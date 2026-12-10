// 动作判定：与本地 Python 版 src/build.py 的 decide() 一致。
// 原则：只在该指数「历史上真有效」的信号区给动作；没过验证的，即使读数极端也只写观察。
//
// v2：只返回枚举与数字（kind / via / 证据组），中文句子由页面渲染。
// 理由：同一份数据要出列表、sheet、桌面表三种视图，句子长度不同；改一句话不该重写 KV 快照。

export const TREND_MIN_TEMP = 45; // 与 cf/src/backtest.js、src/backtest.py 一致

export const GRADE_ZH = {
  strong: "有依据",
  weak: "弱",
  none: "无依据",
  insufficient: "样本不足",
};

export const BUCKET_ZH = [
  ["extreme_cold", "极冷", 0, 10],
  ["cold", "偏冷", 10, 25],
  ["mild_cold", "偏凉", 25, 45],
  ["neutral", "中性", 45, 70],
  ["mild_hot", "偏温", 70, 85],
  ["hot", "偏热", 85, 95],
  ["extreme_hot", "极热", 95, 101],
];

export function bucketOf(temp) {
  if (!Number.isFinite(temp)) return ["na", "无数据"];
  for (const [key, zh, lo, hi] of BUCKET_ZH) if (temp >= lo && temp < hi) return [key, zh];
  return ["na", "无数据"];
}

export function zoneWord(t) {
  if (t >= 95) return "极热";
  if (t >= 85) return "过热";
  if (t >= 70) return "偏温";
  if (t <= 10) return "极冷";
  if (t <= 25) return "偏冷";
  if (t <= 45) return "偏凉";
  return "中性";
}

/** 该分支引用的那一组事件统计；没有 1 年样本时 med/win 给 null（页面显示「历史无同类样本」） */
function evidence(group, base) {
  const has = group && group.events > 0 && group.med250 !== null && group.med250 !== undefined;
  return {
    n: group ? group.events : null,
    med: has && Number.isFinite(group.med250) ? group.med250 : null,
    win: has && Number.isFinite(group.win250) ? group.win250 : null,
    base_med: Number.isFinite(base?.med) ? base.med : null,
    base_win: Number.isFinite(base?.win) ? base.win : null,
  };
}

function out(kind, via, extra = {}) {
  return {
    kind,
    via,
    dd: null,
    n: null,
    med: null,
    win: null,
    base_med: null,
    base_win: null,
    ...extra,
  };
}

/**
 * 输入就是 v2 的公开形状（digest row + instrument），这样 Worker 与页面读的是同一份字段。
 * @param {{investable:boolean, temp:number, dd:number|null,
 *          grades:{cold:string,hot:string,dd10:string}, cold_usable:boolean,
 *          zones:{cold:object,hot:object}, dd10:object, base:{med:number,win:number}}} row
 */
export function decide(row) {
  const t = row.temp;
  const dd = row.dd;
  const coldG = row.grades?.cold;
  const hotG = row.grades?.hot;
  const ddG = row.grades?.dd10;
  const trendG = row.grades?.trend ?? "insufficient";
  const coldUsable = row.cold_usable !== false;
  const base = row.base;
  const trend = row.trend ?? null;
  const bias200 = row.bias200;

  if (!row.investable) return out("ref", "none");
  if (!Number.isFinite(t)) return out("na", "none");

  // 破位：收盘在 MA200 之下（bias200 < 0）。只在体温 ≥45 时才当卖出信号——
  // 25–45 档 6 个 A 股指数没有一致结构，45–70 档才一致为负（胜率 9–39%）。
  const broken = Number.isFinite(bias200) && bias200 < 0;
  if (broken && t >= TREND_MIN_TEMP && t < 85 && (trendG === "strong" || trendG === "weak")) {
    if (trendG === "strong" && t >= 45) return out("trim2", "trend", evidence(trend, base));
    return out("trim1", "trend", evidence(trend, base));
  }

  if (t <= 10 && (coldG === "strong" || coldG === "weak")) {
    return out("buy2", "temp", evidence(row.zones.cold, base));
  }
  if (t <= 25 && coldG === "strong") {
    return out("buy1", "temp", evidence(row.zones.cold, base));
  }
  if (t <= 25 && coldG === "weak") {
    return out("buy0", "temp", evidence(row.zones.cold, base));
  }
  if (t <= 25 && coldG === "none") {
    return out("observe", "temp", evidence(row.zones.cold, base));
  }

  // 回撤信号只在分位信号失灵的市场才算独立信息（A股/港股里两者重叠 51–66%）
  if (Number.isFinite(dd) && dd <= -20 && (ddG === "strong" || ddG === "weak") && !coldUsable) {
    return out("buy1", "dd", { ...evidence(row.dd10, base), dd });
  }
  if (Number.isFinite(dd) && dd <= -10 && ddG === "strong" && !coldUsable) {
    return out("buy0", "dd", { ...evidence(row.dd10, base), dd });
  }

  if (t >= 95 && hotG === "strong") {
    return out("sell2", "hot", evidence(row.zones.hot, base));
  }
  if (t >= 85 && hotG === "strong") {
    return out("sell1", "hot", evidence(row.zones.hot, base));
  }
  if (t >= 85 && hotG === "weak") {
    return out("hold", "hot-weak", evidence(row.zones.hot, base));
  }
  if (t >= 85) {
    return out("hold", "hot-none", evidence(row.zones.hot, base));
  }
  if (t >= 70 && (hotG === "strong" || hotG === "weak")) {
    return out("hold", "warm", evidence(row.zones.hot, base));
  }

  // 破位但这个市场历史上破位后还涨（美股/日本/上证）：给结论，不给减仓
  if (broken && t >= TREND_MIN_TEMP) return out("hold", "break-none", evidence(trend, base));

  return out("neutral", "none", { dd: Number.isFinite(dd) ? dd : null });
}
