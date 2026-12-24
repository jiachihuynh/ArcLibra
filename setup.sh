#!/bin/sh
# Đưa ArcLibra vào menu của riêng bạn, không cần sudo. App chạy thẳng từ thư mục này,
# nên chỉ phải chạy lại script khi chuyển thư mục đi chỗ khác hoặc đổi packaging/arclibra.desktop.
set -e
here=$(dirname "$(readlink -f "$0")")
data="${XDG_DATA_HOME:-$HOME/.local/share}"
mkdir -p "$HOME/.local/bin" "$data/applications" "$data/icons/hicolor/scalable/apps"
ln -sfn "$here/run.sh" "$HOME/.local/bin/arclibra"
ln -sfn "$here/arclibra/data/arclibra.svg" "$data/icons/hicolor/scalable/apps/arclibra.svg"
sed "s|^Exec=.*|Exec=\"$here/run.sh\" %F|" "$here/packaging/arclibra.desktop" > "$data/applications/arclibra.desktop"
update-desktop-database "$data/applications" 2>/dev/null || true
gtk-update-icon-cache -qft "$data/icons/hicolor" 2>/dev/null || true
echo "Xong. ArcLibra chạy từ $here"
