import test from "node:test";
import assert from "node:assert/strict";
import { chartSeries, digestRow, instrument, statFromCalibrate } from "../src/index.js";
import { decide } from "../src/decide.js";

// 确定性价格序列：100 起，每步 +0.1% 叠一个正弦扰动
const closes = Array.from({ length: 1200 }, (_, i) => 100 * Math.pow(1.0005, i) * (1 + 0.02 * Math.sin(i / 17)));

const def = { id: "TEST", name: "测试指数", region: "CN", currency: "CNY", investable: true };
const lat = { date: "2026-12-10", close: closes.at(-1), bias200: 3.2, temp: 9.3, dd_3y: -12.4,
  pct_bias: 4.1, pct_price: 12.0, temp_hist: [1, 2, 3, 4, 5, 6] };

const stat = {
  rows: 1200, first: "2020-01-02", rank_window: 600,
  base: { 250: { n: 900, med: -1.5, win: 48 } },
  zones: { cold_zone: { events: 6, fwd250: { n: 6, med: 25.6, win: 100 }, dd250_med: -20.7 },
           hot_zone: { events: 5, fwd250: { n: 5, med: -14.7, win: 40 }, dd250_med: -20.6 } },
  dd_groups: { dd10: { events: 25, fwd250: { n: 21, med: -7.3, win: 38 }, dd250_med: -30.6 } },
  verdict: { cold_grade: "weak", hot_grade: "none", dd10_grade: "weak", short_history: false, cold_usable: true },
};

test("chartSeries 给 250 点，首点归一到 100", () => {
  const { chart, ma200 } = chartSeries(closes);
  assert.equal(chart.length, 250);
  assert.equal(ma200.length, 250);
  assert.equal(chart[0], 100);
  assert.ok(chart.every(Number.isFinite));
  assert.ok(ma200.at(-1) !== null, "末点 MA200 必须算出来");
});

test("chartSeries 均线取自完整序列：与手算的末点一致", () => {
  const { ma200 } = chartSeries(closes);
  const tail = closes.slice(-200);
  const expect = tail.reduce((a, b) => a + b, 0) / 200;
  const start = closes.length - 750;
  const base = closes[start];
  assert.ok(Math.abs(ma200.at(-1) - (expect / base) * 100) < 0.06, "末点均线应与手算相差 <0.1");
});

test("statFromCalibrate 把回测结果压成可复用的统计块", () => {
  const s = statFromCalibrate(stat);
  assert.deepEqual(s.base, { n: 900, med: -1.5, win: 48 });
  assert.equal(s.zones.cold.events, 6);
  assert.equal(s.zones.cold.med250, 25.6);
  assert.equal(s.zones.hot.win250, 40);
  assert.equal(s.grades.dd10, "weak");
});

test("digest row 只带列表需要的字段，不含 chart", () => {
  const s = statFromCalibrate(stat);
  const row = digestRow(def, lat, s);
  assert.equal(row.schema, undefined);
  assert.equal(row.chart, undefined);
  assert.equal(row.temp, 9.3);
  assert.equal(row.chg5, 5, "6 个点：[1..6] → 末值 6 减第 len-6 个 1 = 5");
  assert.equal(row.bucket, "extreme_cold");
  assert.equal(row.action.kind, "buy2");
  assert.equal(row.action.med, 25.6);
  assert.equal(row.grade.buy, "weak");
  assert.equal(row.grade.sell, "none");
});

test("instrument 带 schema 与 250 点曲线，且能被 decide() 直接消费", () => {
  const s = statFromCalibrate(stat);
  const inst = instrument(def, closes, lat, s);
  assert.equal(inst.schema, 2);
  assert.equal(inst.chart.length, 250);
  assert.equal(inst.zones.cold.events, 6);
  const a = decide({
    investable: true, temp: 9.3, dd: -12.4,
    grades: inst.grades, cold_usable: inst.cold_usable,
    zones: inst.zones, dd10: inst.dd.dd10, base: inst.base,
  });
  assert.equal(a.kind, "buy2");
});

test("posCap = 20 / 60 日波动，封顶 100%，与 Python 同算法", async () => {
  const { posCap } = await import("../src/index.js");
  assert.equal(posCap(40), 50);
  assert.equal(posCap(20), 100);
  assert.equal(posCap(18.1), 100);
  assert.equal(posCap(52), 38);
  assert.equal(posCap(NaN), null);
  assert.equal(posCap(0), null);
});

test("statFromCalibrate 带出破位组与档位；旧 instrument 缺字段时不炸", () => {
  const withTrend = {
    ...stat,
    trend_groups: { trend: { events: 16, fwd250: { n: 12, med: -13.1, win: 40 }, dd250_med: -22.1 } },
    verdict: { ...stat.verdict, trend_grade: "weak", trend_n: 16, trend_override: false },
  };
  const s = statFromCalibrate(withTrend);
  assert.equal(s.trend.events, 16);
  assert.equal(s.trend.med250, -13.1);
  assert.equal(s.grades.trend, "weak");

  const legacy = statFromCalibrate(stat); // 没有 trend_groups（旧 KV）
  assert.equal(legacy.grades.trend, "insufficient");
  assert.equal(legacy.trend.events, 0);
});
