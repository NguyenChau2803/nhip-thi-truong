#!/usr/bin/env python3
"""Tạo dữ liệu GIẢ LẬP (cache/raw.json) để xem thử giao diện khi chưa chạy fetch.py."""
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
S = days[-1]


def walk(p0, vol, drift, v0):
    rows, p = [], p0
    for dd in days:
        r = random.gauss(drift, vol); o = p * (1 + random.gauss(0, vol / 3)); c = p * (1 + r)
        h, l = max(o, c) * (1 + abs(random.gauss(0, vol / 2))), min(o, c) * (1 - abs(random.gauss(0, vol / 2)))
        rows.append([dd, round(o, 2), round(h, 2), round(l, 2), round(c, 2), int(v0 * math.exp(random.gauss(0, .35)))])
        p = c
    return rows


raw = {"demo": True, "fetchedAt": "2026-12-08T16:30:00+07:00", "session": S, "source": "DỮ LIỆU MẪU",
       "indices": {}, "marketIndex": {}, "intraday": {}, "stocks": {}, "foreign": {}, "vp": {}, "secdef": {},
       "deriv": {}, "events": [], "errors": []}
for name, p0, v0 in (("VNINDEX", 1650, 9e8), ("VN30", 1760, 3e8), ("HNX", 225, 9e7), ("UPCOM", 120, 6e7), ("HNX30", 410, 4e7)):
    rows = walk(p0, .008, .0002, v0)
    raw["indices"][name] = rows
    last, prev = rows[-1][4], rows[-2][4]
    raw["marketIndex"][name] = {"valueIndexes": last, "changedValue": last - prev, "grossTradeAmount": 20800.0,
                                "contauctAccTrdVal": 10700.0, "blkTrdAccTrdVal": 10100.0,
                                "fluctuationUpIssueCount": 120, "fluctuationDownIssueCount": 200,
                                "fluctuationSteadinessIssueCount": 50, "fluctuationUpperLimitIssueCount": 7,
                                "fluctuationLowerLimitIssueCount": 4, "highestValueIndexes": rows[-1][2],
                                "lowestValueIndexes": rows[-1][3], "totalVolumeTraded": v0}
    if name in ("VNINDEX", "VN30"):
        p, iv = prev, []
        for i in range(225):
            hh, mm = divmod(9 * 60 + 15 + i + (90 if i >= 135 else 0), 60)
            p = p * (1 + random.gauss(0, .0007)) + (last - prev) / 225
            iv.append([f"{S} {hh:02d}:{mm:02d}", p, p, p, p, random.randint(2000000, 9000000)])
        raw["intraday"][name] = iv
v30 = raw["indices"]["VN30"]
raw["deriv"]["VN30F1M"] = [[r[0], r[1], r[2], r[3], r[4] + random.gauss(-3, 6), 180000] for r in v30[-80:]]
for s in uni["stocks"]:
    rows = walk(random.uniform(8, 120), random.uniform(.012, .028), random.uniform(-.001, .0025), random.uniform(1e6, 2e7))
    raw["stocks"][s["symbol"]] = rows
    c = rows[-1][4]
    raw["vp"][s["symbol"]] = [[round(c * (1 + k / 100), 2), random.randint(10000, 300000), random.randint(10000, 300000), random.randint(0, 20000)]
                              for k in range(-3, 4)]
    raw["secdef"][s["symbol"]] = {"ref": c, "ceil": round(c * 1.07, 2), "floor": round(c * .93, 2)}
raw["events"] = [{"symbol": s["symbol"], "name": "Trả cổ tức bằng tiền mặt", "exDate": days[-1], "recordDate": days[-1],
                  "processDate": days[-1], "description": "Trả cổ tức bằng tiền 1.000 đồng/cổ phiếu"} for s in uni["stocks"][:6]]
hist = {}
for dd in days[-21:]:
    hist[dd] = {}
    for s in uni["stocks"]:
        v = raw["stocks"][s["symbol"]][-1]
        base = v[4] * 1000 * v[5] * .12
        hist[dd][s["symbol"]] = {"b": base * random.uniform(.3, 1.4), "s": base * random.uniform(.3, 1.4),
                                 "ab": random.uniform(4e5, 9e5), "as": random.uniform(4e5, 9e5)}
for sym, x in hist[S].items():
    raw["foreign"][sym] = {"b": x["b"], "s": x["s"], "room": 1.2e8}
(ROOT / "cache").mkdir(exist_ok=True)
(ROOT / "data").mkdir(exist_ok=True)
(ROOT / "cache" / "raw.json").write_text(json.dumps(raw), "utf-8")
(ROOT / "data" / "foreign_history.json").write_text(json.dumps(hist), "utf-8")
print("Đã tạo dữ liệu mẫu.")
