"""把本地看板转成可部署版本。

模板（src/template.html）留了四个标记，本地构建（src/build.py）填本地值，
这个脚本用同一份模板 + dashboard.html 里的 payload 重新渲染一份云端的：

  <!--SUB-->           副标题占位 → 「正在读取快照…」（页面 boot 后填真实时间）
  <!--PAYLOAD-->       内联 JSON → 留空（云端改走 /api/digest）
  /*PAYLOAD_BOOT*/     内联数据引导 → 留空（boot() 自己 fetch）
  <!--REFRESH_NOTE-->  本地「双击 refresh.bat」→ 云端「每天 08:00 自动」

标记缺失直接报错，避免模板改了而线上还是旧页面。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent
TEMPLATE = PROJECT / "src" / "template.html"
SRC = PROJECT / "dashboard.html"
OUT = ROOT / "public" / "index.html"

SUB_CLOUD = "正在读取快照…"
REFRESH_CLOUD = (
    "<b>更新：</b>每天北京时间 08:00 自动抓数、重算、写快照，打开就是最新的；回测每周一重跑一次。"
    "想立刻刷新可以访问 <code>/api/refresh?key=…</code>（key 在本地 <code>.refresh-key.txt</code>）。"
)

MARKERS = ("<!--SUB-->", "<!--PAYLOAD-->", "/*PAYLOAD_BOOT*/", "<!--REFRESH_NOTE-->")


def convert(tpl: str) -> str:
    missing = [m for m in MARKERS if m not in tpl]
    if missing:
        raise SystemExit(f"模板缺标记：{missing} —— 模板被改坏或不是 v2 版本")
    return (
        tpl.replace("<!--SUB-->", SUB_CLOUD)
        .replace("<!--PAYLOAD-->", "")
        .replace("/*PAYLOAD_BOOT*/", "")
        .replace("<!--REFRESH_NOTE-->", REFRESH_CLOUD)
    )


def main() -> int:
    if not SRC.exists() or not TEMPLATE.exists():
        raise SystemExit("missing dashboard.html 或 src/template.html —— 先跑 src/build.py")
    raw = SRC.read_text(encoding="utf-8")
    m = re.search(r'<script id="payload" type="application/json">(.*?)</script>', raw, re.S)
    if not m:
        raise SystemExit("dashboard.html 里找不到 payload —— 它不是 v2 构建产物")
    payload = json.loads(m.group(1).replace("<\\/", "</"))

    html = convert(TEMPLATE.read_text(encoding="utf-8"))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(html, encoding="utf-8")

    # 导出 digest（去掉 details）作为参照快照；首个 KV 由 /api/refresh 灌
    digest = {k: v for k, v in payload.items() if k != "details"}
    (ROOT / "snapshot.json").write_text(
        json.dumps(digest, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    print(f"wrote {OUT} ({OUT.stat().st_size/1024:.0f} KB)")
    print(f"wrote {ROOT/'snapshot.json'} ({(ROOT/'snapshot.json').stat().st_size/1024:.0f} KB, {len(digest['rows'])} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
