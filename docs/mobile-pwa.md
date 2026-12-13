# 移动端 + PWA 改造规格（2026-12-10）

> 这份文件只写「改成什么」和「怎么算改成了」。口径与回测结论在 `README.md`，两边实现同步契约在 `AGENTS.md`。

## 为什么改

线上页面在手机上要滑 2.3 屏才看到第一行数据；展开行里的证据表在 ≤760px 时数字整列消失（`thead th:nth-child(n)` 选择器没限定 `#tbl`，把 `.evtable` 一起打中）；`/api/data` 302KB / gzip 99.4KB 且 `no-store`，每次打开全量重下，其中 84% 字段页面从不读；无 manifest / SW / 图标，不能装成 App。

## 目标形态

移动优先、深色为主（A「系统深色」材质 + C 的行距），桌面同 DOM 换布局：

1. 首屏回答一个问题：今天要不要动手（`N 可以加码 / M 该减仓` + 体温分布 + 可加码清单）。
2. 16 个市场默认按「可以加码 / 可以减仓 / 其余」分组，不再平铺。
3. 点一行 → 整屏 sheet（走势 + 证据表 + 口径），不是展开行。
4. 两篇长说明进「说明」折叠区，不在表格前面。

## 数据契约 v2

服务端只给**数字与枚举**，中文句子全部前端渲染（同一份数据要出列表、sheet、桌面表三种视图；改一句话不该重写 KV 快照）。

```
GET /api/digest        → { schema:2, generated_at, backtest_at, data_dates, errors, rows:[…] }
row = { id, name, region, cur, investable, note, temp, dd_3y, bias200, chg5,
        bucket, action, grade:{ buy, sell } }        // action 为枚举，不是句子

GET /api/instrument?id=HSTECH
     → { schema:2, id, name, close, published, first, rows, rank_window,
         chart[250], ma200[250],
         base:{n,med,win}, zones:{cold,hot}, dd:{dd10}, grades:{…},
         short_history, cold_usable, pct_bias, pct_price }

action ∈ buy2|buy1|buy0|observe|hold|sell1|sell2|neutral|ref|na
bucket ∈ extreme_cold|cold|mild_cold|neutral|mild_hot|hot|extreme_hot|na
```

KV 按键拆分：`snapshot:v2` = digest（≈12KB），`inst:v2:<id>` = 单只详情（≈4KB）。
`/api/data` 保留为 digest 的别名（兼容旧调用），不再返回整张回测表。
`chart` 从 750 点降到 250 点、1 位小数；`ma200` 在完整序列上算完再按同一批下标采样（不能先降采样再算均线）。

## 验收判据（`tools/check_page.py` 逐条断言，可重复跑）

| # | 判据 |
|---|---|
| 1 | 390×844 首屏可见「可以加码」数字与 ≥4 行动作，列表首行 top ≤ 640px |
| 2 | 展开 sheet 后，证据表每一格 `display ≠ none` 且文本非空（复现旧 bug 的断言） |
| 3 | 所有可点元素命中区 ≥44×44（列表行、分段控件、刷新、关闭、表头） |
| 4 | `/api/digest` gzip ≤ 5KB；`/api/instrument` gzip ≤ 3KB |
| 5 | manifest 可解析且含 name/start_url/display/icons；`sw.js` 返回 200；三个图标可下载 |
| 6 | 断网后打开仍显示上次快照，并出现「离线」标记 |
| 7 | 深色主题下正文与关键数字对比度 ≥4.5:1 |
| 8 | 1440 宽桌面仍是七列表格（回归，不许被移动端改动顺手改坏） |
| 9 | 桌面表格行可键盘到达：`tabindex=0`，回车/空格打开详情，有 focus 描边 |
| 10 | 1440 首屏含全部「要动手」的行（按动作分组，不靠滚到第 11 行找） |
| 11 | 同屏字号档数 ≤7（字阶不脱离尺子） |
| 12 | 桌面详情是右侧侧栏，与表格并排不遮挡，背景仍可滚 |

门禁命令：

```bash
cd cf && node --test test/*.test.js && cd .. && D:/software/Python/Python312/python.exe -m pytest tests -q
D:/software/Python/Python312/python.exe tools/check_page.py        # 本地构建产物
D:/software/Python/Python312/python.exe tools/check_page.py --live # 线上
```

## 不做

- 不改指标与回测口径（`RANK_WINDOW_*`、`BUCKETS`、`_grade()` 一律不动）。
- 不加指数、不换数据源。
- 只做深色：不提供浅色主题与切换开关。要加浅色不是改 token 就行——`<html data-theme>`、两处 `theme-color` meta、
  `manifest.theme_color`/`background_color`、状态栏提示文案、第 7 条对比度门禁都得一起动。
- 不做推送通知。

## 已知坑

- **Chrome 的「安装应用」依赖 Google 的 WebAPK 打包服务**。国内直连会一直卡在「仍在添加先前的网站」，图标永远不出现；挂梯子点一次就成，装完之后日常运行不再请求 Google。国产浏览器的「添加到桌面」只是快捷方式，不带 standalone，状态栏仍是浏览器的颜色。
- **`theme-color` 只在 standalone（装成 App）时染状态栏**；普通标签页里状态栏归浏览器，它跟随的是浏览器/系统的深浅色，不是网页。
- **`color-scheme: dark` 与 `theme-color` 是两条链路**：前者决定状态栏图标黑/白（普通标签页也生效），后者决定底色。只修一条会出现「白底深字」这种自洽但难看的状态。
