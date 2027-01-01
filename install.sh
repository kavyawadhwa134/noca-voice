#!/bin/sh
# Installs Noca Voice: checks what it needs, builds the app on this Mac and opens it.
set -eu
cd "$(dirname "$0")"
stop() { printf '\n%s\n' "$1"; exit 1; }
[ "$(uname -s)/$(uname -m)" = "Darwin/arm64" ] || stop "Noca Voice needs a Mac with an Apple chip (M1 or newer)."
[ "$(sw_vers -productVersion | cut -d. -f1)" -ge 14 ] || stop "Noca Voice needs macOS 14 or newer."
if ! xcode-select -p >/dev/null 2>&1; then
  xcode-select --install || true
  stop "Apple's Command Line Tools are needed. Click Install in the window that opened, wait for it to finish, then run this again."
fi
found=""
for c in "$HOME/.local/bin/claude" /opt/homebrew/bin/claude /usr/local/bin/claude; do [ -x "$c" ] && found="$c" && break; done
[ -n "$found" ] || stop "Claude Code is needed. Install it from https://claude.com/claude-code, run 'claude' once to sign in, then run this again."
echo "Building Noca Voice. This takes about a minute..."
sh build.sh
open "$HOME/Applications/Noca Voice.app"
echo "Done. Hold the right Option key and talk."
