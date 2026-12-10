"""指数池定义。

只放「能买得到」的宽基指数——要么有对应的场内 ETF，要么有可投的指数基金。
VIX 不是投资标的，只作为市场情绪参考，单独标记。

source:
  sina  -> AKShare index_zh_daily_sina / index_hk_daily_sina（新浪财经，原始指数点位）
  yahoo -> Yahoo Finance chart API（原始指数点位，不含分红）
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class IndexDef:
    id: str
    name: str
    region: str
    currency: str
    source: str
    code: str
    investable: bool = True
    note: str = ""
    # 指数真实发布日期。数据源常把发布前的时间序列做回算填充，
    # 那段不是真实可交易的行情（新浪 sh000300 从 2002 年起、科创 50 从 2020-01 起），
    # 拿去算「历史最深回撤」会失真，回测窗口从真实发布日之后算起。
    valid_from: str = ""
    # 人工覆盖破位卖出档位。只给回测样本撑不起统计、但机制清楚的短历史指数用；
    # 填了就在 calibrate() 末尾覆盖 trend_grade，文档里必须标明这是人工降级，不是回测结论。
    trend_grade_override: str = ""


UNIVERSE: list[IndexDef] = [
    # 中国大陆
    IndexDef("sh000001", "上证指数", "中国", "CNY", "sina", "sh000001", valid_from="1991-07-15"),
    IndexDef("sz399001", "深证成指", "中国", "CNY", "sina", "sz399001", valid_from="1995-01-23"),
    IndexDef("sh000300", "沪深300", "中国", "CNY", "sina", "sh000300", valid_from="2005-04-08"),
    IndexDef("sh000905", "中证500", "中国", "CNY", "sina", "sh000905", valid_from="2007-01-15"),
    IndexDef("sh000852", "中证1000", "中国", "CNY", "sina", "sh000852"),
    IndexDef("sz399006", "创业板指", "中国", "CNY", "sina", "sz399006", valid_from="2010-06-01"),
    IndexDef("sh000688", "科创50", "中国", "CNY", "sina", "sh000688", note="2020-07 发布", valid_from="2020-07-23"),
    # 香港
    IndexDef("HSI", "恒生指数", "中国香港", "HKD", "sina", "HSI"),
    IndexDef("HSTECH", "恒生科技", "中国香港", "HKD", "sina", "HSTECH", note="2020-08 起，历史仅 5 年"),
    # 美国
    IndexDef("GSPC", "标普500", "美国", "USD", "yahoo", "^GSPC"),
    IndexDef("NDX", "纳斯达克100", "美国", "USD", "yahoo", "^NDX"),
    IndexDef("DJI", "道琼斯", "美国", "USD", "yahoo", "^DJI"),
    IndexDef("RUT", "罗素2000", "美国", "USD", "yahoo", "^RUT"),
    IndexDef("SOX", "费城半导体", "美国", "USD", "yahoo", "^SOX"),
    # 欧洲
    IndexDef("GDAXI", "德国DAX", "欧洲", "EUR", "yahoo", "^GDAXI"),
    IndexDef("FCHI", "法国CAC40", "欧洲", "EUR", "yahoo", "^FCHI"),
    IndexDef("FTSE", "英国富时100", "欧洲", "GBP", "yahoo", "^FTSE"),
    IndexDef("STOXX50E", "欧洲斯托克50", "欧洲", "EUR", "yahoo", "^STOXX50E"),
    # 亚太
    IndexDef("N225", "日经225", "日本", "JPY", "yahoo", "^N225"),
    IndexDef("KS11", "韩国KOSPI", "韩国", "KRW", "yahoo", "^KS11"),
    IndexDef("TWII", "台湾加权", "中国台湾", "TWD", "yahoo", "^TWII"),
    IndexDef("NSEI", "印度Nifty50", "印度", "INR", "yahoo", "^NSEI"),
    IndexDef("AXJO", "澳洲ASX200", "澳大利亚", "AUD", "yahoo", "^AXJO"),
    # 美洲其他 / 新兴
    IndexDef("BVSP", "巴西IBOVESPA", "巴西", "BRL", "yahoo", "^BVSP"),
    IndexDef("GSPTSE", "加拿大TSX", "加拿大", "CAD", "yahoo", "^GSPTSE"),
    IndexDef("MXX", "墨西哥IPC", "墨西哥", "MXN", "yahoo", "^MXX"),
    # 情绪参考（不可投）
    IndexDef("VIX", "VIX恐慌指数", "美国", "USD", "yahoo", "^VIX", investable=False, note="只做情绪参考"),
]

BY_ID = {d.id: d for d in UNIVERSE}
