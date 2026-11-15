#!/bin/zsh
# Builds dist/Telugu Voice Prompt.app (the menu-bar app). Re-run only if the wrapper changes:
# Python changes in menubar/ take effect on the next app start without rebuilding.
# Note: a rebuilt app is a "new" app to macOS, so it asks for permissions again.
set -euo pipefail
ROOT="${0:A:h}"
APP="$ROOT/dist/Telugu Voice Prompt.app"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$ROOT/menubar/bundle/Info.plist" "$APP/Contents/"
clang -O2 -Wall -fobjc-arc -framework Cocoa -DTVP_ROOT="\"$ROOT\"" \
  -o "$APP/Contents/MacOS/telugu-voice-prompt" "$ROOT/menubar/bundle/launcher.m"
if [[ -f "$ROOT/menubar/bundle/AppIcon.icns" ]]; then cp "$ROOT/menubar/bundle/AppIcon.icns" "$APP/Contents/Resources/"; fi
codesign --force --sign - "$APP"
echo "built: $APP"
