// 动作判定：与本地 Python 版 src/build.py 的 decide() 一致。
// 原则：只在该指数「历史上真有效」的信号区给动作；没过验证的，即使读数极端也只写观察。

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

const pct = v => (Number.isFinite(v) ? `${v > 0 ? "+" : ""}${v.toFixed(1)}%` : "—");

function evidenceText(group, base) {
  const f = group?.fwd250;
  if (!group || group.events < 1 || !f || f.n === 0) return "历史无同类样本";
  return `历史类似位置 ${group.events} 次，1 年后中位 ${pct(f.med)}、胜率 ${f.win.toFixed(0)}%（基准 ${pct(base.med)}/${base.win.toFixed(0)}%）`;
}

export function decide(row) {
  const v = row.verdict;
  const latest = row.latest;
  const t = latest.temp;
  const dd = latest.dd_3y;
  const coldG = v.cold_grade;
  const hotG = v.hot_grade;
  const ddG = v.dd10_grade;
  const coldUsable = v.cold_usable !== false;
  const coldZone = row.zones.cold_zone;
  const hotZone = row.zones.hot_zone;
  const dd10 = row.dd_groups.dd10;
  const base = row.base["250"];

  if (!row.investable) {
    return {
      kind: "ref",
      label: "情绪参考 · 不交易",
      why: "VIX 不能直接买，它反映期权市场的恐慌程度。读数高说明市场在怕，只在别的指数触发买点时当背景信息看。",
      hint: "不构成任何买卖动作",
    };
  }
  if (!Number.isFinite(t)) {
    return { kind: "na", label: "数据不足", why: "历史长度不够算分位", hint: "—" };
  }

  if (t <= 10 && (coldG === "strong" || coldG === "weak")) {
    return {
      kind: "buy2",
      label: "极冷 · 分批加码",
      why: `体温 ${t.toFixed(0)} 分，落在 5 年区间最冷 10%；${evidenceText(coldZone, base)}`,
      hint: "有闲钱就投这里，分 3 次；纯月定投的话增量可忽略",
    };
  }
  if (t <= 25 && coldG === "strong") {
    return {
      kind: "buy1",
      label: "偏冷 · 加码",
      why: `体温 ${t.toFixed(0)} 分；${evidenceText(coldZone, base)}`,
      hint: "有新增资金时优先投这里；改月定投金额意义不大",
    };
  }
  if (t <= 25 && coldG === "weak") {
    return {
      kind: "buy0",
      label: "偏冷 · 可小幅加",
      why: `体温 ${t.toFixed(0)} 分，但历史超额有限；${evidenceText(coldZone, base)}`,
      hint: "可小幅加，别重仓押（历史短或超额有限）",
    };
  }
  if (t <= 25 && coldG === "none") {
    return {
      kind: "observe",
      label: "偏冷 · 但不建议抄底",
      why: `体温只有 ${t.toFixed(0)} 分，可这个市场历史上「跌多了」并不反弹：${evidenceText(coldZone, base)}`,
      hint: "只维持原计划定投，不加码",
    };
  }

  // 回撤信号只在分位信号失灵的市场才算独立信息（A股/港股里两者重叠 51–66%）
  if (Number.isFinite(dd) && dd <= -20 && (ddG === "strong" || ddG === "weak") && !coldUsable) {
    return {
      kind: "buy1",
      label: `深跌 ${dd.toFixed(0)}% · 加码`,
      why: `距 3 年高点 ${dd.toFixed(0)}%；${evidenceText(dd10, base)}`,
      hint: "分 2–3 次买，别赌一把反弹",
    };
  }
  if (Number.isFinite(dd) && dd <= -10 && ddG === "strong" && !coldUsable) {
    return {
      kind: "buy0",
      label: `回调 ${dd.toFixed(0)}% · 小幅加`,
      why: `距 3 年高点 ${dd.toFixed(0)}%；${evidenceText(dd10, base)}`,
      hint: "有新增资金时优先投，别改月定投",
    };
  }

  if (t >= 95 && hotG === "strong") {
    return {
      kind: "sell2",
      label: `${zoneWord(t)} · 减仓 1/3`,
      why: `体温 ${t.toFixed(0)} 分（5 年最热 5%）；${evidenceText(hotZone, base)}`,
      hint: "减浮盈最多的那份，留底仓；改善的是回撤，不是收益",
    };
  }
  if (t >= 85 && hotG === "strong") {
    return {
      kind: "sell1",
      label: `${zoneWord(t)} · 减仓 1/4`,
      why: `体温 ${t.toFixed(0)} 分；${evidenceText(hotZone, base)}`,
      hint: "只减仓不清仓；历史样本只有 2 次泡沫，可能失效",
    };
  }
  if (t >= 85 && hotG === "weak") {
    return {
      kind: "hold",
      label: `${zoneWord(t)} · 停投不减仓`,
      why: `体温 ${t.toFixed(0)} 分，但历史上这里卖出只是小亏：${evidenceText(hotZone, base)}`,
      hint: "暂停新增，等回落再说",
    };
  }
  if (t >= 85) {
    return {
      kind: "hold",
      label: `${zoneWord(t)} · 不动`,
      why: `体温 ${t.toFixed(0)} 分，但历史上「涨多了还会涨」：${evidenceText(hotZone, base)}`,
      hint: "别卖出——这正是多数人错过主升浪的地方",
    };
  }
  if (t >= 70 && (hotG === "strong" || hotG === "weak")) {
    return {
      kind: "hold",
      label: `${zoneWord(t)} · 暂缓加仓`,
      why: `体温 ${t.toFixed(0)} 分；${evidenceText(hotZone, base)}`,
      hint: "原计划定投可以继续，但不额外加",
    };
  }

  return {
    kind: "neutral",
    label: `${zoneWord(t)} · 按计划`,
    why: Number.isFinite(dd)
      ? `体温 ${t.toFixed(0)} 分（${zoneWord(t)}），回撤 ${dd.toFixed(0)}%，都没触及这个市场验证过的信号区`
      : `体温 ${t.toFixed(0)} 分（${zoneWord(t)}）`,
    hint: "不动作就是最好的动作",
  };
}
