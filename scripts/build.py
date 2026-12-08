#!/usr/bin/env python3
"""Biến data/raw.json + data/foreign_history.json thành data/dashboard.json cho trang web.
Tính chỉ báo kỹ thuật, độ rộng, nhóm ngành, khối ngoại, chấm điểm và viết nhận định tự động."""
import json, statistics as st
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
VN = timezone(timedelta(hours=7))

_raw_p = ROOT / "cache" / "raw.json"
raw = json.loads((_raw_p if _raw_p.exists() else DATA / "raw.json").read_text("utf-8"))
uni = json.loads((ROOT / "universe.json").read_text("utf-8"))
hist_p = DATA / "foreign_history.json"
fhist = json.loads(hist_p.read_text("utf-8")) if hist_p.exists() else {}
_sec_p = DATA / "sectors.json"
meta = {k: {"name": v[1], "sector": v[0], "exchange": v[2]}
        for k, v in (json.loads(_sec_p.read_text("utf-8")) if _sec_p.exists() else {}).items()}
meta.update({s["symbol"]: s for s in uni["stocks"]})


def fval(f, side):
    """Tiền khối ngoại (đồng) – chấp nhận cả định dạng cũ (buyVal/sellVal) và mới (b/s)."""
    if not f:
        return None
    return f.get(side) if f.get(side) is not None else f.get("buyVal" if side == "b" else "sellVal")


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
session = raw.get("session") or vni[-1][0]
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
        "volBasis": ((raw.get("volCheck") or {}).get(name) or {}).get("used"),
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
    fnet = ty(fval(f, "b") - fval(f, "s")) if f and fval(f, "b") is not None else None
    f20 = [ty(fhist[d][sym]["b"] - fhist[d][sym]["s"]) for d in dates_f
           if sym in fhist[d] and fhist[d][sym].get("b") is not None]
    # dòng tiền chủ động: hiệu chỉnh đơn vị khối lượng của volume-profile theo giá trị giao dịch thật
    vp = raw.get("vp", {}).get(sym) or []
    act = actv = None
    vp_out = None
    if vp:
        tot_pv = sum((b_ + s_ + u_) * pr for pr, b_, s_, u_ in vp)
        k_ = (val[-1] * 1e9) / (tot_pv * 1000 * scale / 1000) if tot_pv else 0
        ab_, as_ = sum(x[1] for x in vp), sum(x[2] for x in vp)
        if ab_ + as_ > 0:
            act = ab_ / (ab_ + as_) * 100
            actv = sum((b_ - s_) * pr for pr, b_, s_, u_ in vp) * 1000 * scale / 1000 * k_ / 1e9
        vp_out = [[rnd(pr * scale, 0), round(b_ * k_), round(s_ * k_), round(u_ * k_)] for pr, b_, s_, u_ in vp]
    a20 = [(fhist[d][sym]["ab"], fhist[d][sym]["as"]) for d in dates_f
           if sym in fhist[d] and fhist[d][sym].get("ab") is not None]
    act20 = (sum(a for a, _ in a20) / sum(a + b_ for a, b_ in a20) * 100) if a20 and sum(a + b_ for a, b_ in a20) else None
    m = meta.get(sym, {})
    ex_ = m.get("exchange", "")
    pct_ = ret(c, 1) or 0
    band = {"HOSE": 6.7, "HNX": 9.5, "UPCOM": 14.0}.get(ex_, 6.7)
    flag = "ce" if pct_ >= band else "fl" if pct_ <= -band else ""
    sd = raw.get("secdef", {}).get(sym) or {}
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
        "fb": rnd(ty(fval(f, "b")), 1) if f and fval(f, "b") is not None else 0,
        "fs": rnd(ty(fval(f, "s")), 1) if f and fval(f, "s") is not None else 0,
        "act": rnd(act, 1), "actv": rnd(actv, 1), "act20": rnd(act20, 1), "an": len(a20), "flag": flag,
        "ref": rnd(sd["ref"] * scale, 0) if sd.get("ref") else None,
        "ceil": rnd(sd["ceil"] * scale, 0) if sd.get("ceil") else None,
        "floor": rnd(sd["floor"] * scale, 0) if sd.get("floor") else None,
        "room": f.get("room") if f else None, "_vp": vp_out,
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
    fl = 0                                                                    # tối đa 40, quy về 25
    if s["volr"]:
        fl += clip((s["volr"] - .7) * 10, 0, 8)                                # khối lượng so với TB20
    if s["adv20"]:
        fl += clip(s["adv20"] / 25, 0, 6)                                      # thanh khoản
    if s["f20"] is not None and s["adv20"]:
        fl += clip(s["f20"] / (s["adv20"] * 20) * 300 + 5, 0, 10)              # khối ngoại 20 phiên
        fl += clip((s["fdays"] / max(s["fn"], 1)) * 6, 0, 6)
    elif s["fnet"] is not None and s["adv20"]:
        fl += clip(s["fnet"] / s["adv20"] * 50 + 8, 0, 16)
    a_ = s["act20"] if s["act20"] is not None else s["act"]
    if a_ is not None:
        fl += clip((a_ - 45) / 15 * 10, 0, 10)                                 # mua chủ động 45% -> 60%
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
# Nhóm tài chính (ngân hàng, chứng khoán, bảo hiểm) định giá bằng P/B thay cho P/E
_pb_fin = {}
for s in stocks:
    if s["sec"] in FIN_SECTORS and s["pb"] and 0 < s["pb"] < 8:
        _pb_fin.setdefault(s["sec"], []).append(s["pb"])
_pb_fin_all = st.median([x for v in _pb_fin.values() for x in v]) if _pb_fin else None
for s in stocks:
    arr = _pe_sec.get(s["sec"], [])
    s["peSec"] = rnd(st.median(arr), 1) if len(arr) >= 3 else (rnd(_pe_all, 1) if _pe_all else None)
    v = q = 0
    s["pbSec"] = None
    if s["sec"] in FIN_SECTORS:
        pa = _pb_fin.get(s["sec"], [])
        s["pbSec"] = rnd(st.median(pa), 2) if len(pa) >= 3 else (rnd(_pb_fin_all, 2) if _pb_fin_all else None)
    if s["pbSec"] and s["pb"]:
        r = s["pb"] / s["pbSec"]
        v += clip((1.4 - r) / 0.8 * 15, 0, 15)                 # P/B rẻ hơn trung vị ngành
        if s["roe"]:
            v += clip((s["roe"] / s["pb"] - 5) / 10 * 10, 0, 10)  # lợi suất trên giá sổ sách: ROE/PB 5% -> 15%
    elif s["pe"] and s["peSec"]:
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
            and s["ma50"] and s["p"] >= s["ma50"] * .97 and s["pe"] and s["pe"] < 40 and (s["roe"] or 0) > 5]
picks = sorted(eligible, key=lambda s: -s["score"])[:10]
for s in picks:
    lo = min(s["ma20"], s["p"]) * .985
    hi = max(s["p"] * 1.005, s["ma20"])
    if s.get("pbSec") and s["pb"]:
        fair = s["p"] / s["pb"] * s["pbSec"]          # tài chính: giá sổ sách × P/B trung vị ngành
    else:
        fair = s["eps"] * s["peSec"] if s.get("eps") and s["peSec"] else s["hi3"]
    target = clip((max(s["hi3"], s["p"] * 1.08) + max(fair, s["p"])) / 2, s["p"] * 1.08, s["p"] * 1.25)
    s["zone"] = [round(lo, -1), round(hi, -1)]
    s["target"], s["stop"] = round(target, -1), round(lo * .93, -1)
    s["fair"] = round(fair, -1) if fair else None
    why = []
    if s.get("pbSec") and s["pb"]:
        if s["pb"] < s["pbSec"]:
            why.append(f"P/B {s['pb']:.2f} thấp hơn trung vị ngành {s['pbSec']:.2f}".replace(".", ","))
    elif s["pe"] and s["peSec"] and s["pe"] < s["peSec"]:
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
    if s["act20"] and s["act20"] >= 52:
        why.append(f"mua chủ động chiếm {s['act20']:.0f}% trong {s['an']} phiên".replace(".", ","))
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
                    "fnet": rnd(sum(x["fnet"] or 0 for x in arr), 1),
                    "actv": rnd(sum(x["actv"] or 0 for x in arr), 1),
                    "act": rnd(st.mean([x["act"] for x in arr if x["act"] is not None]), 1) if any(x["act"] is not None for x in arr) else None})
sectors.sort(key=lambda x: -x["pct"])

# ---------- khối ngoại ----------
fx = [s for s in stocks if s["fnet"] is not None]
fdaily = []
adaily = []
# cùng một rổ mã cho mọi phiên (giao của các phiên có dữ liệu) để tỷ lệ so sánh được
_sets = [set(k for k, v in fhist[d].items() if v.get("ab") is not None) for d in sorted(fhist)[-30:]]
_sets = [x for x in _sets if len(x) >= 20]
_core = set.intersection(*_sets) if _sets else set()
_fsets = [set(k for k, v in fhist[d].items() if v.get("b") is not None) for d in sorted(fhist)[-60:]]
_fsets = [x for x in _fsets if len(x) >= 20]
_fcore = set.intersection(*_fsets) if _fsets else set()
for d in sorted(fhist)[-60:]:
    xs = [v for k, v in fhist[d].items() if v.get("b") is not None and k in _fcore]
    if xs:
        fdaily.append([d, rnd(sum(ty(x["b"] - x["s"]) for x in xs), 1), len(xs)])
    ys = [v for k, v in fhist[d].items() if v.get("ab") is not None and k in _core]
    if ys and sum(x["ab"] + x["as"] for x in ys):
        adaily.append([d, rnd(sum(x["ab"] for x in ys) / sum(x["ab"] + x["as"] for x in ys) * 100, 1), len(ys)])
foreign = {
    "net": rnd(sum(s["fnet"] for s in fx), 1), "buy": rnd(sum(ty(fval(raw["foreign"][s["s"]], "b")) for s in fx), 1),
    "sell": rnd(sum(ty(fval(raw["foreign"][s["s"]], "s")) for s in fx), 1), "n": len(fx),
    "topBuy": [{"s": s["s"], "v": s["fnet"]} for s in sorted(fx, key=lambda s: -s["fnet"])[:10] if s["fnet"] > 0],
    "topSell": [{"s": s["s"], "v": s["fnet"]} for s in sorted(fx, key=lambda s: s["fnet"])[:10] if s["fnet"] < 0],
    "daily": fdaily, "actDaily": adaily,
}

# ---------- dòng tiền chủ động ----------
ax = [x for x in stocks if x["actv"] is not None]
flow = {
    "n": len(ax),
    "net": rnd(sum(x["actv"] for x in ax), 0),
    "ratio": (rnd(sum(x["act"] * (x["val"] or 0) for x in ax if x["act"] is not None) / sum((x["val"] or 0) for x in ax if x["act"] is not None), 1)
              if ax and sum((x["val"] or 0) for x in ax if x["act"] is not None) else None),   # bình quân theo giá trị giao dịch
    "topBuy": [{"s": x["s"], "v": x["actv"], "a": x["act"]} for x in sorted(ax, key=lambda x: -x["actv"])[:12] if x["actv"] > 0],
    "topSell": [{"s": x["s"], "v": x["actv"], "a": x["act"]} for x in sorted(ax, key=lambda x: x["actv"])[:12] if x["actv"] < 0],
}

# ---------- trong phiên, khớp lệnh / thoả thuận, phái sinh ----------
intraday = {k: [[r[0][11:16], rnd(r[4]), int(r[5])] for r in v] for k, v in (raw.get("intraday") or {}).items()}
mi_v = (raw.get("marketIndex") or {}).get("VNINDEX") or {}
matching = None
if mi_v.get("contauctAccTrdVal") is not None:
    matching = {"match": rnd(float(mi_v["contauctAccTrdVal"]), 0), "deal": rnd(float(mi_v.get("blkTrdAccTrdVal") or 0), 0)}
deriv = None
dv, v30 = (raw.get("deriv") or {}).get("VN30F1M"), (raw.get("indices") or {}).get("VN30")
if dv and v30:
    m30 = {r[0]: r[4] for r in v30}
    ser = [[r[0], rnd(r[4], 1), rnd(r[4] - m30[r[0]], 1)] for r in dv if r[0] in m30][-60:]
    if ser:
        deriv = {"close": ser[-1][1], "basis": ser[-1][2], "series": ser,
                 "chg": rnd(ser[-1][1] - ser[-2][1], 1) if len(ser) > 1 else None, "vol": int(dv[-1][5])}

# ---------- sự kiện quyền sắp tới ----------
events = []
for e in raw.get("events") or []:
    if (e.get("exDate") or "") >= session and e.get("symbol") in meta:
        events.append({"s": e["symbol"], "n": meta[e["symbol"]].get("name", ""), "t": e.get("name"),
                       "ex": e.get("exDate"), "rec": e.get("recordDate"), "pay": e.get("processDate"),
                       "d": (e.get("description") or "")[:140]})
events.sort(key=lambda e: e["ex"])

# ---------- thành tích bộ lọc ----------
log_p = DATA / "picks_log.json"
plog = json.loads(log_p.read_text("utf-8")) if log_p.exists() else {}
if picks and not raw.get("demo"):
    plog[session] = [[x["s"], x["p"]] for x in picks]
log_p.write_text(json.dumps(plog, ensure_ascii=False, separators=(",", ":")), "utf-8")
closes = {}
for sym, rows in raw["stocks"].items():
    sc = 1000 if rows and st.median(r[4] for r in rows[-20:]) < 1000 else 1
    closes[sym] = {r[0]: r[4] * sc for r in rows}
vdates = [r[0] for r in vni]
vclose = {r[0]: r[4] for r in vni}


def fwd(sym, d0, n):
    if d0 not in vdates:
        return None, None
    i = vdates.index(d0)
    if i + n >= len(vdates):
        return None, None
    d1 = vdates[i + n]
    c0, c1 = closes.get(sym, {}).get(d0), closes.get(sym, {}).get(d1)
    if not c0 or not c1:
        return None, None
    return (c1 / c0 - 1) * 100, (vclose[d1] / vclose[d0] - 1) * 100


track = {"days": [], "h5": None, "h20": None}
for horizon, key in ((5, "h5"), (20, "h20")):
    rs = []
    for d, lst in plog.items():
        for sym, _ in lst:
            r_, b_ = fwd(sym, d, horizon)
            if r_ is not None:
                rs.append((r_, b_))
    if rs:
        track[key] = {"n": len(rs), "avg": rnd(st.mean(r for r, _ in rs), 2), "bench": rnd(st.mean(b for _, b in rs), 2),
                      "win": rnd(sum(1 for r, _ in rs if r > 0) / len(rs) * 100, 0),
                      "beat": rnd(sum(1 for r, b in rs if r > b) / len(rs) * 100, 0)}
for d in sorted(plog)[-15:][::-1]:
    row = {"d": d, "picks": []}
    for sym, px in plog[d]:
        r5, _ = fwd(sym, d, 5)
        cur = closes.get(sym, {}).get(session)
        row["picks"].append([sym, rnd(r5, 1), rnd((cur / px - 1) * 100, 1) if cur and px else None])
    track["days"].append(row)

# chỉ giữ volume profile cho 60 mã thanh khoản cao nhất + mã được chọn
_keep = {x["s"] for x in sorted(stocks, key=lambda x: -(x["val"] or 0))[:60]} | {x["s"] for x in picks}
for x in stocks:
    x["vp"] = x.pop("_vp") if x["s"] in _keep else None
    if x["s"] not in _keep and (x["val"] or 0) < 5:
        x["spark"] = x["spark"][-30:]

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
    p1 += (f" Khối lượng {'khớp lệnh' if (V.get('volBasis') or '').startswith('khớp') else 'giao dịch'} bằng {f2(V['volRatio'] * 100, 0)}% trung bình 20 phiên"
           + (", thanh khoản cải thiện." if V["volRatio"] > 1.1 else ", thanh khoản suy yếu." if V["volRatio"] < .9 else ", ở mức bình thường."))
b = V.get("breadth") or {}
if b.get("up") is not None:
    p1 += f" Trên HOSE có {b['up']} mã tăng, {b['down']} mã giảm và {b['flat']} mã đứng giá."
if matching:
    p1 += f" Giá trị khớp lệnh trên HOSE đạt {f2(matching['match'], 0)} tỷ, giao dịch thoả thuận {f2(matching['deal'], 0)} tỷ."
text.append({"h": "Diễn biến phiên", "p": p1})
if flow["n"]:
    fb_ = ", ".join(x["s"] for x in flow["topBuy"][:4]) or "không có"
    fs_ = ", ".join(x["s"] for x in flow["topSell"][:4]) or "không có"
    lead_a = sorted([x for x in sectors if x.get("actv") is not None], key=lambda x: -x["actv"])
    txt = (f"Tỷ lệ mua chủ động bình quân {f2(flow['ratio'], 1)}% trên {flow['n']} mã; tổng giá trị mua chủ động ròng "
           f"{'+' if flow['net'] >= 0 else '−'}{f2(flow['net'], 0)} tỷ đồng. Tiền chủ động vào mạnh nhất: {fb_}. Bị bán chủ động mạnh nhất: {fs_}.")
    if lead_a:
        txt += f" Theo ngành, {lead_a[0]['name']} hút tiền chủ động nhiều nhất, {lead_a[-1]['name']} bị rút mạnh nhất."
    text.append({"h": "Dòng tiền chủ động", "p": txt})
if deriv:
    text.append({"h": "Phái sinh", "p": f"VN30F1M đóng cửa {f2(deriv['close'], 1)} điểm, "
                 f"{'cao' if deriv['basis'] >= 0 else 'thấp'} hơn VN30 {f2(deriv['basis'], 1)} điểm "
                 f"({'basis dương rõ – tâm lý ngắn hạn lạc quan' if deriv['basis'] >= 3 else 'basis âm rõ – giới đầu cơ phái sinh nghiêng về kịch bản giảm' if deriv['basis'] <= -3 else 'basis gần 0 – tâm lý phái sinh trung tính'})."})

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
    lead = ", ".join(f"{x['name']} ({pc(x['pct'],1)})" for x in sectors[:3] if x["pct"] > 0) or "không có ngành nào tăng"
    lag = ", ".join(f"{x['name']} ({pc(x['pct'],1)})" for x in sectors[-3:][::-1] if x["pct"] < 0) or "không có ngành nào giảm"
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

# ---------- file tóm tắt cho AI (Phần 2) ----------
def _lv(rows, n=60):
    """Hỗ trợ/kháng cự đơn giản: đáy/đỉnh cục bộ trong n phiên gần nhất."""
    r = rows[-n:]
    lows = sorted({round(r[i][3], 1) for i in range(2, len(r) - 2) if r[i][3] == min(x[3] for x in r[i - 2:i + 3])})
    highs = sorted({round(r[i][2], 1) for i in range(2, len(r) - 2) if r[i][2] == max(x[2] for x in r[i - 2:i + 3])})
    c = r[-1][4]
    return {"support": [x for x in lows if x < c][-3:], "resistance": [x for x in highs if x > c][:3]}


_liq = [x for x in stocks if (x["val"] or 0) >= 20]
brief = {
    "session": session, "updated": raw.get("fetchedAt"),
    "indices": {k: {kk: v.get(kk) for kk in ("close", "chg", "pct", "value", "ma20", "ma50", "rsi", "r1m", "volRatio")}
                for k, v in indices.items()},
    "breadthHOSE": V.get("breadth"), "matching": matching,
    "levelsVNINDEX": _lv(vni), "deriv": deriv and {k: deriv[k] for k in ("close", "basis", "chg")},
    "flow": {k: flow[k] for k in ("ratio", "net")} | {"topBuy": [x["s"] for x in flow["topBuy"][:6]],
                                                       "topSell": [x["s"] for x in flow["topSell"][:6]]},
    "actRatioDaily": adaily[-10:], "foreignDaily": [[d, v] for d, v, *_ in fdaily[-10:]],
    "foreign": {"net": foreign["net"], "topBuy": [[x["s"], x["v"]] for x in foreign["topBuy"][:6]],
                "topSell": [[x["s"], x["v"]] for x in foreign["topSell"][:6]]},
    "sectorsBest": [[x["name"], x["pct"], x.get("actv")] for x in sectors[:4]],
    "sectorsWorst": [[x["name"], x["pct"], x.get("actv")] for x in sectors[-4:]],
    "gainers": [[x["s"], x["pct"], x["val"]] for x in sorted(_liq, key=lambda x: -(x["pct"] or 0))[:8]],
    "losers": [[x["s"], x["pct"], x["val"]] for x in sorted(_liq, key=lambda x: (x["pct"] or 0))[:8]],
    "picks": [{k: x.get(k) for k in ("s", "n", "sec", "p", "pct", "pe", "peSec", "roe", "g", "rsi", "act20", "f20",
                                      "score", "vScore", "qScore", "tScore", "fScore", "zone", "target", "stop")}
              for x in picks],
    "eventsNext10d": [e for e in events if e["ex"] <= (datetime.strptime(session, "%Y-%m-%d") + timedelta(days=10)).strftime("%Y-%m-%d")][:15],
    "track": {k: track[k] for k in ("h5", "h20")},
    "fundPeriod": FUND.get("period"),
}
(DATA / "brief.json").write_text(json.dumps(brief, ensure_ascii=False, separators=(",", ":")), "utf-8")

# ---------- dữ liệu cho bố cục kiểu báo cáo (v3) ----------
def dm(d):
    return d[8:10] + "/" + d[5:7]


def fmt(x, k=2):
    return f2(x, k)


# độ rộng theo nhóm
groups = []
for nm, key in (("HOSE", "VNINDEX"), ("HNX", "HNX")):
    b_ = (indices.get(key) or {}).get("breadth")
    if b_:
        groups.append([nm, b_["up"], b_["flat"], b_["down"]])
_vn30 = set(raw.get("vn30") or [])
if _vn30:
    xs = [x for x in stocks if x["s"] in _vn30]
    if xs:
        groups.append(["VN30", sum(1 for x in xs if (x["pct"] or 0) > 0), sum(1 for x in xs if (x["pct"] or 0) == 0),
                       sum(1 for x in xs if (x["pct"] or 0) < 0)])

# hiệu suất theo tháng
monthly = []
_last = {}
for r in vni:
    _last[r[0][:7]] = r[4]
_ms = sorted(_last)
for i in range(1, len(_ms)):
    monthly.append([_ms[i][5:7] + "/" + _ms[i][2:4], rnd((_last[_ms[i]] / _last[_ms[i - 1]] - 1) * 100, 2)])
monthly = monthly[-13:]
if monthly and session[:7] == _ms[-1] and int(session[8:10]) < 25:
    monthly[-1][0] += "*"

levels = _lv(vni)
lo40 = min(vni[-40:], key=lambda r: r[4])

# khối ngoại theo sàn (trong rổ theo dõi)
fx_ex = []
for exn in ("HOSE", "HNX", "UPCOM"):
    xs = [x for x in stocks if x["ex"] == exn and (x["fb"] or x["fs"])]
    if xs:
        fx_ex.append([exn, rnd(sum(x["fb"] - x["fs"] for x in xs), 1)])
fx_ex.append(["Tổng rổ theo dõi", foreign["net"]])

# 10 mã: trường chi tiết cho thẻ + ngăn kéo
_by = {x["s"]: x for x in stocks}
picksX = []
for x in picks:
    rows = raw["stocks"][x["s"]]
    sc = 1000 if st.median(r[4] for r in rows[-20:]) < 1000 else 1
    hist = []
    for r in rows[-60:]:
        fh = (fhist.get(r[0]) or {}).get(x["s"]) or {}
        fn = ty(fh["b"] - fh["s"]) if fh.get("b") is not None else 0
        hist.append([dm(r[0]), rnd(r[4] * sc, 0), rnd(r[4] * sc * r[5] / 1e9, 1), rnd(fn, 1)])
    up_ = (x["target"] / x["p"] - 1) * 100
    rr = (x["target"] - x["p"]) / (x["p"] - x["stop"]) if x["p"] > x["stop"] else None   # tỷ lệ lời/lỗ
    near20 = x["ma20"] * .97 <= x["p"] <= x["ma20"] * 1.02
    if rr is not None and rr < 1.5:
        v_, vt_ = "b", "Lời/lỗ chưa hấp dẫn"
    elif x["ma20"] >= x["ma50"] and near20:
        v_, vt_ = "a", "Vùng mua"
    elif (x["f20"] or 0) > 0 and x["p"] >= x["ma20"] and near20:
        v_, vt_ = "a", "Vùng mua theo dòng tiền"
    elif x["vScore"] >= 20:
        v_, vt_ = "b", "Tích lũy giá trị"
    else:
        v_, vt_ = "b", "Mua dần, chờ xác nhận"
    risks = []
    if rr is not None and rr < 1.5:
        risks.append(f"tỷ lệ lời/lỗ chỉ {fmt(rr, 1)} lần (mục tiêu so với cắt lỗ)")
    if x.get("fair") and x["fair"] < x["p"]:
        risks.append(f"giá đã cao hơn giá hợp lý theo định giá ngành ({fmt(x['fair'], 0)})")
    if x["p"] < x["ma50"]:
        risks.append(f"giá dưới MA50 ({fmt(x['ma50'], 0)})")
    if x["rsi"] and x["rsi"] < 40:
        risks.append(f"RSI {fmt(x['rsi'], 0)} – xu hướng còn yếu")
    if x["f20"] is not None and x["f20"] < 0:
        risks.append(f"khối ngoại bán ròng {fmt(-x['f20'], 0)} tỷ trong {x['fn']} phiên")
    if x.get("de") and x["de"] > 2 and x["sec"] not in FIN_SECTORS:
        risks.append(f"nợ phải trả gấp {fmt(x['de'], 1)} lần vốn chủ")
    if x["g"] is not None and x["g"] < 0:
        risks.append(f"lợi nhuận 4 quý giảm {fmt(-x['g'], 0)}% so với hai quý trước")
    if x.get("pbSec") and x["pb"]:
        if x["pb"] >= x["pbSec"]:
            risks.append("P/B không còn rẻ hơn ngành")
    elif x["pe"] and x["peSec"] and x["pe"] >= x["peSec"]:
        risks.append("P/E không còn rẻ hơn ngành")
    picksX.append({
        "sym": x["s"], "ex": x["ex"], "sector": x["sec"], "name": x["n"], "price": x["p"], "pe": x["pe"], "pb": x["pb"],
        "pe_med": x["peSec"], "pb_med": x.get("pbSec"), "roe": x["roe"], "g": x["g"], "sv": x["vScore"], "sq": x["qScore"], "st": x["tScore"],
        "sf": x["fScore"], "total": x["score"], "zone": x["zone"], "target": x["target"], "stop": x["stop"],
        "up": rnd(up_, 1), "rr": rnd(rr, 2) if rr is not None else None, "rsi": x["rsi"], "vs20": rnd((x["p"] / x["ma20"] - 1) * 100, 1),
        "vs50": rnd((x["p"] / x["ma50"] - 1) * 100, 1), "f20": x["f20"], "fdays": x["fdays"], "fn": x["fn"],
        "r1m": x["r1m"], "r3m": x["r3m"], "dd": rnd((x["p"] / x["hi3"] - 1) * 100, 1), "ma20": x["ma20"],
        "ma50": x["ma50"], "hi3m": x["hi3"], "lo3m": x["lo3"], "act20": x["act20"], "hist": hist,
        "auto": {"v": v_, "vt": vt_, "th": [w[0].upper() + w[1:] + "." for w in x["why"][:4]] or ["Điểm tổng hợp cao trong rổ theo dõi."],
                 "rk": (lambda t: t[:1].upper() + t[1:])("; ".join(risks[:3]) + ".") if risks else "Theo dõi diễn biến chung của thị trường."},
    })

# lời bình tự động (Claude ghi đè bằng analysis.json "narr" khi có)
V30 = indices.get("VN30") or {}
_pos = ("dưới" if V["close"] < V["ma20"] else "trên") if V["ma20"] else ""
_trend = ("Chỉ số nằm dưới cả MA20 và MA50" if V["ma20"] and V["close"] < V["ma20"] and V["close"] < V["ma50"]
          else "Chỉ số nằm trên cả MA20 và MA50" if V["ma20"] and V["close"] > V["ma20"] and V["close"] > V["ma50"]
          else "Chỉ số giằng co giữa MA20 và MA50")
narr = {
    "hero_lead": text[0]["p"] if text else "",
    "breadth_note": (f"HOSE có <b>{groups[0][1]} mã tăng, {groups[0][3]} mã giảm</b>." if groups else "")
                    + (f" Rổ VN30 có {groups[-1][1]} mã tăng, {groups[-1][3]} mã giảm." if groups and groups[-1][0] == "VN30" else ""),
    "article": {"title": "Diễn biến phiên " + dm(session) + "/" + session[:4], "paras": [t["p"] for t in text]},
    "index_title": f"VN-Index {pc(V.get('r3m') or 0, 1)} trong 3 tháng",
    "index_lead": f"Biểu đồ nến ngày kèm MA20/MA50 và khối lượng. Vùng hỗ trợ gần: {', '.join(fmt(x, 0) for x in levels['support'][-2:]) or '–'}; kháng cự gần: {', '.join(fmt(x, 0) for x in levels['resistance'][:2]) or '–'}.",
    "candle_note": f"{_trend} (MA20 {fmt(V['ma20'], 0)}, MA50 {fmt(V['ma50'], 0)}), RSI(14) {fmt(V['rsi'] or 0, 0)}. Đáy gần nhất trong 40 phiên là <b>{fmt(lo40[4], 0)}</b> ngày {dm(lo40[0])}.",
    "compare_note": "Trong 3 tháng: " + ", ".join(f"{NAMES_} {pc(indices[k]['r3m'] or 0, 1)}" for k, NAMES_ in (("VNINDEX", "VN-Index"), ("VN30", "VN30"), ("HNX", "HNX-Index"), ("UPCOM", "UPCoM")) if k in indices) + ".",
    "monthly_note": f"Tháng gần nhất đã kết thúc: {monthly[-2][0] if len(monthly) > 1 else '–'} {pc(monthly[-2][1], 1) if len(monthly) > 1 else ''}. Từ đầu năm: {pc((vni[-1][4] / ([r[4] for r in vni if r[0][:4] < session[:4]] or [r[4] for r in vni])[-1] - 1) * 100, 1)} (so với giá đóng cửa cuối năm trước).",
    "sector_title": (f"{sectors[0]['name']} dẫn dắt, {sectors[-1]['name']} yếu nhất" if sectors else "Ngành & độ rộng"),
    "sector_article": {"title": "Phân hóa giữa các nhóm ngành", "paras": [t["p"] for t in text if t["h"] == "Nhóm ngành"]},
    "stocks_title": "Ai dẫn dắt, ai kéo lùi",
    "flow_title": ("Khối ngoại mua ròng" if foreign["net"] >= 0 else "Khối ngoại bán ròng") + f" {fmt(abs(foreign['net']), 0)} tỷ" + (f", mua chủ động {fmt(flow['ratio'], 0)}%" if flow.get("ratio") else ""),
    "flow_lead": "Khối ngoại theo mã và theo sàn trong rổ theo dõi, cùng dòng tiền chủ động tính từ khớp lệnh.",
    "fflow_note": "",
    "flow_article": {"title": "Đọc dòng tiền", "paras": [t["p"] for t in text if t["h"] in ("Khối ngoại", "Dòng tiền chủ động")]},
    "world_title": "Thế giới & vĩ mô",
    "world_lead": "Phần này do Claude cập nhật mỗi tối từ SSI và báo chí.",
    "picks_lead": f"Quét {len(stocks)} mã, chấm điểm theo 4 trụ cột: <b>định giá, cơ bản, kỹ thuật, dòng tiền</b> (mỗi trụ tối đa 25 điểm). Dùng báo cáo tài chính {FUND.get('period', '')}. Bấm vào từng mã để xem chi tiết.",
    "picks_note": "",
}

dash = {
    "session": session, "updated": raw.get("fetchedAt"), "demo": bool(raw.get("demo")), "source": raw.get("source"),
    "built": datetime.now(VN).isoformat(timespec="seconds"),
    "indices": indices, "stocks": sorted(stocks, key=lambda s: -(s["val"] or 0)), "sectors": sectors,
    "foreign": foreign, "picks": [s["s"] for s in picks], "text": text,
    "counts": {"up": up_n, "down": dn_n, "flat": len(stocks) - up_n - dn_n, "n": len(stocks)},
    "fundPeriod": FUND.get("period"),
    "groups": groups, "monthly": monthly, "levels": levels, "lo40": [dm(lo40[0]), lo40[4]], "fxEx": fx_ex,
    "picksX": picksX, "narr": narr,
    "flow": flow, "intraday": intraday, "matching": matching, "deriv": deriv, "events": events[:60], "track": track,
    "errors": raw.get("errors", [])[:30],
    "debug": raw.get("debug"),
    "volCheck": raw.get("volCheck"),
}
(DATA / "dashboard.json").write_text(json.dumps(dash, ensure_ascii=False, separators=(",", ":")), "utf-8")
print(f"dashboard.json: phiên {session}, {len(stocks)} mã, {len(picks)} mã chọn lọc.")
