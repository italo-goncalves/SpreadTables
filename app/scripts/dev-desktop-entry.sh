#!/bin/sh
# Desktop integration for the development build (`tauri dev`), for the current user:
# - a desktop entry, so GNOME (Wayland) shows the SpreadTables icon for its window (the
#   shell matches the window's app id to an entry; this one is hidden from menus);
# - the .stb board file type (application/x-spreadtables) with an icon, opened by
#   SpreadTables when double-clicked. A second launch hands its files to the window that
#   is already open, as new tabs.
# The development binary loads its interface from the Vite dev server, so double-clicked
# boards open when `tauri dev` (or `npm run dev`) is running.
set -e
here=$(cd "$(dirname "$0")/../.." && pwd)
data="${XDG_DATA_HOME:-$HOME/.local/share}"

mkdir -p "$data/applications" "$data/mime/packages" "$data/icons/hicolor/256x256/mimetypes"
cat > "$data/applications/org.spreadtables.SpreadTables.desktop" <<EOT
[Desktop Entry]
Type=Application
Name=SpreadTables (development)
Exec=$here/app/src-tauri/target/debug/spreadtables %F
Icon=$here/design/icon/png/spreadtables-256.png
MimeType=application/x-spreadtables;
StartupWMClass=org.spreadtables.SpreadTables
NoDisplay=true
EOT
cp "$here/app/src-tauri/mime/spreadtables.xml" "$data/mime/packages/spreadtables.xml"
cp "$here/design/icon/png/spreadtables-256.png" "$data/icons/hicolor/256x256/mimetypes/application-x-spreadtables.png"

update-mime-database "$data/mime" 2>/dev/null || true
update-desktop-database "$data/applications" 2>/dev/null || true
gtk-update-icon-cache -f -t "$data/icons/hicolor" 2>/dev/null || true
xdg-mime default org.spreadtables.SpreadTables.desktop application/x-spreadtables 2>/dev/null || true
echo "wrote $data/applications/org.spreadtables.SpreadTables.desktop and the .stb file type"
