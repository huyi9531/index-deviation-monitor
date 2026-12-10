// 回测层：与本地 Python 版 src/backtest.py 同构，输出可直接喂给页面。
// 每日只跑 latest()（O(n)，几毫秒）；完整 event study 每周跑一次。

import {
  biasPct,
  drawdownLast,
  drawdownPct,
  forwardReturn,
  median,
  rollingPctRank,
  rollingPctRankLast,
  rollingPctRankTail,
  sma,
  stats,
} from "./indicators.js";

export const SAMPLE_BARS = 3780;
export const BIAS_WINDOW = 200;
export const RANK_WINDOW_MAX = 1250;
export const RANK_WINDOW_MIN = 500;
export const MIN_GAP = 60;
export const HORIZONS = [20, 60, 250];
export const TREND_MA = 200;
export const TREND_CONFIRM = 3;
export const TREND_MIN_TEMP = 45;
export const VOL_WINDOW = 60;

export const BUCKETS = [
  ["extreme_cold", 0, 10],
  ["cold", 10, 25],
  ["mild_cold", 25, 45],
  ["neutral", 45, 70],
  ["mild_hot", 70, 85],
  ["hot", 85, 95],
  ["extreme_hot", 95, 100.01],
];

export const DD_LEVELS = [10, 20, 30];

export function rankWindow(n) {
  return Math.max(RANK_WINDOW_MIN, Math.min(RANK_WINDOW_MAX, Math.floor(n * 0.5)));
}

/** 裁到回测窗口；validFrom 之前的数据是数据源回算的，剔除。 */
export function trim(dates, closes, validFrom) {
  let start = 0;
  if (validFrom) {
    while (start < dates.length && dates[start] < validFrom) start++;
  }
  const d = dates.slice(start);
  const c = closes.slice(start);
  const n = Math.min(d.length, SAMPLE_BARS);
  return { dates: d.slice(-n), closes: c.slice(-n) };
}

export function temperature(close, rw) {
  const bias = biasPct(close, BIAS_WINDOW);
  const pctBias = rollingPctRank(bias, rw);
  const pctPrice = rollingPctRank(close, rw);
  const temp = new Float64Array(close.length).fill(NaN);
  for (let i = 0; i < close.length; i++) {
    const a = pctBias[i];
    const b = pctPrice[i];
    const fa = Number.isFinite(a);
    const fb = Number.isFinite(b);
    temp[i] = fa && fb ? (a + b) / 2 : fa ? a : fb ? b : NaN;
  }
  return { bias, pctBias, pctPrice, temp };
}

export function eventStarts(mask, minGap = MIN_GAP) {
  const idx = [];
  for (let i = 0; i < mask.length; i++) if (mask[i]) idx.push(i);
  if (!idx.length) return [];
  const keep = [idx[0]];
  for (let k = 1; k < idx.length; k++) if (idx[k] - keep[keep.length - 1] >= minGap) keep.push(idx[k]);
  return keep;
}

function pathDrawdown(close, start, horizon) {
  const end = Math.min(start + horizon, close.length - 1);
  if (end - start < 1) return NaN;
  let min = Infinity;
  for (let i = start; i <= end; i++) if (close[i] < min) min = close[i];
  return (min / close[start] - 1) * 100;
}

function runGroup(close, fwd, starts, days) {
  const entry = { days, events: starts.length };
  for (const h of HORIZONS) {
    const vals = starts.map(s => fwd[h][s]);
    entry[`fwd${h}`] = stats(vals);
    const dd = starts.map(s => pathDrawdown(close, s, h)).filter(Number.isFinite);
    entry[`dd${h}_med`] = dd.length ? median(dd) : NaN;
  }
  return entry;
}

function edge(group, baseMed, minEvents = 4) {
  if ((group?.events ?? 0) < minEvents) return NaN;
  const med = group?.fwd250?.med;
  if (!Number.isFinite(med) || !Number.isFinite(baseMed)) return NaN;
  return med - baseMed;
}

function grade(grp, e, direction, baseWin) {
  if (!grp || grp.events < 4 || !Number.isFinite(e)) return "insufficient";
  const dWin = grp.fwd250.win - baseWin;
  if (direction === "buy") {
    if (dWin >= 8 && e >= 5) return "strong";
    if (dWin >= 3 || e >= 8) return "weak";
    return "none";
  }
  // 减仓的理由是「这一年大概率亏钱」：中位还是正收益、或比基准还高，都不构成卖出信号。
  if (e > 0 || !Number.isFinite(grp.fwd250.med) || grp.fwd250.med >= 0) return "none";
  if (e <= -10 || dWin <= -15) return "strong";
  if (e <= -3 || dWin <= -8) return "weak";
  return "none";
}

/** 完整回测：每周跑一次。 */
export function calibrate(def, dates, closes) {
  const close = Float64Array.from(closes);
  const n = close.length;
  const rw = rankWindow(n);
  const ind = temperature(close, rw);
  const temp = ind.temp;

  const fwd = {};
  for (const h of HORIZONS) fwd[h] = forwardReturn(close, h);
  const base = {};
  for (const h of HORIZONS) base[h] = stats(fwd[h]);

  const buckets = {};
  for (const [name, lo, hi] of BUCKETS) {
    const mask = Array.from(temp, t => Number.isFinite(t) && t >= lo && t < hi);
    buckets[name] = runGroup(close, fwd, eventStarts(mask), mask.filter(Boolean).length);
  }

  const zones = {};
  for (const [zname, cond] of [
    ["cold_zone", t => t <= 25],
    ["hot_zone", t => t >= 85],
  ]) {
    const mask = Array.from(temp, t => Number.isFinite(t) && cond(t));
    zones[zname] = runGroup(close, fwd, eventStarts(mask), mask.filter(Boolean).length);
  }

  const dd3y = drawdownPct(close, Math.min(750, n - 1));
  const ddGroups = {};
  for (const lvl of DD_LEVELS) {
    const mask = Array.from(dd3y, d => Number.isFinite(d) && d <= -lvl);
    ddGroups[`dd${lvl}`] = runGroup(close, fwd, eventStarts(mask), mask.filter(Boolean).length);
  }

  // 破位信号：连续 TREND_CONFIRM 日收在 MA200 下方才计事件（单日跌破会反复假触发）
  const ma200 = sma(close, TREND_MA);
  const below = Array.from(close, (c, i) => Number.isFinite(ma200[i]) && c < ma200[i]);
  const broken = new Array(n).fill(false);
  for (let i = TREND_CONFIRM - 1; i < n; i++) {
    let all = true;
    for (let k = 1; k < TREND_CONFIRM; k++) if (!below[i - k]) { all = false; break; }
    broken[i] = all && below[i];
  }
  // 只统计「体温 > 25」的破位：极冷区的破位是最强买点，算进卖出信号会得出反向结论
  const sellZone = broken.map((b, i) => b && Number.isFinite(temp[i]) && temp[i] >= TREND_MIN_TEMP && temp[i] < 85);
  const trendGroup = runGroup(close, fwd, eventStarts(sellZone), sellZone.filter(Boolean).length);

  const baseWin = base[250].win;
  const coldEdge = edge(zones.cold_zone, base[250].med);
  const hotEdge = edge(zones.hot_zone, base[250].med);
  const dd10Edge = edge(ddGroups.dd10, base[250].med);
  const dd20Edge = edge(ddGroups.dd20, base[250].med);

  let coldGrade = grade(zones.cold_zone, coldEdge, "buy", baseWin);
  let hotGrade = grade(zones.hot_zone, hotEdge, "sell", baseWin);
  let dd10Grade = grade(ddGroups.dd10, dd10Edge, "buy", baseWin);
  let dd20Grade = grade(ddGroups.dd20, dd20Edge, "buy", baseWin);

  const trendEdge = edge(trendGroup, base[250].med);
  let trendGrade = grade(trendGroup, trendEdge, "sell", baseWin);

  // 历史不足 8 年：事件高度重叠、独立样本太少，强信号一律降为弱
  const shortHistory = n < 2000;
  if (shortHistory) {
    const down = g => (g === "strong" ? "weak" : g);
    coldGrade = down(coldGrade);
    hotGrade = down(hotGrade);
    dd10Grade = down(dd10Grade);
    dd20Grade = down(dd20Grade);
    trendGrade = down(trendGrade);
  }
  // 人工覆盖（如恒生科技）——见 universe.js 的 trendGradeOverride
  if (def.trendGradeOverride) trendGrade = def.trendGradeOverride;

  // 单调性：档位序 vs 未来 250 日收益中位数
  const xs = [];
  const ys = [];
  BUCKETS.forEach(([name], rank) => {
    const m = buckets[name]?.fwd250?.med;
    if (Number.isFinite(m)) {
      xs.push(rank);
      ys.push(m);
    }
  });
  let spearman = NaN;
  if (xs.length >= 4) spearman = rankCorr(xs, ys);

  return {
    rows: n,
    first: dates[0],
    rank_window: rw,
    base,
    buckets,
    zones,
    dd_groups: ddGroups,
    trend_groups: { trend: trendGroup },
    verdict: {
      cold_edge: coldEdge,
      hot_edge: hotEdge,
      dd10_edge: dd10Edge,
      dd20_edge: dd20Edge,
      cold_grade: coldGrade,
      hot_grade: hotGrade,
      dd10_grade: dd10Grade,
      dd20_grade: dd20Grade,
      cold_n: zones.cold_zone.events,
      hot_n: zones.hot_zone.events,
      dd10_n: ddGroups.dd10.events,
      dd20_n: ddGroups.dd20.events,
      spearman_250: spearman,
      short_history: shortHistory,
      cold_usable: zones.cold_zone.events >= 4,
      trend_edge: trendEdge,
      trend_grade: trendGrade,
      trend_n: trendGroup.events,
      trend_override: !!def.trendGradeOverride,
    },
  };
}

/** 每日只算最新读数：O(n + window)，几毫秒。 */
export function latest(def, dates, closes) {
  const close = Float64Array.from(closes);
  const n = close.length;
  const rw = rankWindow(n);
  const bias = biasPct(close, BIAS_WINDOW);
  const pctBias = rollingPctRankLast(bias, rw);
  const pctPrice = rollingPctRankLast(close, rw);
  const fa = Number.isFinite(pctBias);
  const fb = Number.isFinite(pctPrice);
  const temp = fa && fb ? (pctBias + pctPrice) / 2 : fa ? pctBias : fb ? pctPrice : NaN;
  const pbTail = rollingPctRankTail(bias, rw, 30);
  const ppTail = rollingPctRankTail(close, rw, 30);
  return {
    date: dates[n - 1],
    close: close[n - 1],
    bias200: bias[n - 1],
    pct_bias: pctBias,
    pct_price: pctPrice,
    temp,
    dd_3y: drawdownLast(close, Math.min(750, n - 1)),
    dd_all: drawdownLast(close, null),
    vol60: vol60(close),
    temp_hist: pbTail.map((a, i) => {
      const b = ppTail[i];
      const fa = Number.isFinite(a);
      const fb = Number.isFinite(b);
      return fa && fb ? (a + b) / 2 : fa ? a : fb ? b : NaN;
    }),
  };
}

/** 60 日年化波动（%）：与 Python 的 np.std(log returns)*sqrt(252) 同一算法，ddof=0。 */
export function vol60(close) {
  const n = close.length;
  if (n <= VOL_WINDOW) return NaN;
  const rets = [];
  for (let i = n - VOL_WINDOW; i < n; i++) rets.push(Math.log(close[i] / close[i - 1]));
  const m = rets.reduce((a, b) => a + b, 0) / rets.length;
  const v = rets.reduce((a, b) => a + (b - m) ** 2, 0) / rets.length;
  return Math.sqrt(v) * Math.sqrt(252) * 100;
}

function rankCorr(x, y) {
  const rank = arr => {
    const idx = arr.map((v, i) => [v, i]).sort((a, b) => a[0] - b[0]);
    const r = new Array(arr.length);
    idx.forEach(([, i], k) => {
      r[i] = k;
    });
    return r;
  };
  const rx = rank(x);
  const ry = rank(y);
  const n = rx.length;
  const mx = rx.reduce((a, b) => a + b, 0) / n;
  const my = ry.reduce((a, b) => a + b, 0) / n;
  let num = 0;
  let dx = 0;
  let dy = 0;
  for (let i = 0; i < n; i++) {
    num += (rx[i] - mx) * (ry[i] - my);
    dx += (rx[i] - mx) ** 2;
    dy += (ry[i] - my) ** 2;
  }
  return dx && dy ? num / Math.sqrt(dx * dy) : NaN;
}
