// 指数池：与本地 Python 版 src/universe.py 保持一致。
// source 决定用哪个接口取数：
//   yahoo  -> query1.finance.yahoo.com chart API（境外指数，原始点位）
//   sina   -> 新浪 K 线（A 股指数，4000 根日线，2010 起）
//   tencent-> 腾讯 K 线（港股指数，2000 根日线）
// validFrom 是指数真实发布日，早于它的数据是数据源回算填充的，不是可交易行情。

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
  // 这里可以加 trendGradeOverride: "weak" 人工抬档，但恒生科技当前的实测是反的：
  // 破位 + 体温 >25 之后一年中位 +68%（n=5），减仓等于砍在反弹前。要抬先看 docs/trend-signal.md。
  { id: "HSTECH", name: "恒生科技", region: "中国香港", currency: "HKD", source: "tencent", code: "hkHSTECH", note: "2020-07 起，历史仅 5 年", fallback: { source: "yahoo", code: "^HSTECH" } },
  // 美国
  { id: "GSPC", name: "标普500", region: "美国", currency: "USD", source: "yahoo", code: "^GSPC" },
  { id: "NDX", name: "纳斯达克100", region: "美国", currency: "USD", source: "yahoo", code: "^NDX" },
  { id: "DJI", name: "道琼斯", region: "美国", currency: "USD", source: "yahoo", code: "^DJI" },
  { id: "RUT", name: "罗素2000", region: "美国", currency: "USD", source: "yahoo", code: "^RUT" },
  { id: "SOX", name: "费城半导体", region: "美国", currency: "USD", source: "yahoo", code: "^SOX" },
  // 欧洲
  { id: "GDAXI", name: "德国DAX", region: "欧洲", currency: "EUR", source: "yahoo", code: "^GDAXI" },
  { id: "FCHI", name: "法国CAC40", region: "欧洲", currency: "EUR", source: "yahoo", code: "^FCHI" },
  { id: "FTSE", name: "英国富时100", region: "欧洲", currency: "GBP", source: "yahoo", code: "^FTSE" },
  { id: "STOXX50E", name: "欧洲斯托克50", region: "欧洲", currency: "EUR", source: "yahoo", code: "^STOXX50E" },
  // 亚太
  { id: "N225", name: "日经225", region: "日本", currency: "JPY", source: "yahoo", code: "^N225" },
  { id: "KS11", name: "韩国KOSPI", region: "韩国", currency: "KRW", source: "yahoo", code: "^KS11" },
  { id: "TWII", name: "台湾加权", region: "中国台湾", currency: "TWD", source: "yahoo", code: "^TWII" },
  { id: "NSEI", name: "印度Nifty50", region: "印度", currency: "INR", source: "yahoo", code: "^NSEI" },
  { id: "AXJO", name: "澳洲ASX200", region: "澳大利亚", currency: "AUD", source: "yahoo", code: "^AXJO" },
  // 美洲其他 / 新兴
  { id: "BVSP", name: "巴西IBOVESPA", region: "巴西", currency: "BRL", source: "yahoo", code: "^BVSP" },
  { id: "GSPTSE", name: "加拿大TSX", region: "加拿大", currency: "CAD", source: "yahoo", code: "^GSPTSE" },
  { id: "MXX", name: "墨西哥IPC", region: "墨西哥", currency: "MXN", source: "yahoo", code: "^MXX" },
  // 情绪参考（不可投）
  { id: "VIX", name: "VIX恐慌指数", region: "美国", currency: "USD", source: "yahoo", code: "^VIX", investable: false, note: "只做情绪参考" },
].map(x => ({ investable: true, note: "", validFrom: "", ...x }));

export const BY_ID = Object.fromEntries(UNIVERSE.map(d => [d.id, d]));
