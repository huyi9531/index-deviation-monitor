// Cloudflare Worker：每日抓数 → 算读数 → 写 KV；每周一额外重跑完整回测。
// 页面是静态资源，只从 /api/data 读 KV，不做任何计算，所以访问不消耗 CPU。

import { UNIVERSE } from "./universe.js";
import { fetchAll } from "./fetch.js";
import { calibrate, latest, rankWindow, trim } from "./backtest.js";
import { bucketOf, decide } from "./decide.js";

const SNAPSHOT_KEY = "snapshot:v1";
const CHART_BARS = 750;

const json = (obj, status = 200) =>
  new Response(JSON.stringify(obj), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" },
  });

const GRADE_RANK = { strong: 3, weak: 2, none: 1, insufficient: 0 };

function normalizeChart(closes) {
  const s = closes.slice(-CHART_BARS);
  if (!s.length) return [];
  const base = s[0];
  return s.map(v => Math.round((v / base) * 10000) / 100);
}

function makeRow(def, dates, closes, lat, stat) {
  const base = stat.base;
  const row = {
    id: def.id,
    name: def.name,
    region: def.region,
    currency: def.currency,
    investable: def.investable,
    note: def.note,
    rows: stat.rows,
    first: stat.first,
    published: def.validFrom || stat.first,
    rank_window: stat.rank_window,
    latest: lat,
    base,
    buckets: stat.buckets,
    zones: stat.zones,
    dd_groups: stat.dd_groups,
    verdict: {
      ...stat.verdict,
      base: undefined,
    },
    chart: normalizeChart(closes),
  };
  const v = row.verdict;
  row.bucket = bucketOf(lat.temp)[0];
  row.bucket_zh = bucketOf(lat.temp)[1];
  row.buy_grade =
    GRADE_RANK[v.cold_grade] >= GRADE_RANK[v.dd10_grade] ? v.cold_grade : v.dd10_grade;
  row.action = decide(row);
  return row;
}

/** 只保留少数几个字段交给页面，避免把整张 event study 表塞进 KV。 */
function slimStat(stat) {
  return {
    rows: stat.rows,
    first: stat.first,
    rank_window: stat.rank_window,
    base: stat.base,
    buckets: stat.buckets,
    zones: stat.zones,
    dd_groups: stat.dd_groups,
    verdict: stat.verdict,
  };
}

async function readSnapshot(env) {
  try {
    return await env.DEVMON_KV.get(SNAPSHOT_KEY, "json");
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
  let fullRuns = 0;

  for (const def of UNIVERSE) {
    const s = ok[def.id];
    const old = prevById.get(def.id);

    if (!s) {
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
    let stat = old ? slimStat(old) : null;
    // 首次部署（KV 空）、旧行没有回测统计、或每周一次的全量任务，才跑完整回测
    if (full || !stat?.zones?.cold_zone) {
      stat = slimStat(calibrate(def, dates, closes));
      fullRuns++;
    } else {
      stat.rows = dates.length;
      stat.first = dates[0];
      stat.rank_window = rankWindow(dates.length);
    }

    rows.push(makeRow(def, dates, closes, lat, stat));
  }

  rows.sort((a, b) => {
    const ta = Number.isFinite(a.latest?.temp) ? a.latest.temp : 999;
    const tb = Number.isFinite(b.latest?.temp) ? b.latest.temp : 999;
    return ta - tb;
  });

  const dataDates = [...new Set(rows.map(r => r.latest?.date).filter(Boolean))].sort();
  const snapshot = {
    generated_at: new Date().toISOString(),
    data_dates: dataDates,
    backtest_at: fullRuns > 0 ? new Date().toISOString() : (prev?.backtest_at ?? null),
    rows,
    errors,
  };

  // 一个都没成功就绝不覆盖旧快照
  const live = rows.filter(r => !r.stale).length;
  if (live < UNIVERSE.length * 0.6) {
    return { ok: false, reason: `only ${live}/${UNIVERSE.length} live rows, snapshot kept`, errors };
  }

  await env.DEVMON_KV.put(SNAPSHOT_KEY, JSON.stringify(snapshot));
  return {
    ok: true,
    live,
    stale: rows.filter(r => r.stale).length,
    full_runs: fullRuns,
    errors,
    ms: Date.now() - t0,
    generated_at: snapshot.generated_at,
  };
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url);

    if (url.pathname === "/api/data") {
      const snap = await readSnapshot(env);
      if (!snap) return json({ error: "no snapshot yet" }, 503);
      return new Response(JSON.stringify(snap), {
        headers: {
          "content-type": "application/json; charset=utf-8",
          // 快照每天只变一次，但缓存会让「手动刷新后看不到新数」变成困惑，
          // 这点带宽不值得省，直接禁用
          "cache-control": "no-store",
        },
      });
    }

    if (url.pathname === "/api/refresh") {
      if (!env.REFRESH_KEY || url.searchParams.get("key") !== env.REFRESH_KEY) {
        return new Response("forbidden", { status: 403 });
      }
      const full = url.searchParams.get("full") === "1";
      const out = await refresh(env, { full });
      return json(out, out.ok ? 200 : 500);
    }

    if (url.pathname === "/api/health") return json({ ok: true, ts: Date.now() });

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
