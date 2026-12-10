# Cloudflare Workers 版

每天北京时间 08:00 自动抓 27 个指数、重算读数、写 KV；页面是静态资源，从 `/api/data` 读快照。回测每周一重跑一次。

线上地址：<https://devmon.aiconductor.top>（备用 <https://devmon.mhtm9531.workers.dev>）

## 架构

```
Cron  0 0 * * *   (UTC 00:00 = 北京 08:00)
  └─ scheduled() → refresh({ full: 周一是 true })
       ├─ fetchAll()      27 个源并发抓，单源最多重试 3 次
       ├─ trim()          裁到最近 3780 根；validFrom 之前是回算数据，剔除
       ├─ latest()        每日路径：只算最新一天，O(n)
       ├─ calibrate()     每周路径：完整 event study
       └─ KV["snapshot:v1"]

GET /              → public/index.html（静态资源，不消耗 CPU）
GET /api/data      → KV 快照 JSON（no-store）
GET /api/refresh   → 手动触发，需要 ?key=<REFRESH_KEY>
GET /api/health    → 存活检查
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
python build-page.py                            # 从 ../dashboard.html 生成 public/index.html + snapshot.json
npx wrangler kv key put "snapshot:v1" --binding=DEVMON_KV --path=snapshot.json --remote
npx wrangler deploy
```

`build-page.py` 做五件事：删掉内联 JSON、标题去时间戳、副标题改成占位、注入加载/错误提示、把数据入口换成 `fetch('/api/data')`。改本地看板样式后重跑一次即可。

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
- **首次部署前必须灌一次 snapshot**，否则 `/api/data` 返回 503，页面显示「读取失败」。等第一次 cron 也可以，但要等到第二天。
- **KV 最终一致**：写入后全球边缘节点可能还有几秒旧值，不影响日更场景。

## 测试

```bash
node --test test/*.test.js
```

14 条，覆盖分位口径（参照窗不含当天）、无前视、回撤窗口重置、边界与档位判定。
