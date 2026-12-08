#!/usr/bin/env python3
"""Lấy dữ liệu cuối ngày từ DNSE OpenAPI (LightSpeed) và lưu vào data/.

Cách chạy:
    DNSE_API_KEY=... DNSE_API_SECRET=... python scripts/fetch.py
    python scripts/fetch.py --probe      # gọi thử mỗi loại 1 lần, in cấu trúc phản hồi

Chỉ dùng thư viện chuẩn của Python (không cần pip install).
Cách ký request lấy theo SDK chính thức dnse-sdk-openapi (HMAC-SHA256).
Key/secret chỉ đọc từ biến môi trường, không bao giờ được in ra.
"""
import base64, hashlib, hmac, json, os, sys, time, uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib import parse, request, error

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
BASE = os.getenv("DNSE_BASE_URL", "https://openapi.dnse.com.vn").rstrip("/")
VERSION = os.getenv("DNSE_API_VERSION", "2026-07-23")
VN = timezone(timedelta(hours=7))
HISTORY_DAYS = int(os.getenv("HISTORY_DAYS", "420"))
PAUSE = float(os.getenv("DNSE_PAUSE", "0.12"))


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


TIMEOUT = float(os.getenv("DNSE_TIMEOUT", "20"))


def call(path, query=None, retries=3, timeout=None):
    key, secret = _creds()
    url = BASE + path + ("?" + parse.urlencode(query) if query else "")
    for attempt in range(retries):
        date_value = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S %z")
        nonce = uuid.uuid4().hex
        sig = _sign(secret, "GET", path, date_value, nonce)
        req = request.Request(url, method="GET")
        req.add_header("Date", date_value)
        req.add_header("X-Signature",
                       f'Signature keyId="{key}",algorithm="hmac-sha256",'
                       f'headers="(request-target) date",signature="{sig}",nonce="{nonce}"')
        req.add_header("x-api-key", key)
        req.add_header("version", VERSION)
        req.add_header("Accept", "application/json")
        try:
            with request.urlopen(req, timeout=timeout or TIMEOUT) as r:
                body = r.read().decode("utf-8")
                time.sleep(PAUSE)
                return json.loads(body) if body else None
        except error.HTTPError as e:
            txt = e.read().decode("utf-8", "replace")[:300] if e.fp else ""
            if e.code == 429 or e.code >= 500:
                wait = float(e.headers.get("Retry-After") or 2 * (attempt + 1))
                time.sleep(min(wait, 30))
                continue
            raise DnseError(f"HTTP {e.code} {path}: {txt}")
        except (error.URLError, TimeoutError, OSError) as e:
            last = e
            time.sleep(2 * (attempt + 1))
    raise DnseError(f"Không kết nối được {path} sau {retries} lần: {last!r}")


def check_connection():
    """Gọi thử 1 lần, báo lỗi rõ ràng trong vòng ~1 phút thay vì treo."""
    print(f"Kiểm tra kết nối tới {BASE} …", flush=True)
    t0 = time.time()
    try:
        call("/market/working-dates", retries=2, timeout=15)
        print(f"  OK ({time.time() - t0:.1f}s)", flush=True)
    except DnseError as e:
        msg = str(e)
        print("  LỖI:", msg, flush=True)
        if "HTTP 401" in msg or "HTTP 403" in msg:
            sys.exit("=> DNSE từ chối key: kiểm tra lại DNSE_API_KEY / DNSE_API_SECRET (phải là key Production), "
                     "hoặc tài khoản API chưa được kích hoạt / có giới hạn IP.")
        sys.exit("=> Không kết nối được tới máy chủ DNSE từ máy này (hết thời gian chờ). "
                 "Nhiều khả năng DNSE chặn kết nối từ máy chủ nước ngoài.")


def raw_call(path, query=None):
    """Gọi 1 lần, trả (mã HTTP, cấu trúc phản hồi rút gọn) để chẩn đoán."""
    try:
        return {"q": query, "ok": True, "shape": shape(call(path, query, retries=1))}
    except Exception as e:
        return {"q": query, "ok": False, "err": str(e)[:300]}


def diagnose():
    """Chẩn đoán các API mở rộng (chạy 1 lần để xem DNSE trả gì)."""
    now = int(time.time())
    vn_now = datetime.now(VN)
    t0 = int(vn_now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    p0, p1 = t0 - 86400, t0 - 1                    # hôm qua (theo lịch, có thể là ngày nghỉ)
    w0 = t0 - 3 * 86400                             # 3 ngày gần nhất
    T = [
        ("workingDates", "/market/working-dates", None),
        ("tradingSession", "/market/trading-session", None),
        ("foreignPrevDay", "/price/HPG/foreign-trading", {"boardId": "G1", "from": p0, "to": p1}),
        ("foreign3d", "/price/HPG/foreign-trading", {"boardId": "G1", "from": w0, "to": now, "limit": 3}),
        ("mindexPrevDay", "/price/VNINDEX/market-index", {"from": p0, "to": p1}),
        ("mindex3d", "/price/VNINDEX/market-index", {"from": w0, "to": now, "limit": 3}),
        ("tradesToday", "/price/HPG/trades", {"boardId": "G1", "from": t0, "to": now, "limit": 3}),
        ("tradesPrevDay", "/price/HPG/trades", {"boardId": "G1", "from": p0, "to": p1, "limit": 3}),
        ("trades3d", "/price/HPG/trades", {"boardId": "G1", "from": w0, "to": now, "limit": 3}),
        ("tradesBig", "/price/HPG/trades", {"boardId": "G1", "from": w0, "to": now, "limit": 1000}),
        ("vpEpoch", "/price/HPG/trades/volume-profile", {"time": t0, "boardId": "G1"}),
        ("vpDate", "/price/HPG/trades/volume-profile", {"time": vn_now.strftime("%Y-%m-%d"), "boardId": "G1"}),
        ("quoteLatest", "/price/HPG/quotes/latest", {"boardId": "G1"}),
        ("quotes3d", "/price/HPG/quotes", {"boardId": "G1", "from": w0, "to": now, "limit": 2}),
        ("expected3d", "/price/HPG/expected-price", {"boardId": "G1", "from": w0, "to": now, "limit": 3}),
        ("secdef", "/price/HPG/secdef", {"boardId": "G1"}),
        ("instrAll", "/market/instruments", {"limit": 3}),
        ("instrSTO", "/market/instruments", {"marketId": "STO", "limit": 1000}),
        ("instrVN30", "/market/instruments", {"indexName": "VN30", "limit": 50}),
        ("corpActions", "/market/corporate-actions", {"page": 1, "page_size": 3}),
        ("ohlc1mIdx", "/price/ohlc", {"type": "INDEX", "symbol": "VNINDEX", "resolution": "1", "from": w0, "to": now}),
        ("ohlc5mIdx", "/price/ohlc", {"type": "INDEX", "symbol": "VNINDEX", "resolution": "5", "from": w0, "to": now}),
        ("deriv1", "/price/ohlc", {"type": "DERIVATIVE", "symbol": "VN30F1M", "resolution": "1D", "from": now - 20 * 86400, "to": now}),
        ("deriv2", "/price/ohlc", {"type": "FUTURE", "symbol": "VN30F1M", "resolution": "1D", "from": now - 20 * 86400, "to": now}),
        ("derivLatest", "/price/VN30F1M/trades/latest", None),
        ("instrDeriv", "/market/instruments", {"marketId": "DVX", "limit": 20}),
    ]
    out = {"_runAt": vn_now.isoformat(timespec="seconds")}
    for name, path, q in T:
        r = raw_call(path, q)
        if r.get("ok"):
            # đếm số phần tử thật của danh sách đầu tiên
            try:
                full = call(path, q, retries=1) if name in ("tradesBig", "instrSTO", "instrVN30") else None
                if full is not None:
                    recs = records(full)
                    r["count"] = len(recs)
                    if recs:
                        r["firstTime"], r["lastTime"] = _ts(recs[0]), _ts(recs[-1])
                    if isinstance(full, dict):
                        r["keys"] = list(full.keys())[:10]
            except Exception as e:
                r["countErr"] = str(e)[:200]
        out[name] = r
    return out

def records(payload):
    """Tìm danh sách bản ghi trong phản hồi, bất kể nó được bọc trong khóa nào."""
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if isinstance(payload, dict):
        for k in ("foreigners", "marketIndices", "prices", "data", "items", "content", "records", "result", "foreignTradings",
                  "marketIndexes", "marketIndex", "trades", "quotes"):
            v = payload.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
        for v in payload.values():
            if isinstance(v, list) and v and isinstance(v[0], dict):
                return v
        return [payload]
    return []


def ohlc(kind, symbol, days=HISTORY_DAYS):
    now = int(time.time())
    p = call("/price/ohlc", {"type": kind, "symbol": symbol, "resolution": "1D",
                             "from": now - days * 86400, "to": now + 86400})
    if not isinstance(p, dict) or "t" not in p:
        raise DnseError(f"OHLC {symbol}: phản hồi không có trường t/o/h/l/c/v")
    rows = []
    for i, t in enumerate(p.get("t") or []):
        d = datetime.fromtimestamp(int(t), VN).strftime("%Y-%m-%d")
        rows.append([d, *(float((p.get(k) or [0] * (i + 1))[i] or 0) for k in "ohlcv")])
    rows.sort()
    # gộp nến trùng ngày (nếu có)
    out = {}
    for r in rows:
        out[r[0]] = r
    return list(out.values())


def _ts(rec):
    for k in ("transactionTime", "transactTime", "time", "tradingDate", "date", "createdAt"):
        if rec.get(k):
            return str(rec[k])
    return ""


def _today_range():
    now = int(time.time())
    d0 = int(datetime.now(VN).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    return d0, now


def market_index(name):
    """Bản ghi tổng hợp mới nhất trong ngày: điểm, thanh khoản (tỷ đồng), số mã tăng/giảm."""
    d0, now = _today_range()
    recs = records(call(f"/price/{name}/market-index", {"from": d0, "to": now}))
    recs = [r for r in recs if r.get("valueIndexes")]
    return max(recs, key=_ts) if recs else None


def foreign(symbol):
    """Khối ngoại trong ngày: lấy số luỹ kế (total*) ở bản ghi mới nhất."""
    d0, now = _today_range()
    recs = records(call(f"/price/{symbol}/foreign-trading", {"from": d0, "to": now}))
    recs = [r for r in recs if r.get("totalBuyTradedAmount") is not None]
    if not recs:
        return None
    r = max(recs, key=lambda x: (_ts(x), (x.get("totalBuyTradedAmount") or 0) + (x.get("totalSellTradedAmount") or 0)))
    return {"time": _ts(r), "buyVol": r.get("totalBuyVolume") or 0, "sellVol": r.get("totalSellVolume") or 0,
            "buyVal": r.get("totalBuyTradedAmount") or 0, "sellVal": r.get("totalSellTradedAmount") or 0,
            "room": r.get("foreignerBuyPossibleQuantity")}


def latest_bar(symbol):
    """Nến hôm nay dựng từ lệnh khớp cuối (DNSE chưa đưa nến ngày vào /price/ohlc ngay sau phiên)."""
    recs = records(call(f"/price/{symbol}/trades/latest"))
    recs = [r for r in recs if r.get("matchPrice")]
    if not recs:
        return None
    g1 = [r for r in recs if r.get("boardId") == "G1"] or recs
    r = max(g1, key=lambda x: x.get("totalVolumeTraded") or 0)
    day = _ts(r)[:10]
    if len(day) != 10:
        return None
    c = float(r["matchPrice"])
    vol = float(r.get("totalVolumeTraded") or 0)
    if r.get("grossTradeAmount") and r.get("avgPrice"):      # tỷ đồng / nghìn đồng -> cổ phiếu
        vol = float(r["grossTradeAmount"]) * 1e9 / (float(r["avgPrice"]) * 1000)
    return [day, float(r.get("openPrice") or c), float(r.get("highestPrice") or c), float(r.get("lowestPrice") or c),
            c, vol]


def append_today(rows, bar):
    if bar and rows and bar[0] > rows[-1][0]:
        import math, statistics
        ref = statistics.median([r[5] for r in rows[-20:] if r[5]] or [0])
        if ref and bar[5]:
            k = round(math.log10(ref / bar[5]))           # khớp đơn vị khối lượng với nến lịch sử
            if abs(k) >= 1:
                bar[5] *= 10 ** k
        rows.append(bar)
    return rows


def shape(x, depth=0):
    """Mô tả cấu trúc JSON (không in giá trị dài) để gửi khi cần gỡ lỗi."""
    if depth > 4:
        return "…"
    if isinstance(x, dict):
        return {k: shape(v, depth + 1) for k, v in list(x.items())[:25]}
    if isinstance(x, list):
        return [shape(x[0], depth + 1), f"({len(x)} phần tử)"] if x else []
    return x if isinstance(x, (int, float, bool)) or x is None else str(x)[:40]


def probe():
    check_connection()
    now = int(time.time())
    tests = [
        ("OHLC cổ phiếu", "/price/ohlc", {"type": "STOCK", "symbol": "HPG", "resolution": "1D", "from": now - 10 * 86400, "to": now}),
        ("OHLC chỉ số", "/price/ohlc", {"type": "INDEX", "symbol": "VNINDEX", "resolution": "1D", "from": now - 10 * 86400, "to": now}),
        ("Market index", "/price/VNINDEX/market-index", {"limit": 2}),
        ("Khối ngoại", "/price/HPG/foreign-trading", {"boardId": "G1", "limit": 2}),
        ("Ngày giao dịch", "/market/working-dates", None),
    ]
    for name, path, q in tests:
        print(f"\n=== {name}  {path}")
        try:
            print(json.dumps(shape(call(path, q)), ensure_ascii=False, indent=1)[:1500])
        except Exception as e:
            print("LỖI:", e)


def main():
    if "--probe" in sys.argv:
        return probe()
    check_connection()
    uni = json.loads((ROOT / "universe.json").read_text("utf-8"))
    DATA.mkdir(exist_ok=True)
    out = {"fetchedAt": datetime.now(VN).isoformat(timespec="seconds"), "source": "DNSE OpenAPI",
           "indices": {}, "marketIndex": {}, "stocks": {}, "foreign": {}, "errors": []}

    for name in uni["indices"]:
        print(f"  chỉ số {name}", flush=True)
        try:
            out["indices"][name] = ohlc("INDEX", name)
        except Exception as e:
            out["errors"].append(f"{name} OHLC: {e}")
        try:
            mi = market_index(name)
            if mi:
                out["marketIndex"][name] = mi
                rows = out["indices"].get(name)
                if rows:
                    v = float(mi["valueIndexes"])
                    append_today(rows, [_ts(mi)[:10], rows[-1][4], float(mi.get("highestValueIndexes") or v),
                                        float(mi.get("lowestValueIndexes") or v), v, float(mi.get("totalVolumeTraded") or 0)])
        except Exception as e:
            out["errors"].append(f"{name} market-index: {e}")

    syms = [s["symbol"] for s in uni["stocks"]]
    for i, sym in enumerate(syms, 1):
        try:
            out["stocks"][sym] = ohlc("STOCK", sym)
        except Exception as e:
            out["errors"].append(f"{sym} OHLC: {e}")
        try:
            if out["stocks"].get(sym):
                append_today(out["stocks"][sym], latest_bar(sym))
        except Exception as e:
            out["errors"].append(f"{sym} giá cuối phiên: {e}")
        try:
            f = foreign(sym)
            if f:
                out["foreign"][sym] = f
        except Exception as e:
            out["errors"].append(f"{sym} khối ngoại: {e}")
        if i % 10 == 0:
            print(f"  … {i}/{len(syms)} mã", flush=True)

    if True:  # chẩn đoán API mở rộng – sẽ tắt ở bản sau
        try:
            out["debug"] = diagnose()
        except Exception as e:
            out["debug"] = {"error": str(e)[:300]}

    if not out["indices"].get("VNINDEX"):
        sys.exit("Không lấy được VNINDEX – dừng để không ghi đè dữ liệu cũ.\n" + "\n".join(out["errors"][:10]))

    (DATA / "raw.json").write_text(json.dumps(out, ensure_ascii=False), "utf-8")

    # Lưu lịch sử khối ngoại theo ngày (API chỉ trả số liệu trong phiên, nên tự tích luỹ)
    session = out["indices"]["VNINDEX"][-1][0]
    hist_p = DATA / "foreign_history.json"
    hist = json.loads(hist_p.read_text("utf-8")) if hist_p.exists() else {}
    day = {s: {"b": f["buyVal"], "s": f["sellVal"]} for s, f in out["foreign"].items()}
    if day:
        hist[session] = day
    keep = sorted(hist)[-260:]
    hist_p.write_text(json.dumps({k: hist[k] for k in keep}, ensure_ascii=False), "utf-8")

    print(f"Xong phiên {session}: {len(out['stocks'])} mã, {len(out['foreign'])} mã có khối ngoại, "
          f"{len(out['errors'])} lỗi.")
    for e in out["errors"][:15]:
        print("  -", e)


if __name__ == "__main__":
    main()
