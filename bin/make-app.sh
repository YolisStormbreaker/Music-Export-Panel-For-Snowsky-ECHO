#!/bin/sh
# Build "Music Export Panel.app" in /Applications from the panel's icon and CLI.
# Re-run after changing the icon: ./bin/make-app.sh
set -eu

DIR="$(cd "$(dirname "$0")/.." && pwd)"
APP="/Applications/Music Export Panel.app"
ICON="$DIR/static/icon-1024.png"

[ -f "$ICON" ] || { echo "нет $ICON"; exit 1; }

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Music Export Panel</string>
  <key>CFBundleDisplayName</key><string>Music Export Panel</string>
  <key>CFBundleIdentifier</key><string>local.musicexport.panel</string>
  <key>CFBundleVersion</key><string>1.0</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>launch</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>LSUIElement</key><false/>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
PLIST

cat > "$APP/Contents/MacOS/launch" <<LAUNCH
#!/bin/sh
# The app is the server: it serves until the app quits, then the port is free.
exec "$DIR/bin/music-export" serve
LAUNCH
chmod +x "$APP/Contents/MacOS/launch"

# .icns from the 1024 png, through an iconset
TMP="$(mktemp -d)"
mkdir -p "$TMP/AppIcon.iconset"
for size in 16 32 64 128 256 512; do
  sips -z $size $size "$ICON" --out "$TMP/AppIcon.iconset/icon_${size}x${size}.png" >/dev/null
  dbl=$((size * 2))
  sips -z $dbl $dbl "$ICON" --out "$TMP/AppIcon.iconset/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$TMP/AppIcon.iconset" -o "$APP/Contents/Resources/AppIcon.icns"
rm -rf "$TMP"

# let Launch Services notice the new bundle
touch "$APP"
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister \
  -f "$APP" >/dev/null 2>&1 || true

echo "готово: $APP"
