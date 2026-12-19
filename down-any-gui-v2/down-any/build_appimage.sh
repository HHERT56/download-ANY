#!/usr/bin/env bash
set -euo pipefail

echo "=== Building standalone single-file 'down any.AppImage' ==="
python3 -m pip install --upgrade pyinstaller

# Build single binary from down_any.py
pyinstaller --onefile --windowed --name "down any" down_any.py

APPDIR="DownAny.AppDir"
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/bin"
cp "dist/down any" "$APPDIR/usr/bin/down-any"
chmod +x "$APPDIR/usr/bin/down-any"

# Bundle available core CLI tools inside the single AppImage so it works out of the box
for tool in aria2c curl wget git ffmpeg ffprobe yt-dlp node deno; do
  if command -v "$tool" >/dev/null 2>&1; then
    cp -L "$(command -v "$tool")" "$APPDIR/usr/bin/$tool" || true
    chmod +x "$APPDIR/usr/bin/$tool" || true
  fi
done

cat > "$APPDIR/AppRun" <<'EOF'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
export APPDIR="$HERE"
export PATH="$HERE/usr/bin:$PATH"
exec "$HERE/usr/bin/down-any" "$@"
EOF
chmod +x "$APPDIR/AppRun"

cat > "$APPDIR/down-any.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=down any
Exec=down-any
Icon=down-any
Categories=Network;Utility;
EOF

cat > "$APPDIR/down-any.svg" <<'EOF'
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <rect width="128" height="128" rx="20" fill="#14110b"/>
  <circle cx="64" cy="46" r="32" fill="#e6b83c"/>
  <rect x="56" y="54" width="16" height="58" rx="4" fill="#b88926"/>
</svg>
EOF

if ! command -v appimagetool >/dev/null 2>&1; then
  echo "Downloading appimagetool..."
  curl -fsSL "https://github.com/AppImage/AppImageKit/releases/download/continuous/appimagetool-x86_64.AppImage" -o appimagetool
  chmod +x appimagetool
  ./appimagetool "$APPDIR" "down any.AppImage"
else
  appimagetool "$APPDIR" "down any.AppImage"
fi

echo "Done! Single standalone file created: down any.AppImage"
