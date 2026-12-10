import test from "node:test";
import assert from "node:assert/strict";
import { decide } from "../src/decide.js";

// 造一只最小可用的指数：只填 decide() 需要读的字段（v2 公开形状）。
// 期望值取自线上快照的真实读数（恒生科技：冷区 6 次 / +25.6% / 100%），不是从实现反推。
function row(over = {}) {
  const grp = (events, med250, win250, dd250) => ({ events, med250, win250, dd250 });
  return {
    investable: true,
    temp: 9.3,
    dd: -47.3,
    grades: { cold: "weak", hot: "none", dd10: "weak" },
    cold_usable: true,
    zones: {
      cold: grp(6, 25.6, 100, -20.7),
      hot: grp(5, -14.7, 40, -20.6),
    },
    dd10: grp(25, -7.3, 38.1, -30.6),
    base: { med: -11.5, win: 33.6 },
    ...over,
  };
}

test("极冷且有历史依据 → buy2，带事件数与 1 年中位", () => {
  const a = decide(row());
  assert.equal(a.kind, "buy2");
  assert.equal(a.via, "temp");
  assert.equal(a.n, 6);
  assert.equal(a.med, 25.6);
  assert.equal(a.win, 100);
  assert.equal(a.base_med, -11.5);
});

test("体温 ≤25 但冷区无依据 → observe（不给买）", () => {
  const a = decide(
    row({
      temp: 18,
      dd: -5,
      grades: { ...row().grades, cold: "none" },
    }),
  );
  assert.equal(a.kind, "observe");
  assert.equal(a.via, "temp");
});

test("分位法不可用时，深跌 −20% 以上走回撤法 → buy1 / via=dd", () => {
  const a = decide(
    row({
      temp: 55,
      dd: -23.4,
      cold_usable: false,
      grades: { ...row().grades, dd10: "strong" },
    }),
  );
  assert.equal(a.kind, "buy1");
  assert.equal(a.via, "dd");
  assert.equal(Math.round(a.dd), -23);
  assert.equal(a.n, 25);
});

test("偏热但历史卖出只是小亏 → hold / via=hot-weak，不停投结论", () => {
  const a = decide(
    row({
      temp: 88,
      dd: -3,
      grades: { ...row().grades, hot: "weak" },
    }),
  );
  assert.equal(a.kind, "hold");
  assert.equal(a.via, "hot-weak");
});

test("极热且有依据 → sell1，带热区事件数", () => {
  const a = decide(
    row({
      temp: 90,
      dd: -2,
      grades: { ...row().grades, hot: "strong" },
    }),
  );
  assert.equal(a.kind, "sell1");
  assert.equal(a.via, "hot");
  assert.equal(a.n, 5);
});

test("什么都没触发 → neutral，且不引用任何事件组", () => {
  const a = decide(row({ temp: 55, dd: -6 }));
  assert.equal(a.kind, "neutral");
  assert.equal(a.via, "none");
  assert.equal(a.n, null);
});

test("不可交易的指数（VIX）→ ref，不给动作", () => {
  const a = decide(row({ investable: false }));
  assert.equal(a.kind, "ref");
});
