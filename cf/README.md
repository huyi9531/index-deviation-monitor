# Cloudflare Workers 版

每天北京时间 08:00 自动抓 27 个指数、重算读数、写 KV；页面是静态资源（PWA），从 `/api/digest` 读列表、点开一行再取 `/api/instrument`。回测每周一重跑一次。

线上地址：<https://devmon.aiconductor.top>（备用 <https://devmon.mhtm9531.workers.dev>）

## 架构

```
Cron  0 0 * * *   (UTC 00:00 = 北京 08:00)
  └─ scheduled() → refresh({ full: 周一是 true })
       ├─ fetchAll()      27 个源并发抓，单源最多重试 3 次
       ├─ trim()          裁到最近 3780 根；validFrom 之前是回算数据，剔除
       ├─ latest()        每日路径：只算最新一天，O(n)
       ├─ calibrate()     每周路径：完整 event study
       └─ KV["snapshot:v2"] + KV["inst:v2:<id>"] ×27

GET /                    → public/index.html（静态资源，不消耗 CPU）
GET /manifest.webmanifest → PWA 清单（_headers 指定 content-type）
GET /sw.js                → Service Worker（外壳预缓存 + /api 网络优先）
GET /api/digest           → 列表快照（≈9KB / gzip 3KB）——/api/data 是同义别名
GET /api/instrument?id=X  → 单只详情（图表 250 点 + 证据表，≈4KB / gzip 1.5KB）
GET /api/refresh          → 手动触发，需要 ?key=<REFRESH_KEY>
GET /api/health           → 存活检查
```

**为什么每日和每周分开**：`calibrate()` 要算两个 1250 窗口的滚动分位，是 O(n×window)；27 个指数约 2.7 亿次比较。每日只算最新一天是 O(n+window)，几毫秒。分开之后每日任务的 CPU 可以忽略，每周一次的完整回测即使慢也不影响日常。

## 数据源

| 源 | 覆盖 | 接口 | 实测 |
|---|---|---|---|
| 新浪 K 线 | A 股 7 个指数 | `money.finance.sina.com.cn/.../getKLineData?datalen=4000` | 4000 根，2010 起，1.5–4.2s |
| 腾讯 K 线 | 港股 2 个 | `web.ifzq.gtimg.cn/appstock/app/fqkline/get` | 2000 根，1.0–1.7s，**间歇返回空** |
| Yahoo chart | 境外 18 个 | `query1.finance.yahoo.com/v8/finance/chart` | 16 年，175ms–2.7s，稳定 |

港股配了 fallback：腾讯失败自动切 Yahoo `^HSI` / `^HSTECH`。两个都失败就保留上一份快照并在页面顶部标红，绝不写空数据覆盖。

## 部署

```bash
npx wrangler kv namespace create DEVMON_KV      # 把返回的 id 填进 wrangler.toml
npx wrangler secret put REFRESH_KEY             # 手动刷新用的口令
python build-page.py                            # 用 src/template.html + ../dashboard.html 的 payload 生成 public/index.html
npx wrangler kv key put "snapshot:v1" --binding=DEVMON_KV --path=snapshot.json --remote
npx wrangler deploy
```

`build-page.py` 只做一件事：用同一份模板重新渲染云端版——副标题换占位、去掉内联 payload、去掉内联引导（`boot()` 自己 fetch）、刷新说明换云端口径。模板里的四个标记缺一个就直接报错。改 `src/template.html` 后重跑本脚本即可。

## 运维

```bash
npx wrangler tail                      # 实时日志
npx wrangler deployments list          # 版本历史
curl "https://devmon.aiconductor.top/api/refresh?key=$(cut -d= -f2 .refresh-key.txt)"
curl "https://devmon.aiconductor.top/api/refresh?key=...&full=1"   # 强制完整回测
```

`.refresh-key.txt` 存手动刷新口令，已在 `.gitignore` 里，不要提交。

## 已知限制

- **workers.dev 在国内不稳定**。本项目已绑 `devmon.aiconductor.top`（域名在 Cloudflare 同账号下，走 `routes` + `custom_domain = true` 自动签发证书）。换域名时改 `wrangler.toml` 的 routes 再 deploy，证书约 1 分钟生效。
- **回调地址是第三方的非官方接口**（新浪、腾讯、Yahoo），没有 SLA。接口参数变了会静默失败——`refresh()` 里 `live < 60%` 就拒绝覆盖快照，页面上会把 failed 的指数列出来。
- **`performance.now()` 在 Worker 里恒返回 0**（Cloudflare 冻结了精度），所以拿不到真实 CPU 时间，只能用「跑通没跑通」判断。
- **首次部署前必须灌一次快照**，否则 `/api/digest` 返回 503，页面显示「读取失败」。最省事的做法是部署后立刻调一次 `/api/refresh?key=…&full=1`。
- **`/api/instrument` 依赖每日写入的 27 个 `inst:v2:<id>`**：每日路径靠读它们来复用回测统计块，别手动删 KV 里的 inst 键。
- **KV 最终一致**：写入后全球边缘节点可能还有几秒旧值，不影响日更场景。
- **`inst:v2` 里新增了 `trend` / `vol60` / `pos_cap`**（2026-12-10）。每日路径沿用上一份 instrument 的统计块，
  所以**旧快照没有这些字段时页面会退化成「无破位结论」而不是报错**（`statFromInstrument` 传 `trend: null`）。
  要让破位信号生效，必须跑一次 `calibrate`（每周一或 `/api/refresh?full=1`）。

## 测试

```bash
node --test test/*.test.js
```

36 条，覆盖分位口径（参照窗不含当天）、无前视、回撤窗口重置、边界与档位判定、
破位信号（体温 >25 才生效、极冷区回到买入链）、仓位上限公式，以及旧 instrument 缺字段时的降级。
