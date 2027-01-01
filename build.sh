#!/bin/sh
# Builds Noca Voice and installs it in ~/Applications.
set -eu
cd "$(dirname "$0")"
b=$(mktemp -d); app="$b/Noca Voice.app"; c="$app/Contents"
mkdir -p "$c/MacOS" "$c/Resources" "$b/i.iconset" "$HOME/Applications"
# Some Command Line Tools installs have a stale duplicate module map; hide it for this build only.
m=/Library/Developer/CommandLineTools/usr/include/swift; fix=""
if [ -f "$m/module.modulemap" ] && [ -f "$m/bridging.modulemap" ]; then
  : > "$b/empty.modulemap"
  printf '{"version":0,"case-sensitive":false,"roots":[{"type":"file","name":"%s","external-contents":"%s"}]}' \
    "$m/module.modulemap" "$b/empty.modulemap" > "$b/fix.yaml"
  fix="-vfsoverlay $b/fix.yaml -Xcc -ivfsoverlay -Xcc $b/fix.yaml"
fi
swiftc $fix -O -swift-version 5 -target arm64-apple-macos14.0 main.swift -o "$c/MacOS/NocaVoice"
cp noca_tools.py "$c/Resources/"
swiftc $fix icon.swift -o "$b/icon" && "$b/icon" "$b/i.png"
for s in 16 32 128 256 512; do
  sips -z $s $s "$b/i.png" --out "$b/i.iconset/icon_${s}x${s}.png" >/dev/null
  sips -z $((s*2)) $((s*2)) "$b/i.png" --out "$b/i.iconset/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$b/i.iconset" -o "$c/Resources/icon.icns"
cat > "$c/Info.plist" <<'P'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>Noca Voice</string>
<key>CFBundleIdentifier</key><string>local.noca.voice</string>
<key>CFBundleExecutable</key><string>NocaVoice</string>
<key>CFBundleIconFile</key><string>icon</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>4.2</string>
<key>CFBundleVersion</key><string>9</string>
<key>LSUIElement</key><true/>
<key>NSMicrophoneUsageDescription</key><string>Noca Voice listens for tasks while you have it turned on.</string>
<key>NSSpeechRecognitionUsageDescription</key><string>Noca Voice turns what you say into tasks.</string>
<key>NSAppleEventsUsageDescription</key><string>Noca Voice opens tabs in Safari and reads pages you ask about.</string>
<key>LSMinimumSystemVersion</key><string>14.0</string>
</dict></plist>
P
# A real signing identity keeps your permissions across rebuilds; otherwise sign ad hoc.
id=$(security find-identity -v -p codesigning | awk '/^ *1\)/{print $2}')
/usr/bin/perl -e 'alarm 20; exec @ARGV' codesign --force --timestamp=none --sign "${id:--}" "$app" || codesign --force --sign - "$app"
codesign --verify --strict "$app"
rm -rf "$HOME/Applications/Noca Voice.app"
ditto "$app" "$HOME/Applications/Noca Voice.app"
rm -rf "$b"
echo "Installed $HOME/Applications/Noca Voice.app"
