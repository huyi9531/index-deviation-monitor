// Cloudflare Worker：每日抓数 → 算读数 → 写 KV；每周一额外重跑完整回测。
// 页面是静态资源，只从 /api/digest 与 /api/instrument 读 KV，不做任何计算，所以访问不消耗 CPU。
//
// v2：数据拆两层——列表用 digest（≈12KB），点开才取 instrument（≈4KB）。
// 服务端只给数字与枚举，中文句子在页面里拼；改文案不必重写快照。
//
// 每日路径不跑 calibrate：直接沿用 KV 里上一份 instrument 的 base/zones/dd/grades，
// 只把 chart 与最新读数换成今天的（口径见 AGENTS.md「每日/每周分工」）。

import { UNIVERSE } from "./universe.js";
import { fetchAll } from "./fetch.js";
import { calibrate, latest, rankWindow, trim } from "./backtest.js";
import { bucketOf, decide } from "./decide.js";

const SNAPSHOT_KEY = "snapshot:v2";
const INST_PREFIX = "inst:v2:";
const SCHEMA = 2;
const CHART_BARS = 750; // 近 3 年
const CHART_POINTS = 250; // 送给页面的点数

const json = (obj, status = 200) =>
  new Response(JSON.stringify(obj), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" },
  });

const GRADE_RANK = { strong: 3, weak: 2, none: 1, insufficient: 0 };
const round1 = v => (Number.isFinite(v) ? Math.round(v * 10) / 10 : null);

/** 均线在完整序列上算完再降采样：先降采样再算 MA200 会算错 */
function sma(closes, n) {
  const out = new Array(closes.length).fill(null);
  let sum = 0;
  for (let i = 0; i < closes.length; i++) {
    sum += closes[i];
    if (i >= n) sum -= closes[i - n];
    if (i >= n - 1) out[i] = sum / n;
  }
  return out;
}

export function chartSeries(closes) {
  const n = closes.length;
  const start = Math.max(0, n - CHART_BARS);
  const base = closes[start];
  const ma = sma(closes, 200);
  const len = n - start;
  const idx = [];
  for (let i = 0; i < CHART_POINTS; i++) idx.push(start + Math.round((i * (len - 1)) / (CHART_POINTS - 1)));
  return {
    chart: idx.map(i => round1((closes[i] / base) * 100)),
    ma200: idx.map(i => (ma[i] === null ? null : round1((ma[i] / base) * 100))),
  };
}

function group(g) {
  const f = g?.fwd250;
  const has = f && f.n > 0;
  return {
    events: g?.events ?? 0,
    med250: has ? round1(f.med) : null,
    win250: has ? round1(f.win) : null,
    dd250: round1(g?.dd250_med),
  };
}

/** calibrate() 输出 → v2 的可复用统计块（也正好是 instrument 里存下来的那几项） */
export function statFromCalibrate(stat) {
  return {
    rows: stat.rows,
    first: stat.first,
    rank_window: stat.rank_window,
    base: {
      n: stat.base["250"].n,
      med: round1(stat.base["250"].med),
      win: round1(stat.base["250"].win),
    },
    zones: { cold: group(stat.zones.cold_zone), hot: group(stat.zones.hot_zone) },
    dd: { dd10: group(stat.dd_groups.dd10) },
    grades: {
      cold: stat.verdict.cold_grade,
      hot: stat.verdict.hot_grade,
      dd10: stat.verdict.dd10_grade,
    },
    short_history: !!stat.verdict.short_history,
    cold_usable: stat.verdict.cold_usable !== false,
  };
}

/** 沿用旧 instrument 的统计块，只换时间序列相关的三个字段 */
function statFromInstrument(inst, dates, rw) {
  return {
    rows: dates.length,
    first: dates[0],
    rank_window: rw,
    base: inst.base,
    zones: inst.zones,
    dd: inst.dd,
    grades: inst.grades,
    short_history: inst.short_history,
    cold_usable: inst.cold_usable,
  };
}

export function digestRow(def, lat, s) {
  const hist = lat.temp_hist || [];
  const action = decide({
    investable: def.investable,
    temp: lat.temp,
    dd: lat.dd_3y,
    grades: s.grades,
    cold_usable: s.cold_usable,
    zones: s.zones,
    dd10: s.dd.dd10,
    base: s.base,
  });
  return {
    id: def.id,
    name: def.name,
    region: def.region,
    cur: def.currency,
    investable: def.investable,
    note: def.note ?? null,
    date: lat.date,
    temp: round1(lat.temp),
    dd_3y: round1(lat.dd_3y),
    bias200: round1(lat.bias200),
    chg5: hist.length >= 6 ? round1(hist[hist.length - 1] - hist[hist.length - 6]) : null,
    bucket: bucketOf(lat.temp)[0],
    action,
    grade: {
      buy: GRADE_RANK[s.grades.cold] >= GRADE_RANK[s.grades.dd10] ? s.grades.cold : s.grades.dd10,
      sell: s.grades.hot,
    },
  };
}

export function instrument(def, closes, lat, s) {
  const { chart, ma200 } = chartSeries(closes);
  return {
    schema: SCHEMA,
    id: def.id,
    name: def.name,
    close: round1(lat.close),
    published: def.validFrom || s.first,
    first: s.first,
    rows: s.rows,
    rank_window: s.rank_window,
    chart,
    ma200,
    base: s.base,
    zones: s.zones,
    dd: s.dd,
    grades: s.grades,
    short_history: s.short_history,
    cold_usable: s.cold_usable,
    pct_bias: round1(lat.pct_bias),
    pct_price: round1(lat.pct_price),
  };
}

async function readSnapshot(env) {
  try {
    return await env.DEVMON_KV.get(SNAPSHOT_KEY, "json");
  } catch {
    return null;
  }
}

async function readInstrument(env, id) {
  try {
    return await env.DEVMON_KV.get(INST_PREFIX + id, "json");
  } catch {
    return null;
  }
}

export async function refresh(env, { full = false } = {}) {
  const t0 = Date.now();
  const prev = await readSnapshot(env);
  const prevById = new Map((prev?.rows ?? []).map(r => [r.id, r]));

  const { ok, failed } = await fetchAll(UNIVERSE, 6);
  const errors = failed.map(f => ({ id: f.id, error: String(f.error).slice(0, 160) }));

  const rows = [];
  const writes = [];
  let fullRuns = 0;

  for (const def of UNIVERSE) {
    const s = ok[def.id];
    const old = prevById.get(def.id);

    if (!s) {
      // 抓取失败：沿用上一份读数并标记 stale；inst 键保持不动
      if (old) rows.push({ ...old, stale: true });
      continue;
    }

    const { dates, closes } = trim(s.dates, s.closes, def.validFrom);
    if (dates.length < 400) {
      if (old) rows.push({ ...old, stale: true });
      errors.push({ id: def.id, error: `only ${dates.length} rows after trim` });
      continue;
    }

    const lat = latest(def, dates, closes);
    const rw = rankWindow(dates.length);

    let stat = null;
    if (full) {
      stat = statFromCalibrate(calibrate(def, dates, closes));
      fullRuns++;
    } else {
      const prevInst = await readInstrument(env, def.id);
      stat = prevInst ? statFromInstrument(prevInst, dates, rw) : statFromCalibrate(calibrate(def, dates, closes));
      if (!prevInst) fullRuns++;
    }

    rows.push(digestRow(def, lat, stat));
    writes.push([INST_PREFIX + def.id, instrument(def, closes, lat, stat)]);
  }

  rows.sort((a, b) => (a.temp ?? 999) - (b.temp ?? 999));

  const dataDates = [...new Set(rows.map(r => r.date).filter(Boolean))].sort();
  const snapshot = {
    schema: SCHEMA,
    generated_at: new Date().toISOString(),
    backtest_at: fullRuns > 0 ? new Date().toISOString() : (prev?.backtest_at ?? null),
    data_dates: dataDates,
    rows,
    errors,
  };

  // 一个都没成功就绝不覆盖旧快照
  const live = rows.filter(r => !r.stale).length;
  if (live < UNIVERSE.length * 0.6) {
    return { ok: false, reason: `only ${live}/${UNIVERSE.length} live rows, snapshot kept`, errors };
  }

  await env.DEVMON_KV.put(SNAPSHOT_KEY, JSON.stringify(snapshot));
  for (const [key, value] of writes) await env.DEVMON_KV.put(key, JSON.stringify(value));

  return {
    ok: true,
    live,
    stale: rows.filter(r => r.stale).length,
    full_runs: fullRuns,
    instruments_written: writes.length,
    errors,
    ms: Date.now() - t0,
    generated_at: snapshot.generated_at,
  };
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    const p = url.pathname;

    if (p === "/api/digest" || p === "/api/data") {
      const snap = await readSnapshot(env);
      if (!snap) return json({ error: "no snapshot yet" }, 503);
      return json(snap);
    }

    if (p === "/api/instrument") {
      const id = url.searchParams.get("id");
      if (!id) return json({ error: "missing id" }, 400);
      const inst = await readInstrument(env, id);
      if (!inst) return json({ error: "unknown id" }, 404);
      return json(inst);
    }

    const m = p.match(/^\/api\/instrument\/([A-Za-z0-9._-]+)$/);
    if (m) {
      const inst = await readInstrument(env, m[1]);
      if (!inst) return json({ error: "unknown id" }, 404);
      return json(inst);
    }

    if (p === "/api/refresh") {
      if (!env.REFRESH_KEY || url.searchParams.get("key") !== env.REFRESH_KEY) {
        return new Response("forbidden", { status: 403 });
      }
      const full = url.searchParams.get("full") === "1";
      const out = await refresh(env, { full });
      return json(out, out.ok ? 200 : 500);
    }

    if (p === "/api/health") return json({ ok: true, ts: Date.now() });

    // 诊断留痕：/diag 页面把运行环境打上来，方便判断「为什么状态栏不跟色 / 为什么装不了」。
    // 只存 UA 与几个无关隐私的环境字段，保留最近 5 条。
    if (p === "/api/echo") {
      if (req.method === "POST") {
        let body = {};
        try {
          body = await req.json();
        } catch {
          body = {};
        }
        const rec = {
          at: new Date().toISOString(),
          ua: (req.headers.get("user-agent") || "").slice(0, 400),
          ref: (req.headers.get("referer") || "").slice(0, 200),
          ch_ua: req.headers.get("sec-ch-ua") || null,
          ch_mobile: req.headers.get("sec-ch-ua-mobile") || null,
          ch_platform: req.headers.get("sec-ch-ua-platform") || null,
          client: body && typeof body === "object" ? body : {},
        };
        const prev = (await env.DEVMON_KV.get("diag:last", "json")) || [];
        const list = [rec, ...prev].slice(0, 5);
        await env.DEVMON_KV.put("diag:last", JSON.stringify(list));
        return json({ ok: true });
      }
      if (!env.REFRESH_KEY || url.searchParams.get("key") !== env.REFRESH_KEY) {
        return new Response("forbidden", { status: 403 });
      }
      return json((await env.DEVMON_KV.get("diag:last", "json")) || []);
    }

    return env.ASSETS.fetch(req);
  },

  async scheduled(event, env, ctx) {
    // 周一跑完整回测，其余日子只更新读数
    const isMonday = new Date(event.scheduledTime).getUTCDay() === 1;
    ctx.waitUntil(
      refresh(env, { full: isMonday }).catch(e => {
        console.error("scheduled refresh failed", e);
      }),
    );
  },
};
