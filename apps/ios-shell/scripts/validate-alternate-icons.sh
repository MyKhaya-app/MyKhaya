#!/usr/bin/env bash
# Mac acceptance gate for the iOS alternate (seasonal) app icons.
# See docs/mobile/ios-alternate-icons.md for when and how to run it.
#
#   bash apps/ios-shell/scripts/validate-alternate-icons.sh <approved-commit-sha> [--no-device]
#
# Run it after native source installation (mac-bootstrap.sh or
# install-widget-sources.sh). It:
#   1. refuses to build unless the checkout is exactly the approved commit,
#      the working tree is clean (no staged, unstaged or untracked change),
#      the installed native sources match their canonical copies, and the
#      alternate-icon configuration and plugin registration are present;
#   2. builds MyKhaya-Dev (Debug-Dev, Release-Dev) and MyKhaya-Prod
#      (Debug-Prod, Release-Prod) for the simulator, and MyKhaya-Dev
#      (Debug-Dev) for a device, each into its own log, accepting a build
#      only when xcodebuild exits 0, reports BUILD SUCCEEDED and produced a
#      fresh App.app. Nothing is archived, exported, uploaded or installed;
#   3. asserts the compiled metadata of every successful build against the
#      environment values in ios/App/Config (bundle ID, display name, URL
#      scheme, primary and alternate icons, compiled icon assets, widget
#      bundle ID) and, for the signed device build, the app and widget
#      entitlements;
#   4. requires the working tree to be unchanged afterwards.
#
# Exit status: 0 every mandatory check passed; 1 a build, metadata or
# post-build integrity check failed; 2 a pre-build integrity check failed
# (nothing was built); 3 everything run passed but the device build was
# skipped (--no-device), so entitlements were not validated.
#
# A pass proves compilation and compiled metadata only. Whether the icon
# appears and switches on a device is the manual checklist in the doc.
#
# Overridable for the script tests (src/validate-alternate-icons.test.ts):
#   MYKHAYA_ICON_WORK  output folder (default ~/mykhaya-icon-validation)
#   PLISTBUDDY         PlistBuddy path (default /usr/libexec/PlistBuddy)
set -euo pipefail

usage() { echo "usage: $0 <approved-40-char-commit-sha> [--no-device]" >&2; exit 2; }
[ $# -ge 1 ] || usage
APPROVED=$1
DEVICE=yes
if [ "${2:-}" = "--no-device" ]; then DEVICE=no; elif [ -n "${2:-}" ]; then usage; fi
printf '%s\n' "$APPROVED" | grep -Eq '^[0-9a-f]{40}$' || usage

WORK=${MYKHAYA_ICON_WORK:-$HOME/mykhaya-icon-validation}
DD="$WORK/dd"
LOGS="$WORK/logs"
PLISTBUDDY=${PLISTBUDDY:-/usr/libexec/PlistBuddy}
ALT_ICON=AppIcon-Christmas
PRIMARY_ICON=AppIcon

ROOT=$(git rev-parse --show-toplevel)
SHELL_DIR="$ROOT/apps/ios-shell"
CONFIG_DIR="$SHELL_DIR/ios/App/Config"
mkdir -p "$LOGS"
for f in integrity.txt compilation.txt metadata.txt optional.txt asset-warnings.txt summary.txt; do : > "$LOGS/$f"; done

FAILED=0
note() { printf '%s\n' "$2" | tee -a "$LOGS/$1"; }
pass() { note "$1" "PASS  $2"; }
fail() { note "$1" "FAIL  $2"; FAILED=1; }

env_setting() {
  # env_setting <file> <name>: a value from an xcconfig file
  sed -n "s/^$2 *= *\([^ ]*\).*/\1/p" "$CONFIG_DIR/$1" | head -1 | tr -d '\r'
}

# ---------------------------------------------------------------- 1. integrity
echo "== 1. Repository integrity (before building)"
INTEGRITY_OK=1
ifail() { fail integrity.txt "$1"; INTEGRITY_OK=0; }

for tool in xcodebuild xcrun codesign git; do
  command -v "$tool" > /dev/null 2>&1 && pass integrity.txt "tool available: $tool" || ifail "tool missing: $tool"
done
[ -x "$PLISTBUDDY" ] && pass integrity.txt "tool available: PlistBuddy" || ifail "tool missing: $PLISTBUDDY"

HEAD_SHA=$(git -C "$ROOT" rev-parse HEAD)
[ "$HEAD_SHA" = "$APPROVED" ] && pass integrity.txt "HEAD is the approved commit $APPROVED" \
  || ifail "HEAD is $HEAD_SHA, not the approved commit $APPROVED"

DIRTY=$(git -C "$ROOT" status --porcelain --untracked-files=all)
if [ -z "$DIRTY" ]; then
  pass integrity.txt "working tree clean (no staged, unstaged or untracked changes)"
else
  ifail "working tree not clean before validation:"
  printf '%s\n' "$DIRTY" | sed 's/^/        /' | tee -a "$LOGS/integrity.txt"
fi

for name in MainViewController WidgetBridgePlugin SystemSettingsPlugin NativePushEnvironmentPlugin NativeExternalAuthPlugin AppIconPlugin; do
  if cmp -s "$SHELL_DIR/native/plugin/$name.swift" "$SHELL_DIR/ios/App/App/$name.swift"; then
    pass integrity.txt "installed $name.swift matches native/plugin"
  else
    ifail "installed $name.swift differs from (or is missing beside) native/plugin/$name.swift"
  fi
done

PBX="$SHELL_DIR/ios/App/App.xcodeproj/project.pbxproj"
count() { grep -c "$1" "$2" 2> /dev/null || true; }
n=$(count "ASSETCATALOG_COMPILER_ALTERNATE_APPICON_NAMES = \"$ALT_ICON\";" "$PBX")
[ "$n" = 4 ] && pass integrity.txt "alternate icon listed in all 4 App configurations" \
  || ifail "alternate icon listed in $n App configurations, expected 4"
n=$(count "ASSETCATALOG_COMPILER_APPICON_NAME = $PRIMARY_ICON;" "$PBX")
[ "$n" -ge 4 ] && pass integrity.txt "primary icon $PRIMARY_ICON set in the App configurations" \
  || ifail "primary icon $PRIMARY_ICON set in $n configurations, expected at least 4"
n=$(count "AppIconPlugin.swift in Sources" "$PBX")
[ "$n" = 2 ] && pass integrity.txt "AppIconPlugin.swift compiled by the App target" \
  || ifail "AppIconPlugin.swift in Sources: $n entries, expected 2"
n=$(count "registerPluginInstance(AppIconPlugin())" "$SHELL_DIR/ios/App/App/MainViewController.swift")
[ "$n" = 1 ] && pass integrity.txt "AppIconPlugin registered in MainViewController" \
  || ifail "AppIconPlugin registration found $n times, expected 1"
SET="$SHELL_DIR/ios/App/App/Assets.xcassets/$ALT_ICON.appiconset"
for f in Contents.json MyKhaya-AppIcon-Christmas-1024.png MyKhaya-AppIcon-Christmas-Dark-1024.png; do
  [ -s "$SET/$f" ] && pass integrity.txt "asset set file present: $f" || ifail "asset set file missing: $f"
done

{
  echo "HEAD $HEAD_SHA"
  sw_vers 2>&1 || true
  xcodebuild -version 2>&1 || true
  xcodebuild -showsdks 2>&1 | grep -i iphone || true
  node -v 2>&1 || true
  pnpm -v 2>&1 || true
} > "$LOGS/environment.txt"

if [ "$INTEGRITY_OK" != 1 ]; then
  echo
  echo "Repository integrity FAILED: nothing was built. See $LOGS/integrity.txt"
  exit 2
fi

# ---------------------------------------------------------------- 2. builds
echo "== 2. Compilation (separate logs; no archive, export, upload or install)"
: > "$LOGS/built.txt"
build() {
  # build <scheme> <configuration> <sim|device>
  local scheme=$1 config=$2 kind=$3 label product dest status marker
  label="$config-$kind"
  if [ "$kind" = sim ]; then
    dest='generic/platform=iOS Simulator'
    product="${DD:?}/Build/Products/$config-iphonesimulator/App.app"
  else
    dest='generic/platform=iOS'
    product="${DD:?}/Build/Products/$config-iphoneos/App.app"
  fi
  rm -rf "${product:?}"
  marker="$LOGS/.start-$label"
  touch "$marker"
  set +e
  if [ "$kind" = sim ]; then
    xcodebuild -project "$SHELL_DIR/ios/App/App.xcodeproj" -scheme "$scheme" -configuration "$config" \
      -sdk iphonesimulator -destination "$dest" -derivedDataPath "$DD" \
      -disableAutomaticPackageResolution -onlyUsePackageVersionsFromResolvedFile \
      build > "$LOGS/build-$label.log" 2>&1
  else
    xcodebuild -project "$SHELL_DIR/ios/App/App.xcodeproj" -scheme "$scheme" -configuration "$config" \
      -destination "$dest" -allowProvisioningUpdates -derivedDataPath "$DD" \
      -disableAutomaticPackageResolution -onlyUsePackageVersionsFromResolvedFile \
      build > "$LOGS/build-$label.log" 2>&1
  fi
  status=$?
  set -e
  if [ "$status" -ne 0 ]; then
    fail compilation.txt "$label: xcodebuild exited $status (log: build-$label.log)"
  elif ! grep -q '\*\* BUILD SUCCEEDED \*\*' "$LOGS/build-$label.log"; then
    fail compilation.txt "$label: no BUILD SUCCEEDED in build-$label.log"
  elif [ ! -d "$product" ] || [ -z "$(find "$product" -maxdepth 0 -newer "$marker")" ]; then
    fail compilation.txt "$label: no freshly built App.app at $product"
  else
    pass compilation.txt "$label: built $product"
    printf '%s %s %s\n' "$label" "$config" "$product" >> "$LOGS/built.txt"
  fi
}
build MyKhaya-Dev Debug-Dev sim
build MyKhaya-Dev Release-Dev sim
build MyKhaya-Prod Debug-Prod sim
build MyKhaya-Prod Release-Prod sim
if [ "$DEVICE" = yes ]; then
  build MyKhaya-Dev Debug-Dev device
else
  note compilation.txt "SKIP  Debug-Dev-device: --no-device given (entitlements will not be validated)"
fi

# Reported, never a pass/fail on their own: Xcode wording varies by version.
grep -hiE '(warning|error).*(appicon|app icon|asset|xcassets|actool|icon)' "$LOGS"/build-*.log 2> /dev/null \
  | sort -u > "$LOGS/asset-warnings.txt" || true
[ -s "$LOGS/asset-warnings.txt" ] || echo "none found" > "$LOGS/asset-warnings.txt"

# ---------------------------------------------------------------- 3. metadata
echo "== 3. Compiled metadata (successful, freshly built products only)"
pb() { "$PLISTBUDDY" -c "Print :$1" "$2" 2> /dev/null; }
expect() {
  # expect <label> <what> <actual> <expected>
  if [ "$3" = "$4" ]; then pass metadata.txt "$1: $2 = $4"; else fail metadata.txt "$1: $2 is '$3', expected '$4'"; fi
}

while read -r label config app; do
  case "$config" in
    *-Dev) envfile=Environment-Dev.xcconfig ;;
    *-Prod) envfile=Environment-Prod.xcconfig ;;
  esac
  bundle=$(env_setting "$envfile" MYKHAYA_APP_BUNDLE_ID)
  display=$(env_setting "$envfile" MYKHAYA_DISPLAY_NAME)
  scheme=$(env_setting "$envfile" MYKHAYA_URL_SCHEME)
  group=$(env_setting "$envfile" MYKHAYA_APP_GROUP)
  apns=$(env_setting "$config.xcconfig" MYKHAYA_APNS_BUILD_ENVIRONMENT)
  info="$app/Info.plist"
  if [ ! -f "$info" ]; then fail metadata.txt "$label: Info.plist missing, metadata not inspected"; continue; fi

  expect "$label" CFBundleIdentifier "$(pb CFBundleIdentifier "$info" || true)" "$bundle"
  expect "$label" CFBundleDisplayName "$(pb CFBundleDisplayName "$info" || true)" "$display"
  expect "$label" "URL scheme" "$(pb CFBundleURLTypes:0:CFBundleURLSchemes:0 "$info" || true)" "$scheme"
  expect "$label" "primary icon" "$(pb CFBundleIcons:CFBundlePrimaryIcon:CFBundleIconName "$info" || true)" "$PRIMARY_ICON"

  if pb "CFBundleIcons:CFBundleAlternateIcons:$ALT_ICON" "$info" > /dev/null; then
    pass metadata.txt "$label: CFBundleAlternateIcons contains $ALT_ICON"
    altname=$(pb "CFBundleIcons:CFBundleAlternateIcons:$ALT_ICON:CFBundleIconName" "$info" || true)
    if [ -n "$altname" ]; then
      expect "$label" "$ALT_ICON CFBundleIconName" "$altname" "$ALT_ICON"
    else
      note optional.txt "INFO  $label: $ALT_ICON entry has no CFBundleIconName (older Xcode format; the entry itself is present)"
    fi
  else
    fail metadata.txt "$label: CFBundleAlternateIcons has no $ALT_ICON entry"
  fi

  # Compiled asset evidence: either form Xcode may emit counts.
  evidence=""
  if [ -f "$app/Assets.car" ] && xcrun assetutil --info "$app/Assets.car" 2> /dev/null \
       | grep -Eq "\"(Name|RenditionName)\" *: *\"$ALT_ICON"; then
    evidence="Assets.car renditions named $ALT_ICON"
  fi
  if ls "$app"/"$ALT_ICON"*.png > /dev/null 2>&1; then
    evidence="${evidence:+$evidence; }loose $ALT_ICON*.png files in the bundle"
  fi
  if [ -n "$evidence" ]; then
    pass metadata.txt "$label: compiled $ALT_ICON assets present ($evidence)"
  else
    fail metadata.txt "$label: no compiled $ALT_ICON assets (neither Assets.car renditions nor bundle PNGs)"
  fi

  expect "$label" "widget CFBundleIdentifier" \
    "$(pb CFBundleIdentifier "$app/PlugIns/MyKhayaWidgets.appex/Info.plist" || true)" "$bundle.widgets"

  # Optional: generated only when Xcode emits iPad icon variants.
  if pb "CFBundleIcons~ipad:CFBundleAlternateIcons:$ALT_ICON" "$info" > /dev/null; then
    note optional.txt "INFO  $label: iPad alternate icon entry present"
  else
    note optional.txt "INFO  $label: no iPad alternate icon entry (optional: depends on the iPad variants Xcode generates; acceptance is on iPhone)"
  fi

  case "$label" in
    *-device)
      for target in app widget; do
        if [ "$target" = app ]; then bin="$app"; else bin="$app/PlugIns/MyKhayaWidgets.appex"; fi
        ent="$LOGS/entitlements-$label-$target.plist"
        if ! codesign -d --entitlements :- "$bin" > "$ent" 2> /dev/null || [ ! -s "$ent" ]; then
          fail metadata.txt "$label: could not read $target entitlements"
          continue
        fi
        expect "$label" "$target App Group" "$(pb com.apple.security.application-groups:0 "$ent" || true)" "$group"
        if [ "$target" = app ]; then
          expect "$label" "aps-environment" "$(pb aps-environment "$ent" || true)" "$apns"
          expect "$label" "Sign in with Apple" "$(pb com.apple.developer.applesignin:0 "$ent" || true)" "Default"
        fi
      done
      ;;
  esac
done < "$LOGS/built.txt"
[ -s "$LOGS/metadata.txt" ] || note metadata.txt "(no successful build to inspect)"

# ---------------------------------------------------------------- 4. after
echo "== 4. Repository integrity (after building)"
AFTER=$(git -C "$ROOT" status --porcelain --untracked-files=all)
if [ -z "$AFTER" ]; then
  pass integrity.txt "working tree unchanged after the builds"
else
  fail integrity.txt "working tree changed during validation (not discarded; review it):"
  printf '%s\n' "$AFTER" | sed 's/^/        /' | tee -a "$LOGS/integrity.txt"
fi
[ "$(git -C "$ROOT" rev-parse HEAD)" = "$APPROVED" ] && pass integrity.txt "HEAD still $APPROVED" \
  || fail integrity.txt "HEAD moved during validation"

# ---------------------------------------------------------------- summary
section() {
  local title=$1 file=$2 total failed
  total=$(grep -cE '^(PASS|FAIL)' "$LOGS/$file" || true)
  failed=$(grep -c '^FAIL' "$LOGS/$file" || true)
  echo "$title: $((total - failed)) passed, $failed failed"
  grep '^FAIL' "$LOGS/$file" | sed 's/^/  /' || true
}
{
  echo "MyKhaya alternate icon validation for $APPROVED"
  section "Repository integrity" integrity.txt
  section "Compilation" compilation.txt
  grep '^SKIP' "$LOGS/compilation.txt" | sed 's/^/  /' || true
  section "Compiled metadata" metadata.txt
  echo "Asset warnings (reported, not judged):"
  sed 's/^/  /' "$LOGS/asset-warnings.txt"
  echo "Optional / informational:"
  sed 's/^/  /' "$LOGS/optional.txt"
  echo "Remaining manual validation: the physical-device checklist in docs/mobile/ios-alternate-icons.md"
  echo "(a pass here proves compilation and compiled metadata only)."
  if [ "$FAILED" != 0 ]; then
    echo "RESULT: FAILED"
  elif [ "$DEVICE" = no ]; then
    echo "RESULT: INCOMPLETE (device build skipped; entitlements not validated)"
  else
    echo "RESULT: PASSED"
  fi
  echo "Logs: $LOGS"
} | tee "$LOGS/summary.txt"

if [ "$FAILED" != 0 ]; then exit 1; fi
if [ "$DEVICE" = no ]; then exit 3; fi
exit 0
