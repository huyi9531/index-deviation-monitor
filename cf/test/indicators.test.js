import test from "node:test";
import assert from "node:assert/strict";
import { sma, biasPct, rollingPctRank, rollingPctRankLast, drawdownPct, drawdownLast, forwardReturn, stats } from "../src/indicators.js";
import { bucketOf, zoneWord } from "../src/decide.js";

const near = (a, b, tol = 1e-9) => assert.ok(Math.abs(a - b) <= tol, `${a} != ${b}`);
const isNaNv = v => Number.isNaN(v);

test("sma 前 n-1 个是 NaN，之后是精确均值", () => {
  const out = sma([1, 2, 3, 4, 5], 3);
  assert.ok(isNaNv(out[0]) && isNaNv(out[1]));
  near(out[2], 2);
  near(out[3], 3);
  near(out[4], 4);
});

test("sma 输入比窗口短时全 NaN", () => {
  const out = sma([1, 2], 5);
  assert.equal(out.length, 2);
  assert.ok(isNaNv(out[0]) && isNaNv(out[1]));
});

test("biasPct 手算：110/100-1 = +10%", () => {
  const out = biasPct([90, 100, 110], 3);
  near(out[2], 10);
});

test("rollingPctRank 参照窗不含当天", () => {
  // window=2：值 3 对比 [1,2] -> 100；值 0 对比 [2,3] -> 0
  const out = rollingPctRank([1, 2, 3, 0], 2);
  assert.ok(isNaNv(out[0]) && isNaNv(out[1]));
  near(out[2], 100);
  near(out[3], 0);
});

test("rollingPctRank 与相等值比较给 50 分位", () => {
  const out = rollingPctRank([5, 5, 5], 2);
  near(out[2], 50);
});

test("rollingPctRankLast 与整段计算一致", () => {
  const v = Array.from({ length: 50 }, (_, i) => Math.sin(i / 5) * 10 + i);
  const full = rollingPctRank(v, 20);
  near(rollingPctRankLast(v, 20), full[v.length - 1]);
});

test("rollingPctRank 无前视：改未来数据不影响过去", () => {
  const v = Array.from({ length: 200 }, (_, i) => Math.sin(i / 7) * 5 + i * 0.01);
  const a = rollingPctRank(v, 60);
  const w = v.slice();
  for (let i = 150; i < 200; i++) w[i] = 999;
  const b = rollingPctRank(w, 60);
  for (let i = 0; i < 150; i++) {
    if (isNaNv(a[i])) assert.ok(isNaNv(b[i]));
    else near(a[i], b[i], 1e-12);
  }
});

test("drawdownPct 手算：100->80 = -20%", () => {
  const out = drawdownPct([100, 90, 80], null);
  near(out[0], 0);
  near(out[1], -10);
  near(out[2], -20);
});

test("drawdownPct 窗口会重置峰值", () => {
  const out = drawdownPct([100, 80, 60], 2);
  near(out[1], -20);
  near(out[2], -25);
});

test("drawdownLast 与整段最后一个值一致", () => {
  const v = [100, 90, 120, 60, 80];
  near(drawdownLast(v, 3), drawdownPct(v, 3)[4]);
  near(drawdownLast(v, null), drawdownPct(v, null)[4]);
});

test("forwardReturn 最后 horizon 个是 NaN", () => {
  const out = forwardReturn([100, 110, 121], 2);
  near(out[0], 21);
  assert.ok(isNaNv(out[1]) && isNaNv(out[2]));
});

test("stats 给中位与胜率", () => {
  const s = stats([10, -5, 20, NaN]);
  assert.equal(s.n, 3);
  near(s.med, 10);
  near(s.win, 200 / 3);
});

test("bucketOf 边界", () => {
  assert.equal(bucketOf(0)[0], "extreme_cold");
  assert.equal(bucketOf(10)[0], "cold");
  assert.equal(bucketOf(25)[0], "mild_cold");
  assert.equal(bucketOf(95)[0], "extreme_hot");
  assert.equal(bucketOf(NaN)[0], "na");
});

test("zoneWord 与档位一致", () => {
  assert.equal(zoneWord(5), "极冷");
  assert.equal(zoneWord(20), "偏冷");
  assert.equal(zoneWord(35), "偏凉");
  assert.equal(zoneWord(90), "过热");
  assert.equal(zoneWord(98), "极热");
});
