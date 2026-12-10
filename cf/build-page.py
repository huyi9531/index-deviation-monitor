"""把本地生成的 dashboard.html 转成可部署版本：内联 JSON 改成 fetch('/api/data')。

本地版把数据烤进 HTML，部署版数据每天变，必须走接口。其余样式与交互一行不动，
所以这个脚本只做五个定点替换，改完直接用浏览器验证。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT.parent / "dashboard.html"
OUT = ROOT / "public" / "index.html"

BOOT_CSS = """<style>
.boot{margin:40px 0;padding:16px 18px;border:1px solid var(--line);border-radius:12px;background:var(--card);color:var(--ink2);font-size:13px}
.errbox{display:none;margin:0 0 14px;padding:10px 14px;border:1px solid #f5c2bd;border-left:3px solid var(--danger);border-radius:10px;background:var(--danger-bg);color:#8a2718;font-size:12.5px;line-height:1.6}
</style>
</head>"""

BOOT_HTML = """<div id="boot" class="boot">正在读取快照…</div>
<div id="errbox" class="errbox">部分指数抓取失败，正在沿用上一份数据：<span id="errlist"></span></div>
"""

BOOT_JS = """let DATA = null, ROWS = [];

async function boot() {
  const bootEl = document.getElementById('boot');
  try {
    const r = await fetch('/api/data?t=' + Date.now(), { cache: 'no-store' });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    DATA = await r.json();
    ROWS = DATA.rows || [];
    if (!ROWS.length) throw new Error('快照里没有数据');
  } catch (e) {
    bootEl.textContent = '读取失败：' + e.message + '。快照可能还没生成（等一次定时任务或手动 /api/refresh）。';
    return;
  }
  bootEl.style.display = 'none';

  const stamp = new Date(DATA.generated_at).toLocaleString('zh-CN', { hour12: false });
  const dates = (DATA.data_dates || []).join('、');
  const n = ROWS.filter(r => r.investable).length;
  const bt = DATA.backtest_at
    ? new Date(DATA.backtest_at).toLocaleDateString('zh-CN')
    : '—';
  document.getElementById('sub').textContent =
    `读数更新 ${stamp} · 各市场最后交易日 ${dates} · ${n} 个可投指数 · 回测更新于 ${bt} · 每天 08:00 自动跑`;

  if (DATA.errors && DATA.errors.length) {
    document.getElementById('errbox').style.display = 'block';
    document.getElementById('errlist').textContent = DATA.errors.map(e => e.id + ': ' + e.error).join(' · ');
  }
  renderBar();
  renderTable();
}
"""


def convert(html: str) -> str:
    # 1) 去掉内联 JSON 块（数据改走 /api/data）
    i = html.find('<script id="payload"')
    if i < 0:
        raise SystemExit("payload script not found — 请先用 src/build.py 生成 dashboard.html")
    j = html.find("</script>", i) + len("</script>")
    html = html[:i] + html[j:]

    # 2) 标题去掉时间戳
    html = re.sub(r"<title>[^<]*</title>", "<title>全球指数偏离度监控</title>", html)

    # 3) 副标题改成占位，由 JS 填
    html = re.sub(
        r'<div class="sub">[^<]*</div>',
        '<div class="sub" id="sub">正在读取快照…</div>',
        html,
    )

    # 4) 注入 icon（避免 favicon 404）与加载/错误提示
    html = html.replace("</head>", '<link rel="icon" href="data:,">\n' + BOOT_CSS, 1)
    html = html.replace('<div class="wrap">', '<div class="wrap">\n  ' + BOOT_HTML, 1)

    # 5) 替换数据入口
    old = """const DATA = JSON.parse(document.getElementById('payload').textContent);
const ROWS = DATA.rows;"""
    if old not in html:
        raise SystemExit("DATA bootstrap not found")
    html = html.replace(old, BOOT_JS, 1)

    # 5b) 本地版的「双击 refresh.bat」在云端不成立
    html = html.replace(
        "<p><b>刷新：</b>双击目录里的 <code>refresh.bat</code>，脚本抓数、重跑回测、重写本页，约 40 秒。</p>",
        "<p><b>更新：</b>每天北京时间 08:00 自动抓数、重算、写快照，打开就是最新的；回测每周一重跑一次。"
        "想立刻刷新可以访问 <code>/api/refresh?key=…</code>（key 在本地 <code>.refresh-key.txt</code>）。</p>",
    )

    # 6) 末尾改为启动
    html = html.replace("renderBar();\nrenderTable();", "boot();", 1)
    return html


def main() -> int:
    if not SRC.exists():
        raise SystemExit(f"missing {SRC}")
    html = convert(SRC.read_text(encoding="utf-8"))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(html, encoding="utf-8")

    # 顺手导出一份初始快照：部署时灌进 KV，避免第一次 cron 之前页面是空的
    raw = SRC.read_text(encoding="utf-8")
    m = re.search(r'<script id="payload" type="application/json">(.*?)</script>', raw, re.S)
    payload = json.loads(m.group(1).replace("<\\/", "</"))
    payload["backtest_at"] = payload.get("generated_at")
    payload["errors"] = []
    (ROOT / "snapshot.json").write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    size = (ROOT / "snapshot.json").stat().st_size / 1024
    print(f"wrote {OUT} ({(OUT.stat().st_size)/1024:.0f} KB)")
    print(f"wrote {ROOT/'snapshot.json'} ({size:.0f} KB, {len(payload['rows'])} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
