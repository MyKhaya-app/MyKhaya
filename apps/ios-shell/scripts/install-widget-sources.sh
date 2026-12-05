#!/usr/bin/env bash
set -euo pipefail

# Installs the repo-managed native widget/plugin sources
# (apps/ios-shell/native/) into the Mac-generated ios/ Xcode project, then
# runs setup-widget-extension.rb to create/update the MyKhayaWidgets target.
# Idempotent — safe to re-run after `git pull` picks up source changes.
# Called from mac-bootstrap.sh; see docs/mobile/ios-widgets.md for the full
# picture and docs/mobile/ios-shell-mac-checklist.md for the manual
# verification checklist this feeds into.

if [ "$(uname)" != "Darwin" ]; then
  echo "ERROR: this script only runs on macOS (Xcode/xcodeproj required)." >&2
  exit 1
fi

if [ ! -d ios ]; then
  echo "ERROR: ios/ not found. Run 'npx cap add ios' first (see docs/mobile/ios-shell-mac-checklist.md)." >&2
  exit 1
fi

if ! gem list -i xcodeproj >/dev/null 2>&1; then
  echo "ERROR: the 'xcodeproj' Ruby gem is not installed. It ships with CocoaPods" >&2
  echo "       (brew install cocoapods, per docs/mobile/ios-shell-mac-checklist.md)." >&2
  echo "       If CocoaPods is installed and this still fails, run: gem install xcodeproj" >&2
  exit 1
fi

echo "== 1. Copy widget extension Swift sources =="
mkdir -p MyKhayaWidgets
rsync -a --delete native/widgets/ MyKhayaWidgets/
echo "Copied $(find MyKhayaWidgets -name '*.swift' | wc -l | tr -d ' ') Swift files into MyKhayaWidgets/"

echo "== 2. Copy main-app plugin sources (WidgetBridgePlugin, SystemSettingsPlugin, MainViewController) =="
cp native/plugin/WidgetBridgePlugin.swift ios/App/App/WidgetBridgePlugin.swift
cp native/plugin/SystemSettingsPlugin.swift ios/App/App/SystemSettingsPlugin.swift
cp native/plugin/NativePushEnvironmentPlugin.swift ios/App/App/NativePushEnvironmentPlugin.swift
cp native/plugin/NativeExternalAuthPlugin.swift ios/App/App/NativeExternalAuthPlugin.swift
cp native/plugin/AppIconPlugin.swift ios/App/App/AppIconPlugin.swift
cp native/plugin/MainViewController.swift ios/App/App/MainViewController.swift
# The shared snapshot model/store used to be copied here as loose files
# (WidgetSnapshot.swift/WidgetSnapshotStore.swift) because both the App
# target and the widget extension needed their own compiled copy. They now
# live in the MyKhayaWidgetCore local Swift Package (apps/ios-shell/native/
# WidgetCore/) instead — both targets `import MyKhayaWidgetCore` (wired by
# setup-widget-extension.rb), so there is exactly one compiled copy, and it
# can be linked by XCTest (an app extension's own compiled code cannot be
# an XCTest host — verified). Do not reintroduce loose copies here.

echo "== 3. Add WidgetBridgePlugin/SystemSettingsPlugin/MainViewController.swift to the App target =="
ruby scripts/add-app-target-sources.rb

echo "== 4. Point Main.storyboard's bridge view controller at MainViewController =="
STORYBOARD="ios/App/App/Base.lproj/Main.storyboard"
if [ -f "$STORYBOARD" ]; then
  # customModule="Capacitor" is correct for Capacitor's own CAPBridgeViewController
  # (it really lives in that framework) but wrong for MainViewController, which is
  # compiled into the App target itself — leaving it in place after swapping only
  # customClass produced "Unknown class _TtC9Capacitor18MainViewController in
  # Interface Builder file" (UIKit looked for the class in the wrong module), which
  # silently fails to load any root view controller: no crash, no bridge init, no
  # WKWebView navigation — just a black screen. customModuleProvider="target" is
  # what Xcode itself writes for a class defined in whatever target owns the file,
  # so it stays correct regardless of the target's product/module name.
  if grep -q 'customClass="MainViewController" customModule="Capacitor"' "$STORYBOARD"; then
    perl -pi -e 's/customClass="MainViewController" customModule="Capacitor"/customClass="MainViewController" customModuleProvider="target"/' "$STORYBOARD"
    echo "Fixed leftover customModule=\"Capacitor\" on MainViewController (self-healing): $STORYBOARD"
  elif grep -q 'customClass="MainViewController"' "$STORYBOARD"; then
    echo "Storyboard already uses MainViewController: $STORYBOARD"
  elif grep -q 'customClass="CAPBridgeViewController"' "$STORYBOARD"; then
    perl -pi -e 's/customClass="CAPBridgeViewController" customModule="Capacitor"/customClass="MainViewController" customModuleProvider="target"/' "$STORYBOARD"
    echo "Updated storyboard custom class to MainViewController: $STORYBOARD"
  else
    echo "WARNING: $STORYBOARD has neither CAPBridgeViewController nor MainViewController as its custom class — inspect manually." >&2
  fi
else
  echo "WARNING: $STORYBOARD not found — inspect manually (see ensure-storyboard-scene-delegate.sh)." >&2
fi

echo "== 5. Check the widget deep-link URL scheme is per-environment (see native/widgets/Shared/DeepLink.swift) =="
# The tracked Info.plist registers $(MYKHAYA_URL_SCHEME), which each build
# configuration sets (DEV mykhaya, PROD mykhaya-prod). Never write a literal
# scheme here: one literal would register the same scheme in both apps.
INFO_PLIST="ios/App/App/Info.plist"
SCHEME_VALUE=$(/usr/libexec/PlistBuddy -c "Print :CFBundleURLTypes:0:CFBundleURLSchemes:0" "$INFO_PLIST" 2>/dev/null || true)
if [ "$SCHEME_VALUE" != '$(MYKHAYA_URL_SCHEME)' ]; then
  echo "ERROR: $INFO_PLIST URL scheme is '$SCHEME_VALUE', expected \$(MYKHAYA_URL_SCHEME). Restore it from git." >&2
  exit 1
fi
echo "URL scheme comes from the build configuration: OK"

echo "== 6. Create/update the MyKhayaWidgets Xcode target, App Group, entitlements, embed phase =="
ruby scripts/setup-widget-extension.rb

echo "== 6b. Link the MyKhayaWidgetCore local Swift Package into App and MyKhayaWidgets =="
ruby scripts/link-widget-core-package.rb

echo "== 6c. Check the committed DEV/PROD shared schemes =="
ruby scripts/ensure-widget-schemes.rb

echo "== 7. Post-install entitlement audit (APNs and Sign in with Apple must survive) =="
# The App target uses separate per-configuration entitlements files
# (AppDebug.entitlements / AppRelease.entitlements) rather than a single
# App.entitlements — see docs/mobile/ios-shell-mac-checklist.md.
for ENTITLEMENTS_FILE in ios/App/App/AppDebug.entitlements ios/App/App/AppRelease.entitlements; do
  if [ -f "$ENTITLEMENTS_FILE" ]; then
    echo "-- $ENTITLEMENTS_FILE --"
    /usr/libexec/PlistBuddy -c "Print" "$ENTITLEMENTS_FILE" | grep -A2 -E 'aps-environment|application-groups|applesignin' || true
  else
    echo "WARNING: $ENTITLEMENTS_FILE not found" >&2
  fi
done

echo ""
echo "== Done. Widget sources installed. Next: open Xcode, build the MyKhaya-Dev or MyKhaya-Prod scheme, =="
echo "   then work through docs/mobile/ios-widgets.md's manual verification checklist."
