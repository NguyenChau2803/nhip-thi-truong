#!/usr/bin/env python3
"""Lấy dữ liệu phiên gần nhất ĐÃ ĐÓNG CỬA từ DNSE OpenAPI (LightSpeed) và lưu vào cache/ + data/.

Chạy:  DNSE_API_KEY=... DNSE_API_SECRET=... python scripts/fetch.py
       python scripts/fetch.py --probe        # gọi thử, in cấu trúc phản hồi

- Mở máy hôm sau (kể cả lúc phiên mới đang chạy) vẫn lấy đúng số liệu phiên hôm trước.
- Toàn bộ cổ phiếu HOSE + các mã HNX/UPCoM trong universe.json.
- Dòng tiền chủ động (mua/bán chủ động) từ phân bố khối lượng theo giá.
- Khối ngoại + dòng tiền chủ động được tải bù dần cho 20 phiên gần nhất.
Chỉ dùng thư viện chuẩn Python. Key/secret chỉ đọc từ biến môi trường, không bao giờ in ra.
"""
import base64, hashlib, hmac, json, os, sys, threading, time, uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib import parse, request, error

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CACHE = ROOT / "cache"
BASE = os.getenv("DNSE_BASE_URL", "https://openapi.dnse.com.vn").rstrip("/")
VERSION = os.getenv("DNSE_API_VERSION", "2026-07-23")
VN = timezone(timedelta(hours=7))
HISTORY_DAYS = int(os.getenv("HISTORY_DAYS", "420"))
WORKERS = int(os.getenv("DNSE_WORKERS", "6"))
TIMEOUT = float(os.getenv("DNSE_TIMEOUT", "20"))
BACKFILL_DAYS = 20          # số phiên lịch sử khối ngoại / dòng tiền cần có
BACKFILL_PER_RUN = 5        # mỗi lần chạy tải bù tối đa bấy nhiêu phiên
BACKFILL_TOP = 150          # tải bù cho bấy nhiêu mã thanh khoản cao nhất

_lock = threading.Lock()
_stats = {"calls": 0, "retries": 0}


class DnseError(Exception):
    pass


def _creds():
    k, s = os.getenv("DNSE_API_KEY"), os.getenv("DNSE_API_SECRET")
    if not k or not s:
        sys.exit("Thiếu DNSE_API_KEY / DNSE_API_SECRET trong biến môi trường.")
    return k, s


def _sign(secret, method, path, date_value, nonce):
    msg = f"(request-target): {method.lower()} {path}\ndate: {date_value}\nnonce: {nonce}"
    mac = hmac.new(secret.encode(), msg.encode(), hashlib.sha256).digest()
    return parse.quote(base64.b64encode(mac).decode(), safe="")


def call(path, query=None, retries=4, timeout=None):
    key, secret = _creds()
    q = {k: v for k, v in (query or {}).items() if v is not None}
    url = BASE + path + ("?" + parse.urlencode(q) if q else "")
    last = None
    for attempt in range(retries):
        date_value = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S %z")
        nonce = uuid.uuid4().hex
        req = request.Request(url, method="GET")
        req.add_header("Date", date_value)
        req.add_header("X-Signature",
                       f'Signature keyId="{key}",algorithm="hmac-sha256",headers="(request-target) date",'
                       f'signature="{_sign(secret, "GET", path, date_value, nonce)}",nonce="{nonce}"')
        req.add_header("x-api-key", key)
        req.add_header("version", VERSION)
        req.add_header("Accept", "application/json")
        try:
            with _lock:
                _stats["calls"] += 1
            with request.urlopen(req, timeout=timeout or TIMEOUT) as r:
                body = r.read().decode("utf-8")
                return json.loads(body) if body else None
        except error.HTTPError as e:
            txt = e.read().decode("utf-8", "replace")[:300] if e.fp else ""
            if e.code == 429 or e.code >= 500:
                with _lock:
                    _stats["retries"] += 1
                time.sleep(min(float(e.headers.get("Retry-After") or 1.5 * (attempt + 1)), 20))
                last = e
                continue
            raise DnseError(f"HTTP {e.code} {path}: {txt}")
        except (error.URLError, TimeoutError, OSError) as e:
            last = e
            time.sleep(1.5 * (attempt + 1))
    raise DnseError(f"Không kết nối được {path} sau {retries} lần: {last!r}")


def check_connection():
    print(f"Kiểm tra kết nối tới {BASE} …", flush=True)
    t0 = time.time()
    try:
        wd = call("/market/working-dates", retries=2, timeout=15)
        print(f"  OK ({time.time() - t0:.1f}s)", flush=True)
        return wd
    except DnseError as e:
        msg = str(e)
        print("  LỖI:", msg, flush=True)
        if "HTTP 401" in msg or "HTTP 403" in msg:
            sys.exit("=> DNSE từ chối key: kiểm tra lại DNSE_API_KEY / DNSE_API_SECRET.")
        sys.exit("=> Không kết nối được tới máy chủ DNSE từ máy này.")


def records(payload):
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if isinstance(payload, dict):
        for k in ("foreigners", "marketIndices", "trades", "volumeProfile", "corporateActions", "data",
                  "quotes", "items", "records", "result"):
            v = payload.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
        return [payload]
    return []


def _ts(rec):
    for k in ("transactionTime", "time", "tradingDate", "date"):
        if rec.get(k):
            return str(rec[k])
    return ""


# ---------------- ngày phiên ----------------
def pick_session(wd_payload, vni_rows):
    """Phiên gần nhất đã đóng cửa + các phiên trước đó (mới -> cũ).
    working-dates của DNSE chỉ liệt kê các ngày giao dịch từ hôm nay trở đi, nên lịch sử lấy từ nến VN-Index."""
    upcoming = {d for d in (wd_payload or {}).get("workingDates", []) if isinstance(d, str)}
    now = datetime.now(VN)
    today = now.strftime("%Y-%m-%d")
    closed = now.hour * 60 + now.minute >= 15 * 60 + 5
    past = sorted({r[0] for r in vni_rows if r[0] < today}, reverse=True)
    if today in upcoming and closed:
        session = today
    else:
        # ngày làm việc gần nhất trước hôm nay; nến ngày của DNSE có thể chưa có, nên hỏi market-index để xác nhận
        d = now - timedelta(days=1)
        while d.weekday() >= 5:
            d -= timedelta(days=1)
        cand = d.strftime("%Y-%m-%d")
        session = past[0] if past else cand
        if cand > session:
            try:
                if market_index("VNINDEX", cand):
                    session = cand
            except Exception:
                pass
    return session, [session] + [d for d in past if d < session]


def day_range(day):
    d0 = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=VN)
    return int(d0.timestamp()), int((d0 + timedelta(days=1)).timestamp()) - 1


# ---------------- các lệnh lấy dữ liệu ----------------
def ohlc(kind, symbol, resolution="1D", frm=None, to=None):
    now = int(time.time())
    p = call("/price/ohlc", {"type": kind, "symbol": symbol, "resolution": resolution,
                             "from": frm or now - HISTORY_DAYS * 86400, "to": to or now + 86400})
    if not isinstance(p, dict) or "t" not in p:
        raise DnseError(f"OHLC {symbol}: phản hồi không có t/o/h/l/c/v")
    out = {}
    for i, t in enumerate(p.get("t") or []):
        dt = datetime.fromtimestamp(int(t), VN)
        key = dt.strftime("%Y-%m-%d") if resolution == "1D" else dt.strftime("%Y-%m-%d %H:%M")
        out[key] = [key, *(float((p.get(k) or [0] * (i + 1))[i] or 0) for k in "ohlcv")]
    return [out[k] for k in sorted(out)]


def session_bar(symbol, day):
    """Nến của ngày `day` dựng từ lệnh khớp cuối cùng của ngày đó (DNSE trả mới nhất trước)."""
    f, t = day_range(day)
    recs = [r for r in records(call(f"/price/{symbol}/trades", {"boardId": "G1", "from": f, "to": t, "limit": 1}))
            if r.get("matchPrice")]
    if not recs:
        return None
    r = recs[0]
    c = float(r["matchPrice"])
    vol = float(r.get("totalVolumeTraded") or 0)
    if r.get("grossTradeAmount") and r.get("avgPrice"):      # tỷ đồng / nghìn đồng -> cổ phiếu
        vol = float(r["grossTradeAmount"]) * 1e9 / (float(r["avgPrice"]) * 1000)
    return [day, float(r.get("openPrice") or c), float(r.get("highestPrice") or c),
            float(r.get("lowestPrice") or c), c, vol, float(r.get("grossTradeAmount") or 0)]


def append_bar(rows, bar):
    if not bar or not rows:
        return rows
    import math, statistics
    if bar[0] > rows[-1][0]:
        ref = statistics.median([r[5] for r in rows[-20:] if r[5]] or [0])
        if ref and bar[5]:
            k = round(math.log10(ref / bar[5]))
            if abs(k) >= 1:
                bar[5] *= 10 ** k
        rows.append(bar[:6])
    return rows


def market_index(name, day):
    f, t = day_range(day)
    recs = [r for r in records(call(f"/price/{name}/market-index", {"from": f, "to": t})) if r.get("valueIndexes")]
    return max(recs, key=_ts) if recs else None


def foreign_day(symbol, day):
    f, t = day_range(day)
    recs = [r for r in records(call(f"/price/{symbol}/foreign-trading", {"from": f, "to": t, "limit": 10}))
            if r.get("totalBuyTradedAmount") is not None]
    if not recs:
        return None
    r = max(recs, key=lambda x: ((x.get("totalBuyTradedAmount") or 0) + (x.get("totalSellTradedAmount") or 0), _ts(x)))
    return {"b": r.get("totalBuyTradedAmount") or 0, "s": r.get("totalSellTradedAmount") or 0,
            "room": r.get("foreignerBuyPossibleQuantity"), "lim": r.get("foreignerOrderLimitQuantity")}


def volume_profile(symbol, day):
    recs = records(call(f"/price/{symbol}/trades/volume-profile", {"time": day, "boardId": "G1"}))
    rows = [[float(r.get("price") or 0), float(r.get("buyVol") or 0), float(r.get("sellVol") or 0),
             float(r.get("unknownVol") or 0)] for r in recs if r.get("price")]
    rows.sort()
    return rows


def secdef(symbol):
    recs = records(call(f"/price/{symbol}/secdef", {"boardId": "G1"}))
    if not recs:
        return None
    r = recs[0]
    return {"ref": r.get("basicPrice"), "ceil": r.get("ceilingPrice"), "floor": r.get("floorPrice"),
            "status": r.get("symbolTradingSanctionStatusCode")}


def instruments(market_id):
    out, page = [], 1
    while page < 10:
        p = call("/market/instruments", {"marketId": market_id, "limit": 1000, "page": page})
        recs = records(p)
        out += recs
        if len(recs) < 1000:
            break
        page += 1
    return out


def corporate_actions():
    out, page = [], 1
    while page <= 5:
        p = call("/market/corporate-actions", {"page": page, "page_size": 100})
        recs = records(p)
        out += recs
        tot = ((p or {}).get("pagination") or {}).get("totalRecords") or 0
        if len(out) >= tot or not recs:
            break
        page += 1
    return [{k: r.get(k) for k in ("symbol", "name", "exDate", "recordDate", "processDate", "description")} for r in out]


def pmap(fn, items, label):
    res, errs, n = {}, [], len(items)
    done = [0]

    def run(it):
        try:
            return it, fn(it), None
        except Exception as e:
            return it, None, f"{label} {it}: {str(e)[:160]}"
        finally:
            with _lock:
                done[0] += 1
                if done[0] % 100 == 0 or done[0] == n:
                    print(f"  {label}: {done[0]}/{n}", flush=True)

    with ThreadPoolExecutor(WORKERS) as ex:
        for it, v, e in ex.map(run, items):
            if e:
                errs.append(e)
            elif v is not None:
                res[it] = v
    return res, errs


# ---------------- chẩn đoán ----------------
def shape(x, depth=0):
    if depth > 4:
        return "…"
    if isinstance(x, dict):
        return {k: shape(v, depth + 1) for k, v in list(x.items())[:25]}
    if isinstance(x, list):
        return [shape(x[0], depth + 1), f"({len(x)} phần tử)"] if x else []
    return x if isinstance(x, (int, float, bool)) or x is None else str(x)[:40]


def probe():
    wd = check_connection()
    session, _ = pick_session(wd, ohlc("INDEX", "VNINDEX"))
    f, t = day_range(session)
    print("Phiên gần nhất đã đóng:", session)
    for name, path, q in [
        ("OHLC", "/price/ohlc", {"type": "STOCK", "symbol": "HPG", "resolution": "1D", "from": f - 5 * 86400, "to": t}),
        ("Lệnh khớp cuối", "/price/HPG/trades", {"boardId": "G1", "from": f, "to": t, "limit": 1}),
        ("Khối ngoại", "/price/HPG/foreign-trading", {"from": f, "to": t, "limit": 2}),
        ("Volume profile", "/price/HPG/trades/volume-profile", {"time": session, "boardId": "G1"}),
        ("Market index", "/price/VNINDEX/market-index", {"from": f, "to": t}),
    ]:
        print(f"\n=== {name}")
        try:
            print(json.dumps(shape(call(path, q)), ensure_ascii=False, indent=1)[:1200])
        except Exception as e:
            print("LỖI:", e)


# ---------------- chính ----------------
def main():
    if "--probe" in sys.argv:
        return probe()
    t_start = time.time()
    wd = check_connection()
    session, done_days = pick_session(wd, ohlc("INDEX", "VNINDEX"))
    print(f"Phiên cần lấy: {session}", flush=True)
    DATA.mkdir(exist_ok=True)
    CACHE.mkdir(exist_ok=True)
    uni = json.loads((ROOT / "universe.json").read_text("utf-8"))
    errors = []

    # 1) Danh sách mã: toàn bộ cổ phiếu HOSE + mã bổ sung trong universe.json
    syms = []
    try:
        for r in instruments("STO"):
            s = r.get("symbol") or ""
            if r.get("securityGroupId") == "ST" and len(s) == 3 and s.isalpha():
                syms.append(s)
    except Exception as e:
        errors.append(f"danh sách mã HOSE: {e}")
    syms = sorted(set(syms) | {s["symbol"] for s in uni["stocks"]})
    vn30 = []
    try:
        p_ = call("/market/instruments", {"indexName": "VN30", "limit": 50})
        vn30 = sorted({r.get("symbol") for r in records(p_) if r.get("symbol")})
    except Exception as e:
        errors.append(f"danh sách VN30: {e}")
    print(f"Số mã: {len(syms)}", flush=True)

    # 2) Chỉ số: OHLC ngày + tổng hợp phiên + nến 1 phút trong phiên
    out = {"fetchedAt": datetime.now(VN).isoformat(timespec="seconds"), "session": session, "source": "DNSE OpenAPI",
           "indices": {}, "marketIndex": {}, "intraday": {}, "stocks": {}, "foreign": {}, "vp": {}, "secdef": {},
           "deriv": {}, "events": [], "vn30": vn30, "errors": errors}
    f, t = day_range(session)
    for name in uni["indices"]:
        try:
            rows = [r for r in ohlc("INDEX", name) if r[0] <= session]
            mi = market_index(name, session)
            vol_today = float((mi or {}).get("totalVolumeTraded") or 0)
            if name in ("VNINDEX", "VN30"):
                out["intraday"][name] = [r[:5] + [r[5]] for r in ohlc("INDEX", name, "1", f, t)]
                # Nến ngày của DNSE có gồm thoả thuận không? So nến ngày phiên trước với tổng nến 1 phút cùng phiên
                # (nến phút chỉ có khớp lệnh). Nếu khớp nhau -> nến ngày chỉ là khớp lệnh, dùng tổng nến phút cho hôm nay.
                try:
                    prev = [r for r in rows if r[0] < session]
                    if prev and out["intraday"][name]:
                        pf, pt = day_range(prev[-1][0])
                        m_prev = sum(r[5] or 0 for r in ohlc("INDEX", name, "1", pf, pt))
                        m_today = sum(r[5] or 0 for r in out["intraday"][name])
                        k = prev[-1][5] / m_prev if m_prev else None
                        out.setdefault("volCheck", {})[name] = {"prevDay": prev[-1][0], "prevDaily": prev[-1][5],
                                                                "prevMinuteSum": m_prev, "todayMinuteSum": m_today,
                                                                "todayTotal": vol_today}
                        if k and 0.95 <= k <= 1.05 and m_today:
                            vol_today = m_today
                            out["volCheck"][name]["used"] = "khớp lệnh (tổng nến phút)"
                        else:
                            out["volCheck"][name]["used"] = "totalVolumeTraded"
                except Exception as e:
                    errors.append(f"kiểm tra khối lượng {name}: {e}")
            if mi:
                out["marketIndex"][name] = mi
                v = float(mi["valueIndexes"])
                append_bar(rows, [session, rows[-1][4] if rows else v, float(mi.get("highestValueIndexes") or v),
                                  float(mi.get("lowestValueIndexes") or v), v, vol_today])
            out["indices"][name] = rows
        except Exception as e:
            errors.append(f"chỉ số {name}: {e}")
    if not out["indices"].get("VNINDEX"):
        sys.exit("Không lấy được VNINDEX – dừng để không ghi đè dữ liệu cũ.\n" + "\n".join(errors[:10]))

    # 3) Phái sinh VN30F1M
    try:
        out["deriv"]["VN30F1M"] = [r for r in ohlc("DERIVATIVE", "VN30F1M", "1D", int(time.time()) - 120 * 86400)
                                   if r[0] <= session]
    except Exception as e:
        errors.append(f"phái sinh: {e}")

    # 4) Cổ phiếu: OHLC ngày + nến phiên + khối ngoại + dòng tiền chủ động
    def one(sym):
        rows = [r for r in ohlc("STOCK", sym) if r[0] <= session]
        if not rows:
            return None
        if rows[-1][0] < session:
            append_bar(rows, session_bar(sym, session))
        if rows[-1][0] != session:          # mã không giao dịch trong phiên
            return {"rows": rows}
        res = {"rows": rows}
        try:
            res["foreign"] = foreign_day(sym, session)
        except Exception:
            pass
        try:
            res["vp"] = volume_profile(sym, session)
        except Exception:
            pass
        return res

    got, errs = pmap(one, syms, "cổ phiếu")
    errors += errs[:40]
    for sym, r in got.items():
        out["stocks"][sym] = r["rows"]
        if r.get("foreign"):
            out["foreign"][sym] = r["foreign"]
        if r.get("vp"):
            out["vp"][sym] = r["vp"]

    # 5) Giá tham chiếu/trần/sàn phiên tới cho 200 mã thanh khoản cao nhất
    def val20(rows):
        return sum(r[4] * r[5] for r in rows[-20:]) / 20
    liquid = sorted(out["stocks"], key=lambda s: -val20(out["stocks"][s]))
    sd, errs = pmap(secdef, liquid[:200], "giá tham chiếu")
    out["secdef"] = sd
    errors += errs[:10]

    # 6) Sự kiện quyền
    try:
        out["events"] = corporate_actions()
    except Exception as e:
        errors.append(f"sự kiện quyền: {e}")

    # 7) Lịch sử khối ngoại + dòng tiền chủ động (tải bù dần đến 20 phiên)
    hist_p = DATA / "foreign_history.json"
    hist = json.loads(hist_p.read_text("utf-8")) if hist_p.exists() else {}
    day_rec = {}
    for s in out["stocks"]:
        fr, vp = out["foreign"].get(s), out["vp"].get(s)
        if fr or vp:
            rec = {}
            if fr:
                rec["b"], rec["s"] = fr["b"], fr["s"]
            if vp:
                rec["ab"], rec["as"] = sum(x[1] for x in vp), sum(x[2] for x in vp)
            day_rec[s] = rec
    if day_rec:
        hist[session] = day_rec
    want = done_days[1:BACKFILL_DAYS]
    missing = [d for d in want if d not in hist or len(hist[d]) < 20 or "ab" not in next(iter(hist[d].values()), {})]
    todo = missing[:BACKFILL_PER_RUN]
    if todo and time.time() - t_start < 12 * 60:
        top = liquid[:BACKFILL_TOP]
        print(f"Tải bù lịch sử {len(todo)} phiên: {', '.join(todo)}", flush=True)
        for d in todo:
            def back(sym, d=d):
                rec = {}
                fr = foreign_day(sym, d)
                if fr:
                    rec["b"], rec["s"] = fr["b"], fr["s"]
                vp = volume_profile(sym, d)
                if vp:
                    rec["ab"], rec["as"] = sum(x[1] for x in vp), sum(x[2] for x in vp)
                return rec or None
            got_d, _ = pmap(back, top, f"tải bù {d}")
            if got_d:
                hist.setdefault(d, {}).update(got_d)
    keep = sorted(hist)[-260:]
    hist_p.write_text(json.dumps({k: hist[k] for k in keep}, ensure_ascii=False, separators=(",", ":")), "utf-8")

    (CACHE / "raw.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), "utf-8")
    print(f"Xong phiên {session}: {len(out['stocks'])} mã, {len(out['foreign'])} mã có khối ngoại, "
          f"{len(out['vp'])} mã có dòng tiền chủ động, {_stats['calls']} lần gọi API, "
          f"{time.time() - t_start:.0f}s, {len(errors)} cảnh báo.", flush=True)
    for e in errors[:15]:
        print("  -", e)


if __name__ == "__main__":
    main()
