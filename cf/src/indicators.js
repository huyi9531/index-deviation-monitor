// 指标层：与本地 Python 版 src/indicators.py 一一对应。
// 约定：输入 Float64Array / number[]，输出同长 Float64Array，缺失为 NaN。
// 输入里的 NaN 先做前向填充（停牌日价格不变是合理假设）。

export function ffill(values) {
  const out = Float64Array.from(values, v => (Number.isFinite(v) ? v : NaN));
  let last = NaN;
  for (let i = 0; i < out.length; i++) {
    if (Number.isFinite(out[i])) last = out[i];
    else if (Number.isFinite(last)) out[i] = last;
  }
  return out;
}

export function sma(values, n) {
  const v = ffill(values);
  const out = new Float64Array(v.length).fill(NaN);
  if (n <= 0 || v.length < n) return out;
  let sum = 0;
  for (let i = 0; i < v.length; i++) {
    sum += v[i];
    if (i >= n) sum -= v[i - n];
    if (i >= n - 1) out[i] = sum / n;
  }
  return out;
}

export function biasPct(values, n) {
  const v = ffill(values);
  const ma = sma(v, n);
  const out = new Float64Array(v.length).fill(NaN);
  for (let i = 0; i < v.length; i++) {
    if (Number.isFinite(ma[i]) && ma[i] !== 0) out[i] = (v[i] / ma[i] - 1) * 100;
  }
  return out;
}

/**
 * 当前值在「此前 window 个点」中的百分位（0-100）。
 * 参照窗不含当天：把今天丢进排序池会让最大值永远拿不到 100 分，信号在极端处被系统性削弱。
 * 参照窗里只要有一个缺失值就给 NaN（与 Python 版一致）。
 */
export function rollingPctRank(values, window) {
  const v = ffill(values);
  const n = v.length;
  const out = new Float64Array(n).fill(NaN);
  for (let i = window; i < n; i++) {
    out[i] = pctRankAt(v, i, window);
  }
  return out;
}

/** 只算最后一个点，供每日更新用：O(window) 而不是 O(n*window)。 */
export function rollingPctRankLast(values, window) {
  const v = ffill(values);
  return pctRankAt(v, v.length - 1, window);
}

/** 只算末尾 count 个点（页面要的 30 天体温变化），O(count*window)。 */
export function rollingPctRankTail(values, window, count) {
  const v = ffill(values);
  const out = [];
  const start = Math.max(window, v.length - count);
  for (let i = start; i < v.length; i++) out.push(pctRankAt(v, i, window));
  return out;
}

function pctRankAt(v, i, window) {
  if (i < window) return NaN;
  const cur = v[i];
  if (!Number.isFinite(cur)) return NaN;
  let less = 0;
  let eq = 0;
  for (let j = i - window; j < i; j++) {
    const x = v[j];
    if (!Number.isFinite(x)) return NaN;
    if (x < cur) less++;
    else if (x === cur) eq++;
  }
  return ((less + eq * 0.5) / window) * 100;
}

/** 相对滚动高点的回撤（负数为跌）。window 为 null 表示全区间高点。 */
export function drawdownPct(values, window) {
  const v = ffill(values);
  const n = v.length;
  const out = new Float64Array(n).fill(NaN);
  if (n === 0) return out;
  if (!window || window >= n) {
    let peak = -Infinity;
    for (let i = 0; i < n; i++) {
      if (v[i] > peak) peak = v[i];
      out[i] = peak !== 0 ? (v[i] / peak - 1) * 100 : NaN;
    }
    return out;
  }
  for (let i = 0; i < n; i++) {
    let peak = -Infinity;
    const lo = Math.max(0, i - window + 1);
    for (let j = lo; j <= i; j++) if (v[j] > peak) peak = v[j];
    out[i] = peak !== 0 ? (v[i] / peak - 1) * 100 : NaN;
  }
  return out;
}

/** 只算最后一个点的回撤，O(window)。 */
export function drawdownLast(values, window) {
  const v = ffill(values);
  const n = v.length;
  if (n === 0) return NaN;
  const lo = window ? Math.max(0, n - window) : 0;
  let peak = -Infinity;
  for (let j = lo; j < n; j++) if (v[j] > peak) peak = v[j];
  return peak !== 0 ? (v[n - 1] / peak - 1) * 100 : NaN;
}

/** 未来 horizon 个交易日的收益（%）。最后 horizon 个点为 NaN。 */
export function forwardReturn(values, horizon) {
  const v = ffill(values);
  const n = v.length;
  const out = new Float64Array(n).fill(NaN);
  for (let i = 0; i < n - horizon; i++) out[i] = (v[i + horizon] / v[i] - 1) * 100;
  return out;
}

export function median(arr) {
  const x = Array.from(arr).filter(Number.isFinite).sort((a, b) => a - b);
  if (!x.length) return NaN;
  const m = x.length >> 1;
  return x.length % 2 ? x[m] : (x[m - 1] + x[m]) / 2;
}

export function stats(arr) {
  const x = Array.from(arr).filter(Number.isFinite);
  if (!x.length) return { n: 0, med: NaN, mean: NaN, win: NaN };
  const sum = x.reduce((a, b) => a + b, 0);
  return {
    n: x.length,
    med: median(x),
    mean: sum / x.length,
    win: (x.filter(v => v > 0).length / x.length) * 100,
  };
}
