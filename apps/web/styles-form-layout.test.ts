import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

// Structural contract for the shared form layout and sheet containment
// (components/form-layout.tsx, docs/design/forms.md). jsdom has no layout:
// rendered geometry is measured by scripts/form-layout-harness.mjs.

const css = readFileSync(join(process.cwd(), "app", "styles.css"), "utf8").replace(/\r\n/g, "\n");
const rule = (selector: string) => {
  // Anchored to the start of a line, so ".form-section-body" does not match
  // the end of a compound selector.
  const start = css.indexOf(`
${selector} {`);
  expect(start, selector).toBeGreaterThan(-1);
  return css.slice(start, css.indexOf("}", start));
};
const DATE_TIME = 'input[type="date"], input[type="time"], input[type="datetime-local"], input[type="month"]';

describe("shared form layout CSS", () => {
  it("normalises consumer date/time controls without outranking module rules or reaching PCC", () => {
    expect(rule(`:where(${DATE_TIME}):where(:not(.pcc-root *))`)).toMatch(/-webkit-appearance:\s*none;[\s\S]*appearance:\s*none;/);
    expect(rule("input,\nselect,\ntextarea")).toContain("min-width: 0;");
    expect(css).toContain(`.consumer-date-time-control,\n.form-field > :is(${DATE_TIME}) {`);
  });

  it("contains every primitive within its parent", () => {
    for (const selector of [".form-layout", ".form-section-body", ".form-field"]) {
      expect(rule(selector)).toContain("grid-template-columns: minmax(0, 1fr);");
      expect(rule(selector)).toContain("min-width: 0;");
    }
    expect(rule(".form-section")).toContain("min-inline-size: 0;");
    expect(rule(".form-row")).toMatch(/repeat\(\s*auto-fit,\s*minmax\(\s*min\(100%,/);
    expect(rule(".form-field > :is(input, select, textarea)")).toContain("max-width: 100%;");
  });

  it("does not hide overflow globally", () => {
    expect(css).not.toMatch(/(^|\n)(html|body|html,\s*body)\s*\{[^}]*overflow-x:\s*hidden/);
    expect(rule(".form-layout")).not.toContain("overflow");
  });

  it("keeps sheets inside the side safe areas and above the keyboard", () => {
    expect(rule(".sheet-backdrop")).toContain("padding: max(1rem, var(--safe-top)) var(--safe-right) 0 var(--safe-left);");
    expect(rule(".sheet-backdrop.sheet-follows-visual-viewport")).toMatch(/height:\s*var\(--sheet-viewport-height\);[\s\S]*top:\s*var\(--sheet-viewport-top\);/);
    expect(rule(".sheet-backdrop.sheet-follows-visual-viewport > .bottom-sheet")).toContain("max-height: 100%;");
    expect(rule(".bottom-sheet.has-footer > .sheet-content")).toContain("padding-bottom: 1.5rem;");
    expect(rule(".sheet-footer")).toContain("calc(0.75rem + var(--safe-bottom))");
  });

  it("keeps the notifications tray out of the side safe areas too", () => {
    const start = css.indexOf(".sheet-backdrop:has(.notification-tray) {");
    expect(css.slice(start, css.indexOf("}", start))).toContain(
      "padding: calc(var(--app-header-height) + 0.5rem) max(1rem, var(--safe-right)) 1rem max(1rem, var(--safe-left));",
    );
  });

  it("lets a sheet use a short landscape screen without stacking the footer padding on the home-indicator inset", () => {
    const start = css.indexOf("@media (max-height: 520px) {\n  .bottom-sheet {");
    expect(start).toBeGreaterThan(-1);
    const block = css.slice(start, css.indexOf("\n}\n", start));
    expect(block).toMatch(/ {2}\.bottom-sheet \{\s*max-height: 100%;/);
    expect(block).toMatch(/ {2}\.bottom-sheet\.full-height \{\s*height: 100%;/);
    expect(block).toMatch(/ {2}\.sheet-footer \{\s*padding-bottom: max\(0\.75rem, var\(--safe-bottom\)\);/);
    // Portrait, the Duo and desktop keep the full allowance.
    expect(rule(".bottom-sheet")).toContain("max-height: min(88dvh, 820px);");
  });

  it("draws a form sheet at its own text sizes without switching off the person's", () => {
    const correction = rule(".bottom-sheet:is([data-size], :has(.form-layout))");
    // Without the comment the build drops the only property iOS knows.
    expect(correction).toMatch(/\/\* autoprefixer: ignore next \*\/\s*-webkit-text-size-adjust: 100%;\s*text-size-adjust: 100%;/);
    expect(css.match(/^\s*(-webkit-)?text-size-adjust:/gm)).toHaveLength(2);
    expect(css).not.toMatch(/text-size-adjust:\s*none/);
  });

  it("keeps every wide-sheet rule behind a sheet's own size and off a phone in landscape", () => {
    const guard = "@media (min-height: 521px), (min-device-width: 521px) and (min-device-height: 521px) {";
    const containers = [...css.matchAll(/@container form-sheet/g)];
    expect(containers.length).toBeGreaterThan(0);
    for (const { index } of containers) {
      const media = css.lastIndexOf("\n@media", index) + 1;
      expect(css.slice(media, css.indexOf("\n", media))).toBe(guard);
      expect(css.slice(media, index)).not.toContain("\n}\n");
    }
    expect(rule(".bottom-sheet[data-size]")).toContain("container: form-sheet / inline-size;");
    expect(css.match(/container(-name)?: form-sheet/g)).toHaveLength(1);
    expect(rule(".form-row-roomy")).toContain("display: contents;");
    expect(rule(".bottom-sheet")).toContain("max-width: 720px;");
  });

  it("lets only the notifications tray go without a size", () => {
    const sources = ["app", "components"].flatMap((dir) =>
      readdirSync(join(process.cwd(), dir), { recursive: true, encoding: "utf8" })
        .filter((file) => file.endsWith(".tsx") && !file.includes(".test."))
        .map((file) => ({ file: `${dir}/${file.replaceAll("\\", "/")}`, text: readFileSync(join(process.cwd(), dir, file), "utf8") })));
    expect(sources.filter(({ text }) => /size=\{null\}/.test(text)).map(({ file }) => file)).toEqual(["components/notification-tray.tsx"]);
    // It hangs from its bell, so nothing may centre it.
    expect(css).toContain(".sheet-backdrop:has(> .bottom-sheet[data-size]) {\n    align-items: center;");
  });

  it("wraps a long member name instead of cutting it off or widening the row", () => {
    expect(rule(".member-list")).toContain("grid-template-columns: minmax(0, 1fr);");
    expect(rule(".member-row-name")).toContain("overflow-wrap: anywhere;");
    expect(rule(".member-row-name")).not.toMatch(/nowrap|ellipsis/);
  });

  it("gives the sheet close button a 44px hit area", () => {
    expect(rule(".bottom-sheet-close::after")).toContain("inset: -5px;");
  });
});
