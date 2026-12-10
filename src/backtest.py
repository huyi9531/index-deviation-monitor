"""信号校准：偏离度到底能不能用？

对每个指数做事件研究（event study）：
  事件 = 信号区间进入条件的第一天；事件之间至少间隔 MIN_GAP 个交易日，
         否则同一次下跌会被数成几十次（样本自相关，统计不可信）
  结果 = 事件后 20/60/250 个交易日的收益，以及 250 日内相对起点的最大回撤

基准 = 全样本任意一天的同期收益分布。
edge  = 事件组的中位收益 - 基准中位收益。

两套信号分开验证，因为它们的适用市场不同：
  A. 体温（分位法）：BIAS200 的滚动分位 + 价格滚动分位的均值。
     适合「有明确牛熊周期、长期不趋势性上行」的市场（A 股、港股）。
  B. 回撤（位置法）：相对近 3 年高点的回撤深度。
     适合长期单边上涨、永远跌不到低分位的市场（美股、印度）。

结论只认两件事：
  1) 冷信号组 250 日胜率与收益显著高于基准 -> 这个指数的「跌多了买」有依据
  2) 热信号组 250 日收益显著低于基准 -> 「涨多了卖」有依据
两条都不成立时，标「信号弱，不构成动作依据」。这不是占位符，是回测结论。
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from indicators import bias_pct, drawdown_pct, forward_return, rolling_pct_rank, sma  # noqa: E402
from universe import UNIVERSE, IndexDef  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"

SAMPLE_BARS = 3780        # 约 15 年，跨市场统一窗口
BIAS_WINDOW = 200
RANK_WINDOW_MAX = 1250    # 约 5 年
RANK_WINDOW_MIN = 500     # 历史短的指数（恒生科技/科创50）自动收缩
MIN_GAP = 60              # 事件去重间隔（交易日）
HORIZONS = (20, 60, 250)
TREND_MA = 200            # 破位信号用的均线
TREND_CONFIRM = 3         # 连续几日收在均线下方才算破位，过滤单日假阳线
TREND_MIN_TEMP = 45.0     # 破位只在体温 ≥45（中性及以上）时算卖信号
VOL_WINDOW = 60           # 仓位上限用的波动窗口

# 体温档位（0-100）
BUCKETS = [
    ("extreme_cold", 0.0, 10.0),
    ("cold", 10.0, 25.0),
    ("mild_cold", 25.0, 45.0),
    ("neutral", 45.0, 70.0),
    ("mild_hot", 70.0, 85.0),
    ("hot", 85.0, 95.0),
    ("extreme_hot", 95.0, 100.01),
]

# 回撤档位（相对近 3 年高点的跌幅，负数）
DD_LEVELS = [-10.0, -20.0, -30.0]


def load(idx: IndexDef) -> tuple[list[str], np.ndarray]:
    p = RAW / f"{idx.id}.csv"
    if not p.exists():
        raise FileNotFoundError(p)
    dates: list[str] = []
    closes: list[float] = []
    with p.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            try:
                closes.append(float(r["close"]))
                dates.append(r["date"])
            except (KeyError, TypeError, ValueError):
                continue
    if idx.valid_from:
        keep = [i for i, d in enumerate(dates) if d >= idx.valid_from]
        if keep:
            dates = [dates[i] for i in keep]
            closes = [closes[i] for i in keep]
    n = min(len(closes), SAMPLE_BARS)
    return dates[-n:], np.asarray(closes[-n:], dtype=float)


def rank_window(n: int) -> int:
    return max(RANK_WINDOW_MIN, min(RANK_WINDOW_MAX, int(n * 0.5)))


def temperature(close: np.ndarray, rw: int) -> dict[str, np.ndarray]:
    """体温 = BIAS200 的滚动分位 与 价格滚动分位 的均值（两者都不含当日自身）。"""
    bias = bias_pct(close, BIAS_WINDOW)
    pct_bias = rolling_pct_rank(bias, rw)
    pct_price = rolling_pct_rank(close, rw)
    both = np.isfinite(pct_bias) & np.isfinite(pct_price)
    temp = np.where(
        both,
        (pct_bias + pct_price) / 2.0,
        np.where(np.isfinite(pct_bias), pct_bias, np.where(np.isfinite(pct_price), pct_price, np.nan)),
    )
    return {"bias": bias, "pct_bias": pct_bias, "pct_price": pct_price, "temp": temp}


def _event_starts(mask: np.ndarray, min_gap: int = MIN_GAP) -> np.ndarray:
    """连续 True 区间取起点；相邻事件间隔小于 min_gap 的合并为一个。"""
    idx = np.flatnonzero(mask)
    if idx.size == 0:
        return idx
    keep = [int(idx[0])]
    for i in idx[1:]:
        if i - keep[-1] >= min_gap:
            keep.append(int(i))
    return np.asarray(keep, dtype=int)


def _path_drawdown(close: np.ndarray, start: int, horizon: int) -> float:
    end = min(start + horizon, close.size - 1)
    seg = close[start:end + 1]
    if seg.size < 2:
        return float("nan")
    return float((seg.min() / close[start] - 1.0) * 100.0)


def _stats(x: np.ndarray) -> dict[str, float | int]:
    x = x[np.isfinite(x)]
    if x.size == 0:
        return {"n": 0, "med": float("nan"), "mean": float("nan"), "win": float("nan")}
    return {
        "n": int(x.size),
        "med": float(np.median(x)),
        "mean": float(x.mean()),
        "win": float((x > 0).mean() * 100.0),
    }


def _run_group(close: np.ndarray, fwd: dict, starts: np.ndarray, days: int) -> dict:
    entry: dict = {"days": days, "events": int(starts.size)}
    for h in HORIZONS:
        entry[f"fwd{h}"] = _stats(fwd[h][starts])
        dd = np.array([_path_drawdown(close, int(s), h) for s in starts])
        dd = dd[np.isfinite(dd)]
        entry[f"dd{h}_med"] = float(np.median(dd)) if dd.size else float("nan")
    return entry


def _edge(group: dict, base_med: float, min_events: int = 4) -> float:
    if group.get("events", 0) < min_events:
        return float("nan")
    med = group.get("fwd250", {}).get("med", float("nan"))
    if not np.isfinite(med):
        return float("nan")
    return float(med - base_med)


def calibrate(idx: IndexDef) -> dict:
    dates, close = load(idx)
    n = close.size
    rw = rank_window(n)
    ind = temperature(close, rw)
    temp = ind["temp"]

    fwd = {h: forward_return(close, h) for h in HORIZONS}
    base = {h: _stats(fwd[h]) for h in HORIZONS}

    buckets: dict[str, dict] = {}
    for name, lo, hi in BUCKETS:
        mask = np.isfinite(temp) & (temp >= lo) & (temp < hi)
        buckets[name] = _run_group(close, fwd, _event_starts(mask), int(mask.sum()))

    zones: dict[str, dict] = {}
    for zname, cond in (("cold_zone", lambda t: t <= 25.0), ("hot_zone", lambda t: t >= 85.0)):
        mask = np.isfinite(temp) & cond(temp)
        zones[zname] = _run_group(close, fwd, _event_starts(mask), int(mask.sum()))

    # 回撤信号（相对近 3 年高点）
    dd3y = drawdown_pct(close, min(750, n - 1))
    dd_groups: dict[str, dict] = {}
    for lvl in DD_LEVELS:
        mask = np.isfinite(dd3y) & (dd3y <= lvl)
        dd_groups[f"dd{int(abs(lvl))}"] = _run_group(close, fwd, _event_starts(mask), int(mask.sum()))

    cold_edge = _edge(zones["cold_zone"], base[250]["med"])
    # 破位信号（卖）：连续 TREND_CONFIRM 日收在 MA200 下方。
    # 只统计「体温 > 25」的部分——极冷区的破位是最强买点（创业板 +20.9%/胜率 70%、
    # 上证 +12.3%/100%、恒生科技 +33%/100%），把那段算进卖出信号会得出反向结论。
    ma200 = sma(close, TREND_MA)
    below = np.isfinite(ma200) & (close < ma200)
    broken = np.zeros(n, dtype=bool)
    for i in range(TREND_CONFIRM - 1, n):
        if below[i - TREND_CONFIRM + 1 : i + 1].all():
            broken[i] = True
    sell_zone = broken & np.isfinite(temp) & (temp >= TREND_MIN_TEMP) & (temp < 85.0)
    trend_group = _run_group(close, fwd, _event_starts(sell_zone), int(sell_zone.sum()))
    # 回撤法与分位法在同一市场高度冗余：A 股/港股/韩国里 51–66% 的回撤事件
    # 落在冷区前后一年内（同一轮下跌的两种刻度）。只有当分位法在本市场不可用时，
    # 回撤法才提供独立信息（美股/日本：冷区几乎不触发，重叠 0–19%）。
    cold_usable = zones["cold_zone"]["events"] >= 4
    hot_edge = _edge(zones["hot_zone"], base[250]["med"])
    dd10_edge = _edge(dd_groups["dd10"], base[250]["med"])
    dd20_edge = _edge(dd_groups["dd20"], base[250]["med"])
    trend_edge = _edge(trend_group, base[250]["med"])

    def _grade(grp: dict, edge: float, direction: str, base_win: float) -> str:
        """strong / weak / none / insufficient——四档，不把「没验证」硬说成「有效」。

        阈值是事先定下的先验，不是拿回测拟合出来的；之后不再调，调了就是曲线拟合。
        买入看胜率提升（降低亏损概率），卖出看收益衰减（顶部收益变异）。
        """
        if grp.get("events", 0) < 4 or not np.isfinite(edge):
            return "insufficient"
        d_win = grp["fwd250"]["win"] - base_win
        if direction == "buy":
            if d_win >= 8 and edge >= 5:
                return "strong"
            if d_win >= 3 or edge >= 8:
                return "weak"
            return "none"
        med = grp["fwd250"]["med"]
        # 减仓的理由是「这一年大概率亏钱」：中位还是正收益、或比基准还高，都不构成卖出信号。
        # 罗素 2000 就是被这条挡掉的——它各档破位后一年中位都是正收益。
        if edge > 0 or not np.isfinite(med) or med >= 0:
            return "none"
        if edge <= -10 or d_win <= -15:
            return "strong"
        if edge <= -3 or d_win <= -8:
            return "weak"
        return "none"

    cold_grade = _grade(zones["cold_zone"], cold_edge, "buy", base[250]["win"])
    hot_grade = _grade(zones["hot_zone"], hot_edge, "sell", base[250]["win"])
    dd10_grade = _grade(dd_groups["dd10"], dd10_edge, "buy", base[250]["win"])
    dd20_grade = _grade(dd_groups["dd20"], dd20_edge, "buy", base[250]["win"])

    # 历史不足 8 年（约 2000 个交易日）的指数，事件之间高度重叠、独立样本极少，
    # 强信号一律降为 weak：恒生科技 5 年、科创 50 7 年，都不该拿 6 次重叠事件说「胜率 100%」。
    short_history = n < 2000
    if short_history:
        cold_grade = "weak" if cold_grade == "strong" else cold_grade
        hot_grade = "weak" if hot_grade == "strong" else hot_grade
        dd10_grade = "weak" if dd10_grade == "strong" else dd10_grade
        dd20_grade = "weak" if dd20_grade == "strong" else dd20_grade
    trend_grade = _grade(trend_group, trend_edge, "sell", base[250]["win"])
    if short_history:
        trend_grade = "weak" if trend_grade == "strong" else trend_grade
    # 人工覆盖（如恒生科技）——见 universe.py 的 trend_grade_override 注释
    if idx.trend_grade_override:
        trend_grade = idx.trend_grade_override

    # 单调性：档位序 vs 未来 250 日收益中位数（Spearman 秩相关）
    order = [nm for nm, _, _ in BUCKETS]
    xs, ys = [], []
    for rank, name in enumerate(order):
        med = buckets.get(name, {}).get("fwd250", {}).get("med")
        if med is not None and np.isfinite(med):
            xs.append(rank)
            ys.append(med)
    spearman = float("nan")
    if len(xs) >= 4:
        spearman = float(np.corrcoef(np.argsort(np.argsort(xs)), np.argsort(np.argsort(ys)))[0, 1])

    last = -1
    latest = {
        "date": dates[last],
        "close": float(close[last]),
        "bias200": float(ind["bias"][last]),
        "pct_bias": float(ind["pct_bias"][last]),
        "pct_price": float(ind["pct_price"][last]),
        "temp": float(temp[last]),
        "dd_3y": float(dd3y[last]),
        "vol60": float(np.std(np.diff(np.log(close[-(VOL_WINDOW + 1):]))) * np.sqrt(252) * 100.0)
        if n > VOL_WINDOW else float("nan"),
        "dd_all": float(drawdown_pct(close, None)[last]),  # 窗口内（15 年）最深回撤，非指数全历史
        "temp_hist": [float(x) for x in temp[-30:]],
    }

    return {
        "id": idx.id,
        "name": idx.name,
        "region": idx.region,
        "currency": idx.currency,
        "investable": idx.investable,
        "note": idx.note,
        "rows": int(n),
        "first": dates[0],
        # 指数自身的历史起点（真实发布日），与回测窗口起点分开，避免把「窗口 15 年」误读成「指数只有 15 年」
        "published": idx.valid_from or dates[0],
        "rank_window": rw,
        "latest": latest,
        "base": {str(h): base[h] for h in HORIZONS},
        "buckets": buckets,
        "zones": zones,
        "dd_groups": dd_groups,
        "trend_groups": {"trend": trend_group},
        "verdict": {
            "cold_edge": cold_edge,
            "hot_edge": hot_edge,
            "dd10_edge": dd10_edge,
            "dd20_edge": dd20_edge,
            "cold_grade": cold_grade,
            "hot_grade": hot_grade,
            "dd10_grade": dd10_grade,
            "dd20_grade": dd20_grade,
            "cold_n": zones["cold_zone"]["events"],
            "hot_n": zones["hot_zone"]["events"],
            "dd10_n": dd_groups["dd10"]["events"],
            "dd20_n": dd_groups["dd20"]["events"],
            "spearman_250": spearman,
            "short_history": short_history,
            "cold_usable": cold_usable,
            "trend_edge": trend_edge,
            "trend_grade": trend_grade,
            "trend_n": trend_group["events"],
            "trend_override": bool(idx.trend_grade_override),
        },
    }


def main() -> int:
    out = []
    for idx in UNIVERSE:
        try:
            res = calibrate(idx)
            out.append(res)
            v = res["verdict"]
            print(
                f"{res['id']:10s} {res['name']:12s} n={res['rows']:5d} rw={res['rank_window']:4d} "
                f"temp={res['latest']['temp']:5.1f} dd3y={res['latest']['dd_3y']:6.1f} | "
                f"cold {v['cold_grade']:12s} edge={v['cold_edge']:7.1f} n={v['cold_n']:3d} | "
                f"hot {v['hot_grade']:12s} edge={v['hot_edge']:7.1f} n={v['hot_n']:3d} | "
                f"dd10 {v['dd10_grade']:12s} edge={v['dd10_edge']:7.1f} n={v['dd10_n']:3d} | "
                f"trend {v['trend_grade']:12s} edge={v['trend_edge']:7.1f} n={v['trend_n']:3d} | "
                f"vol60={res['latest']['vol60']:5.1f} rho={v['spearman_250']:5.2f}"
            )
        except Exception as e:  # noqa: BLE001
            print(f"FAIL {idx.id}: {type(e).__name__}: {e}", file=sys.stderr)

    dest = ROOT / "data" / "calibration.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nwrote {dest} ({len(out)} indices)")
    return 0 if len(out) == len(UNIVERSE) else 1


if __name__ == "__main__":
    raise SystemExit(main())
