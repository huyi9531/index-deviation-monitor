"""生成 PWA 图标（PNG），用真 Chrome 渲染 SVG，避免引第三方依赖。

产物（写到 cf/public/icons/）：
  icon-192.png / icon-512.png   普通图标（iOS/Android 桌面、favicon）
  maskable-512.png              Android 自适应图标：满出血底色 + 图标缩到 60%，落在安全区内
  apple-touch-icon.png          180×180，iOS 要求不透明、不带圆角（系统自己切）

用法：D:/software/Python/Python312/python.exe tools/make_icons.py
"""
from __future__ import annotations

from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "cf" / "public" / "icons"

# 体温计：一管渐变的「水银」+ 一个球底 + 两道刻度。
# 深色底是为了和 App 本体（纯黑深色）一致；水银用体温色阶里的蓝→橙，是语义不是装饰。
SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="{size}" height="{size}">
  <defs>
    <!-- 用户坐标系渐变：管子与球共用一套映射，交界处才不会出现硬边 -->
    <linearGradient id="mercury" gradientUnits="userSpaceOnUse" x1="0" y1="404" x2="0" y2="190">
      <stop offset="0" stop-color="#4E8FE8"/>
      <stop offset="0.45" stop-color="#8FB6CC"/>
      <stop offset="1" stop-color="#FF8A5B"/>
    </linearGradient>
    <clipPath id="tube"><rect x="236" y="96" width="40" height="250" rx="20"/></clipPath>
  </defs>
  <rect width="512" height="512" fill="{bg}"/>
  <g transform="translate(256 256) scale({scale}) translate(-256 -247)">
    <!-- 玻璃管 -->
    <rect x="236" y="96" width="40" height="250" rx="20" fill="rgba(255,255,255,.09)"
          stroke="rgba(255,255,255,.30)" stroke-width="6"/>
    <!-- 水银：从球里一路填到液面，被管裁掉溢出部分 -->
    <rect x="241" y="190" width="30" height="210" fill="url(#mercury)" clip-path="url(#tube)"/>
    <!-- 球 -->
    <circle cx="256" cy="360" r="41" fill="rgba(255,255,255,.09)"
            stroke="rgba(255,255,255,.30)" stroke-width="6"/>
    <circle cx="256" cy="360" r="35" fill="url(#mercury)"/>
    <!-- 刻度 -->
    <g stroke="rgba(255,255,255,.40)" stroke-width="7" stroke-linecap="round">
      <path d="M292 150h30"/><path d="M292 210h30"/><path d="M292 270h30"/>
    </g>
  </g>
</svg>"""

TARGETS = [
    ("icon-512.png", 512, 1.18, "#0E1116"),
    ("icon-192.png", 192, 1.18, "#0E1116"),
    ("apple-touch-icon.png", 180, 1.18, "#0E1116"),
    ("maskable-512.png", 512, 1.0, "#0E1116"),
]


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        for name, size, scale, bg in TARGETS:
            page = browser.new_page(viewport={"width": size, "height": size}, device_scale_factor=1)
            page.set_content(
                f'<html><body style="margin:0">'
                f"{SVG.format(size=size, scale=scale, bg=bg)}</body></html>"
            )
            page.wait_for_timeout(80)
            page.screenshot(path=str(OUT / name), omit_background=False, clip={"x": 0, "y": 0, "width": size, "height": size})
            page.close()
            print(f"wrote {OUT / name}")
        browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
