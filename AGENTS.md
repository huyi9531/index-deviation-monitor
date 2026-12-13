# 项目协作规范 · 指数偏离度监控

> 优先级：用户当轮明确指令 > 本文档 > 全局 AGENTS.md；文档间冲突以更具体者为准，仍无法裁决时停下说明，不自行选择。

16 个主要指数（含 VIX 情绪参考，可投 15 个）放在同一把尺子上：体温、距 3 年高点回撤、按回测校准后的动作。池子只争可投市场：中国（沪/深/港）、美国、日本、韩国。线上 <https://devmon.aiconductor.top>，本地双击 `refresh.bat` 重建 `dashboard.html`。
口径与回测结论见 `README.md`，Worker 架构与运维见 `cf/README.md`；本文件只写「改代码前必须已经知道」的契约。

## 两套实现，一套口径（最常见的静默错误来源）

同一套指标写了两遍：本地 Python 跑批，`cf/` 里的 Worker 每日自动跑。**改任何指标或判定必须两边同时改、跑两边测试**，否则本地与线上的结论会静默不一致。

| 职责 | 本地 | 云端 |
|---|---|---|
| 指数池 / `validFrom` | `src/universe.py` | `cf/src/universe.js` |
| 指标（纯函数层） | `src/indicators.py` | `cf/src/indicators.js` |
| 回测、窗口、阈值 | `src/backtest.py` | `cf/src/backtest.js` |
| 动作判定 `decide()` | `src/build.py` | `cf/src/decide.js` |
| 仓位上限口径 | `src/build.py`（`VOL_TARGET`） | `cf/src/index.js` |
| 页面模板 | `src/template.html`（两侧共用） | 同左，由 `cf/build-page.py` 填云端值 |

`dashboard.html`、`cf/public/index.html`、`data/calibration.json` 都是**提交在库里的生成物**，`data/raw/` 是 gitignore 的抓数缓存。
同一指数两边数据源也不同：本地港股走新浪（AKShare），云端走腾讯 + Yahoo `^HSI`/`^HSTECH` 兜底，读数差 1–2 分，动作不受影响——这是刻意保留的冗余。

## 领域词汇（这些词都不是字面意思）

- **体温 `temp`**（0–100）：`BIAS200` 的滚动分位与价格滚动分位取均值。不是温度计，也不是 PE。
- **`cold_usable`**：分位法在该市场是否可用（冷区事件 ≥4 次为可用）；它决定回撤法能不能独立发言。
- **`buy_grade`**：`cold_grade` 与 `dd10_grade` 取更强的一个，页面「买」列显示的是它，不是体温法单独的结果。
- **四档评级**：`strong` / `weak` / `none` / `insufficient`，分别对应有依据 / 弱 / 无依据 / 样本不足。`none` 不等于信号反向，只是没通过验证。
- **`dd_3y`**：相对近 750 个交易日的滚动高点；**`dd_all`** 是相对回测窗口（15 年）最高点的**现时**回撤，不是「窗口内最深的那次」，页面也不用它。

## 三条不能动的判定规则

1. **体温是两个同源分位的均值，不是交叉验证。** 两者高度相关，取均值只是降噪；任何「两个指标同时确认才算信号」的设计在这里没有信息量。
2. **回撤法只在 `cold_usable === false` 的市场独立触发。** A 股/港股/韩国里「距 3 年高点 −10%」的事件 51–66% 落在冷区前后一年内（同一轮下跌的两种刻度），重复触发等于把同一件事算两遍；美股/日本冷区几乎不触发（重叠 0–19%），回撤才是独立信息。
3. **历史不足 2000 个交易日的指数，强信号一律降为 `weak`。** 恒生科技、科创 50 的事件高度重叠，不降级就会得出「胜率 100%」这类假结论。
4. **不加破位类择时信号。** 2026-12-10 上线当天拆掉：策略级 9/26 变好、中位 ΔCalmar −0.04，且信号会迟到（中证500 破位在 8 月、11 月才显示）。结论与数字在 `docs/trend-signal.md`，重新启用前中位 ΔCalmar 必须先转正。
5. **卖点 250 日中位 ≥ 0 或超额 > 0 时最高只给 `none`。** 高胜率基准的市场（如纳指 89%）会被「胜率降 8pp」误触发；护栏是「减仓要能说出这一年为什么亏」。

## 每日 / 每周分工（云端）

`cron 0 0 * * *`（UTC 00:00 = 北京 08:00），周一 `scheduled()` 传 `full: true`。每日只算 `latest()`（O(n)），每周才跑 `calibrate()`（两个 1250 窗滚动分位，16 个指数约 1.6 亿次比较）——**别把 `calibrate` 挪进每日路径**。
KV 两处：`snapshot:v2`（digest，列表用）+ `inst:v2:<id>`×27（单只详情）。每日只换 `latest` 与 chart，统计块沿用上一份 instrument；页脚用 `backtest_at` 标回测日期，不假装每天重算。

## 常见改动怎么做

- **改样式**：改 `src/template.html` → 跑 `build.py`（出 `dashboard.html`）→ `cf/build-page.py`（出 `cf/public/index.html`）→ `cd cf && npx wrangler deploy`。**漏了 build-page，线上仍是旧页面**。
  模板是普通 HTML，四个标记由两侧填：`<!--SUB-->`、`<!--PAYLOAD-->`、`/*PAYLOAD_BOOT*/`、`<!--REFRESH_NOTE-->`。标记缺失时 `build-page.py` 直接报错，不会再出现「模板改了线上没变」。
- **改数据形状**：`cf/src/index.js` 的 `digestRow()` / `instrument()` 与 `src/build.py` 的同名函数一起改，跑 `pytest tests/test_build.py`（它会真的调 node 跑 JS 版 `decide()` 对比，两边漂移会红）。
- **改体温窗口**：窗口不在 `indicators`，在两边 `backtest` 的 `RANK_WINDOW_MAX/MIN`（1250/500，另按 `n*0.5` 收缩）。改它等于改回测结论，必须重跑 `calibrate` 并重新核对动作分级。
- **加 / 删一个指数**：两边 `universe` 同时改 → 补写死的计数（搜「个主要指数 / 个指数放在 / 个可投指数」这类**描述池子大小**的短语，当前 7 处：`src/template.html` 两处、`tests/test_build.py` 一行、`cf/public/manifest.webmanifest` 的 description、`docs/mobile-pwa.md`、`README.md`、`cf/README.md`、本文件第 1 行）→ 重跑 `backtest.py`、`build.py`、`cf/build-page.py`。**别把历史实验数字一起改**：「25 个标的」「10 个指数没有一个达标」「26 个指数做破位回测」描述的是已完成的实验，改了就成伪造记录；同理 `docs/trend-signal.md`、`.agents/ledger.md` 里的旧计数不动。→ 其余：`data/calibration.json` 条目数跟着变；KV 里遗留的 `inst:v2:<id>` 不用清（digest 不含就不显示）。**只收可投标的**：没有对应场内 ETF 或可投指数基金的市场不入池（欧洲/新兴/台股已因此移出）。`validFrom` 只对会回算的数据源有意义：新浪 A 股指数必填真实发布日，Yahoo 只给 16 年、无回算段，境外指数一律留空。
- **改图标**：改 `tools/make_icons.py` 里的 SVG → 跑它重新生成 `cf/public/icons/` 四个尺寸 → **把 `cf/public/sw.js` 的 `VERSION` 加一** → deploy。图标标错了尺寸或 content-type，Chrome 的安装会失败但页面照常显示，属于静默错误。
- **改仓位上限口径**：`VOL_TARGET`（本地 `src/build.py` 与云端 `cf/src/index.js`）两边同时改，目标波动一改，所有指数的上限都会变。
- **改档位 / 阈值**：两边 `backtest` 的 `BUCKETS` 与 `_grade()` 一起改，并补边界断言。`_grade()` 的阈值是先验，调它去凑更好看的数字就是曲线拟合。
- **改动作文案**：句子在 `src/template.html` 的 `actionLabel/actionWhy/actionHint` 里，不在服务端——改文案不用刷 KV。改完仍然只有「加码只对新增资金有意义」这一种口径，别退回「定投金额 ×2」。
- **收尾**：本地跑 `backtest.py` + `build.py` 重建页面 → 部署后调 `/api/refresh?full=1` 强制重算，否则要等下周一。

## 本仓特有的坑

- `data/raw/` 不在库里，干净 clone 直接跑 `backtest.py` 会全 FAIL **但仍然覆盖已提交的 `data/calibration.json`**。先跑 `src/fetch.py`，或事后 `git checkout -- data/calibration.json`。
- `node --test test/`（目录形式）直接 `MODULE_NOT_FOUND`，只报 1 个 "test failed"，要写 `node --test test/*.test.js`。
- 云端 `live < 60%` 时拒绝写 KV，页面顶部标红沿用旧数据的指数——别「优化」成无条件写入。
- `/api/digest` 与 `/api/instrument` 都必须 `no-store`、页面请求带时间戳；离线由 Service Worker 自己缓存（带 `x-from-cache: 1`），别在 HTTP 层加 `max-age`。
- **每日路径不跑 `calibrate`**：沿用的是 KV 里上一份 instrument 的 base/zones/dd/grades。这意味着 instrument 的统计块是「事实来源」之一，删字段会连带打掉每日路径的判定输入。
- **改了外壳资源（图标、CSS 里的静态资源）必须升 `sw.js` 的 `VERSION`**：导航是网络优先，页面会自动更新；但图标/静态资源走缓存优先，不升版本，装过的用户会一直看到旧图标，而且看不出来是缓存问题。
- 本机 `python3` 是 Microsoft Store 空壳桩，用 `D:/software/Python/Python312/python.exe`；Yahoo 抓数先走 `127.0.0.1:7897` 代理再退回直连。

## 最短验证闭环

```bash
cd cf && node --test test/*.test.js && cd .. && D:/software/Python/Python312/python.exe -m pytest tests -q
D:/software/Python/Python312/python.exe src/build.py && D:/software/Python/Python312/python.exe cf/build-page.py
D:/software/Python/Python312/python.exe tools/check_page.py
```

期望 `pass 27` + `23 passed`，页面验收 `9/9 通过`，约 15 秒（check_page 要起 Chrome）。仓库没有 CI，这三条就是门禁。
动了取数、KV 或 cron 再加一步：`cd cf && npx wrangler deploy` → 调 `"/api/refresh?full=1&key=$(cut -d= -f2 .refresh-key.txt)"`（**必须带 `?key=`，直接 GET 是 403**；口令在 `cf/.refresh-key.txt`，格式与重设方法见 `cf/README.md` 运维段）→ `tools/check_page.py --live`。

**动 `cf/` 下任何东西之前先读 `cf/README.md`**：部署、secret、KV 命令、路由、已知限制都在那里，本文件不重复。
移动端形态、v2 数据契约、那张验收表的来源：`docs/mobile-pwa.md`。

## Agent 自主决策与复用约定

- 改一边先判断另一边是否受影响，受影响就一起改；不留「先改本地、云端以后再补」的中间态。
- 新增指数优先复用现有三种 `source`（sina / tencent / yahoo），不引入新数据源。
- 报告与文档用中文，数字必须带时点（哪个交易日收盘）；先给结论，后给依据。
- 接任务五件套（背景、交付物、不做边界、约束、验收）缺项先补齐；「优化一下」先翻译成可测标准再动手。
- 授权边界：改代码、跑测试、`wrangler deploy` 自己的 Worker 直接做；删 KV、改域名解析、强推、对外发布报告先问人。

## 文档维护约定（常驻，不删除）

本文档过时导致你走弯路时顺手改它，只改受影响的最小范围；公共接口、命令、目录约定变了必须同步。

- **收规则不收故事**：一条 = 一句可执行的规范 + 一行证据指针（测试 / commit / `docs/`）。单条 ≤5 行；同一条被追加第三次就重写，别再挂一句。
- **手册不进正文**：发版、同步、批量脚本、参数全表放就近 `README` / `docs/`，正文留入口。
- **先删后加**：事实型内容（某次数值、某天现象）在代码改完或测试锁住后即失效，删掉。例外是「最短验证闭环」的期望输出（如 `12 passed`）——那是断言不是快照，别带日期。
- **预算**：≤200 行（简单）/ ≤400（常规）/ ≤600（机制多）；超了先外置手册，再动契约。
