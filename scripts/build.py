#!/usr/bin/env python3
"""Biến data/raw.json + data/foreign_history.json thành data/dashboard.json cho trang web.
Tính chỉ báo kỹ thuật, độ rộng, nhóm ngành, khối ngoại, chấm điểm và viết nhận định tự động."""
import json, statistics as st
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
VN = timezone(timedelta(hours=7))

raw = json.loads((DATA / "raw.json").read_text("utf-8"))
uni = json.loads((ROOT / "universe.json").read_text("utf-8"))
hist_p = DATA / "foreign_history.json"
fhist = json.loads(hist_p.read_text("utf-8")) if hist_p.exists() else {}
meta = {s["symbol"]: s for s in uni["stocks"]}


# ---------- tiện ích ----------
def sma(a, n):
    return sum(a[-n:]) / n if len(a) >= n else None


def rsi(c, n=14):
    if len(c) <= n:
        return None
    g = l = 0.0
    for i in range(1, n + 1):
        d = c[i] - c[i - 1]
        g += max(d, 0); l += max(-d, 0)
    g /= n; l /= n
    for i in range(n + 1, len(c)):
        d = c[i] - c[i - 1]
        g = (g * (n - 1) + max(d, 0)) / n
        l = (l * (n - 1) + max(-d, 0)) / n
    return 100.0 if l == 0 else 100 - 100 / (1 + g / l)


def ret(c, n):
    return (c[-1] / c[-1 - n] - 1) * 100 if len(c) > n and c[-1 - n] else None


def calib(amount, reference, target):
    """API có thể trả tiền theo đồng, nghìn đồng hoặc triệu đồng. Chọn hệ số sao cho
    amount*hệ số/reference gần với tỷ lệ hợp lý nhất (target)."""
    if not amount or not reference:
        return 1
    import math
    return min((1, 1e3, 1e6), key=lambda k: abs(math.log(amount * k / reference / target)))


FX_K = 1     # hệ số quy đổi tiền khối ngoại về đồng (tự hiệu chỉnh bên dưới)


def ty(x, k=None):
    """Đổi số tiền (đã nhân hệ số về đồng) sang tỷ đồng."""
    return None if x is None else x * (FX_K if k is None else k) / 1e9


def rnd(x, k=2):
    return None if x is None else round(x, k)


def clip(x, a, b):
    return max(a, min(b, x))


# ---------- chỉ số ----------
def _breadth(mi):
    g = lambda k: int(mi.get(k) or 0)
    ce, fl = g("fluctuationUpperLimitIssueCount"), g("fluctuationLowerLimitIssueCount")
    # DNSE đếm mã trần/sàn riêng với mã tăng/giảm -> cộng gộp để "tăng" bao gồm cả trần
    return {"up": g("fluctuationUpIssueCount") + ce, "down": g("fluctuationDownIssueCount") + fl,
            "flat": g("fluctuationSteadinessIssueCount"), "ceil": ce, "floor": fl}


vni = raw["indices"]["VNINDEX"]
session = vni[-1][0]
indices = {}
for name, rows in raw["indices"].items():
    if len(rows) < 2:
        continue
    c = [r[4] for r in rows]
    mi = raw.get("marketIndex", {}).get(name, {})
    last, prev = c[-1], c[-2]
    if mi.get("valueIndexes") and str(rows[-1][0]) == session:
        last = float(mi["valueIndexes"])
        if mi.get("priorValueIndexes"):
            prev = float(mi["priorValueIndexes"])
        elif mi.get("changedValue") is not None:
            prev = last - float(mi["changedValue"])
    vol = [r[5] for r in rows]
    indices[name] = {
        "close": rnd(last), "chg": rnd(last - prev), "pct": rnd((last / prev - 1) * 100),
        "ma20": rnd(sma(c, 20)), "ma50": rnd(sma(c, 50)), "ma200": rnd(sma(c, 200)), "rsi": rnd(rsi(c), 1),
        "r1w": rnd(ret(c, 5)), "r1m": rnd(ret(c, 21)), "r3m": rnd(ret(c, 63)), "r1y": rnd(ret(c, 250)),
        "hi52": rnd(max(r[2] for r in rows[-250:])), "lo52": rnd(min(r[3] for r in rows[-250:])),
        "volRatio": rnd(vol[-1] / (sum(vol[-21:-1]) / 20), 2) if len(vol) > 21 and sum(vol[-21:-1]) else None,
        "valueRaw": mi.get("grossTradeAmount"),
        "breadth": _breadth(mi) if mi else None,
        "series": [[r[0], rnd(r[1]), rnd(r[4]), rnd(r[3]), rnd(r[2]), int(r[5])] for r in rows[-260:]],
        "date": rows[-1][0],
    }

# ---------- cổ phiếu ----------
dates_f = sorted(fhist)[-20:]
_univ_val = sum(r[-1][4] * (1000 if r[-1][4] < 1000 else 1) * r[-1][5] for r in raw["stocks"].values() if r and r[-1][0] == session)
_fx_tot = sum((f.get("buyVal") or 0) + (f.get("sellVal") or 0) for f in raw.get("foreign", {}).values())
FX_K = 1  # DNSE trả tiền khối ngoại theo đồng
for _n, _x in indices.items():
    _v = _x.pop("valueRaw", None)
    # DNSE trả grossTradeAmount của chỉ số theo đơn vị tỷ đồng (VD 20803,68); dữ liệu mẫu theo đồng
    _x["value"] = rnd(_v if _v and _v < 1e7 else (_v / 1e9 if _v else None), 0)

stocks = []
for sym, rows in raw["stocks"].items():
    if len(rows) < 30 or rows[-1][0] != session:
        continue
    scale = 1000 if st.median(r[4] for r in rows[-20:]) < 1000 else 1
    c = [r[4] * scale for r in rows]
    v = [r[5] for r in rows]
    val = [r[4] * scale * r[5] / 1e9 for r in rows]  # tỷ đồng (xấp xỉ theo giá đóng cửa)
    hi3, lo3 = max(r[2] for r in rows[-63:]) * scale, min(r[3] for r in rows[-63:]) * scale
    f = raw.get("foreign", {}).get(sym)
    fnet = ty((f["buyVal"] - f["sellVal"])) if f else None
    f20 = [ty(fhist[d][sym]["b"] - fhist[d][sym]["s"]) for d in dates_f if sym in fhist[d]]
    m = meta.get(sym, {})
    stocks.append({
        "s": sym, "n": m.get("name", ""), "sec": m.get("sector", "Khác"), "ex": m.get("exchange", ""),
        "p": rnd(c[-1], 0), "chg": rnd(c[-1] - c[-2], 0), "pct": rnd(ret(c, 1)),
        "r1w": rnd(ret(c, 5)), "r1m": rnd(ret(c, 21)), "r3m": rnd(ret(c, 63)),
        "ma20": rnd(sma(c, 20), 0), "ma50": rnd(sma(c, 50), 0), "rsi": rnd(rsi(c), 1),
        "pos": rnd((c[-1] - lo3) / (hi3 - lo3) * 100 if hi3 > lo3 else 50, 0), "hi3": rnd(hi3, 0), "lo3": rnd(lo3, 0),
        "vol": int(v[-1]), "val": rnd(val[-1], 1), "adv20": rnd(sum(val[-21:-1]) / 20, 1),
        "volr": rnd(v[-1] / (sum(v[-21:-1]) / 20), 2) if sum(v[-21:-1]) else None,
        "fnet": rnd(fnet, 1), "f20": rnd(sum(f20), 1) if f20 else None,
        "fdays": sum(1 for x in f20 if x > 0), "fn": len(f20),
        "spark": [rnd(x, 0) for x in c[-60:]],
    })

# ---------- chấm điểm: định giá 25 + cơ bản 25 + kỹ thuật 25 + dòng tiền 25 ----------
for s in stocks:
    p, m20, m50, r = s["p"], s["ma20"], s["ma50"], s["rsi"]
    t = 0
    if m20 and m50:
        t += 8 if p > m20 else 0
        t += 8 if m20 > m50 else 0
        t += 6 if p > m50 else 0
        gap = (p / m20 - 1) * 100
        t += 10 if -2 <= gap <= 4 else 6 if 4 < gap <= 8 else 3 if -5 <= gap < -2 else 0   # gần MA20 = điểm vào đẹp
    if r is not None:
        t += 14 if 45 <= r <= 65 else 9 if 40 <= r < 45 or 65 < r <= 70 else 3 if 35 <= r < 40 else 0
    if s["r1m"] is not None:
        t += clip(s["r1m"] / 2 + 4, 0, 8)
    t += 6 if s["pos"] is not None and 40 <= s["pos"] <= 85 else 2
    fl = 0
    if s["volr"]:
        fl += clip((s["volr"] - .7) * 12, 0, 12)
    if s["adv20"]:
        fl += clip(s["adv20"] / 25, 0, 8)                                      # thanh khoản
    if s["f20"] is not None and s["adv20"]:
        fl += clip(s["f20"] / (s["adv20"] * 20) * 400 + 6, 0, 12)              # khối ngoại 20 phiên
        fl += clip((s["fdays"] / max(s["fn"], 1)) * 8, 0, 8)
    elif s["fnet"] is not None and s["adv20"]:
        fl += clip(s["fnet"] / s["adv20"] * 60 + 10, 0, 20)
    s["tScore"], s["fScore"] = round(t * 25 / 60), round(fl * 25 / 40)

# ---------- cơ bản & định giá (từ data/fundamentals.json, cập nhật mỗi quý) ----------
fund_p = DATA / "fundamentals.json"
FUND = json.loads(fund_p.read_text("utf-8")) if fund_p.exists() else {"stocks": {}}
FIN_SECTORS = {"Ngân hàng", "Dịch vụ tài chính", "Bảo hiểm"}
for s in stocks:
    f = FUND["stocks"].get(s["s"])
    s["pe"] = s["pb"] = s["roe"] = s["g"] = s["de"] = None
    if f:
        if f.get("eps") and f["eps"] > 0:
            s["pe"] = rnd(s["p"] / f["eps"], 1)
        if f.get("bv") and f["bv"] > 0:
            s["pb"] = rnd(s["p"] / f["bv"], 2)
        s["roe"] = rnd(f["roe"] * 100, 1) if f.get("roe") is not None else None
        s["g"] = rnd(f["g"] * 100, 1) if f.get("g") is not None else None
        s["de"] = f.get("de")
        s["eps"] = f.get("eps")
# P/E trung vị theo ngành (chỉ mã có lãi, P/E < 60)
_pe_sec = {}
for s in stocks:
    if s["pe"] and s["pe"] < 60:
        _pe_sec.setdefault(s["sec"], []).append(s["pe"])
_pe_all = st.median([x for v in _pe_sec.values() for x in v]) if _pe_sec else None
for s in stocks:
    arr = _pe_sec.get(s["sec"], [])
    s["peSec"] = rnd(st.median(arr), 1) if len(arr) >= 3 else (rnd(_pe_all, 1) if _pe_all else None)
    v = q = 0
    if s["pe"] and s["peSec"]:
        r = s["pe"] / s["peSec"]
        v += clip((1.4 - r) / 0.8 * 15, 0, 15)                 # rẻ hơn trung vị ngành
        v += clip((25 - s["pe"]) / 17 * 10, 0, 10)             # P/E tuyệt đối thấp
    if s["roe"] is not None:
        q += clip((s["roe"] - 5) / 20 * 12, 0, 12)             # ROE 5% -> 25%
    if s["g"] is not None:
        q += clip((s["g"] + 20) / 50 * 9, 0, 9)                # LN 4 quý: -20% -> +30%
    if s["de"] is not None:
        q += 2 if s["sec"] in FIN_SECTORS else clip((3 - s["de"]) / 2 * 4, 0, 4)
    s["vScore"], s["qScore"] = round(v), round(q)
    s["score"] = s["vScore"] + s["qScore"] + s["tScore"] + s["fScore"]

eligible = [s for s in stocks if (s["adv20"] or 0) >= 10 and s["rsi"] and s["rsi"] < 72 and s["ma20"]
            and s["p"] >= s["ma50"] * .97 and s["pe"] and s["pe"] < 40 and (s["roe"] or 0) > 5]
picks = sorted(eligible, key=lambda s: -s["score"])[:10]
for s in picks:
    lo = min(s["ma20"], s["p"]) * .985
    hi = max(s["p"] * 1.005, s["ma20"])
    fair = s["eps"] * s["peSec"] if s.get("eps") and s["peSec"] else s["hi3"]
    target = clip((max(s["hi3"], s["p"] * 1.08) + max(fair, s["p"])) / 2, s["p"] * 1.08, s["p"] * 1.25)
    s["zone"] = [round(lo, -1), round(hi, -1)]
    s["target"], s["stop"] = round(target, -1), round(lo * .93, -1)
    s["fair"] = round(fair, -1) if fair else None
    why = []
    if s["pe"] and s["peSec"] and s["pe"] < s["peSec"]:
        why.append(f"P/E {s['pe']:.1f} thấp hơn trung vị ngành {s['peSec']:.1f}".replace(".", ","))
    if s["roe"] and s["roe"] >= 15:
        why.append(f"ROE {s['roe']:.0f}% – sinh lời tốt")
    if s["g"] is not None and s["g"] > 5:
        why.append(f"lợi nhuận 4 quý gần nhất tăng {s['g']:.0f}% so với hai quý trước")
    if s["p"] > s["ma20"] > s["ma50"]:
        why.append("xu hướng tăng: giá trên MA20 và MA20 trên MA50")
    elif s["p"] > s["ma50"]:
        why.append("giá giữ trên MA50")
    if abs(s["p"] / s["ma20"] - 1) < .03:
        why.append("đang gần MA20, rủi ro mua đuổi thấp")
    if 45 <= s["rsi"] <= 65:
        why.append(f"RSI {s['rsi']:.0f} – còn dư địa, chưa quá mua")
    if s["volr"] and s["volr"] > 1.2:
        why.append(f"khối lượng gấp {s['volr']:.1f} lần trung bình 20 phiên".replace(".", ","))
    if s["f20"] and s["f20"] > 0:
        why.append(f"khối ngoại mua ròng {s['f20']:,.0f} tỷ trong {s['fn']} phiên".replace(",", "."))
    s["why"] = why

# ---------- ngành ----------
secs = {}
for s in stocks:
    secs.setdefault(s["sec"], []).append(s)
sectors = []
for name, arr in secs.items():
    tv = sum(x["val"] or 0 for x in arr)
    w = sum((x["pct"] or 0) * (x["val"] or 0) for x in arr) / tv if tv else 0
    sectors.append({"name": name, "n": len(arr), "pct": rnd(w), "avg": rnd(st.mean(x["pct"] or 0 for x in arr)),
                    "val": rnd(tv, 0), "up": sum(1 for x in arr if (x["pct"] or 0) > 0),
                    "down": sum(1 for x in arr if (x["pct"] or 0) < 0),
                    "fnet": rnd(sum(x["fnet"] or 0 for x in arr), 1)})
sectors.sort(key=lambda x: -x["pct"])

# ---------- khối ngoại ----------
fx = [s for s in stocks if s["fnet"] is not None]
fdaily = []
for d in sorted(fhist)[-30:]:
    fdaily.append([d, rnd(sum(ty(x["b"] - x["s"]) for x in fhist[d].values()), 1)])
foreign = {
    "net": rnd(sum(s["fnet"] for s in fx), 1), "buy": rnd(sum(ty(raw["foreign"][s["s"]]["buyVal"]) for s in fx), 1),
    "sell": rnd(sum(ty(raw["foreign"][s["s"]]["sellVal"]) for s in fx), 1), "n": len(fx),
    "topBuy": [{"s": s["s"], "v": s["fnet"]} for s in sorted(fx, key=lambda s: -s["fnet"])[:10] if s["fnet"] > 0],
    "topSell": [{"s": s["s"], "v": s["fnet"]} for s in sorted(fx, key=lambda s: s["fnet"])[:10] if s["fnet"] < 0],
    "daily": fdaily,
}

# ---------- nhận định tự động ----------
V = indices["VNINDEX"]
up_n = sum(1 for s in stocks if (s["pct"] or 0) > 0); dn_n = sum(1 for s in stocks if (s["pct"] or 0) < 0)


def sgn(x, a="tăng", b="giảm"):
    return a if x >= 0 else b


def f2(x, k=2):
    return f"{abs(x):,.{k}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def pc(x, k=2):
    return ("+" if x >= 0 else "-") + f2(x, k) + "%"


text = []
p1 = (f"VN-Index {sgn(V['chg'])} {f2(V['chg'])} điểm ({pc(V['pct'])}) lên {f2(V['close'])} điểm."
      if V['chg'] >= 0 else f"VN-Index {sgn(V['chg'])} {f2(V['chg'])} điểm ({pc(V['pct'])}) xuống {f2(V['close'])} điểm.")
if V.get("volRatio"):
    p1 += (f" Khối lượng khớp bằng {f2(V['volRatio'] * 100, 0)}% trung bình 20 phiên"
           + (", thanh khoản cải thiện." if V["volRatio"] > 1.1 else ", thanh khoản suy yếu." if V["volRatio"] < .9 else ", ở mức bình thường."))
b = V.get("breadth") or {}
if b.get("up") is not None:
    p1 += f" Trên HOSE có {b['up']} mã tăng, {b['down']} mã giảm và {b['flat']} mã đứng giá."
text.append({"h": "Diễn biến phiên", "p": p1})

trend = []
if V["ma20"] and V["ma50"]:
    pos = "trên" if V["close"] > V["ma20"] else "dưới"
    pos2 = "trên" if V["close"] > V["ma50"] else "dưới"
    trend.append(f"Chỉ số đang nằm {pos} MA20 ({f2(V['ma20'])}) và {pos2} MA50 ({f2(V['ma50'])}).")
    if V["ma20"] > V["ma50"] and V["close"] > V["ma20"]:
        trend.append("Cấu trúc xu hướng ngắn hạn tích cực.")
    elif V["close"] < V["ma20"] < V["ma50"]:
        trend.append("Xu hướng ngắn hạn đang yếu, nên ưu tiên quản trị rủi ro.")
    else:
        trend.append("Thị trường đang trong giai đoạn giằng co, chưa có xu hướng rõ ràng.")
if V["rsi"]:
    trend.append(f"RSI(14) ở mức {V['rsi']:.0f}" + (" – vùng quá mua." if V["rsi"] > 70 else " – vùng quá bán." if V["rsi"] < 30 else "."))
if V.get("r1m") is not None:
    trend.append(f"So với một tháng trước, VN-Index {sgn(V['r1m'])} {f2(V['r1m'],1)}%.")
text.append({"h": "Xu hướng kỹ thuật", "p": " ".join(trend)})

if sectors:
    lead = ", ".join(f"{x['name']} ({pc(x['pct'],1)})" for x in sectors[:3])
    lag = ", ".join(f"{x['name']} ({pc(x['pct'],1)})" for x in sectors[-3:][::-1])
    text.append({"h": "Nhóm ngành", "p": f"Trong rổ {len(stocks)} mã theo dõi có {up_n} mã tăng và {dn_n} mã giảm. "
                 f"Nhóm dẫn dắt: {lead}. Nhóm kém nhất: {lag}."})
if fx:
    fb = ", ".join(x["s"] for x in foreign["topBuy"][:3]) or "không có"
    fs = ", ".join(x["s"] for x in foreign["topSell"][:3]) or "không có"
    text.append({"h": "Khối ngoại", "p": f"Trên {len(fx)} mã theo dõi, khối ngoại {sgn(foreign['net'], 'mua ròng', 'bán ròng')} "
                 f"{f2(foreign['net'],0)} tỷ đồng. Mua ròng mạnh nhất: {fb}. Bán ròng mạnh nhất: {fs}."})
if picks:
    text.append({"h": "Mã đáng theo dõi", "p": "Bộ lọc kỹ thuật và dòng tiền chọn ra: " + ", ".join(p["s"] for p in picks)
                 + f". Bộ lọc chấm 4 trụ: định giá, cơ bản (báo cáo tài chính {FUND.get('period', '')}), kỹ thuật và dòng tiền."})

dash = {
    "session": session, "updated": raw.get("fetchedAt"), "demo": bool(raw.get("demo")), "source": raw.get("source"),
    "built": datetime.now(VN).isoformat(timespec="seconds"),
    "indices": indices, "stocks": sorted(stocks, key=lambda s: -(s["val"] or 0)), "sectors": sectors,
    "foreign": foreign, "picks": [s["s"] for s in picks], "text": text,
    "counts": {"up": up_n, "down": dn_n, "flat": len(stocks) - up_n - dn_n, "n": len(stocks)},
    "fundPeriod": FUND.get("period"),
    "errors": raw.get("errors", [])[:30],
    "debug": raw.get("debug"),
}
(DATA / "dashboard.json").write_text(json.dumps(dash, ensure_ascii=False, separators=(",", ":")), "utf-8")
print(f"dashboard.json: phiên {session}, {len(stocks)} mã, {len(picks)} mã chọn lọc.")
