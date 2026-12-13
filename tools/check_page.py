"""验收脚本：把 docs/mobile-pwa.md 里那张表逐条跑一遍。

用法：
    python tools/check_page.py                 # 本地构建产物 dashboard.html
    python tools/check_page.py --live          # 线上（走系统代理或 HTTPS_PROXY）
    python tools/check_page.py --url <任意地址>

任何一条 FAIL 都会以非零码退出。这不是「看一眼」脚本，是门禁。
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import sys
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
LOCAL = (ROOT / "dashboard.html").as_uri()
LIVE = "https://devmon.aiconductor.top/"
PROXY = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")

# 池子大小从 universe 读，别写死——加减指数时这条门禁不该跟着改。
sys.path.insert(0, str(ROOT / "src"))
from universe import UNIVERSE  # noqa: E402

PAGE_ROWS = len(UNIVERSE)

IOS_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
          "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")

results: list[tuple[str, bool, str]] = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), str(detail)))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  — {detail}" if detail else ""))


# ---------------------------------------------------------------- 工具

def hexlum(rgb):
    r, g, b = [c / 255 for c in rgb]
    f = lambda v: v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast(a, b):
    la, lb = hexlum(a), hexlum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


# 页面内取「前景色 + 有效背景色（向上找到第一个不透明的祖先）」
JS_CONTRAST = """(sel) => {
  const parse = s => {
    const m = s.match(/[\\d.]+/g);
    if (!m) return null;
    return [+m[0], +m[1], +m[2], m.length > 3 ? +m[3] : 1];
  };
  const el = document.querySelector(sel);
  if (!el) return null;
  const fg = parse(getComputedStyle(el).color);
  let node = el, bg = null;
  while (node) {
    const c = parse(getComputedStyle(node).backgroundColor);
    if (c && c[3] > 0.95) { bg = c; break; }
    node = node.parentElement;
  }
  return { fg: fg && fg.slice(0,3), bg: bg && bg.slice(0,3), weight: getComputedStyle(el).fontWeight,
           size: parseFloat(getComputedStyle(el).fontSize) };
}"""


def run(browser, url, live):
    base = url.rstrip("/")
    mobile = {"width": 390, "height": 844}
    ctx = browser.new_context(viewport=mobile, device_scale_factor=3, is_mobile=True, has_touch=True,
                              user_agent=IOS_UA)
    page = ctx.new_page()
    page.goto(url, wait_until="networkidle", timeout=60000)
    page.wait_for_timeout(600)

    # 1. 首屏：列表首行 top ≤ 640，且至少 4 行动作
    top = page.evaluate("""() => {
      const r = document.querySelector('#cards .row');
      const rows = document.querySelectorAll('#cards .row');
      return { top: r ? Math.round(r.getBoundingClientRect().top + window.scrollY) : null,
               n: rows.length };
    }""")
    check("1 首屏可见动作且首行 ≤640", top["top"] is not None and top["top"] <= 640 and top["n"] >= 4,
          f"首行 top={top['top']}px，可见 {top['n']} 行")

    # 2. 证据表：每一格都看得见且有值（旧版在 ≤760px 把 3/4/5 列 display:none 了）
    page.evaluate("document.querySelector('#cards .row').click()")
    page.wait_for_timeout(700)
    ev = page.evaluate("""() => {
      const tds = [...document.querySelectorAll('#sheetBody .ev td')];
      const hidden = tds.filter(td => getComputedStyle(td).display === 'none').length;
      const empty = tds.filter(td => !td.textContent.trim()).length;
      return { n: tds.length, hidden, empty,
               first: tds.slice(0, 4).map(td => td.textContent.trim()) };
    }""")
    check("2 证据表 5 列都有数字", ev["n"] >= 16 and ev["hidden"] == 0 and ev["empty"] == 0,
          f"{ev['n']} 格，隐藏 {ev['hidden']}，空 {ev['empty']}，首行 {ev['first']}")
    page.keyboard.press("Escape")
    page.wait_for_timeout(250)

    # 3. 可点元素 ≥44×44
    small = page.evaluate("""() => {
      const sel = 'button, summary, [data-id], th';
      const bad = [];
      document.querySelectorAll(sel).forEach(el => {
        const r = el.getBoundingClientRect();
        if (r.width === 0 && r.height === 0) return;           // 不可见
        if (getComputedStyle(el).visibility === 'hidden') return;
        if (r.height < 43.5 || r.width < 43.5) {
          bad.push(`${el.tagName.toLowerCase()}${el.id ? '#' + el.id : ''} ${Math.round(r.width)}×${Math.round(r.height)}`);
        }
      });
      return bad;
    }""")
    check("3 所有可点元素 ≥44×44", not small, "过小的：" + "；".join(small[:6]) if small else "全部达标")

    # 4. 动作语义不能只靠颜色：持有 400，买入 600（灰度可辨）
    page.evaluate("document.querySelectorAll('.seg button')[1].click()")
    page.wait_for_timeout(200)
    w = page.evaluate("""() => {
      const buy = [...document.querySelectorAll('#cards .act-buy')].map(e => +getComputedStyle(e).fontWeight);
      const hold = [...document.querySelectorAll('#cards .act-hold')].map(e => +getComputedStyle(e).fontWeight);
      return { buy: buy[0] ?? null, hold: hold[0] ?? null };
    }""")
    check("4 灰度下动作可辨（买/卖 600、持有 400）",
          w["buy"] is not None and w["hold"] is not None and w["buy"] >= 600 and w["hold"] <= 400,
          f"buy={w['buy']} hold={w['hold']}")

    # 5. 字号跟随系统：根字号 20px 时行高与字都要长，且不横向溢出
    scaled = page.evaluate("""() => {
      document.documentElement.style.fontSize = '20px';
      const r = document.querySelector('#cards .row');
      const nm = document.querySelector('#cards .row .nm');
      const out = { rowH: Math.round(r.getBoundingClientRect().height),
                    nmSize: parseFloat(getComputedStyle(nm).fontSize),
                    overflow: document.documentElement.scrollWidth - window.innerWidth };
      document.documentElement.style.fontSize = '';
      return out;
    }""")
    check("5 根字号 20px 时字号/行高跟随且不溢出",
          scaled["nmSize"] > 19 and scaled["rowH"] > 78 and scaled["overflow"] <= 0,
          f"行高 {scaled['rowH']}px，字号 {scaled['nmSize']}px，横向溢出 {scaled['overflow']}")

    # 6. 深色对比度（正文 / 次文 / 体温数字）
    pairs = {"正文": "#cards .row .nm", "动作-持有": "#cards .act-hold", "体温数字": "#cards .temp"}
    worst = []
    for label, sel in pairs.items():
        c = page.evaluate(JS_CONTRAST, sel)
        if not c:
            continue
        ratio = contrast(c["fg"], c["bg"])
        worst.append((label, round(ratio, 2)))
    ok6 = all(r >= 4.5 for _, r in worst)
    check("6 深色对比度 ≥4.5:1", ok6, "；".join(f"{k} {v}" for k, v in worst))

    # 6b. 深色声明：缺 color-scheme，安卓状态栏会按浅色画（白底深字）
    scheme = page.evaluate("""() => ({
      css: getComputedStyle(document.documentElement).colorScheme,
      meta: (document.querySelector('meta[name=color-scheme]') || {}).content || null,
      theme: (document.querySelector('meta[name=theme-color]') || {}).content || null,
    })""")
    check("6b 声明了深色 color-scheme（状态栏/手势条跟随）",
          scheme["css"] == "dark" and scheme["meta"] == "dark" and scheme["theme"] == "#000000",
          f"css={scheme['css']} meta={scheme['meta']} theme-color={scheme['theme']}")

    # 7. 桌面回归：1440 宽仍是七列表格
    page.set_viewport_size({"width": 1440, "height": 900})
    page.wait_for_timeout(400)
    desk = page.evaluate("""() => {
      const tbl = document.querySelector('#tbl');
      const ths = [...document.querySelectorAll('#tbl thead th')].filter(th => th.getBoundingClientRect().width > 0);
      const rows = document.querySelectorAll('#tbl tbody tr.rowd').length;
      return { tblVisible: tbl ? getComputedStyle(document.querySelector('.dtable')).display : 'none',
               cols: ths.length, rows, cards: getComputedStyle(document.querySelector('.cards')).display };
    }""")
    check("7 桌面是七列表格、手机卡片隐藏", desk["cols"] == 7 and desk["rows"] == PAGE_ROWS and desk["cards"] == "none",
          f"{desk['cols']} 列 / {desk['rows']} 行（期望 {PAGE_ROWS}），卡片 display={desk['cards']}")

    # 11. 桌面的行要能键盘到达：指针 1px 的输入里总有不用鼠标的人（终端里 review、手伤、读屏）
    focusable = page.evaluate("""() => {
      const tr = document.querySelector('#tbody tr.rowd');
      return { tabIndex: tr ? tr.tabIndex : null };
    }""")
    opened = False
    if focusable["tabIndex"] is not None and focusable["tabIndex"] >= 0:
        page.evaluate("document.querySelector('#tbody tr.rowd').focus()")
        page.keyboard.press("Enter")
        page.wait_for_timeout(600)
        opened = page.evaluate("!!document.querySelector('#sheet') && !document.querySelector('#sheet').hidden")
        page.keyboard.press("Escape")
        page.wait_for_timeout(250)
    check("11 桌面行可键盘打开详情", focusable["tabIndex"] == 0 and opened,
          f"tabIndex={focusable['tabIndex']}，回车后弹出={opened}")

    # 12. 1440 首屏要装下全部「要动手」的行——这页唯一的目的，滚一下才看到就是失败
    view = page.evaluate("""() => {
      const H = window.innerHeight;
      const rows = [...document.querySelectorAll('#tbody tr.rowd')];
      const act = rows.filter(r => r.querySelector('.act-buy, .act-sell'));
      const inView = act.filter(r => { const b = r.getBoundingClientRect(); return b.top >= 0 && b.bottom <= H; });
      return { total: act.length, inView: inView.length };
    }""")
    check("12 1440 首屏含全部要动手的行", view["total"] > 0 and view["inView"] == view["total"],
          f"{view['inView']}/{view['total']} 行在首屏内")

    # 13. 字号档数：脱离尺子的第一个信号，是同屏一堆差 0.5px 的字号
    fonts = page.evaluate("""() => {
      const s = new Set();
      document.querySelectorAll('body *').forEach(el => {
        if (!el.textContent.trim() || !el.offsetParent) return;
        s.add(getComputedStyle(el).fontSize);
      });
      return [...s].sort((a, b) => parseFloat(a) - parseFloat(b));
    }""")
    check("13 同屏字号档数 ≤7", len(fonts) <= 7, f"{len(fonts)} 档：{', '.join(fonts)}")

    # 14. 1440 打开详情时列表仍在，且面板不压在表格上——桌面读一只、比一只的前提
    page.evaluate("document.querySelector('#tbody tr.rowd').click()")
    page.wait_for_timeout(700)
    geo = page.evaluate("""() => {
      const t = document.querySelector('#tbl').getBoundingClientRect();
      const p = document.querySelector('#sheet .panel').getBoundingClientRect();
      return { tblRight: Math.round(t.right), tblW: Math.round(t.width),
               panelLeft: Math.round(p.left), panelW: Math.round(p.width), panelH: Math.round(p.height) };
    }""")
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    check("14 桌面详情与列表并排、互不遮挡",
          geo["panelW"] >= 320 and geo["panelH"] >= 600 and geo["panelLeft"] >= geo["tblRight"] and geo["tblW"] >= 700,
          f"表格宽 {geo['tblW']} 右缘 {geo['tblRight']}，面板 {geo['panelW']}×{geo['panelH']} 左缘 {geo['panelLeft']}")

    ctx.close()

    if live:
        # 8. PWA 资产
        def get(path):
            req = urllib.request.Request(base + path, headers={"User-Agent": IOS_UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()

        try:
            st, hdr, body = get("/manifest.webmanifest")
            mani = json.loads(body)
            icons = [i["src"] for i in mani.get("icons", [])]
            icon_ok = all(get(p)[0] == 200 for p in icons)
            check("8a manifest 可解析且图标可下载",
                  st == 200 and mani.get("name") and mani.get("start_url") and mani.get("display") == "standalone" and icon_ok,
                  f"{st}，{len(icons)} 个图标，display={mani.get('display')}，content-type={hdr.get('content-type')}")
        except Exception as e:  # noqa: BLE001
            check("8a manifest 可解析且图标可下载", False, repr(e))
        try:
            st, hdr, body = get("/sw.js")
            check("8b sw.js 可下载", st == 200 and b"addEventListener" in body, f"{st}, {len(body)}B")
        except Exception as e:  # noqa: BLE001
            check("8b sw.js 可下载", False, repr(e))

        # 9. 数据体量
        for path, limit in (("/api/digest", 5), ("/api/instrument?id=HSTECH", 3)):
            req = urllib.request.Request(base + path,
                                         headers={"Accept-Encoding": "gzip", "User-Agent": IOS_UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read()
                enc = r.headers.get("content-encoding", "")
                size = len(raw)
                gz = size if "gzip" in enc else len(gzip.compress(raw, 9))
            check(f"9 {path} gzip ≤{limit}KB", gz <= limit * 1024, f"{gz/1024:.1f}KB (编码 {enc or 'identity'})")

        # 10. 离线：装好 SW 后断网重开，仍显示上次快照
        ctx2 = browser.new_context(viewport=mobile, device_scale_factor=3, is_mobile=True, has_touch=True,
                                   user_agent=IOS_UA)
        p2 = ctx2.new_page()
        p2.goto(base + "/", wait_until="networkidle", timeout=60000)
        p2.wait_for_timeout(1200)
        p2.reload(wait_until="networkidle")
        p2.wait_for_timeout(800)
        controlled = p2.evaluate("!!navigator.serviceWorker.controller")
        ctx2.set_offline(True)
        p2.reload(wait_until="domcontentloaded")
        p2.wait_for_timeout(1200)
        off = p2.evaluate("""() => {
          const rows = document.querySelectorAll('#cards .row').length;
          const banner = document.querySelector('#offline');
          return { rows, banner: banner && !banner.hidden ? banner.textContent.trim() : null,
                   boot: document.querySelector('#boot') ? document.querySelector('#boot').textContent.slice(0, 40) : null };
        }""")
        ctx2.close()
        check("10 断网仍显示上次快照", controlled and off["rows"] >= 1 and off["banner"],
              f"受 SW 控制={controlled}，行数={off['rows']}，提示={off['banner']!r}")
    else:
        # 本地：检查图标文件与 manifest 是否随构建存在
        pub = ROOT / "cf" / "public"
        ok = (pub / "manifest.webmanifest").exists() and (pub / "sw.js").exists() and \
             all((pub / "icons" / n).exists() for n in ("icon-192.png", "icon-512.png", "maskable-512.png", "apple-touch-icon.png"))
        check("8 PWA 资产齐全（本地文件）", ok, "cf/public 下 manifest/sw/4 个图标")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--url")
    args = ap.parse_args()
    url = args.url or (LIVE if args.live else LOCAL)
    live = url.startswith("http")
    print(f"检查目标：{url}\n")

    launch = {"channel": "chrome", "headless": True}
    if live and PROXY and "127.0.0.1" not in url and "localhost" not in url:
        launch["proxy"] = {"server": PROXY}
    with sync_playwright() as p:
        browser = p.chromium.launch(**launch)
        run(browser, url, live)
        browser.close()

    bad = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(bad)}/{len(results)} 通过")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
