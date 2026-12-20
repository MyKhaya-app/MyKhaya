import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

// The Owner approved hiding the sheet's header and Save/Cancel footer for the
// Calendar location suggestions only, on a landscape screen without room
// (docs/architecture/location-services.md \u00a721.18). This pins that scope: the
// shared sheet knows nothing about it, and one Calendar file switches it on.

const root = process.cwd();
const css = readFileSync(join(root, "app", "styles.css"), "utf8")
  .replace(/\r\n/g, "\n")
  .replace(/\/\*[\s\S]*?\*\//g, "");

function sources(dir: string): string[] {
  return readdirSync(join(root, dir), { withFileTypes: true, recursive: true })
    .filter((entry) => entry.isFile() && /\.(tsx?|css)$/.test(entry.name) && !/\.test\./.test(entry.name))
    .map((entry) => relative(root, join(entry.parentPath, entry.name)).replaceAll("\\", "/"));
}

describe("styles.css \u2014 location suggestions' landscape exception", () => {
  it("hides a sheet's header and footer in exactly one rule, behind the panel's own attribute", () => {
    const hiding = [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)]
      .filter(([, selector, body]) => /\.sheet-footer|\.bottom-sheet[^,]*header/.test(selector!) && /display:\s*none/.test(body!))
      .map(([, selector]) => selector!.trim());
    expect(hiding).toContain('.bottom-sheet[data-location-panel="cramped"] > :is(.sheet-handle, header, .sheet-footer)');
    expect(hiding.filter((selector) => selector.includes("data-location-panel"))).toHaveLength(1);
    expect(css.match(/data-location-panel/g)).toHaveLength(1);
  });

  it("is switched on only by the Calendar location panel, which only Calendar uses", () => {
    const files = [...sources("app"), ...sources("components")];
    const using = (pattern: RegExp) => files.filter((file) => pattern.test(readFileSync(join(root, file), "utf8"))).sort();
    expect(using(/dataset\.locationPanel|data-location-panel/)).toEqual(["app/calendar/location-panel-position.ts", "app/styles.css"]);
    expect(using(/from "\.\/location-panel-position"/)).toEqual(["app/calendar/location-field.tsx"]);
    expect(using(/<LocationField\b/)).toEqual(["app/calendar/page.tsx"]);
  });
});
