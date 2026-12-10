// 指数池：与本地 Python 版 src/universe.py 保持一致。
// source 决定用哪个接口取数：
//   yahoo  -> query1.finance.yahoo.com chart API（境外指数，原始点位）
//   sina   -> 新浪 K 线（A 股指数，4000 根日线，2010 起）
//   tencent-> 腾讯 K 线（港股指数，2000 根日线）
// validFrom 是指数真实发布日，早于它的数据是数据源回算填充的，不是可交易行情。
// 覆盖范围限定为可投市场：中国（含港股）、美国、日本、韩国。欧洲、新兴市场与买不到的罗素/台股 2026-12-10 移出。

export const UNIVERSE = [
  // 中国大陆
  { id: "sh000001", name: "上证指数", region: "中国", currency: "CNY", source: "sina", code: "sh000001", validFrom: "1991-07-15" },
  { id: "sz399001", name: "深证成指", region: "中国", currency: "CNY", source: "sina", code: "sz399001", validFrom: "1995-01-23" },
  { id: "sh000300", name: "沪深300", region: "中国", currency: "CNY", source: "sina", code: "sh000300", validFrom: "2005-04-08" },
  { id: "sh000905", name: "中证500", region: "中国", currency: "CNY", source: "sina", code: "sh000905", validFrom: "2007-01-15" },
  { id: "sh000852", name: "中证1000", region: "中国", currency: "CNY", source: "sina", code: "sh000852", validFrom: "2014-10-17" },
  { id: "sz399006", name: "创业板指", region: "中国", currency: "CNY", source: "sina", code: "sz399006", validFrom: "2010-06-01" },
  { id: "sh000688", name: "科创50", region: "中国", currency: "CNY", source: "sina", code: "sh000688", note: "2020-07 发布", validFrom: "2020-07-23" },
  // 香港
  { id: "HSI", name: "恒生指数", region: "中国香港", currency: "HKD", source: "tencent", code: "hkHSI", fallback: { source: "yahoo", code: "^HSI" } },
  { id: "HSTECH", name: "恒生科技", region: "中国香港", currency: "HKD", source: "tencent", code: "hkHSTECH", note: "2020-07 起，历史仅 5 年", fallback: { source: "yahoo", code: "^HSTECH" } },
  // 美国
  { id: "GSPC", name: "标普500", region: "美国", currency: "USD", source: "yahoo", code: "^GSPC" },
  { id: "NDX", name: "纳斯达克100", region: "美国", currency: "USD", source: "yahoo", code: "^NDX" },
  { id: "DJI", name: "道琼斯", region: "美国", currency: "USD", source: "yahoo", code: "^DJI" },
  { id: "SOX", name: "费城半导体", region: "美国", currency: "USD", source: "yahoo", code: "^SOX" },
  // 日本 / 韩国
  { id: "N225", name: "日经225", region: "日本", currency: "JPY", source: "yahoo", code: "^N225" },
  { id: "KS11", name: "韩国KOSPI", region: "韩国", currency: "KRW", source: "yahoo", code: "^KS11" },
  // 情绪参考（不可投）
  { id: "VIX", name: "VIX恐慌指数", region: "美国", currency: "USD", source: "yahoo", code: "^VIX", investable: false, note: "只做情绪参考" },
].map(x => ({ investable: true, note: "", validFrom: "", ...x }));

export const BY_ID = Object.fromEntries(UNIVERSE.map(d => [d.id, d]));
