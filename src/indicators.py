"""纯函数指标层。

约定：
- 输入一维 float 数组（时间升序），输出同长度 float 数组，前导不足处为 NaN。
- 所有指标只依赖当前及历史数据，不出现前视。
- 输入含 NaN 时先做前向填充（停牌日价格不变是合理假设），再计算。
"""
from __future__ import annotations

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view


def _ffill(values: np.ndarray) -> np.ndarray:
    out = np.asarray(values, dtype=float).copy()
    last = np.nan
    for i in range(out.size):
        if np.isfinite(out[i]):
            last = out[i]
        elif np.isfinite(last):
            out[i] = last
    return out


def sma(values: np.ndarray, n: int) -> np.ndarray:
    """简单移动平均。窗口内必须全部有效，否则该点为 NaN。"""
    v = _ffill(values)
    out = np.full(v.shape, np.nan)
    if n <= 0 or v.size < n:
        return out
    win = sliding_window_view(v, n)
    valid = np.isfinite(win).all(axis=1)
    means = np.full(win.shape[0], np.nan)
    means[valid] = win[valid].mean(axis=1)
    out[n - 1:] = means
    return out


def bias_pct(values: np.ndarray, n: int) -> np.ndarray:
    """乖离率：(close / MA(n) - 1) * 100。均值为 0 时返回 NaN。"""
    v = _ffill(values)
    ma = sma(v, n)
    out = np.full(v.shape, np.nan)
    ok = np.isfinite(ma) & (ma != 0)
    out[ok] = (v[ok] / ma[ok] - 1.0) * 100.0
    return out


def rolling_pct_rank(values: np.ndarray, window: int) -> np.ndarray:
    """当前值在「此前 window 个点」中的百分位（0-100）。

    参照窗口不含当前值本身——把今天丢进排序池，会让最大值永远拿不到 100
    分（自己和自己相等），信号在极端处被系统性地削弱。
    口径：(严格小于的个数 + 0.5 * 相等的个数) / window * 100。
    参照点不足 window 个、或参照窗含缺失值时给 NaN。
    """
    v = _ffill(values)
    out = np.full(v.shape, np.nan)
    if window <= 0 or v.size <= window:
        return out
    win = sliding_window_view(v[:-1], window)  # 第 i 行 => v[i-window:i]
    cur = v[window:]
    ok = np.isfinite(cur) & np.isfinite(win).all(axis=1)
    if not ok.any():
        return out
    c = cur[ok][:, None]
    sub = win[ok]
    less = (sub < c).sum(axis=1)
    eq = (sub == c).sum(axis=1)
    out[window:][ok] = (less + 0.5 * eq) / window * 100.0
    return out


def drawdown_pct(values: np.ndarray, window: int | None = None) -> np.ndarray:
    """相对滚动高点的回撤（负数为跌）。window=None 表示全历史高点。"""
    v = _ffill(values)
    out = np.full(v.shape, np.nan)
    n = v.size
    if n == 0:
        return out
    if window is None or window >= n:
        peak = np.maximum.accumulate(v)
    else:
        peak = np.empty(n)
        for i in range(n):
            lo = max(0, i - window + 1)
            peak[i] = v[lo:i + 1].max()
    ok = np.isfinite(peak) & (peak != 0)
    out[ok] = (v[ok] / peak[ok] - 1.0) * 100.0
    return out


def slope_pct(values: np.ndarray, ma_window: int, slope_window: int) -> np.ndarray:
    """均线斜率，用百分比表示：MA(t) 相对 MA(t-slope_window) 的变化率。

    用均线斜率而不是逐日涨跌，是为了过滤噪声、判断「趋势在不在」。
    """
    v = _ffill(values)
    ma = sma(v, ma_window)
    out = np.full(v.shape, np.nan)
    for i in range(slope_window, v.size):
        a, b = ma[i], ma[i - slope_window]
        if np.isfinite(a) and np.isfinite(b) and b != 0:
            out[i] = (a / b - 1.0) * 100.0
    return out


def forward_return(values: np.ndarray, horizon: int) -> np.ndarray:
    """未来 horizon 个交易日的收益（%）。最后一个 horizon 点为 NaN。"""
    v = _ffill(values)
    out = np.full(v.shape, np.nan)
    if horizon <= 0 or v.size <= horizon:
        return out
    out[:-horizon] = (v[horizon:] / v[:-horizon] - 1.0) * 100.0
    return out
