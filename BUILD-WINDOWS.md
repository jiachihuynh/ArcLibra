# Build ArcLibra trên Windows 10/11

Hướng dẫn cho người hoặc Claude Code làm việc trên máy Windows 64-bit. Mã nguồn dùng chung cho Linux và Windows.

## 1. Công cụ cần có (cài một lần)

```powershell
winget install Git.Git
winget install MSYS2.MSYS2
winget install JRSoftware.InnoSetup
```

Calibre là tuỳ chọn, chỉ cần khi gửi EPUB sang Kindle: `winget install calibre.calibre`.

## 2. Lấy mã nguồn

```powershell
git clone https://github.com/jiachihuynh/ArcLibra.git
cd ArcLibra
```

## 3. Build

```powershell
powershell -ExecutionPolicy Bypass -File packaging\windows\make.ps1
```

Script tự cài gói MSYS2 (UCRT64), biên dịch ba DLL trong `arclibra/native/`, chạy unit test, đóng gói bằng PyInstaller và tạo bộ cài.
Lần sau thêm `-SkipPackages` cho nhanh. MSYS2 không nằm ở `C:\msys64` thì thêm `-Msys2 <đường dẫn>`.

Kết quả trong `dist/`:

- `ArcLibra-<phiên bản>-windows-x64-setup.exe`: bộ cài, không cần quyền quản trị
- `ArcLibra-<phiên bản>-windows-x64-portable.zip`: bản giải nén là chạy
- `ArcLibra\ArcLibra.exe`: chạy thử ngay (cần cả thư mục, không chép riêng file exe)

## 4. Kiểm tra

Test tự động trên app thật, trong cửa sổ **MSYS2 UCRT64** tại thư mục dự án (đừng đụng chuột, phím khi đang chạy):

```bash
python tests/smoke.py shots
```

Cần thử tay, vì GitHub Actions không có thiết bị thật:

- Kindle nối như ổ USB: cắm vào, thanh Kindle hiện dưới kệ sách, sách đã có được đánh dấu tích, gửi một cuốn AZW3.
- Kindle đời mới (MTP, không hiện thành ổ đĩa): phần này ở `arclibra/native/wpd.cpp`, **chưa từng chạy với máy thật**.
- Gửi EPUB khi có Calibre và khi không có.
- Màn hình phóng to 125–150 %, hộp thoại chọn file và thư mục.

App ghi lỗi vào `%LOCALAPPDATA%\arclibra\log.txt`. Chưa có Kindle thì đặt biến môi trường `ARCLIBRA_KINDLE` là một thư mục
có thư mục con `documents` để giả lập.

## Phần riêng của Windows

| File | Việc |
|---|---|
| `arclibra/webview2.py`, `native/webview2.cpp` | Hiển thị sách bằng WebView2 |
| `arclibra/kindle.py` (`_find_windows`, `WpdKindle`), `native/wpd.cpp` | Nhận Kindle: ổ USB, MTP |
| `packaging/windows/` | Script build, PyInstaller, Inno Setup |

Khi sửa, giữ cho bản Linux vẫn chạy: `app.py` và `kindle.py` dùng chung, phân nhánh bằng `WIN`.
