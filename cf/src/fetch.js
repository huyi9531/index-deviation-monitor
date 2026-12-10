// 取数层：三个源、统一输出 { dates: string[], closes: number[] }（升序去重）。
// 每个源都要能容忍单次失败；上层看到 null 就保留上一份快照，绝不写空数据覆盖。

const UA = {
  "User-Agent":
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36",
};

const TIMEOUT_MS = 20_000;

async function httpText(url, attempt = 0) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), TIMEOUT_MS);
  try {
    const r = await fetch(url, { headers: UA, signal: ctrl.signal, cf: { cacheTtl: 0 } });
    const t = await r.text();
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    return t;
  } finally {
    clearTimeout(timer);
  }
}

function dedupSorted(pairs) {
  const m = new Map();
  for (const [d, c] of pairs) if (Number.isFinite(c) && c > 0) m.set(d, c);
  return [...m.entries()].sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
}

export function sinaUrl(symbol) {
  return `https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData?symbol=${symbol}&scale=240&ma=no&datalen=4000`;
}

export function tencentUrl(symbol) {
  return `https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=${symbol},day,,,2000,qfq`;
}

export function yahooUrl(symbol) {
  return `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(symbol)}?range=16y&interval=1d`;
}

export function parseSina(text) {
  const j = JSON.parse(text);
  if (!Array.isArray(j)) return [];
  return dedupSorted(j.map(r => [String(r.day).slice(0, 10), Number(r.close)]));
}

export function parseTencent(text, symbol) {
  const j = JSON.parse(text);
  const rows = j?.data?.[symbol]?.day;
  if (!Array.isArray(rows)) return [];
  // 腾讯格式：[date, open, close, high, low, volume]
  return dedupSorted(rows.map(r => [String(r[0]).slice(0, 10), Number(r[2])]));
}

export function parseYahoo(text) {
  const j = JSON.parse(text);
  const res = j?.chart?.result?.[0];
  const ts = res?.timestamp;
  const cl = res?.indicators?.quote?.[0]?.close;
  if (!Array.isArray(ts) || !Array.isArray(cl)) return [];
  const pairs = [];
  for (let i = 0; i < ts.length; i++) {
    if (cl[i] == null) continue;
    // Yahoo 的 timestamp 是 UTC 零点对应的交易日，直接取 UTC 日期
    const d = new Date(ts[i] * 1000).toISOString().slice(0, 10);
    pairs.push([d, Number(cl[i])]);
  }
  return dedupSorted(pairs);
}

const FETCHERS = {
  sina: { url: sinaUrl, parse: (t, _s) => parseSina(t) },
  tencent: { url: tencentUrl, parse: parseTencent },
  yahoo: { url: yahooUrl, parse: (t, _s) => parseYahoo(t) },
};

export async function fetchSeries(source, code, attempts = 3) {
  const f = FETCHERS[source];
  if (!f) throw new Error(`unknown source ${source}`);
  let lastErr;
  for (let i = 0; i < attempts; i++) {
    try {
      const text = await httpText(f.url(code));
      const rows = f.parse(text, code);
      if (rows.length < 200) throw new Error(`only ${rows.length} rows`);
      return {
        dates: rows.map(r => r[0]),
        closes: rows.map(r => r[1]),
      };
    } catch (e) {
      lastErr = e;
      await new Promise(r => setTimeout(r, 800 * (i + 1)));
    }
  }
  throw new Error(`${source}/${code}: ${lastErr?.message ?? "failed"}`);
}

/** 抓一个指数：主源失败时用 fallback，两者都失败返回 null（调用方保留旧数据）。 */
export async function fetchIndex(def) {
  try {
    const s = await fetchSeries(def.source, def.code);
    return { ...s, via: def.source };
  } catch (e1) {
    if (def.fallback) {
      try {
        const s = await fetchSeries(def.fallback.source, def.fallback.code);
        return { ...s, via: def.fallback.source };
      } catch (e2) {
        return { error: `${e1.message} | fallback: ${e2.message}` };
      }
    }
    return { error: e1.message };
  }
}

/** 并发抓全部指数，返回 { ok: {...}, failed: [...] }。 */
export async function fetchAll(universe, concurrency = 8) {
  const out = {};
  const failed = [];
  const queue = [...universe];
  const workers = Array.from({ length: Math.min(concurrency, queue.length) }, async () => {
    for (;;) {
      const def = queue.shift();
      if (!def) return;
      const r = await fetchIndex(def);
      if (r.error) failed.push({ id: def.id, error: r.error });
      else out[def.id] = r;
    }
  });
  await Promise.all(workers);
  return { ok: out, failed };
}
