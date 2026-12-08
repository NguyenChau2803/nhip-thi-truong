#!/usr/bin/env python3
"""Tạo dữ liệu GIẢ LẬP để xem thử giao diện khi chưa chạy fetch.py.
Trang sẽ hiện băng 'DỮ LIỆU MẪU' khi dùng dữ liệu này."""
import json, math, random
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
random.seed(7)
uni = json.loads((ROOT / "universe.json").read_text("utf-8"))

days, d = [], date(2026, 12, 8)
while len(days) < 300:
    if d.weekday() < 5:
        days.append(d.isoformat())
    d -= timedelta(days=1)
days.reverse()


def walk(p0, vol, drift, v0):
    rows, p = [], p0
    for dd in days:
        r = random.gauss(drift, vol)
        o = p * (1 + random.gauss(0, vol / 3))
        c = p * (1 + r)
        h, l = max(o, c) * (1 + abs(random.gauss(0, vol / 2))), min(o, c) * (1 - abs(random.gauss(0, vol / 2)))
        rows.append([dd, round(o, 2), round(h, 2), round(l, 2), round(c, 2), int(v0 * math.exp(random.gauss(0, .35)))])
        p = c
    return rows


raw = {"demo": True, "fetchedAt": "2026-12-08T16:30:00+07:00", "source": "DỮ LIỆU MẪU",
       "indices": {}, "marketIndex": {}, "stocks": {}, "foreign": {}, "errors": []}
for name, p0, v0 in (("VNINDEX", 1450, 9e8), ("VN30", 1540, 3e8), ("HNX", 225, 9e7), ("UPCOM", 95, 6e7), ("HNX30", 480, 4e7)):
    raw["indices"][name] = walk(p0, .009, .0006, v0)
    last, prev = raw["indices"][name][-1][4], raw["indices"][name][-2][4]
    up = random.randint(120, 260); dn = random.randint(90, 220)
    raw["marketIndex"][name] = {"indexName": name, "valueIndexes": last, "priorValueIndexes": prev,
                                "changedValue": last - prev, "changedRatio": (last / prev - 1) * 100,
                                "fluctuationUpIssueCount": up, "fluctuationDownIssueCount": dn,
                                "fluctuationSteadinessIssueCount": random.randint(40, 90),
                                "fluctuationUpperLimitIssueCount": random.randint(2, 12),
                                "fluctuationLowerLimitIssueCount": random.randint(0, 6),
                                "grossTradeAmount": v0 * 25000 * random.uniform(.8, 1.2), "totalVolumeTraded": v0}
for s in uni["stocks"]:
    p0 = random.uniform(8, 120)
    raw["stocks"][s["symbol"]] = walk(p0, random.uniform(.012, .028), random.uniform(-.001, .0025), random.uniform(1e6, 2e7))
hist = {}
for dd in days[-25:]:
    hist[dd] = {}
    for s in uni["stocks"]:
        v = raw["stocks"][s["symbol"]][-1]
        base = v[4] * 1000 * v[5] * .12
        hist[dd][s["symbol"]] = {"b": base * random.uniform(.3, 1.4), "s": base * random.uniform(.3, 1.4)}
for sym, x in hist[days[-1]].items():
    raw["foreign"][sym] = {"time": days[-1], "buyVal": x["b"], "sellVal": x["s"]}
(ROOT / "data").mkdir(exist_ok=True)
(ROOT / "data" / "raw.json").write_text(json.dumps(raw), "utf-8")
(ROOT / "data" / "foreign_history.json").write_text(json.dumps(hist), "utf-8")
print("Đã tạo dữ liệu mẫu.")
