"""把校准结果渲染成单文件看板 dashboard.html。

v2（2026-12-10）：页面改成移动优先 + PWA，数据拆成 digest（列表）与 details（单只详情）。
服务端只产出数字与枚举，中文句子在模板里拼——与 cf/src/index.js 保持同一形状。

本地版把 payload 内联进 HTML（双击就能开）；云端版由 cf/build-page.py 把 payload 换成 fetch。
"""
from __future__ import annotations

import csv
import json
import math
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
TEMPLATE = Path(__file__).resolve().parent / "template.html"
CHART_BARS = 750   # 近 3 年
CHART_POINTS = 250 # 与 cf/src/index.js 一致

GRADE_RANK = {"strong": 3, "weak": 2, "none": 1, "insufficient": 0}
BUCKETS = [
    ("extreme_cold", 0, 10),
    ("cold", 10, 25),
    ("mild_cold", 25, 45),
    ("neutral", 45, 70),
    ("mild_hot", 70, 85),
    ("hot", 85, 95),
    ("extreme_hot", 95, 101),
]


def round1(v):
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return round(f, 1) if math.isfinite(f) else None


def clean(o):
    """json.dumps 默认会写出 NaN，那不是合法 JSON，浏览器 JSON.parse 会直接抛错。"""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    return o


def bucket_of(temp):
    if temp is None or temp != temp:
        return "na"
    for key, lo, hi in BUCKETS:
        if lo <= temp < hi:
            return key
    return "na"


def load_closes(rid: str) -> list[float]:
    p = RAW / f"{rid}.csv"
    if not p.exists():
        return []
    vals: list[float] = []
    with p.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            try:
                vals.append(float(r["close"]))
            except (KeyError, TypeError, ValueError):
                continue
    return vals


def sma(vals: list[float], n: int) -> list[float | None]:
    out: list[float | None] = [None] * len(vals)
    total = 0.0
    for i, v in enumerate(vals):
        total += v
        if i >= n:
            total -= vals[i - n]
        if i >= n - 1:
            out[i] = total / n
    return out


def chart_series(closes: list[float]) -> dict:
    """均线在完整序列上算完再降采样：先降采样再算 MA200 会算错。"""
    if len(closes) < 2:
        return {"chart": [], "ma200": []}
    window = closes[-CHART_BARS:]
    base = window[0]
    ma = sma(closes, 200)
    start = len(closes) - len(window)
    idx = [start + round(i * (len(window) - 1) / (CHART_POINTS - 1)) for i in range(CHART_POINTS)]
    chart = [round1(closes[i] / base * 100) for i in idx]
    ma200 = [None if ma[i] is None else round1(ma[i] / base * 100) for i in idx]
    return {"chart": chart, "ma200": ma200}


def group(g: dict) -> dict:
    f = (g or {}).get("fwd250") or {}
    has = bool(f.get("n"))
    return {
        "events": (g or {}).get("events", 0),
        "med250": round1(f.get("med")) if has else None,
        "win250": round1(f.get("win")) if has else None,
        "dd250": round1((g or {}).get("dd250_med")),
    }


VOL_TARGET = 20.0   # 仓位上限 = VOL_TARGET / 60 日年化波动，封顶 100%
TREND_MIN_TEMP = 45.0  # 与 src/backtest.py 一致：破位只在体温 ≥45 时算卖信号


def pos_cap(vol60):
    """波动决定上限，不决定时点：波动越高，单市场仓位上限越低。

    回测（15 年、月度调仓、换手 0.1–0.7 次/年）：20% 目标波动把上证的最大回撤
    从 −48.5% 降到 −36.4%、创业板从 −68.7% 降到 −55.0%，年化基本不变。
    """
    if vol60 is None:
        return None
    try:
        v = float(vol60)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v) or v <= 0:
        return None
    return max(1, min(100, round(VOL_TARGET / v * 100)))


# ---------------------------------------------------------------- decide
# 与 cf/src/decide.js 一一对应：只给枚举与数字，中文句子在模板里拼。

def _ev(grp: dict | None, base: dict) -> dict:
    has = bool(grp and grp.get("events") and grp.get("med250") is not None)
    return {
        "n": grp.get("events") if grp else None,
        "med": grp.get("med250") if has else None,
        "win": grp.get("win250") if has else None,
        "base_med": base.get("med"),
        "base_win": base.get("win"),
    }


def decide(row: dict) -> dict:
    t = row["temp"]
    dd = row["dd"]
    bias200 = row.get("bias200")
    g = row["grades"]
    cold_g, hot_g, dd_g = g["cold"], g["hot"], g["dd10"]
    trend_g = g.get("trend", "insufficient")
    cold_usable = row.get("cold_usable", True)
    zones, dd10, base = row["zones"], row["dd10"], row["base"]
    trend = row.get("trend") or {}

    def out(kind, via, extra=None):
        d = {"kind": kind, "via": via, "dd": None, "n": None, "med": None, "win": None,
             "base_med": None, "base_win": None}
        if extra:
            d.update(extra)
        return d

    if not row.get("investable", True):
        return out("ref", "none")
    if t is None or t != t:
        return out("na", "none")

    # 破位：收盘在 MA200 之下（bias200 < 0）。
    # 只在体温 ≥45 时才当卖出信号：25–45 档 6 个 A 股指数没有一致结构（−7.6 ~ +11.7pp），
    # 45–70 档才一致为负（胜率 9–39%）。极冷区的破位更是最强买点（创业板 +20.9%/70%）。
    broken = bias200 is not None and bias200 < 0
    if broken and t >= TREND_MIN_TEMP and t < 85 and trend_g in ("strong", "weak"):
        if trend_g == "strong" and t >= 45:
            return out("trim2", "trend", _ev(trend, base))
        return out("trim1", "trend", _ev(trend, base))

    if t <= 10 and cold_g in ("strong", "weak"):
        return out("buy2", "temp", _ev(zones["cold"], base))
    if t <= 25 and cold_g == "strong":
        return out("buy1", "temp", _ev(zones["cold"], base))
    if t <= 25 and cold_g == "weak":
        return out("buy0", "temp", _ev(zones["cold"], base))
    if t <= 25 and cold_g == "none":
        return out("observe", "temp", _ev(zones["cold"], base))

    # 回撤信号只在分位信号失灵的市场才算独立信息（A股/港股里两者重叠 51–66%）
    if dd is not None and dd <= -20 and dd_g in ("strong", "weak") and not cold_usable:
        return out("buy1", "dd", {**_ev(dd10, base), "dd": dd})
    if dd is not None and dd <= -10 and dd_g == "strong" and not cold_usable:
        return out("buy0", "dd", {**_ev(dd10, base), "dd": dd})

    if t >= 95 and hot_g == "strong":
        return out("sell2", "hot", _ev(zones["hot"], base))
    if t >= 85 and hot_g == "strong":
        return out("sell1", "hot", _ev(zones["hot"], base))
    if t >= 85 and hot_g == "weak":
        return out("hold", "hot-weak", _ev(zones["hot"], base))
    if t >= 85:
        return out("hold", "hot-none", _ev(zones["hot"], base))
    if t >= 70 and hot_g in ("strong", "weak"):
        return out("hold", "warm", _ev(zones["hot"], base))

    # 破位但这个市场历史上破位后还涨（美股/日本）：给结论，不给减仓
    if broken and t >= TREND_MIN_TEMP:
        return out("hold", "break-none", _ev(trend, base))

    return out("neutral", "none", {"dd": dd if dd is not None else None})


# ---------------------------------------------------------------- payload

def build_payload(cal: list[dict]) -> dict:
    rows, details = [], {}
    for r in cal:
        latest = r["latest"]
        v = r["verdict"]
        zones = {"cold": group(r["zones"]["cold_zone"]), "hot": group(r["zones"]["hot_zone"])}
        dd10 = group(r["dd_groups"]["dd10"])
        trend = group((r.get("trend_groups") or {}).get("trend"))
        base = {
            "n": r["base"]["250"]["n"],
            "med": round1(r["base"]["250"]["med"]),
            "win": round1(r["base"]["250"]["win"]),
        }
        grades = {"cold": v["cold_grade"], "hot": v["hot_grade"], "dd10": v["dd10_grade"],
                  "trend": v.get("trend_grade", "insufficient")}
        vol60 = round1(latest.get("vol60"))
        cap = pos_cap(vol60)
        stat = {
            "investable": r["investable"],
            "temp": latest["temp"],
            "dd": latest["dd_3y"],
            "bias200": latest.get("bias200"),
            "grades": grades,
            "cold_usable": v.get("cold_usable", True),
            "zones": zones,
            "dd10": dd10,
            "trend": trend,
            "base": base,
        }
        action = decide(stat)
        hist = latest.get("temp_hist") or []
        rows.append({
            "id": r["id"],
            "name": r["name"],
            "region": r["region"],
            "cur": r["currency"],
            "investable": r["investable"],
            "note": r.get("note") or None,
            "date": latest["date"],
            "temp": round1(latest["temp"]),
            "dd_3y": round1(latest["dd_3y"]),
            "bias200": round1(latest["bias200"]),
            "chg5": round1(hist[-1] - hist[-6]) if len(hist) >= 6 else None,
            "bucket": bucket_of(latest["temp"]),
            "action": action,
            "vol60": vol60,
            "pos_cap": cap,
            "grade": {
                "buy": grades["cold"] if GRADE_RANK[grades["cold"]] >= GRADE_RANK[grades["dd10"]] else grades["dd10"],
                "sell": max((grades["hot"], grades["trend"]), key=lambda k: GRADE_RANK[k]),
            },
        })
        closes = load_closes(r["id"])
        details[r["id"]] = {
            "schema": 2,
            "id": r["id"],
            "name": r["name"],
            "close": round1(latest["close"]),
            "published": r.get("published") or r["first"],
            "first": r["first"],
            "rows": r["rows"],
            "rank_window": r["rank_window"],
            **chart_series(closes),
            "base": base,
            "zones": zones,
            "dd": {"dd10": dd10},
            "trend": trend,
            "grades": grades,
            "short_history": bool(v.get("short_history")),
            "trend_override": bool(v.get("trend_override")),
            "cold_usable": v.get("cold_usable", True),
            "vol60": vol60,
            "pos_cap": cap,
            "pct_bias": round1(latest["pct_bias"]),
            "pct_price": round1(latest["pct_price"]),
        }

    rows.sort(key=lambda x: (x["temp"] if x["temp"] is not None else 999))
    dates = sorted({r["date"] for r in rows if r.get("date")})
    return clean({
        "schema": 2,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "backtest_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "data_dates": dates,
        "errors": [],
        "rows": rows,
        "details": details,
    })


def render(payload: dict) -> str:
    tpl = TEMPLATE.read_text(encoding="utf-8")
    data_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    dates = "、".join(payload["data_dates"])
    n = sum(1 for r in payload["rows"] if r["investable"])
    stamp = f"生成 {payload['generated_at'][:16].replace('T', ' ')} · 各市场最后交易日 {dates} · {n} 个可投指数"
    return (
        tpl.replace("<!--SUB-->", stamp)
        .replace(
            "<!--PAYLOAD-->",
            f'<script id="payload" type="application/json">{data_json}</script>',
        )
        .replace(
            "/*PAYLOAD_BOOT*/",
            "DATA = JSON.parse(document.getElementById('payload').textContent);\n"
            "DETAILS = DATA.details || {};",
        )
        .replace(
            "<!--REFRESH_NOTE-->",
            "<b>刷新：</b>双击目录里的 <code>refresh.bat</code>，脚本抓数、重跑回测、重写本页，约 40 秒。",
        )
    )


def main() -> int:
    cal_path = ROOT / "data" / "calibration.json"
    if not cal_path.exists():
        print("run src/backtest.py first", file=sys.stderr)
        return 1
    cal = json.loads(cal_path.read_text(encoding="utf-8"))
    payload = build_payload(cal)
    html = render(payload)
    out = ROOT / "dashboard.html"
    out.write_text(html, encoding="utf-8")

    rows = payload["rows"]
    buy = sum(1 for r in rows if r["investable"] and r["action"]["kind"] in ("buy0", "buy1", "buy2"))
    sell = sum(1 for r in rows if r["investable"] and r["action"]["kind"] in ("sell1", "sell2", "trim1", "trim2"))
    print(f"wrote {out}  ({out.stat().st_size/1024:.0f} KB, {len(rows)} rows)")
    print(f"buy={buy} sell={sell}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
