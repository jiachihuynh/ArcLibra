# ArcLibra

Thư viện và trình đọc ebook offline cho Windows 10/11 và Linux. Đọc EPUB, AZW3, MOBI, PRC và PDF.

*Offline ebook library and reader for Windows 10/11 and Linux: EPUB, AZW3, MOBI, PRC, PDF.*

## Tải về

Vào trang [Releases](https://github.com/jiachihuynh/ArcLibra/releases/latest):

| Máy | File | Cách cài |
|---|---|---|
| Windows 10 (1809 trở lên), 11, 64-bit | `ArcLibra-…-windows-x64-setup.exe` | Mở file, không cần quyền quản trị |
| Windows, không muốn cài | `ArcLibra-…-windows-x64-portable.zip` | Giải nén, chạy `ArcLibra.exe` |
| Linux Mint 21+, Ubuntu 22.04+ | `arclibra_…_amd64.deb` | `sudo apt install ./arclibra_*_amd64.deb` |

File Windows chưa có chữ ký số, nên SmartScreen có thể báo "Windows protected your PC": bấm **More info → Run anyway**.
Có thể đối chiếu file tải về với `SHA256SUMS.txt`.

## Chạy từ mã nguồn (Linux, không cần sudo)

```bash
./setup.sh
```

Menu trỏ thẳng vào thư mục này, nên sửa mã nguồn xong chỉ cần đóng app rồi mở lại.

## Thư mục sách

Bấm **Thêm thư mục** để chọn nơi chứa sách; app quét lại mỗi lần mở. Muốn có sẵn một thư mục mặc định khi chạy từ mã nguồn,
ghi đường dẫn vào file `default-folder.txt` cạnh `run.sh`.

## Gửi sang Kindle

Cắm Kindle bằng cáp USB và mở khoá màn hình. App tự nhận ra Kindle, quét sách trong máy và đánh dấu tích xanh lên những cuốn đã có.
Gửi một cuốn bằng chuột phải → **Gửi sang Kindle**, gửi nhiều cuốn bằng nút **Gửi sang Kindle** trên thanh công cụ.

- AZW3, MOBI, PRC, PDF được chép nguyên file. EPUB cần [Calibre](https://calibre-ebook.com) để chuyển sang AZW3, vì Kindle không đọc được EPUB chép qua cáp.
- Bìa sách được gửi kèm để hiện ở màn hình chính của Kindle; mỗi lần cắm, app bù lại bìa còn thiếu.
- App không ghi đè hay xoá sách có sẵn trong Kindle.
- Sách được khớp theo tên file, hoặc theo tên sách và tác giả. Với Kindle đời mới (kết nối MTP) app chỉ thấy tên file, nên sách đã đổi tên có thể không được đánh dấu.

## Sửa thông tin sách

Chuột phải vào sách → **Sửa thông tin…** để đổi tên sách, tác giả, ảnh bìa, nhà xuất bản, ngày xuất bản. Thông tin mới dùng trong
app và được ghi vào bản gửi sang Kindle; file gốc trên máy giữ nguyên. Với PDF, Kindle chỉ nhận tên sách mới.

## Phím tắt

| Phím | Tác dụng |
|---|---|
| ← → PageUp/PageDown Space, lăn chuột, bấm mép trang | Lật trang |
| Ctrl+← / Ctrl+→ | Chương (hoặc trang PDF) trước, sau |
| Ctrl+F / Ctrl+T / Ctrl+D | Tìm trong sách / mục lục / đánh dấu trang |
| Ctrl + `+` `-` `0`, Ctrl+lăn chuột | Cỡ chữ, thu phóng |
| Alt+← | Quay lại sau khi bấm liên kết |
| F11 / Esc | Toàn màn hình / đóng, về thư viện |

## Dữ liệu

Tiến độ đọc, dấu trang và ảnh bìa nằm ở `~/.local/share/arclibra` (Linux) hoặc `%LOCALAPPDATA%\arclibra` (Windows). File sách không bao giờ bị sửa, di chuyển hay xoá.

## Kiến trúc

- `arclibra/formats/`: bộ đọc EPUB, MOBI/KF8 (tự viết) và PDF (poppler-glib qua ctypes). KF8 chỉ giải nén các bản ghi của chương đang mở.
- `arclibra/webreader.py`, `data/reader.js`: phần chung để hiển thị sách chữ; `webview.py` dùng WebKitGTK (Linux), `webview2.py` và `native/webview2.cpp` dùng WebView2 (Windows). Script trong sách và mọi truy cập mạng đều bị chặn.
- `arclibra/pdfview.py`: hiển thị PDF, vẽ trang ở luồng nền.
- `arclibra/library.py`, `scanner.py`: SQLite và tiến trình con đọc bìa/metadata.
- `arclibra/kindle.py`, `kindlebar.py`: nhận Kindle (ổ đĩa USB, MTP qua gvfs hoặc `native/wpd.cpp`), khớp sách, gửi sách.
  Đặt `ARCLIBRA_KINDLE` là một thư mục có thư mục con `documents` để thử mà không cần Kindle.
- `arclibra/app.py`, `shelf.py`, `sidebar.py`, `icons.py`: cửa sổ chính, kệ sách, thanh bên và biểu tượng.

Chạy test: `python3 -m unittest discover -s tests` và `python3 tests/smoke.py <thư mục ảnh chụp>` (điều khiển app thật).

Đóng gói: `packaging/build-deb.sh` cho Linux, `packaging/windows/make.ps1` cho Windows (xem [BUILD-WINDOWS.md](BUILD-WINDOWS.md)). GitHub Actions làm cả hai;
đẩy tag `v…` sẽ tạo bản phát hành.

## Giới hạn

Không mở sách có khoá DRM, KFX hay Topaz.
