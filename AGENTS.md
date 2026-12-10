# 指数偏离度监控

27 个主要指数（含 VIX 情绪参考，可投 26 个）放在同一把尺子上：体温、距 3 年高点回撤、按市场回测校准后的动作。
线上 <https://devmon.aiconductor.top>｜本地 `dashboard.html`｜口径、回测结论与局限见 `README.md`。

## 两套实现，一套口径

同一套指标写了两遍：本地 Python（跑批生成静态页）与 `cf/`（Worker 每日自动跑）。
**改任何指标或判定，必须四处同时改并跑两边测试**，否则本地与线上的结论会静默不一致。

| 职责 | 本地 | 云端 |
|---|---|---|
| 指数池 | `src/universe.py` | `cf/src/universe.js` |
| 指标 | `src/indicators.py` | `cf/src/indicators.js` |
| 回测 | `src/backtest.py` | `cf/src/backtest.js` |
| 动作判定 | `src/build.py` 的 `decide()` | `cf/src/decide.js` |
| 页面 | `src/build.py` 的 HTML 模板 | `cf/public/index.html`（生成物） |

唯一的已知差异：恒生科技本地用新浪（2020-08 起）、云端用腾讯（2020-07 起），读数差 1–2 分，动作不受影响。要完全对齐就把 Python 侧也换腾讯。

## 术语（改代码前先对齐，这些词全都不是字面意思）

- **体温 `temp`**（0–100）：乖离率分位与价格分位的均值，不是温度计也不是 PE。
- **冷区 / 热区**：`temp ≤ 25` / `temp ≥ 85`；`cold_usable` 指分位法在该市场是否可用（冷区事件 ≥4 次）。
- **`buy_grade`**：`cold_grade` 与 `dd10_grade` 取更强的一个，页面「买」列显示的是它，不是体温法单独的结果。
- **四档评级**：`strong` 有依据 / `weak` 弱 / `none` 无依据 / `insufficient` 样本不足；`none` 不等于信号反向，只是没通过验证。
- **距 3 年高点 `dd_3y`**：相对近 750 个交易日的滚动高点，不是历史最高点；`dd_all` 是回测窗口（15 年）内的最深回撤，也不是全历史。

## 三条不能动的判定规则

1. **体温是两个同源分位的均值，不是交叉验证。** 两者相关系数 0.55–0.92，取均值只是降噪。任何「两个指标同时确认才算信号」的设计在这里都没有信息量（实测 3310 个样本 0 次分歧）。
2. **回撤信号只在 `cold_usable === false` 的市场独立触发。** A 股/港股/韩国里「距 3 年高点 −10%」的事件有 51–66% 落在冷区前后一年内，是同一轮下跌的两种刻度；重复触发等于把同一件事算两遍。美股/日本冷区几乎不触发（重叠 0–19%），回撤才是独立信息。
3. **历史不足 2000 个交易日的指数，强信号一律降为 `weak`。** 恒生科技（5 年）、科创 50（7 年）事件高度重叠，不降级就会得出「胜率 100%」这类假结论。

## 数据源

A 股走新浪 `getKLineData?datalen=4000`，港股走腾讯 `fqkline`（**Worker 里会间歇返回 `{"code":0,"data":{}}`，必须靠 Yahoo `^HSI` 兜底**），境外走 Yahoo chart。
数据源会把指数发布前的序列回算填充（新浪 `sh000300` 给 2002 年起），`validFrom` 按真实发布日裁掉——改指数池时必须一起填。
抓取失败不覆盖快照：`refresh()` 里 live < 60% 直接拒绝写入，页面顶部标红列失败项。

## 每日 / 每周分工

`cron 0 0 * * *`（UTC 00:00 = 北京 08:00），周一多跑一次完整回测。
每日只算 `latest()`（O(n)），每周才跑 `calibrate()`（两个 1250 窗滚动分位，27 个指数约 2.7 亿次比较）。**别把 calibrate 挪进每日路径**。
KV 单键 `snapshot:v1`：每日保留旧的 `zones/verdict`，只换 `latest`；页脚用 `backtest_at` 标注回测日期，不假装每天重算。

## 常见改动怎么做

- **改页面样式**：改 `src/build.py` 模板 → 跑 `build.py` → 跑 `cf/build-page.py` → `cd cf && npx wrangler deploy`。**漏了 build-page，线上还是旧页面。** 模板是 Python f-string，CSS/JS 里每个 `{` `}` 都要双写，漏一个整页渲染失败。
- **改体温窗口**：窗口不在 `indicators`，而在两边 `backtest` 的 `RANK_WINDOW_MAX`（1250 ≈ 5 年）/ `RANK_WINDOW_MIN`（500），`rankWindow()` 还会按 `n*0.5` 自适应收缩。改它等于改回测结论，必须重跑 `calibrate` 并重新核对动作分级。
- **加一个指数**：两边 `universe` 同时加，填 `validFrom`；港股类记得配 `fallback`；历史不足 2000 日的会自动降级。
- **改档位阈值**：两边 `backtest` 的 `BUCKETS` / zones 条件一起改，并在两边测试里补边界断言。
- **改完的收尾**：本地 `src/backtest.py` + `src/build.py` 重建页面；云端 deploy 后调一次 `/api/refresh?full=1` 强制重算，否则要等下周一。改动作文案时保持「加码只对新增资金有意义」这个限定，别退回「定投金额 ×2」。

## 最短验证闭环

```bash
cd cf && node --test test/*.test.js && cd .. && D:/software/Python/Python312/python.exe -m pytest tests -q
```

14 + 12 条，约 1 秒。改了取数、KV 或 cron 再加一步：`cd cf && npx wrangler deploy` 后调 `/api/refresh`。
本机 `python3` 是 Store 空壳桩；`node --test test/` 目录模式会 MODULE_NOT_FOUND，要写 `test/*.test.js`（已在 `cf/package.json` 里）。

## 部署与密钥

`cd cf && npx wrangler deploy`。域名与 cron 在 `wrangler.toml`，KV id 也在里面（公开仓库里只是标识符）。
手动刷新口令在 `cf/.refresh-key.txt`（已 gitignore，**不要提交**），调用 `/api/refresh?key=…`。
`/api/data` 必须 `cache-control: no-store` + URL 带时间戳：带 `max-age` 会被 Chrome 缓存，手动刷新后仍显示旧时间。

## Agent 自主决策与复用约定

- 改一边时先判断另一边是否受影响；受影响就一起改。
- 新增指数优先复用现有 `source` 三选一，不引入新数据源；确需新源要先在本机验证 3 次抓取稳定性。
- 报告与文档用中文；数字必须带时点（哪个交易日收盘、哪一季）。
- 接任务五件套（背景、交付物、不做边界、约束、验收）缺项先补齐；「优化一下」先翻译成可测标准再动手。
- 授权边界：改代码、跑测试、部署到自己的 Worker 直接做；删 KV、改域名解析、强推、公开发布报告先问人。

## 文档维护约定

行数超预算时按序处理：① 取证式的探查过程移到 `.agents/ledger.md`；② 口径细节移到 `README.md` 或 `cf/README.md`，原位留一行指针；③ 迁移史与计数快照直接删；④ 最后才动判定规则。每次只改一个 commit，别一次重写。
