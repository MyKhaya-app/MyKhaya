import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * Seasonal themes are decorative skins (docs/architecture/app-themes.md).
 * Any CSS rule scoped to a theme — a selector mentioning `data-app-theme` —
 * may only change decorative paint, never geometry, layout, typography or
 * behaviour, and may only live in the consumer stylesheet under `.app-shell`.
 * This guard is the CSS half of "Classic stays visually identical; themes
 * never move anything". (Geometry is also compared against the Phase 0A
 * baseline; see apps/web/test-results/seasonal-themes-baseline/README.md.)
 */

const THEME_SELECTOR = /data-app-theme/;

// Decorative paint only. Anything else in a theme rule fails.
const ALLOWED_PROPERTIES = new Set([
  "background-image",
  "color",
  "fill",
  "stroke",
  "opacity",
  "filter",
  "content",
]);

type ThemeRuleViolation ={ selector: string; property?: string; reason: string };

/** Flat rule extraction, entering @media/@supports blocks. Comments removed. */
function rules(css: string): Array<{ selector: string; body: string }> {
  const text = css.replace(/\/\*[\s\S]*?\*\//g, "");
  const found: Array<{ selector: string; body: string }> = [];
  const pattern = /([^{}]+)\{([^{}]*)\}/g;
  let match: RegExpExecArray | null;
  while ((match = pattern.exec(text)) !== null) {
    const selector = (match[1] ?? "").replace(/^[\s\S]*;/, "").trim();
    found.push({ selector, body: match[2] ?? "" });
  }
  return found;
}

function themeRuleViolations(css: string, { consumer }: { consumer: boolean }): ThemeRuleViolation[] {
  const violations: ThemeRuleViolation[] = [];
  for (const { selector, body } of rules(css)) {
    if (!THEME_SELECTOR.test(selector)) continue;
    if (!consumer) {
      violations.push({ selector, reason: "theme rules belong only in the consumer stylesheet" });
      continue;
    }
    for (const part of selector.split(",")) {
      if (THEME_SELECTOR.test(part) && !/\.app-shell\b/.test(part)) {
        violations.push({ selector: part.trim(), reason: "theme selectors must be scoped under .app-shell" });
      }
    }
    for (const declaration of body.split(";")) {
      const property = declaration.split(":")[0]?.trim().toLowerCase();
      if (!property) continue;
      if (property.startsWith("--")) {
        violations.push({ selector, property, reason: "themes must not redefine design tokens" });
      } else if (!ALLOWED_PROPERTIES.has(property)) {
        violations.push({ selector, property, reason: "layout/typography/behaviour property in a theme rule" });
      }
      if (/!important/.test(declaration)) {
        violations.push({ selector, property, reason: "no !important in theme rules" });
      }
    }
  }
  return violations;
}

function cssFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (name === "node_modules" || name === "test-results" || name === ".next") return [];
    return statSync(path).isDirectory() ? cssFiles(path) : name.endsWith(".css") ? [path] : [];
  });
}

describe("app theme CSS safeguard", () => {
  it("finds no theme rule that changes layout, tokens or anything outside the consumer shell", () => {
    const root = __dirname;
    const consumer = join(root, "app", "styles.css");
    const files = [
      ...cssFiles(join(root, "app")),
      join(root, "..", "..", "packages", "design-tokens", "src", "tokens.css"),
    ];
    const problems = files.flatMap((file) =>
      themeRuleViolations(readFileSync(file, "utf8"), { consumer: file === consumer }).map(
        (violation) => `${relative(root, file)}: ${violation.selector} ${violation.property ?? ""} — ${violation.reason}`,
      ),
    );
    expect(problems).toEqual([]);
  });

  it("rejects the kinds of theme rule it exists to stop", () => {
    const bad = `
      .app-shell[data-app-theme="christmas"] .app-header { height: 80px; padding: 0; border-radius: 0; }
      [data-app-theme="christmas"] .card { opacity: 0.9; }
      .app-shell[data-app-theme="christmas"] { --colour-forest: red; }
      .app-shell[data-app-theme="christmas"] .app-header-botanical { opacity: 0.2 !important; }
      @media (min-width: 760px) { .app-shell[data-app-theme="christmas"] .bottom-nav { position: absolute; } }
    `;
    const reasons = themeRuleViolations(bad, { consumer: true }).map((v) => `${v.property ?? ""}:${v.reason}`);
    expect(reasons).toEqual(
      expect.arrayContaining([
        "height:layout/typography/behaviour property in a theme rule",
        "padding:layout/typography/behaviour property in a theme rule",
        "border-radius:layout/typography/behaviour property in a theme rule",
        ":theme selectors must be scoped under .app-shell",
        "--colour-forest:themes must not redefine design tokens",
        "opacity:no !important in theme rules",
        "position:layout/typography/behaviour property in a theme rule",
      ]),
    );
    expect(themeRuleViolations(bad, { consumer: false }).length).toBeGreaterThan(0);
  });

  it("accepts a purely decorative, shell-scoped theme rule", () => {
    const good = `.app-shell[data-app-theme="christmas"] .app-header-botanical { opacity: 0.12; color: #fff; }`;
    expect(themeRuleViolations(good, { consumer: true })).toEqual([]);
  });
});

/**
 * The Home hero decoration (an Owner-approved seasonal slot) is the one place
 * a theme brings its own element. Its rules must stay keyed to that element,
 * so Classic, which never renders it, gets no new computed value: either the
 * rule styles the decoration itself, or it is scoped by
 * `:has(> .home-hero-decoration)` and only makes the strip and avatars
 * positioned (paint order, no geometry).
 */
describe("Home hero decoration CSS safeguard", () => {
  const css = readFileSync(join(__dirname, "app", "styles.css"), "utf8");
  const decorationRules = rules(css).filter(({ selector }) => /home-hero-decoration/.test(selector));

  it("exists, and every rule is keyed to the decoration", () => {
    expect(decorationRules.length).toBeGreaterThan(0);
    for (const { selector, body } of decorationRules) {
      for (const part of selector.split(",")) {
        const target = part.trim();
        const stylesDecoration = /\.home-hero-decoration\s*$/.test(target);
        const scopedByDecoration = /:has\(>\s*\.home-hero-decoration\)/.test(target);
        expect(stylesDecoration || scopedByDecoration, target).toBe(true);
        if (!stylesDecoration) {
          // Scoped rules on the strip or avatars: position: relative only.
          const declarations = body.split(";").map((d) => d.trim()).filter(Boolean);
          expect(declarations, target).toEqual(["position: relative"]);
        }
      }
      expect(body).not.toMatch(/!important/);
      expect(body).not.toMatch(/--[a-z-]+\s*:/); // no design tokens
    }
  });

  it("can never take a tap", () => {
    const base = decorationRules.find(({ selector }) => selector.trim() === ".home-hero-decoration");
    expect(base?.body).toMatch(/pointer-events:\s*none/);
    expect(base?.body).toMatch(/position:\s*absolute/);
  });
});
