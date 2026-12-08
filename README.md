# Nhịp Thị Trường – dashboard chứng khoán tự cập nhật

Trang web tĩnh lấy dữ liệu DNSE OpenAPI sau mỗi phiên, tự tính chỉ báo và viết nhận định. Chạy miễn phí trên GitHub: **GitHub Actions** lấy dữ liệu, **GitHub Pages** phục vụ trang web.

```
index.html                 ← giao diện (đọc data/dashboard.json)
universe.json              ← danh sách 100 mã theo dõi + ngành (sửa tuỳ ý)
scripts/fetch.py           ← gọi DNSE API (chỉ dùng thư viện chuẩn Python)
scripts/build.py           ← tính MA, RSI, ngành, khối ngoại, chấm điểm, nhận định
scripts/make_demo.py       ← tạo dữ liệu giả để xem thử
.github/workflows/update.yml  ← chạy 16:15 các ngày thứ Hai–thứ Sáu
.github/workflows/probe.yml   ← kiểm tra kết nối khi cần gỡ lỗi
```

## Cài đặt (khoảng 10 phút, làm trên máy tính)

1. **Tạo repo:** đăng nhập github.com → **New repository** → đặt tên, ví dụ `nhip-thi-truong`. Chọn **Public**, vì GitHub Pages miễn phí cần repo public. Key không nằm trong code nên public vẫn an toàn.
2. **Tải code lên:** giải nén file zip → trong repo bấm **Add file → Upload files** → kéo toàn bộ nội dung vào → **Commit changes**.
   - Thư mục `.github` là thư mục ẩn. Nếu máy không hiện, hãy bật xem file ẩn, hoặc tạo tay hai file workflow bằng **Add file → Create new file** với đường dẫn `.github/workflows/update.yml`.
3. **Cất key:** **Settings → Secrets and variables → Actions → New repository secret**, tạo 2 secret:
   - `DNSE_API_KEY` = API key
   - `DNSE_API_SECRET` = API secret
4. **Bật trang web:** **Settings → Pages → Source: Deploy from a branch → Branch: `main` / `(root)` → Save**. Sau 1–2 phút trang có địa chỉ `https://<tên-github>.github.io/nhip-thi-truong/`. Lúc này trang hiện **dữ liệu mẫu**.
5. **Kiểm tra kết nối:** tab **Actions** → **Kiểm tra kết nối DNSE** → **Run workflow**. Mở log và xem từng mục có dữ liệu hay báo lỗi.
6. **Chạy thật:** **Actions → Cập nhật dữ liệu → Run workflow**. Khi xong (khoảng 2–3 phút), tải lại trang và băng "DỮ LIỆU MẪU" sẽ biến mất.

Từ đó, workflow tự chạy lúc 16:15 mỗi ngày giao dịch.

## Lưu ý

- **Không** dán key vào code, vào chat hay vào issue. Nếu lỡ lộ key, hãy tạo key mới trên DNSE.
- Key phải là key **Production**. Key Sandbox không gọi được các API giá `/price/*`.
- GitHub có thể chạy trễ vài phút so với lịch. Repo không có hoạt động trong 60 ngày sẽ bị tạm dừng lịch chạy; việc workflow tự commit hằng ngày thường đủ để giữ lịch.
- Lịch sử khối ngoại chỉ có từ ngày bắt đầu chạy, vì API chỉ trả số liệu trong phiên. Biểu đồ khối ngoại và điểm "khối ngoại 20 phiên" sẽ đầy đủ sau khoảng một tháng.
- Muốn theo dõi thêm mã: thêm vào `universe.json`, gồm `symbol`, `name`, `sector`, `exchange`.
- Trước khi chia sẻ rộng, nên kiểm tra điều khoản sử dụng dữ liệu của DNSE. Phần "Mã đáng theo dõi" là bộ lọc máy, không phải khuyến nghị đầu tư.

## Chạy trên máy tính

```bash
python scripts/make_demo.py && python scripts/build.py   # xem thử bằng dữ liệu giả
export DNSE_API_KEY=... DNSE_API_SECRET=...
python scripts/fetch.py --probe                          # kiểm tra kết nối
python scripts/fetch.py && python scripts/build.py       # dữ liệu thật
python -m http.server 8000                               # mở http://localhost:8000
```
