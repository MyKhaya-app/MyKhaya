import { createHash } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

// Seasonal Themes Phase 6: the Christmas alternate Home Screen icon.
// Checks the committed Xcode configuration, asset catalogue and native
// allowlist on any OS. They are not a build: xcodebuild on the Mac and a
// physical device remain the only evidence the icon compiles and appears.
// See docs/architecture/app-themes.md ("Native iOS Home Screen icon").

function path(relative: string): string {
  return fileURLToPath(new URL(`../${relative}`, import.meta.url));
}
function read(relative: string): string {
  return readFileSync(path(relative), "utf8").replace(/\r\n/g, "\n");
}

const ASSETS = "ios/App/App/Assets.xcassets";
const PBXPROJ = read("ios/App/App.xcodeproj/project.pbxproj");
const ALTERNATE_SET = "AppIcon-Christmas";

/** buildSettings blocks of every XCBuildConfiguration, with their target product type. */
function buildSettingBlocks(): Array<{ name: string; settings: string }> {
  const blocks: Array<{ name: string; settings: string }> = [];
  const pattern = /isa = XCBuildConfiguration;\s*(?:baseConfigurationReference = [^;]+;\s*)?buildSettings = \{([\s\S]*?)\n\t\t\t\};\s*name = "?([^";]+)"?;/g;
  let match: RegExpExecArray | null;
  while ((match = pattern.exec(PBXPROJ)) !== null) blocks.push({ settings: match[1]!, name: match[2]! });
  return blocks;
}

function png(relative: string): { width: number; height: number; colourType: number; bytes: Buffer } {
  const bytes = readFileSync(path(relative));
  expect([...bytes.subarray(0, 8)]).toEqual([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  return { width: bytes.readUInt32BE(16), height: bytes.readUInt32BE(20), colourType: bytes[25]!, bytes };
}

describe("alternate icon asset catalogue", () => {
  const set = JSON.parse(read(`${ASSETS}/${ALTERNATE_SET}.appiconset/Contents.json`)) as {
    images: Array<{ filename?: string; idiom: string; platform: string; size: string; appearances?: Array<{ value: string }> }>;
  };

  it("mirrors the primary icon's structure: light, dark and a system-generated tinted slot", () => {
    const primary = JSON.parse(read(`${ASSETS}/AppIcon.appiconset/Contents.json`)) as typeof set;
    const shape = (s: typeof set) =>
      s.images.map((i) => ({ idiom: i.idiom, platform: i.platform, size: i.size, appearance: i.appearances?.[0]?.value ?? "any", hasFile: Boolean(i.filename) }));
    expect(shape(set)).toEqual(shape(primary));
    expect(shape(set)).toEqual([
      { idiom: "universal", platform: "ios", size: "1024x1024", appearance: "any", hasFile: true },
      { idiom: "universal", platform: "ios", size: "1024x1024", appearance: "dark", hasFile: true },
      { idiom: "universal", platform: "ios", size: "1024x1024", appearance: "tinted", hasFile: false },
    ]);
  });

  it.each(["MyKhaya-AppIcon-Christmas-1024.png", "MyKhaya-AppIcon-Christmas-Dark-1024.png"])(
    "%s is a 1024x1024 opaque RGB PNG, like the primary icon",
    (file) => {
      const image = png(`${ASSETS}/${ALTERNATE_SET}.appiconset/${file}`);
      expect([image.width, image.height]).toEqual([1024, 1024]);
      expect(image.colourType).toBe(2); // truecolour, no alpha channel
    },
  );

  it("is the Owner-approved supplied artwork, unchanged", () => {
    const digest = (file: string) =>
      createHash("sha256").update(readFileSync(path(`${ASSETS}/${ALTERNATE_SET}.appiconset/${file}`))).digest("hex");
    expect(digest("MyKhaya-AppIcon-Christmas-1024.png").startsWith("19263b1914245ac6")).toBe(true);
    expect(digest("MyKhaya-AppIcon-Christmas-Dark-1024.png").startsWith("8e34f0e64f1c3d1f")).toBe(true);
  });

  it("leaves the primary AppIcon exactly as it was", () => {
    const primary = JSON.parse(read(`${ASSETS}/AppIcon.appiconset/Contents.json`)) as typeof set;
    expect(primary.images.map((i) => i.filename ?? null)).toEqual([
      "MyKhaya-AppIcon-1024x1024.png",
      "MyKhaya-AppIcon-Dark-1024.png",
      null,
    ]);
    for (const file of ["MyKhaya-AppIcon-1024x1024.png", "MyKhaya-AppIcon-Dark-1024.png"]) {
      expect(existsSync(path(`${ASSETS}/AppIcon.appiconset/${file}`))).toBe(true);
    }
  });
});

describe("Xcode configuration", () => {
  const blocks = buildSettingBlocks();
  const app = blocks.filter((b) => /ASSETCATALOG_COMPILER_APPICON_NAME = AppIcon;/.test(b.settings));
  const others = blocks.filter((b) => !app.includes(b));

  it("includes the alternate set in all four App configurations, through the documented build setting", () => {
    expect(app.map((b) => b.name).sort()).toEqual(["Debug-Dev", "Debug-Prod", "Release-Dev", "Release-Prod"]);
    for (const block of app) {
      expect(block.settings).toContain(`ASSETCATALOG_COMPILER_ALTERNATE_APPICON_NAMES = "${ALTERNATE_SET}";`);
      // The primary icon and the "only named sets" policy are unchanged.
      expect(block.settings).toContain("ASSETCATALOG_COMPILER_APPICON_NAME = AppIcon;");
      expect(block.settings).toContain("ASSETCATALOG_COMPILER_INCLUDE_ALL_APPICON_ASSETS = NO;");
    }
  });

  it("adds it to no other target or project configuration (the widget has no app icons)", () => {
    for (const block of others) expect(block.settings).not.toContain("ALTERNATE_APPICON_NAMES");
  });

  it("lets Xcode generate the icon metadata: Info.plist declares no icon keys by hand", () => {
    expect(read("ios/App/App/Info.plist")).not.toMatch(/CFBundleIcons|CFBundleAlternateIcons|CFBundleIconName/);
  });

  it("compiles AppIconPlugin.swift into the App target", () => {
    const ref = PBXPROJ.match(/(\w{24}) \/\* AppIconPlugin\.swift \*\/ = \{isa = PBXFileReference;/)?.[1];
    expect(ref).toBeDefined();
    const buildFile = PBXPROJ.match(new RegExp(`(\\w{24}) /\\* AppIconPlugin\\.swift in Sources \\*/ = \\{isa = PBXBuildFile; fileRef = ${ref} `))?.[1];
    expect(buildFile).toBeDefined();
    // The same Sources phase as the other repo-local plugins.
    const phase = PBXPROJ.split("isa = PBXSourcesBuildPhase;").slice(1).find((p) => p.includes("SystemSettingsPlugin.swift in Sources"));
    expect(phase?.split("};")[0]).toContain(`${buildFile} /* AppIconPlugin.swift in Sources */`);
    expect(read("scripts/add-app-target-sources.rb")).toContain("  AppIconPlugin.swift\n");
  });

  it("keeps DEV and PROD identical apart from their existing identity (no new environment value)", () => {
    for (const env of ["Dev", "Prod"]) {
      expect(read(`ios/App/Config/Environment-${env}.xcconfig`)).not.toMatch(/APPICON|AppIcon/);
    }
  });
});

describe("native allowlist", () => {
  const swift = read("native/plugin/AppIconPlugin.swift");

  it("maps exactly the approved keys to compiled icon sets (classic = primary)", () => {
    const table = swift.match(/approvedIcons: \[String: String\?\] = \[([\s\S]*?)\]/)?.[1] ?? "";
    expect(table.replace(/\s+/g, " ").trim()).toBe(`"classic": nil, "christmas": "${ALTERNATE_SET}",`);
  });

  it("uses only Apple's documented alternate-icon API, on the main thread, after the system's confirmation", () => {
    expect(swift).toContain("supportsAlternateIcons");
    expect(swift).toContain("alternateIconName");
    expect(swift).toContain("setAlternateIconName(target)");
    expect(swift).toContain("DispatchQueue.main.async");
    expect(swift).not.toMatch(/perform\(|NSSelectorFromString|_setAlternateIconName|valueForKey/);
    // A change resolves only inside the completion handler.
    const setIcon = swift.slice(swift.indexOf("@objc func setIcon"));
    const completion = setIcon.indexOf("setAlternateIconName(target) { error in");
    expect(setIcon.indexOf('result["changed"] = true')).toBeGreaterThan(completion);
    expect(swift).toContain('"busy"');
    expect(swift).toContain('"not_active"');
  });

  it("is registered by MainViewController like the other repo-local plugins", () => {
    expect(read("native/plugin/MainViewController.swift")).toContain("bridge?.registerPluginInstance(AppIconPlugin())");
  });
});
