#!/bin/sh
# Lets GNOME (Wayland) show the SpreadTables icon for the window started by `tauri dev`.
# The shell matches the window's app id to a desktop entry; this one is hidden from menus.
set -e
here=$(cd "$(dirname "$0")/../.." && pwd)
dir="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$dir"
cat > "$dir/org.spreadtables.SpreadTables.desktop" <<EOT
[Desktop Entry]
Type=Application
Name=SpreadTables (development)
Exec=$here/app/src-tauri/target/debug/spreadtables
Icon=$here/design/icon/png/spreadtables-256.png
StartupWMClass=org.spreadtables.SpreadTables
NoDisplay=true
EOT
update-desktop-database "$dir" 2>/dev/null || true
echo "wrote $dir/org.spreadtables.SpreadTables.desktop"
