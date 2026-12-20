import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

// The desktop web layer (1280px and wider, browser only) is one appended
// section of app/styles.css. Phones, tablets from 760 to 1279px and the
// native app at every size must not see it, so every rule in it sits inside
// @media (min-width: 1280px) and is scoped to the browser shell.

const css = readFileSync(join(process.cwd(), "app", "styles.css"), "utf8").replace(/\r\n/g, "\n");
const START = "/* === Desktop web (>=1280px, browser only)";
const END = "/* === End of Desktop web (>=1280px, browser only)";
const SCOPE = ".app-shell:not(.native-shell-app)";
// Touch screens at 1280px and wider (a 13" iPad Pro, an Android tablet in
// landscape) get the desktop layout but keep the released forms and sheets,
// so rules for those are additionally limited to a mouse or trackpad, the
// same query as the released centred-dialog rule.
// A wider step (1440px) is still inside the layer, so it is allowed too.
const ALLOWED_QUERIES = [
  "@media (min-width: 1280px)",
  "@media (min-width: 1280px) and (hover: hover) and (pointer: fine)",
  "@media (min-width: 1440px)",
];

const withoutComments = (text: string) => text.replace(/\/\*[\s\S]*?\*\//g, "");

/** Top-level statements of a CSS text as [prelude, body] pairs. */
function blocks(text: string): [string, string][] {
  const out: [string, string][] = [];
  let depth = 0;
  let prelude = "";
  let bodyStart = 0;
  for (let index = 0; index < text.length; index += 1) {
    const char = text[index];
    if (char === "{") {
      if (depth === 0) bodyStart = index + 1;
      depth += 1;
    } else if (char === "}") {
      depth -= 1;
      if (depth === 0) {
        out.push([prelude.trim(), text.slice(bodyStart, index)]);
        prelude = "";
      }
    } else if (depth === 0) {
      prelude += char;
    }
  }
  expect(depth, "balanced braces").toBe(0);
  expect(prelude.trim(), "no declarations outside a block").toBe("");
  return out;
}

/** Splits a selector list on its top-level commas (not those inside :is()). */
function selectors(list: string): string[] {
  const parts: string[] = [];
  let depth = 0;
  let current = "";
  for (const char of list) {
    if (char === "(") depth += 1;
    if (char === ")") depth -= 1;
    if (char === "," && depth === 0) {
      parts.push(current.trim());
      current = "";
    } else current += char;
  }
  parts.push(current.trim());
  return parts.filter(Boolean);
}

const start = css.indexOf(START);
const end = css.indexOf(END);
const section = withoutComments(css.slice(start, end));

describe("desktop web section (>=1280px, browser only)", () => {
  it("exists once and is closed by its end marker", () => {
    expect(start).toBeGreaterThan(-1);
    expect(end).toBeGreaterThan(start);
    expect(css.indexOf(START, start + 1)).toBe(-1);
  });

  it("holds nothing but @media (min-width: 1280px) blocks, some for a mouse or trackpad only", () => {
    const top = blocks(section);
    expect(top.length).toBeGreaterThan(0);
    for (const [prelude] of top) expect(ALLOWED_QUERIES).toContain(prelude);
    expect(top.map(([prelude]) => prelude)).toContain(ALLOWED_QUERIES[0]);
  });

  it("gives the two-column Add event form to a mouse or trackpad only; touch keeps the released sheet", () => {
    for (const [prelude, body] of blocks(section)) {
      if (body.includes("#calendar-new-event-form")) expect(prelude).toBe(ALLOWED_QUERIES[1]);
    }
  });

  it("scopes every rule to the browser shell, never the native app", () => {
    let rules = 0;
    for (const [, body] of blocks(section)) {
      for (const [prelude] of blocks(body)) {
        expect(prelude.startsWith("@"), `no nested at-rule: ${prelude}`).toBe(false);
        for (const selector of selectors(prelude)) {
          rules += 1;
          expect(selector.startsWith(SCOPE), selector).toBe(true);
          // The scope is the only mention of the native shell allowed.
          expect(selector.slice(SCOPE.length), selector).not.toMatch(/native|html\./);
        }
      }
    }
    expect(rules).toBeGreaterThan(10);
  });

  it("uses no !important", () => {
    expect(section).not.toContain("!important");
  });

  it("is the only place that targets 1280px, so nothing else leaks in at that width", () => {
    const outside = withoutComments(css.slice(0, start) + css.slice(end));
    expect(outside).not.toMatch(/@media[^{]*min-width:\s*1280px/);
  });

  it("hands the Around the house dock to the rail and drops its reserved space", () => {
    expect(section).toMatch(/\.app-shell:not\(\.native-shell-app\) \.around-house-dock\s*\{\s*display:\s*none;/);
    expect(section).toMatch(/\.app-shell:not\(\.native-shell-app\) \.app-main\s*\{\s*padding-bottom:\s*calc\(4rem \+ var\(--safe-bottom\)\);/);
  });

  it("keeps the released 760px browser shell rules untouched (224px rail, dock reserve)", () => {
    const tablet = css.slice(css.indexOf("/* --- Browser tablet/desktop shell (Phase 6)"));
    expect(tablet).toMatch(/\.app-shell:not\(\.native-shell-app\)\s*\{\s*min-height:\s*100vh;\s*padding-left:\s*224px;/);
    expect(tablet).toMatch(/padding-bottom:\s*calc\(max\(10rem, var\(--around-house-dock-height, 0px\) \+ 2rem\) \+ var\(--safe-bottom\)\);/);
  });
});
