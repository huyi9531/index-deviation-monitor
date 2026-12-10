"""把校准结果渲染成单文件看板 dashboard.html。

设计目标：每天打开一眼能答三个问题——谁冷了、谁热了、我现在该不该动手。
所以主表只留六列，其余全塞进展开行。结论写在最上面，不让人自己推。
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
CHART_BARS = 750  # 约 3 年

GRADE_ZH = {
    "strong": "有依据",
    "weak": "弱",
    "none": "无依据",
    "insufficient": "样本不足",
}
BUCKET_ZH = [
    ("extreme_cold", "极冷"),
    ("cold", "偏冷"),
    ("mild_cold", "偏凉"),
    ("neutral", "中性"),
    ("mild_hot", "偏温"),
    ("hot", "偏热"),
    ("extreme_hot", "极热"),
]


def clean(o):
    """json.dumps 默认会写出 NaN，那不是合法 JSON，浏览器 JSON.parse 会直接抛错。"""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    return o


def bucket_of(temp: float | None) -> tuple[str, str]:
    if temp is None or temp != temp:
        return "na", "无数据"
    for key, zh in BUCKET_ZH:
        lo, hi = {
            "extreme_cold": (0, 10),
            "cold": (10, 25),
            "mild_cold": (25, 45),
            "neutral": (45, 70),
            "mild_hot": (70, 85),
            "hot": (85, 95),
            "extreme_hot": (95, 101),
        }[key]
        if lo <= temp < hi:
            return key, zh
    return "na", "无数据"


def load_series(rid: str) -> list[float]:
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
    return vals[-CHART_BARS:]


def zone_word(t: float) -> str:
    if t >= 95:
        return "极热"
    if t >= 85:
        return "过热"
    if t >= 70:
        return "偏温"
    if t <= 10:
        return "极冷"
    if t <= 25:
        return "偏冷"
    if t <= 45:
        return "偏凉"
    return "中性"


def decide(row: dict) -> dict:
    """把回测结论和当前读数合成一句可执行的话。

    原则：只在该指数「历史上真有效」的信号区给动作；
    没通过验证的，即使读数极端也只写「观察」，不给买卖建议。
    """
    v = row["verdict"]
    latest = row["latest"]
    t = latest["temp"]
    dd = latest["dd_3y"]
    cold_g = v["cold_grade"]
    hot_g = v["hot_grade"]
    dd_g = v["dd10_grade"]

    cold_zone = row["zones"]["cold_zone"]
    hot_zone = row["zones"]["hot_zone"]
    dd10 = row["dd_groups"]["dd10"]
    cold_usable = v.get("cold_usable", True)

    def ev(group: dict) -> str:
        f = group["fwd250"]
        if group["events"] < 1 or f["n"] == 0:
            return "历史无同类样本"
        return f"历史类似位置 {group['events']} 次，1 年后中位 {f['med']:+.1f}%、胜率 {f['win']:.0f}%"

    base = row["base"]["250"]

    # 1) 买信号
    if t is not None and t != t:
        return {"kind": "na", "label": "数据不足", "why": "历史长度不够算分位", "hint": "—"}
    if t <= 10 and cold_g in ("strong", "weak"):
        return {
            "kind": "buy2",
            "label": "极冷 · 分批加码",
            "why": f"体温 {t:.0f} 分，落在 5 年区间最冷 10%；{ev(cold_zone)}（基准 {base['med']:+.1f}%/{base['win']:.0f}%）",
            "hint": "有闲钱就投这里，分 3 次；纯月定投的话增量可忽略",
        }
    if t <= 25 and cold_g == "strong":
        return {
            "kind": "buy1",
            "label": "偏冷 · 加码",
            "why": f"体温 {t:.0f} 分；{ev(cold_zone)}（基准 {base['med']:+.1f}%/{base['win']:.0f}%）",
            "hint": "有新增资金时优先投这里；改月定投金额意义不大",
        }
    if t <= 25 and cold_g == "weak":
        return {
            "kind": "buy0",
            "label": "偏冷 · 可小幅加",
            "why": f"体温 {t:.0f} 分，但历史超额有限；{ev(cold_zone)}",
            "hint": "可小幅加，别重仓押（历史短或超额有限）",
        }
    if t <= 25 and cold_g == "none":
        return {
            "kind": "observe",
            "label": "偏冷 · 但不建议抄底",
            "why": f"体温只有 {t:.0f} 分，可这个市场历史上「跌多了」并不反弹：{ev(cold_zone)}",
            "hint": "只维持原计划定投，不加码",
        }
    # 回撤信号只在分位信号不可用的市场才算独立信息：A 股/港股/韩国里两者重叠
    # 51–66%（同一轮下跌的两种刻度），重复触发等于把同一件事算两遍。
    if dd is not None and dd <= -20 and dd_g in ("strong", "weak") and not cold_usable:
        return {
            "kind": "buy1",
            "label": f"深跌 {dd:.0f}% · 加码",
            "why": f"距 3 年高点 {dd:.0f}%；{ev(dd10)}",
            "hint": "分 2–3 次买，别赌一把反弹",
        }
    if dd is not None and dd <= -10 and dd_g == "strong" and not cold_usable:
        return {
            "kind": "buy0",
            "label": f"回调 {dd:.0f}% · 小幅加",
            "why": f"距 3 年高点 {dd:.0f}%；{ev(dd10)}",
            "hint": "有新增资金时优先投，别改月定投",
        }

    # 2) 卖信号
    if t >= 95 and hot_g == "strong":
        return {
            "kind": "sell2",
            "label": f"{zone_word(t)} · 减仓 1/3",
            "why": f"体温 {t:.0f} 分（5 年最热 5%）；{ev(hot_zone)}",
            "hint": "减浮盈最多的那份，留底仓；改善的是回撤，不是收益",
        }
    if t >= 85 and hot_g == "strong":
        return {
            "kind": "sell1",
            "label": f"{zone_word(t)} · 减仓 1/4",
            "why": f"体温 {t:.0f} 分；{ev(hot_zone)}（基准 {base['med']:+.1f}%/{base['win']:.0f}%）",
            "hint": "只减仓不清仓；历史样本只有 2 次泡沫，可能失效",
        }
    if t >= 85 and hot_g == "weak":
        return {
            "kind": "hold",
            "label": f"{zone_word(t)} · 停投不减仓",
            "why": f"体温 {t:.0f} 分，但历史上这里卖出只是小亏：{ev(hot_zone)}",
            "hint": "暂停新增，等回落再说",
        }
    if t >= 85:
        return {
            "kind": "hold",
            "label": f"{zone_word(t)} · 不动",
            "why": f"体温 {t:.0f} 分，但历史上「涨多了还会涨」：{ev(hot_zone)}",
            "hint": "别卖出——这正是多数人错过主升浪的地方",
        }
    if t >= 70 and hot_g in ("strong", "weak"):
        return {
            "kind": "hold",
            "label": f"{zone_word(t)} · 暂缓加仓",
            "why": f"体温 {t:.0f} 分；{ev(hot_zone)}",
            "hint": "原计划定投可以继续，但不额外加",
        }

    # 兜底不再写死「中性」：80 分的指数不该被叫成中性，档位词跟着读数走
    return {
        "kind": "neutral",
        "label": f"{zone_word(t)} · 按计划",
        "why": f"体温 {t:.0f} 分（{zone_word(t)}），回撤 {dd:.0f}%，都没触及这个市场验证过的信号区" if dd is not None and dd == dd else f"体温 {t:.0f} 分（{zone_word(t)}）",
        "hint": "不动作就是最好的动作",
    }


def build_rows(cal: list[dict]) -> list[dict]:
    rows = []
    for r in cal:
        series = load_series(r["id"])
        norm = []
        if series:
            base = series[0]
            norm = [round(v / base * 100, 2) for v in series]
        t = r["latest"]["temp"]
        key, zh = bucket_of(t)
        # 买信号取「体温法」和「回撤法」里更强的那个：费半、道指这类市场
        # 分位法永远不触发，只有回撤法有效，分开显示会让人误以为没依据。
        _rank = {"strong": 3, "weak": 2, "none": 1, "insufficient": 0}
        _best = max(
            (r["verdict"]["cold_grade"], r["verdict"]["dd10_grade"]),
            key=lambda g: _rank.get(g, 0),
        )
        action = decide(r)
        if not r["investable"]:
            action = {
                "kind": "ref",
                "label": "情绪参考 · 不交易",
                "why": "VIX 不能直接买，它反映的是期权市场的恐慌程度。读数高说明市场在怕，只在别的指数触发买点时当背景信息看。",
                "hint": "不构成任何买卖动作",
            }
        rows.append(
            {
                **r,
                "bucket": key,
                "bucket_zh": zh,
                "buy_grade": _best,
                "action": action,
                "chart": norm,
            }
        )
    rows.sort(key=lambda x: (x["latest"]["temp"] if x["latest"]["temp"] == x["latest"]["temp"] else 999))
    return rows


def main() -> int:
    cal_path = ROOT / "data" / "calibration.json"
    if not cal_path.exists():
        print("run src/backtest.py first", file=sys.stderr)
        return 1
    cal = json.loads(cal_path.read_text(encoding="utf-8"))
    rows = build_rows(cal)

    # 汇总
    invest = [r for r in rows if r["investable"]]
    cold = [r for r in invest if r["bucket"] in ("extreme_cold", "cold")]
    hot = [r for r in invest if r["bucket"] in ("hot", "extreme_hot")]
    hot_top = [r for r in invest if r["bucket"] in ("mild_hot", "hot", "extreme_hot")]
    buy_signals = [r for r in invest if r["action"]["kind"] in ("buy0", "buy1", "buy2")]
    sell_signals = [r for r in invest if r["action"]["kind"] in ("sell1", "sell2")]

    dates = sorted({r["latest"]["date"] for r in rows})
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    payload = clean({
        "generated_at": stamp,
        "data_dates": dates,
        "rows": rows,
    })

    html = render(payload, cold, hot, hot_top, buy_signals, sell_signals, invest)
    out = ROOT / "dashboard.html"
    out.write_text(html, encoding="utf-8")
    print(f"wrote {out}  ({out.stat().st_size/1024:.0f} KB)")
    print(f"cold={len(cold)} hot={len(hot)} buy={len(buy_signals)} sell={len(sell_signals)}")
    return 0


def render(payload: dict, cold, hot, hot_top, buy_signals, sell_signals, invest) -> str:
    data_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")

    def names(items, limit=4):
        if not items:
            return "无"
        s = "、".join(f"{r['name']}" for r in items[:limit])
        return s + (f" 等 {len(items)} 个" if len(items) > limit else "")

    cold_line = names(cold)
    hot_line = names(sorted(hot_top, key=lambda r: -(r["latest"]["temp"] or 0)))
    buy_line = names(buy_signals)
    sell_line = names(sell_signals)

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>全球指数偏离度监控 · {payload['generated_at']}</title>
<style>
:root {{
  --bg:#f7f7f8; --card:#fff; --ink:#111315; --ink2:#5c6370; --ink3:#8b929e;
  --line:#e4e6ea; --line2:#eef0f3;
  --cold:#2563eb; --cold-bg:#eef4ff;
  --cool:#0ea5e9; --cool-bg:#eff9ff;
  --mid:#6b7280; --mid-bg:#f3f4f6;
  --warm:#f59e0b; --warm-bg:#fff8eb;
  --hot:#e8590c; --hot-bg:#fff1e8;
  --danger:#d92d20; --danger-bg:#fef0ef;
  --ok:#067647; --ok-bg:#ecfdf3;
  --mono:ui-monospace,SFMono-Regular,"SF Mono",Menlo,Consolas,monospace;
}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--ink);
  font:14px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;
  -webkit-font-smoothing:antialiased}}
.wrap{{max-width:1280px;margin:0 auto;padding:32px 24px 80px}}
h1{{font-size:22px;font-weight:650;letter-spacing:-.01em;margin:0 0 6px}}
.sub{{color:var(--ink3);font-size:12.5px;font-family:var(--mono)}}
.verdicts{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:24px 0 20px}}
@media(max-width:900px){{.verdicts{{grid-template-columns:1fr 1fr}}}}
.vcard{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px}}
.vcard .k{{font-size:11.5px;color:var(--ink3);letter-spacing:.06em;text-transform:uppercase}}
.vcard .v{{font-size:15px;font-weight:600;margin-top:6px;line-height:1.45}}
.vcard .n{{font-size:12px;color:var(--ink2);margin-top:4px}}
.vcard.cold{{border-left:3px solid var(--cold)}}
.vcard.hot{{border-left:3px solid var(--hot)}}
.vcard.buy{{border-left:3px solid var(--ok)}}
.vcard.sell{{border-left:3px solid var(--danger)}}

.note{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px;margin:0 0 22px}}
.note h2{{font-size:13px;margin:0 0 8px;font-weight:650;letter-spacing:.02em}}
.note p{{margin:0 0 7px;color:var(--ink2);font-size:13px;line-height:1.65}}
.note p:last-child{{margin-bottom:0}}
.note b{{color:var(--ink)}}
.note code{{font-family:var(--mono);font-size:12px;background:#f1f2f4;padding:1px 5px;border-radius:4px}}
.note.howto{{border-left:3px solid #111315}}

.bar{{display:flex;height:34px;border-radius:9px;overflow:hidden;margin:0 0 10px;border:1px solid var(--line)}}
.bar div{{display:flex;align-items:center;justify-content:center;font-size:11.5px;font-variant-numeric:tabular-nums;color:#fff;font-weight:600}}

.toolbar{{display:flex;gap:8px;align-items:center;margin:22px 0 10px;flex-wrap:wrap}}
.toolbar button{{border:1px solid var(--line);background:var(--card);color:var(--ink2);border-radius:8px;
  padding:6px 12px;font-size:12.5px;cursor:pointer;font-family:inherit}}
.toolbar button.on{{background:var(--ink);color:#fff;border-color:var(--ink)}}
.toolbar .sp{{flex:1}}
.toolbar .hint{{font-size:12px;color:var(--ink3)}}

table{{width:100%;border-collapse:separate;border-spacing:0;background:var(--card);
  border:1px solid var(--line);border-radius:12px;overflow:hidden;font-size:13.5px}}
thead th{{text-align:left;font-weight:600;font-size:11.5px;color:var(--ink3);letter-spacing:.05em;
  text-transform:uppercase;padding:10px 12px;background:#fafbfc;border-bottom:1px solid var(--line);
  cursor:pointer;user-select:none;white-space:nowrap}}
thead th:hover{{color:var(--ink)}}
tbody td{{padding:11px 12px;border-bottom:1px solid var(--line2);vertical-align:middle}}
tbody tr:last-child td{{border-bottom:none}}
tbody tr.row{{cursor:pointer}}
tbody tr.row:hover{{background:#fbfbfc}}
.num{{font-family:var(--mono);font-variant-numeric:tabular-nums;text-align:right;white-space:nowrap}}
.name{{font-weight:600}}
.name small{{display:block;font-weight:400;color:var(--ink3);font-size:11.5px}}

.pill{{display:inline-flex;align-items:center;gap:5px;padding:3px 9px;border-radius:999px;
  font-size:12px;font-weight:600;white-space:nowrap}}
.pill.extreme_cold{{background:var(--cold-bg);color:var(--cold)}}
.pill.cold{{background:var(--cool-bg);color:#0369a1}}
.pill.mild_cold{{background:#f0f9ff;color:#0c4a6e}}
.pill.neutral{{background:var(--mid-bg);color:#4b5563}}
.pill.mild_hot{{background:var(--warm-bg);color:#a16207}}
.pill.hot{{background:var(--hot-bg);color:var(--hot)}}
.pill.extreme_hot{{background:var(--danger-bg);color:var(--danger)}}
.pill.na{{background:var(--mid-bg);color:var(--ink3)}}

.tbar{{position:relative;height:6px;background:#eef0f3;border-radius:3px;width:78px;display:inline-block;vertical-align:middle;margin-left:8px}}
.tbar i{{position:absolute;left:0;top:0;bottom:0;border-radius:3px;display:block}}

.act{{font-weight:600;font-size:13px}}
.act.buy2,.act.buy1,.act.buy0{{color:var(--ok)}}
.act.sell2,.act.sell1{{color:var(--danger)}}
.act.hold{{color:var(--hot)}}
.act.neutral,.act.observe{{color:var(--ink2)}}
.act-sub{{font-size:11.5px;color:var(--ink3);margin-top:2px}}

.g{{font-size:11.5px;font-weight:600;font-variant-numeric:tabular-nums}}
.g.s{{color:var(--ok)}} .g.w{{color:#a16207}} .g.n{{color:var(--ink3)}} .g.i{{color:#c2c7cf}}

.detail td{{background:#fbfcfd;padding:0}}
.dbox{{padding:18px 16px 22px;display:grid;grid-template-columns:1.35fr 1fr;gap:22px}}
@media(max-width:900px){{.dbox{{grid-template-columns:1fr}}}}
canvas{{width:100%;height:190px;display:block}}
.dmeta{{font-size:12.5px;color:var(--ink2);line-height:1.75}}
.dmeta b{{color:var(--ink);font-weight:600}}
.evtable{{width:100%;border-collapse:collapse;font-size:12px;margin-top:10px}}
.evtable th{{text-align:left;color:var(--ink3);font-weight:600;padding:5px 6px;border-bottom:1px solid var(--line);font-size:11px}}
.evtable td{{padding:5px 6px;border-bottom:1px solid var(--line2);font-variant-numeric:tabular-nums}}
.evtable td.n{{text-align:right;font-family:var(--mono)}}

@media(max-width:760px){{
  .wrap{{padding:20px 12px 60px}}
  .verdicts{{grid-template-columns:1fr;gap:8px}}
  table{{font-size:12.5px}}
  thead th,tbody td{{padding:9px 8px}}
  thead th:nth-child(3),tbody td:nth-child(3),
  thead th:nth-child(4),tbody td:nth-child(4),
  thead th:nth-child(5),tbody td:nth-child(5),
  thead th:nth-child(7),tbody td:nth-child(7){{display:none}}
  .name small{{display:none}}
  .tbar{{display:none}}
  .dbox{{grid-template-columns:1fr;gap:14px}}
  .toolbar .hint{{display:none}}
  footer{{font-size:11.5px}}
}}
footer{{margin-top:34px;color:var(--ink3);font-size:12px;line-height:1.8}}
footer b{{color:var(--ink2)}}
</style>
</head>
<body>
<div class="wrap">
  <h1>全球指数偏离度监控</h1>
  <div class="sub">生成 {payload['generated_at']} · 各市场最后交易日 {', '.join(payload['data_dates'])} · {len(invest)} 个可投指数 · 回测 15 年 · 每天手动刷新一次就够</div>

  <div class="verdicts">
    <div class="vcard cold"><div class="k">最冷</div><div class="v">{cold_line}</div><div class="n">{len(cold)} 个指数落在偏冷及以下</div></div>
    <div class="vcard hot"><div class="k">最热</div><div class="v">{hot_line}</div><div class="n">{len(hot_top)} 个指数落在偏温及以上，最高 {max([r["latest"]["temp"] for r in hot_top]) if hot_top else 0:.0f} 分</div></div>
    <div class="vcard buy"><div class="k">现在可以动手买</div><div class="v">{buy_line}</div><div class="n">{len(buy_signals)} 个通过了历史验证</div></div>
    <div class="vcard sell"><div class="k">现在可以动手卖</div><div class="v">{sell_line}</div><div class="n">{len(sell_signals)} 个通过了历史验证</div></div>
  </div>

  <div class="note">
    <h2>先说清楚这个工具能做什么、不能做什么</h2>
    <p><b>能做的：</b>把 27 个主要指数放在同一把尺子上，告诉你它现在在自己五年历史的什么位置。跌到极端就提醒你加码，涨到极端就提醒你停止加仓——这两个动作本身不依赖预测。</p>
    <p><b>不能做的：</b>不预测方向。它不知道明天涨跌，也不知道底在哪里。它只回答「这个位置历史上买过之后是什么结果」。</p>
    <p><b>回测说过一件反直觉的事：</b>「涨太多就卖」在大多数市场是错的。15 年数据里，纳指、标普、韩国、科创 50 在极热区之后的一年，收益并没有变差，<b>提前卖掉的代价大于躲过的回撤</b>。真正被验证过的卖出信号只在少数市场成立（沪深 300、中证 1000、恒生、墨西哥）。所以这张表上大量「极热」对应的动作是<b>停投，而不是卖出</b>。</p>
    <p><b>还要分清两件事：</b>低分位之后一年收益确实更高（沪深 300 冷区后 +12.9%，基准 +2.7%），但这<b>不等于</b>「跌多了加码」这个策略能多赚钱。另一份组合级回测算过：把加码做成定投金额 ×2，四条腿的年化增量在 −0.50 ~ +0.33pp 之间，因为加码的边际资金相对于已经投进去的存量太小。信号有前瞻性，和策略能提升收益，是两回事。</p>
    <p><b>组合层面的现实：</b>把这套信号做成完整策略去跑（月度调仓、现金按 0 收益、信号次日收盘执行），10 个指数<b>没有一个达标</b>——年化比纯定投低 0.2–3.8pp，最大回撤只缩 3–29%。拆开看：加码腿的增量是 −0.50 ~ +0.33pp（约等于零），卖出腿在中国/港股为正（Calmar +44%）但在美国是 −3.26pp。<b>所以「加码」只在你有新增资金时才有意义，改月定投的金额没有用。</b></p>
    <p><b>安全不来自信号：</b>来自仓位上限（单一市场不超过组合的 20–25%）、分批、不加杠杆、不用杠杆 ETF。信号只是让你在情绪上不追高、不割肉。</p>
  </div>

  <div class="note howto">
    <h2>怎么用：一张表，三种动作，三条硬规矩</h2>
    <p><b>频率：</b>每周或每月看一次，3 分钟。不要每天看——看得越勤，越容易把噪声当信号，最后还是会手痒追涨杀跌。</p>
    <p><b>只看「当前动作」这一列，只做三种事：</b>①「加码」→ <b>手上有一笔新钱时</b>优先投这里，拆成 2–3 次；如果你只有月定投，把金额调大对年化的影响接近零，别为它改预算。②「停投·不减仓」→ 暂停这个市场的新增投入，已持有的不动。③「减仓」→ 只卖浮盈最多的那份，留底仓，不清仓、不做空。</p>
    <p><b>三条硬规矩：</b>单一市场不超过组合的 20–25%；永远不用杠杆（含 3 倍 ETF、合约、期权）；连续 3 次信号都没带来超额，说明这个市场的结构变了，停用它的信号，别硬套。</p>
    <p><b>刷新：</b>双击目录里的 <code>refresh.bat</code>，脚本抓数、重跑回测、重写本页，约 40 秒。</p>
  </div>

  <div class="bar" id="bar"></div>

  <div class="toolbar">
    <button data-f="all" class="on">全部</button>
    <button data-f="cold">偏冷以下</button>
    <button data-f="hot">偏温以上</button>
    <button data-f="action">有动作</button>
    <span class="sp"></span>
    <span class="hint">点行展开 · 点表头排序</span>
  </div>

  <table id="tbl">
    <thead><tr>
      <th data-sort="name">指数</th>
      <th data-sort="temp" class="num" style="text-align:right">体温</th>
      <th data-sort="bias" class="num" style="text-align:right">乖离 200 日</th>
      <th data-sort="dd" class="num" style="text-align:right">距 3 年高点</th>
      <th data-sort="chg" class="num" style="text-align:right">5 日变化</th>
      <th data-sort="action">当前动作</th>
      <th data-sort="grade">信号可信度</th>
    </tr></thead>
    <tbody></tbody>
  </table>

  <footer>
    <p><b>口径</b>：体温 = [价格相对 200 日均线的乖离率] 在过去约 5 年中的分位，与 [价格本身] 在过去约 5 年中的分位，两者取均值。分位计算不含当天本身。历史不足 5 年的指数（恒生科技、科创 50）自动缩短窗口，表中已标注。</p>
    <p><b>体温不是复合信号：</b>乖离率分位和价格分位都来自同一条价格序列（两者相关系数 0.55–0.92），取均值只是降噪，<b>不构成交叉验证</b>。指望「两个指标同时确认」是没有信息量的——这点已经被单独验证过：同源的两种刻度在 3310 个样本里 0 次分歧。</p>
    <p><b>信号可信度</b>：把历史上每次进入该区域的第一天当作一个事件（两次事件至少隔 60 个交易日），统计事件后 250 个交易日的收益与胜率，与全样本基准比较。有依据 = 胜率提升 ≥8pp 且收益超额 ≥5pp；弱 = 提升 ≥3pp 或超额 ≥8pp；无依据 = 都不满足；样本不足 = 事件少于 4 次。历史不足 8 年的指数（恒生科技、科创 50），因为事件高度重叠、独立样本太少，强信号一律降为「弱」。<b>这是统计不是保证。</b></p>
    <p><b>数据</b>：A 股与港股指数来自新浪财经（AKShare），境外指数来自 Yahoo Finance。均为价格指数，不含分红，所以长期收益被低估约 1–3%/年，分位类指标不受影响。</p>
    <p><b>免责声明</b>：本页由脚本自动生成，不构成投资建议。数据可能有误，历史规律可能失效。投资决策请自行判断并承担后果。</p>
  </footer>
</div>

<script id="payload" type="application/json">{data_json}</script>
<script>
const DATA = JSON.parse(document.getElementById('payload').textContent);
const ROWS = DATA.rows;
const KIND_ORDER = {{neutral:0, observe:1, hold:2, buy0:3, buy1:4, buy2:5, sell1:6, sell2:7, na:8}};
const GRADE_CLS = {{strong:'s', weak:'w', none:'n', insufficient:'i'}};
const GRADE_TXT = {{strong:'有依据', weak:'弱', none:'无依据', insufficient:'样本不足'}};
const BUCKET_COLOR = {{extreme_cold:'#2563eb',cold:'#0ea5e9',mild_cold:'#7dd3fc',neutral:'#9ca3af',mild_hot:'#fbbf24',hot:'#f97316',extreme_hot:'#dc2626',na:'#d1d5db'}};
const fmt = (v,d=1) => (v===null||v===undefined||Number.isNaN(v)) ? '—' : v.toFixed(d);
const pct = v => (v===null||v===undefined||Number.isNaN(v)) ? '—' : (v>0?'+':'') + v.toFixed(1) + '%';

let sortKey = 'temp', sortDir = 1, filter = 'all';
const expanded = new Set();

function chg5(r) {{
  // 体温分相对 5 个交易日前的差：正=在升温，负=在降温
  const t = r.latest && r.latest.temp_hist;
  if (!t || t.length < 6) return null;
  return t[t.length-1] - t[t.length-6];
}}

function rowHTML(r, i) {{
  const ch = chg5(r);
  const a = r.action;
  const g = r.verdict;
  const temp = r.latest.temp;
  const bias = r.latest.bias200;
  const dd = r.latest.dd_3y;
  const gradeBits = ['买 ' + GRADE_TXT[r.buy_grade], '卖 ' + GRADE_TXT[g.hot_grade]];
  const gcls = GRADE_CLS[r.buy_grade] || 'i';
  const gcls2 = GRADE_CLS[g.hot_grade] || 'i';
  const open = expanded.has(r.id);
  let html = `<tr class="row" data-id="${{r.id}}">
    <td><div class="name">${{r.name}}<small>${{r.region}} · ${{r.currency}}${{r.note ? ' · ' + r.note : ''}}</small></div></td>
    <td class="num"><span class="pill ${{r.bucket}}">${{r.bucket_zh}} ${{fmt(temp,0)}}</span>
      <span class="tbar"><i style="width:${{Math.max(2,Math.min(100,temp||0))}}%;background:${{BUCKET_COLOR[r.bucket]}}"></i></span></td>
    <td class="num">${{pct(bias)}}</td>
    <td class="num" style="color:${{dd<-20?'#2563eb':dd<-5?'#0369a1':'inherit'}}">${{pct(dd)}}</td>
    <td class="num" style="color:${{ch===null?'inherit':ch>0?'#dc2626':'#2563eb'}}">${{ch===null?'—':(ch>0?'+':'')+ch.toFixed(1)}}</td>
    <td><div class="act ${{a.kind}}">${{a.label}}</div><div class="act-sub">${{a.hint}}</div></td>
    <td><span class="g ${{gcls}}">${{gradeBits[0]}}</span> <span style="color:#d1d5db">/</span> <span class="g ${{gcls2}}">${{gradeBits[1]}}</span></td>
  </tr>`;
  if (open) html += `<tr class="detail"><td colspan="7"><div class="dbox">
     <div><canvas id="c_${{r.id}}" height="190"></canvas></div>
     <div class="dmeta">
       <div><b>为什么是这个动作：</b>${{a.why}}</div>
       <table class="evtable">
         <tr><th>历史信号</th><th>次数</th><th>1 年后中位</th><th>胜率</th><th>之后 1 年最深跌</th></tr>
         <tr><td>体温 ≤25（偏冷）</td><td class="n">${{r.zones.cold_zone.events}}</td><td class="n">${{pct(r.zones.cold_zone.fwd250.med)}}</td><td class="n">${{fmt(r.zones.cold_zone.fwd250.win,0)}}%</td><td class="n">${{pct(r.zones.cold_zone.dd250_med)}}</td></tr>
         <tr><td>体温 ≥85（偏热）</td><td class="n">${{r.zones.hot_zone.events}}</td><td class="n">${{pct(r.zones.hot_zone.fwd250.med)}}</td><td class="n">${{fmt(r.zones.hot_zone.fwd250.win,0)}}%</td><td class="n">${{pct(r.zones.hot_zone.dd250_med)}}</td></tr>
         <tr><td>回撤 ≥10%</td><td class="n">${{r.dd_groups.dd10.events}}</td><td class="n">${{pct(r.dd_groups.dd10.fwd250.med)}}</td><td class="n">${{fmt(r.dd_groups.dd10.fwd250.win,0)}}%</td><td class="n">${{pct(r.dd_groups.dd10.dd250_med)}}</td></tr>
         <tr><td>全样本基准</td><td class="n">—</td><td class="n">${{pct(r.base['250'].med)}}</td><td class="n">${{fmt(r.base['250'].win,0)}}%</td><td class="n">—</td></tr>
       </table>
       <div style="margin-top:8px;color:#8b929e;font-size:11.5px">现值 <b style="color:#5c6370">${{fmt(r.latest.close,2)}}</b> · 指数自 ${{r.published}} 起 · 回测窗口 ${{r.first}} 起 ${{r.rows}} 个交易日 · 滚动窗口 ${{r.rank_window}} 天<br>信号分级：体温买 ${{GRADE_TXT[r.verdict.cold_grade]}} · 回撤买 ${{GRADE_TXT[r.verdict.dd10_grade]}} · 卖出 ${{GRADE_TXT[r.verdict.hot_grade]}}${{r.verdict.short_history ? ' · <span style="color:#a16207">历史不足 8 年，强信号已降级</span>' : ''}}<br>乖离率 5 年分位 ${{fmt(r.latest.pct_bias,0)}} · 价格 5 年分位 ${{fmt(r.latest.pct_price,0)}}</div>
     </div>
  </div></td></tr>`;
  return html;
}}

function draw(r) {{
  const cv = document.getElementById('c_' + r.id);
  if (!cv || !r.chart || r.chart.length < 2) return;
  const dpr = window.devicePixelRatio || 1;
  const w = cv.clientWidth, h = 190;
  cv.width = w * dpr; cv.height = h * dpr;
  const ctx = cv.getContext('2d');
  ctx.scale(dpr, dpr);
  ctx.clearRect(0,0,w,h);
  const s = r.chart, n = s.length;
  const lo = Math.min(...s), hi = Math.max(...s);
  const pad = 10;
  const x = i => pad + i * (w - pad*2) / (n-1);
  const y = v => h - pad - (v - lo) / (hi - lo || 1) * (h - pad*2);
  // 均线
  const ma = []; let sum = 0;
  for (let i=0;i<n;i++) {{ sum += s[i]; if (i>=200) sum -= s[i-200]; ma.push(i>=199 ? sum/200 : null); }}
  ctx.strokeStyle = '#e4e6ea'; ctx.lineWidth = 1;
  ctx.beginPath(); ctx.moveTo(pad, y(100)); ctx.lineTo(w-pad, y(100)); ctx.stroke();
  // 价格
  const grd = ctx.createLinearGradient(0,0,0,h);
  grd.addColorStop(0,'rgba(37,99,235,.18)'); grd.addColorStop(1,'rgba(37,99,235,0)');
  ctx.beginPath(); ctx.moveTo(x(0), y(s[0]));
  for (let i=1;i<n;i++) ctx.lineTo(x(i), y(s[i]));
  ctx.lineTo(x(n-1), h-pad); ctx.lineTo(x(0), h-pad); ctx.closePath();
  ctx.fillStyle = grd; ctx.fill();
  ctx.beginPath(); ctx.moveTo(x(0), y(s[0]));
  for (let i=1;i<n;i++) ctx.lineTo(x(i), y(s[i]));
  ctx.strokeStyle = '#2563eb'; ctx.lineWidth = 1.6; ctx.stroke();
  // MA200
  ctx.beginPath(); let started = false;
  for (let i=0;i<n;i++) {{ if (ma[i]===null) continue; if(!started){{ctx.moveTo(x(i),y(ma[i]));started=true;}} else ctx.lineTo(x(i),y(ma[i])); }}
  ctx.strokeStyle = '#f59e0b'; ctx.lineWidth = 1.2; ctx.setLineDash([4,3]); ctx.stroke(); ctx.setLineDash([]);
  // 标注
  ctx.fillStyle = '#8b929e'; ctx.font = '11px ui-monospace,monospace';
  ctx.fillText('高 ' + hi.toFixed(0) + '（起点=100）', pad, 12);
  ctx.fillText('低 ' + lo.toFixed(0), pad, h-2);
  ctx.fillStyle = '#f59e0b'; ctx.fillText('200 日均线', w-78, 12);
}}

function renderTable() {{
  let rows = ROWS.slice();
  if (filter !== 'all') rows = rows.filter(r => r.investable);
  if (filter === 'cold') rows = rows.filter(r => ['extreme_cold','cold'].includes(r.bucket));
  if (filter === 'hot') rows = rows.filter(r => ['mild_hot','hot','extreme_hot'].includes(r.bucket));
  if (filter === 'action') rows = rows.filter(r => ['buy0','buy1','buy2','sell1','sell2'].includes(r.action.kind));
  const key = sortKey;
  rows.sort((a,b) => {{
    let va, vb;
    if (key === 'temp') {{ va = a.latest.temp ?? 999; vb = b.latest.temp ?? 999; }}
    else if (key === 'bias') {{ va = a.latest.bias200 ?? 0; vb = b.latest.bias200 ?? 0; }}
    else if (key === 'dd') {{ va = a.latest.dd_3y ?? 0; vb = b.latest.dd_3y ?? 0; }}
    else if (key === 'chg') {{ va = chg5(a) ?? 0; vb = chg5(b) ?? 0; }}
    else if (key === 'grade') {{ const R={{strong:3,weak:2,none:1,insufficient:0}}; va = -(R[a.buy_grade]||0)*10 - (R[a.verdict.hot_grade]||0); vb = -(R[b.buy_grade]||0)*10 - (R[b.verdict.hot_grade]||0); }}
    else if (key === 'action') {{ va = KIND_ORDER[a.action.kind] ?? 9; vb = KIND_ORDER[b.action.kind] ?? 9; }}
    else {{ va = a.name; vb = b.name; }}
    if (va < vb) return -1 * sortDir;
    if (va > vb) return 1 * sortDir;
    return 0;
  }});
  document.querySelector('#tbl tbody').innerHTML = rows.map(rowHTML).join('');
  rows.forEach(r => {{ if (expanded.has(r.id)) draw(r); }});
}}

function renderBar() {{
  const order = ['extreme_cold','cold','mild_cold','neutral','mild_hot','hot','extreme_hot'];
  const zh = {{extreme_cold:'极冷',cold:'偏冷',mild_cold:'偏凉',neutral:'中性',mild_hot:'偏温',hot:'偏热',extreme_hot:'极热'}};
  const counts = {{}};
  order.forEach(k => counts[k] = 0);
  ROWS.filter(r=>r.investable).forEach(r => {{ if (counts[r.bucket] !== undefined) counts[r.bucket]++; }});
  const total = ROWS.filter(r=>r.investable).length;
  document.getElementById('bar').innerHTML = order.map(k => {{
    const n = counts[k];
    if (!n) return '';
    return `<div style="flex:${{n}};background:${{BUCKET_COLOR[k]}}">${{zh[k]}} ${{n}}</div>`;
  }}).join('');
}}

document.querySelector('#tbl thead').addEventListener('click', e => {{
  const th = e.target.closest('th'); if (!th) return;
  const k = th.dataset.sort;
  if (sortKey === k) sortDir *= -1; else {{ sortKey = k; sortDir = (k==='name') ? 1 : 1; }}
  renderTable();
}});

document.querySelector('#tbl tbody').addEventListener('click', e => {{
  const tr = e.target.closest('tr.row'); if (!tr) return;
  const id = tr.dataset.id;
  if (expanded.has(id)) expanded.delete(id); else expanded.add(id);
  renderTable();
}});

document.querySelectorAll('.toolbar button').forEach(btn => {{
  btn.addEventListener('click', () => {{
    document.querySelectorAll('.toolbar button').forEach(b => b.classList.remove('on'));
    btn.classList.add('on');
    filter = btn.dataset.f;
    renderTable();
  }});
}});

window.addEventListener('resize', () => {{ ROWS.forEach(r => {{ if (expanded.has(r.id)) draw(r); }}); }});
renderBar();
renderTable();
</script>
</body>
</html>"""


if __name__ == "__main__":
    raise SystemExit(main())
