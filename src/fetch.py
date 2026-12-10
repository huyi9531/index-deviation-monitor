"""抓取指数日线，落 data/raw/{id}.csv（date,close 升序）。

两个源：
- sina  : AKShare 新浪接口，A 股与港股指数，原始点位，历史长
- yahoo : Yahoo Finance chart API，境外指数，原始点位，不含分红

失败不静默：每个标的都会打印 OK / FAIL，退出码非 0 表示有标的没拿到。
缓存策略：本地 CSV 已覆盖到最近一个交易日就不重抓（--force 强制重抓）。
"""
from __future__ import annotations

import argparse
import csv
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from universe import UNIVERSE, IndexDef  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PROXY = {"http": "http://127.0.0.1:7897", "https": "http://127.0.0.1:7897"}
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/158.0 Safari/537.36"}


def _cache_path(idx: IndexDef) -> Path:
    return RAW / f"{idx.id}.csv"


def _read_cache(idx: IndexDef) -> list[tuple[str, float]]:
    p = _cache_path(idx)
    if not p.exists():
        return []
    rows: list[tuple[str, float]] = []
    with p.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            try:
                rows.append((r["date"], float(r["close"])))
            except (TypeError, ValueError):
                continue
    return rows


def _write_cache(idx: IndexDef, rows: list[tuple[str, float]]) -> None:
    p = _cache_path(idx)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "close"])
        for d, c in rows:
            w.writerow([d, f"{c:.6f}"])
    tmp.replace(p)


def _recent_enough(rows: list[tuple[str, float]], max_lag_days: int = 4) -> bool:
    """已有数据最后一天距今不超过 max_lag_days（跨周末）。"""
    if not rows:
        return False
    try:
        last = datetime.strptime(rows[-1][0], "%Y-%m-%d").date()
    except ValueError:
        return False
    return (date.today() - last) <= timedelta(days=max_lag_days)


def fetch_yahoo(idx: IndexDef, years: int = 16) -> list[tuple[str, float]]:
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/"
        f"{requests.utils.quote(idx.code)}?range={years}y&interval=1d&events=div%2Csplits"
    )
    last_err: Exception | None = None
    # 先走本机代理，再退回直连：Yahoo 在部分网络下直连会断，但不该假设代理一定开着
    routes = [PROXY, None]
    for attempt in range(4):
        try:
            r = requests.get(url, headers=UA, timeout=30, proxies=routes[min(attempt, 1)])
            r.raise_for_status()
            res = r.json()["chart"]["result"]
            if not res:
                raise ValueError("empty chart result")
            data = res[0]
            ts = data.get("timestamp") or []
            closes = data["indicators"]["quote"][0].get("close") or []
            rows: list[tuple[str, float]] = []
            for t, c in zip(ts, closes):
                if c is None:
                    continue
                d = datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y-%m-%d")
                rows.append((d, float(c)))
            # 同一 UTC 日期可能重复（极少见），保留最后一个
            dedup: dict[str, float] = {}
            for d, c in rows:
                dedup[d] = c
            return sorted(dedup.items())
        except Exception as e:  # noqa: BLE001 - 网络层什么都可能抛
            last_err = e
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"yahoo fetch failed: {type(last_err).__name__}: {last_err}")


def fetch_sina(idx: IndexDef) -> list[tuple[str, float]]:
    import akshare as ak

    if idx.code.startswith(("sh", "sz")):
        df = ak.index_zh_daily_sina(symbol=idx.code)
    else:
        df = ak.index_hk_daily_sina(symbol=idx.code)
    rows: list[tuple[str, float]] = []
    for d, c in zip(df["date"], df["close"]):
        ds = d if isinstance(d, str) else str(d)[:10]
        try:
            rows.append((ds, float(c)))
        except (TypeError, ValueError):
            continue
    return sorted(rows)


def fetch_one(idx: IndexDef) -> list[tuple[str, float]]:
    return fetch_yahoo(idx) if idx.source == "yahoo" else fetch_sina(idx)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="忽略缓存强制重抓")
    ap.add_argument("--only", default="", help="只抓指定 id，逗号分隔")
    args = ap.parse_args()

    targets = UNIVERSE
    if args.only:
        want = {s.strip() for s in args.only.split(",") if s.strip()}
        targets = [d for d in UNIVERSE if d.id in want]
        missing = want - {d.id for d in targets}
        if missing:
            print(f"unknown id: {sorted(missing)}", file=sys.stderr)
            return 2

    RAW.mkdir(parents=True, exist_ok=True)
    failures: list[str] = []
    for idx in targets:
        cached = _read_cache(idx)
        if not args.force and _recent_enough(cached):
            print(f"SKIP {idx.id:10s} {idx.name:12s} cache -> {cached[-1][0]} ({len(cached)} rows)")
            continue
        try:
            rows = fetch_one(idx)
            if len(rows) < 250:
                raise ValueError(f"only {len(rows)} rows")
            _write_cache(idx, rows)
            print(f"OK   {idx.id:10s} {idx.name:12s} {rows[0][0]} -> {rows[-1][0]}  {len(rows):5d} rows  last={rows[-1][1]:.2f}")
        except Exception as e:  # noqa: BLE001
            failures.append(idx.id)
            prev = f" prev_last={cached[-1][0]}" if cached else ""
            print(f"FAIL {idx.id:10s} {idx.name:12s} {type(e).__name__}: {str(e)[:110]}{prev}", file=sys.stderr)
        time.sleep(0.6)

    if failures:
        print(f"\n{len(failures)} failed: {failures}", file=sys.stderr)
        return 1
    print(f"\nall {len(targets)} ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
