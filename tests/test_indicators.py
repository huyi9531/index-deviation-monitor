"""指标层特征测试。

先写测试的原因：BIAS / 分位 / 回撤 三个指标一旦算错，
看板上的每一个红绿灯都是错的，而且错得很像对的。
"""
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from indicators import bias_pct, drawdown_pct, rolling_pct_rank, sma, slope_pct  # noqa: E402


def approx(a, b, tol=1e-9):
    if math.isnan(a) and math.isnan(b):
        return True
    return abs(a - b) <= tol


def test_sma_exact():
    assert [None, None, 2.0, 3.0, 4.0] == [
        None if math.isnan(v) else v for v in sma(np.array([1.0, 2, 3, 4, 5]), 3)
    ]


def test_sma_short_input_all_nan():
    out = sma(np.array([1.0, 2.0]), 5)
    assert out.shape == (2,)
    assert np.isnan(out).all()


def test_bias_pct_hand_computed():
    # 收盘 110，MA(3)=100 -> +10%
    close = np.array([90.0, 100.0, 110.0])
    out = bias_pct(close, 3)
    assert math.isnan(out[0]) and math.isnan(out[1])
    assert approx(out[2], 10.0), out[2]


def test_bias_pct_zero_mean_no_div_by_zero():
    out = bias_pct(np.array([0.0, 0.0, 0.0]), 3)
    assert math.isnan(out[2])  # 均值为 0 时给 NaN，不能给 inf


def test_rolling_pct_rank_known_window():
    # window=2 表示与「此前 2 个点」比较。
    # 值 3 在 [1,2] 中最大 -> 100；值 0 在 [2,3] 中最小 -> 0。
    out = rolling_pct_rank(np.array([1.0, 2.0, 3.0, 0.0]), 2)
    assert np.isnan(out[0]) and np.isnan(out[1])  # 参照点不足
    assert approx(out[2], 100.0)   # 3 vs [1,2]
    assert approx(out[3], 0.0)     # 0 vs [2,3]


def test_rolling_pct_rank_ties():
    # 与相等的单点比较 -> 50 分位，不是 100
    out = rolling_pct_rank(np.array([5.0, 5.0, 5.0]), 2)
    assert approx(out[2], 50.0)


def test_rolling_pct_rank_no_lookahead():
    """改掉 t 之后的数据，t 位置的分位必须一模一样。"""
    rng = np.random.default_rng(0)
    x = rng.normal(0, 1, 200)
    a = rolling_pct_rank(x, 60)
    y = x.copy()
    y[150:] = 999.0
    b = rolling_pct_rank(y, 60)
    assert np.allclose(a[:150], b[:150], equal_nan=True)

def test_drawdown_pct_hand_computed():
    # 峰 100 跌到 80 -> -20%
    out = drawdown_pct(np.array([100.0, 90.0, 80.0]), window=None)
    assert approx(out[0], 0.0)
    assert approx(out[1], -10.0)
    assert approx(out[2], -20.0)


def test_drawdown_window_resets():
    # 窗口 2：[100, 80] -> 峰 100，跌 -20%；[80, 60] -> 峰 80，跌 -25%
    out = drawdown_pct(np.array([100.0, 80.0, 60.0]), window=2)
    assert approx(out[1], -20.0)
    assert approx(out[2], -25.0)


def test_slope_pct_basic():
    # 线性上涨序列，MA 斜率应为正
    out = slope_pct(np.linspace(100, 200, 300), ma_window=50, slope_window=20)
    assert not math.isnan(out[-1])
    assert out[-1] > 0


def test_slope_pct_flat():
    out = slope_pct(np.full(300, 100.0), ma_window=50, slope_window=20)
    assert approx(out[-1], 0.0)


def test_all_indicators_handle_nan_in_input():
    x = np.array([1.0, 2.0, np.nan, 4.0, 5.0, 6.0])
    for fn in (
        lambda v: sma(v, 2),
        lambda v: bias_pct(v, 2),
        lambda v: drawdown_pct(v, None),
        lambda v: rolling_pct_rank(v, 2),
    ):
        out = fn(x)
        assert out.shape == x.shape
        assert not np.isinf(out).any()
