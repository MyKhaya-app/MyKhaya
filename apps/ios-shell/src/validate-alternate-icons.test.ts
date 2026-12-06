import { spawnSync } from "node:child_process";
import { appendFileSync, chmodSync, copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { delimiter, dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { afterEach, describe, expect, it } from "vitest";

// SCRIPT TESTS ONLY. These run scripts/validate-alternate-icons.sh against a
// throwaway git repository built from the committed project files, with
// stubbed xcodebuild, PlistBuddy, xcrun and codesign. They prove the
// script's checks and failure propagation; they are NOT Xcode validation
// and say nothing about whether the app compiles or the icon works.

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const SCRIPT = join(ROOT, "scripts", "validate-alternate-icons.sh");
// Git for Windows' sh is bash; elsewhere use bash directly.
const SHELL = process.platform === "win32" ? "sh" : "bash";
const shellAvailable =
  spawnSync(SHELL, ["-c", "set -o pipefail && exit 0"]).status === 0 && spawnSync("git", ["--version"]).status === 0;

const PLUGINS = [
  "MainViewController",
  "WidgetBridgePlugin",
  "SystemSettingsPlugin",
  "NativePushEnvironmentPlugin",
  "NativeExternalAuthPlugin",
  "AppIconPlugin",
];

const XCODEBUILD = `#!/usr/bin/env bash
# Stub. Behaviour per configuration comes from STUB_* variables.
echo "xcodebuild $*" >> "$STUB_CALLS"
case "$*" in *-version*) echo "Xcode STUB"; exit 0;; *-showsdks*) echo "iOS STUB SDK"; exit 0;; esac
arg() { local want=$1; shift; while [ $# -gt 0 ]; do [ "$1" = "$want" ] && { echo "$2"; return; }; shift; done; }
config=$(arg -configuration "$@"); dd=$(arg -derivedDataPath "$@")
case "$*" in *iphonesimulator*) product="$dd/Build/Products/$config-iphonesimulator/App.app";; *) product="$dd/Build/Products/$config-iphoneos/App.app";; esac
if [ "$config" = "\${STUB_FAIL:-}" ]; then echo "error: stubbed compile failure"; echo "** BUILD FAILED **"; exit 65; fi
case "$config" in
  *-Dev) bundle=app.mykhaya.mobile; display=MyKhaya-Dev; scheme=mykhaya;;
  *) bundle=app.mykhaya.mobile.prod; display=MyKhaya; scheme=mykhaya-prod;;
esac
[ "$config" = "\${STUB_BAD_BUNDLE:-}" ] && bundle=app.mykhaya.mobile.wrong
[ "$config" = "\${STUB_BAD_SCHEME:-}" ] && scheme=mykhaya-wrong
mkdir -p "$product/PlugIns/MyKhayaWidgets.appex"
# Keep the fake product strictly newer than the script's marker even on
# filesystems with coarse timestamp resolution.
sleep 1
touch "$product"
{
  echo "CFBundleIdentifier=$bundle"
  echo "CFBundleDisplayName=$display"
  echo "CFBundleURLTypes:0:CFBundleURLSchemes:0=$scheme"
  echo "CFBundleIcons:CFBundlePrimaryIcon:CFBundleIconName=AppIcon"
  if [ "$config" != "\${STUB_NO_ALT:-}" ]; then
    echo "CFBundleIcons:CFBundleAlternateIcons:AppIcon-Christmas=Dict"
    echo "CFBundleIcons:CFBundleAlternateIcons:AppIcon-Christmas:CFBundleIconName=AppIcon-Christmas"
  fi
} > "$product/Info.plist"
echo "CFBundleIdentifier=$bundle.widgets" > "$product/PlugIns/MyKhayaWidgets.appex/Info.plist"
if [ "$config" != "\${STUB_NO_ASSET:-}" ]; then echo '"Name" : "AppIcon-Christmas"' > "$product/Assets.car"; else echo '"Name" : "AppIcon"' > "$product/Assets.car"; fi
[ -n "\${STUB_TOUCH:-}" ] && echo "changed by the build" >> "$STUB_TOUCH"
echo "warning: stubbed AppIcon-Christmas asset warning"
echo "** BUILD SUCCEEDED **"
`;

// Reads the stub "plists" above (KEY=VALUE lines, KEY a PlistBuddy path).
const PLISTBUDDY = `#!/usr/bin/env bash
key=\${2#Print :}
line=$(grep -m1 "^$key=" "$3") || exit 1
echo "\${line#*=}"
`;
const XCRUN = `#!/usr/bin/env bash
[ "$1" = assetutil ] && [ "$2" = --info ] && cat "$3"
`;
const CODESIGN = `#!/usr/bin/env bash
bin="\${@: -1}"
case "$bin" in *Dev-iphoneos*) group=group.app.mykhaya.mobile;; *) group=group.app.mykhaya.mobile.prod;; esac
echo "com.apple.security.application-groups:0=$group"
case "$bin" in *.appex) ;; *) echo "aps-environment=development"; echo "com.apple.developer.applesignin:0=Default";; esac
`;

const temps: string[] = [];
afterEach(() => {
  for (const dir of temps.splice(0)) rmSync(dir, { recursive: true, force: true });
});

function git(cwd: string, ...args: string[]) {
  const result = spawnSync("git", ["-c", "user.name=test", "-c", "user.email=test@example.invalid", ...args], { cwd, encoding: "utf8" });
  if (result.status !== 0) throw new Error(`git ${args.join(" ")}: ${result.stderr}`);
  return result.stdout.trim();
}

function copy(from: string, to: string) {
  mkdirSync(dirname(to), { recursive: true });
  copyFileSync(from, to);
}

/** A throwaway repository holding the committed iOS project files the script checks. */
function fixture() {
  const base = mkdtempSync(join(tmpdir(), "mk-alt-icons-"));
  temps.push(base);
  const repo = join(base, "repo");
  const shell = join(repo, "apps", "ios-shell");
  for (const name of readdirSync(join(ROOT, "ios", "App", "Config"))) {
    copy(join(ROOT, "ios", "App", "Config", name), join(shell, "ios", "App", "Config", name));
  }
  copy(join(ROOT, "ios", "App", "App.xcodeproj", "project.pbxproj"), join(shell, "ios", "App", "App.xcodeproj", "project.pbxproj"));
  for (const name of PLUGINS) {
    copy(join(ROOT, "native", "plugin", `${name}.swift`), join(shell, "native", "plugin", `${name}.swift`));
    copy(join(ROOT, "ios", "App", "App", `${name}.swift`), join(shell, "ios", "App", "App", `${name}.swift`));
  }
  const set = join(shell, "ios", "App", "App", "Assets.xcassets", "AppIcon-Christmas.appiconset");
  copy(join(ROOT, "ios", "App", "App", "Assets.xcassets", "AppIcon-Christmas.appiconset", "Contents.json"), join(set, "Contents.json"));
  // Stand-ins: the script only requires the images to be present.
  writeFileSync(join(set, "MyKhaya-AppIcon-Christmas-1024.png"), "png");
  writeFileSync(join(set, "MyKhaya-AppIcon-Christmas-Dark-1024.png"), "png");
  writeFileSync(join(repo, "tracked.txt"), "tracked\n");
  git(base, "init", "-q", repo);
  git(repo, "config", "core.autocrlf", "false");
  git(repo, "add", "-A");
  git(repo, "commit", "-q", "-m", "fixture");
  const bin = join(base, "bin");
  mkdirSync(bin);
  const stubs: Record<string, string> = { xcodebuild: XCODEBUILD, PlistBuddy: PLISTBUDDY, xcrun: XCRUN, codesign: CODESIGN };
  for (const [name, body] of Object.entries(stubs)) {
    writeFileSync(join(bin, name), body.replace(/\r\n/g, "\n"));
    chmodSync(join(bin, name), 0o755);
  }
  return { base, repo, bin, sha: git(repo, "rev-parse", "HEAD"), calls: join(base, "calls.log"), work: join(base, "work") };
}

function run(f: ReturnType<typeof fixture>, stub: Record<string, string> = {}, args: string[] = [f.sha]) {
  const result = spawnSync(SHELL, [SCRIPT, ...args], {
    cwd: f.repo,
    encoding: "utf8",
    env: {
      ...process.env,
      PATH: `${f.bin}${delimiter}${process.env.PATH}`,
      PLISTBUDDY: join(f.bin, "PlistBuddy"),
      MYKHAYA_ICON_WORK: f.work,
      STUB_CALLS: f.calls,
      ...stub,
    },
  });
  const summaryFile = join(f.work, "logs", "summary.txt");
  const builds = existsSync(f.calls)
    ? readFileSync(f.calls, "utf8").split("\n").filter((line) => line.includes(" build")).length
    : 0;
  return {
    status: result.status,
    output: `${result.stdout}${result.stderr}`,
    summary: existsSync(summaryFile) ? readFileSync(summaryFile, "utf8") : "",
    metadata: existsSync(join(f.work, "logs", "metadata.txt")) ? readFileSync(join(f.work, "logs", "metadata.txt"), "utf8") : "",
    calls: existsSync(f.calls) ? readFileSync(f.calls, "utf8") : "",
    builds,
  };
}

describe.skipIf(!shellAvailable)("validate-alternate-icons.sh (script tests with stubbed Xcode, not native validation)", () => {
  it("passes a fully successful simulated validation, asserting every mandatory value", { timeout: 120_000 }, () => {
    const f = fixture();
    const r = run(f);
    expect(r.status, r.output).toBe(0);
    expect(r.summary).toContain("RESULT: PASSED");
    expect(r.summary).toMatch(/Compilation: 5 passed, 0 failed/);
    expect(r.summary).toMatch(/Compiled metadata: \d+ passed, 0 failed/);
    for (const label of ["Debug-Dev-sim", "Release-Dev-sim", "Debug-Prod-sim", "Release-Prod-sim", "Debug-Dev-device"]) {
      expect(r.metadata).toContain(`PASS  ${label}: CFBundleAlternateIcons contains AppIcon-Christmas`);
      expect(r.metadata).toContain(`PASS  ${label}: compiled AppIcon-Christmas assets present`);
    }
    expect(r.metadata).toContain("PASS  Release-Prod-sim: CFBundleIdentifier = app.mykhaya.mobile.prod");
    expect(r.metadata).toContain("PASS  Release-Prod-sim: URL scheme = mykhaya-prod");
    expect(r.metadata).toContain("PASS  Debug-Dev-device: app App Group = group.app.mykhaya.mobile");
    expect(r.metadata).toContain("PASS  Debug-Dev-device: widget App Group = group.app.mykhaya.mobile");
    expect(r.metadata).toContain("PASS  Debug-Dev-device: aps-environment = development");
    expect(r.metadata).toContain("PASS  Debug-Dev-device: Sign in with Apple = Default");
    const buildCalls = r.calls.split("\n").filter((line) => line.includes(" build"));
    expect(buildCalls).toHaveLength(5);
    for (const call of buildCalls) {
      expect(call).toContain("-disableAutomaticPackageResolution");
      expect(call).toContain("-onlyUsePackageVersionsFromResolvedFile");
    }
    expect(r.summary).toContain("stubbed AppIcon-Christmas asset warning");
    expect(r.summary).toContain("Remaining manual validation");
  });

  it("fails on a failed Xcode build and never inspects that build", { timeout: 120_000 }, () => {
    const r = run(fixture(), { STUB_FAIL: "Release-Prod" });
    expect(r.status, r.output).toBe(1);
    expect(r.summary).toContain("FAIL  Release-Prod-sim: xcodebuild exited 65");
    expect(r.metadata).not.toContain("Release-Prod-sim");
    expect(r.summary).toContain("RESULT: FAILED");
  });

  it("fails a successful build that is missing the alternate icon metadata", { timeout: 120_000 }, () => {
    const r = run(fixture(), { STUB_NO_ALT: "Debug-Dev" });
    expect(r.status, r.output).toBe(1);
    expect(r.summary).toContain("FAIL  Debug-Dev-sim: CFBundleAlternateIcons has no AppIcon-Christmas entry");
    expect(r.summary).toContain("RESULT: FAILED");
  });

  it("fails a successful build with the wrong bundle identifier", { timeout: 120_000 }, () => {
    const r = run(fixture(), { STUB_BAD_BUNDLE: "Release-Dev" });
    expect(r.status, r.output).toBe(1);
    expect(r.summary).toContain("FAIL  Release-Dev-sim: CFBundleIdentifier is 'app.mykhaya.mobile.wrong', expected 'app.mykhaya.mobile'");
  });

  it("fails a successful build with the wrong environment URL scheme", { timeout: 120_000 }, () => {
    const r = run(fixture(), { STUB_BAD_SCHEME: "Debug-Prod" });
    expect(r.status, r.output).toBe(1);
    expect(r.summary).toContain("FAIL  Debug-Prod-sim: URL scheme is 'mykhaya-wrong', expected 'mykhaya-prod'");
  });

  it("fails a successful build without compiled alternate icon assets", { timeout: 120_000 }, () => {
    const r = run(fixture(), { STUB_NO_ASSET: "Debug-Prod" });
    expect(r.status, r.output).toBe(1);
    expect(r.summary).toContain("FAIL  Debug-Prod-sim: no compiled AppIcon-Christmas assets");
  });

  it("refuses to build from a dirty working tree, and leaves the change in place", { timeout: 120_000 }, () => {
    const f = fixture();
    writeFileSync(join(f.repo, "untracked-note.txt"), "local work");
    appendFileSync(join(f.repo, "tracked.txt"), "local edit\n");
    const r = run(f);
    expect(r.status, r.output).toBe(2);
    expect(r.output).toContain("working tree not clean before validation");
    expect(r.output).toContain("untracked-note.txt");
    expect(r.builds).toBe(0);
    expect(readFileSync(join(f.repo, "tracked.txt"), "utf8")).toContain("local edit");
    expect(existsSync(join(f.repo, "untracked-note.txt"))).toBe(true);
  });

  it("fails when a tracked file changes during validation, without discarding it", { timeout: 120_000 }, () => {
    const f = fixture();
    const r = run(f, { STUB_TOUCH: join(f.repo, "tracked.txt") });
    expect(r.status, r.output).toBe(1);
    expect(r.summary).toMatch(/Repository integrity: \d+ passed, 1 failed/);
    expect(r.output).toContain("working tree changed during validation");
    expect(readFileSync(join(f.repo, "tracked.txt"), "utf8")).toContain("changed by the build");
  });

  it("refuses any commit other than the approved one", { timeout: 120_000 }, () => {
    const f = fixture();
    const r = run(f, {}, ["0".repeat(40)]);
    expect(r.status, r.output).toBe(2);
    expect(r.output).toContain(`HEAD is ${f.sha}, not the approved commit`);
    expect(r.builds).toBe(0);
  });

  it("refuses when an installed plugin differs from its canonical source", { timeout: 120_000 }, () => {
    const f = fixture();
    appendFileSync(join(f.repo, "apps", "ios-shell", "ios", "App", "App", "AppIconPlugin.swift"), "// drift\n");
    git(f.repo, "commit", "-q", "-am", "drift");
    const r = run(f, {}, [git(f.repo, "rev-parse", "HEAD")]);
    expect(r.status, r.output).toBe(2);
    expect(r.output).toContain("installed AppIconPlugin.swift differs");
    expect(r.builds).toBe(0);
  });

  it("reports INCOMPLETE (exit 3) when the device build is skipped", { timeout: 120_000 }, () => {
    const f = fixture();
    const r = run(f, {}, [f.sha, "--no-device"]);
    expect(r.status, r.output).toBe(3);
    expect(r.summary).toContain("RESULT: INCOMPLETE");
    expect(r.summary).toContain("Compilation: 4 passed, 0 failed");
  });
});
