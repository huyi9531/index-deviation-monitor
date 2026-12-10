"""锁定 v2 payload 的形状，并防止 Python / JS 两套 decide() 漂移。

期望值不是从实现反推：nig 用线上快照同款读数（恒生科技：冷区 6 次 / +25.6% / 100%），
并且 JS 侧的结果是**真的调 node 跑 cf/src/decide.js** 得到的，不是抄一遍。
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import build  # noqa: E402

CF = ROOT / "cf"


def _stat(temp, dd, cold, hot, dd10, cold_usable=True, investable=True):
    grp = lambda events, med, win: {"events": events, "med250": med, "win250": win, "dd250": -20.0}
    return {
        "investable": investable,
        "temp": temp,
        "dd": dd,
        "grades": {"cold": cold, "hot": hot, "dd10": dd10},
        "cold_usable": cold_usable,
        "zones": {"cold": grp(6, 25.6, 100.0), "hot": grp(5, -14.7, 40.0)},
        "dd10": grp(25, -7.3, 38.1),
        "base": {"n": 1303, "med": -11.5, "win": 33.6},
    }


CASES = [
    ("极冷弱依据", _stat(9.3, -47.3, "weak", "none", "weak")),
    ("偏冷强依据", _stat(18.0, -30.0, "strong", "none", "none")),
    ("偏冷无依据", _stat(20.0, -8.0, "none", "none", "none")),
    ("深跌加码（分位不可用）", _stat(55.0, -23.4, "none", "none", "strong", cold_usable=False)),
    ("过热停投（卖出弱）", _stat(88.0, -3.0, "none", "weak", "none")),
    ("极热减仓（卖出强）", _stat(96.0, -2.0, "none", "strong", "none")),
    ("中性", _stat(55.0, -6.0, "none", "none", "none")),
    ("VIX 不可交易", _stat(72.0, -1.0, "none", "none", "none", investable=False)),
]


def test_pos_cap_from_vol60():
    """仓位上限 = 20% / 60 日年化波动，封顶 100%；波动越高上限越低。"""
    assert build.pos_cap(40.0) == 50
    assert build.pos_cap(20.0) == 100
    assert build.pos_cap(18.1) == 100
    assert build.pos_cap(52.0) == 38
    assert build.pos_cap(None) is None
    assert build.pos_cap(0.0) is None

JS_DECIDE = """
import { decide } from "./src/decide.js";
let buf = "";
process.stdin.on("data", d => (buf += d)).on("end", () => {
  const cases = JSON.parse(buf);
  console.log(JSON.stringify(cases.map(c => decide(c))));
});
"""


def js_decide(cases):
    out = subprocess.run(
        ["node", "--input-type=module", "-e", JS_DECIDE],
        cwd=CF, capture_output=True, text=True, check=True, input=json.dumps(cases),
    )
    return json.loads(out.stdout)


@pytest.mark.parametrize("label,stat", CASES)
def test_decide_matches_js(label, stat):
    py = build.decide(stat)
    js = js_decide([stat])[0]
    assert (py["kind"], py["via"]) == (js["kind"], js["via"]), label
    for key in ("n", "med", "win", "base_med", "base_win"):
        assert py[key] == js[key], f"{label} 字段 {key}：py={py[key]} js={js[key]}"


def test_decide_returns_enums_not_sentences():
    """v2 契约：不再返回 label/why/hint 中文句子（句子在页面里拼）。"""
    out = build.decide(_stat(9.3, -47.3, "weak", "none", "weak"))
    assert set(out) == {"kind", "via", "dd", "n", "med", "win", "base_med", "base_win"}
    assert isinstance(out["kind"], str) and out["kind"].isascii()
    assert out["kind"] == "buy2" and out["via"] == "temp"


def test_payload_shape_from_real_calibration():
    cal_path = ROOT / "data" / "calibration.json"
    if not cal_path.exists():
        pytest.skip("run src/backtest.py first")
    payload = build.build_payload(json.loads(cal_path.read_text(encoding="utf-8")))

    assert payload["schema"] == 2
    digest = {k: v for k, v in payload.items() if k != "details"}
    assert len(digest["rows"]) == len(payload["details"]) == 16
    assert set(digest) == {"schema", "generated_at", "backtest_at", "data_dates", "errors", "rows"}

    row = digest["rows"][0]
    assert set(row) == {"id", "name", "region", "cur", "investable", "note", "date", "temp",
                        "dd_3y", "bias200", "chg5", "bucket", "action", "grade", "vol60", "pos_cap"}
    assert row["bucket"] in {"extreme_cold", "cold", "mild_cold", "neutral", "mild_hot", "hot", "extreme_hot", "na"}
    assert row["action"]["kind"] in {"buy0", "buy1", "buy2", "observe", "hold", "sell1", "sell2",
                                     "neutral", "ref", "na"}
    assert row["grade"]["sell"] in {"strong", "weak", "none", "insufficient"}
    assert row["vol60"] is None or 0 < row["vol60"] < 200
    assert row["pos_cap"] is None or 1 <= row["pos_cap"] <= 100

    assert payload["details"]["HSTECH"]["vol60"] > 30, "恒生科技 60 日年化波动应 >30"
    assert payload["details"]["HSTECH"]["pos_cap"] <= 66

    inst = payload["details"]["HSTECH"]
    assert inst["schema"] == 2
    assert len(inst["chart"]) == len(inst["ma200"]) == 250
    assert inst["chart"][0] == 100
    assert inst["ma200"][-1] is not None, "末点 MA200 必须算得出来"
    assert "chart" not in row
