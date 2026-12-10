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

/**
 * Christmas "First Snow": visual enhancements that are part of the Christmas
 * theme, supplied through the registry's optional slots. Their elements and
 * classes exist only while a theme supplies them, and:
 * - the snow is a background layer on the existing green fields
 *   (.theme-first-snow): background properties only, never position,
 *   stacking or layout, so nothing moves on any platform;
 * - every other rule styles a First Snow element (or something inside it),
 *   or is the Home hero's countdown row (.home-hero-countdown), which may
 *   only add grid rows;
 * - none uses :has(), and none positions anything.
 * So Classic, which renders none of these, gets no new computed value.
 */
describe("First Snow CSS safeguard", () => {
  const css = readFileSync(join(__dirname, "app", "styles.css"), "utf8");
  const SNOW = /\.theme-first-snow\b/;
  const OWN = /\.(christmas-(countdown[\w-]*|mistletoe|tree-mini)|theme-holiday-[\w-]+)\b/;
  const ROW = /\.home-hero-countdown\b/;
  const snowRules = rules(css).filter(({ selector }) => SNOW.test(selector) || OWN.test(selector) || ROW.test(selector));
  const declarations = (body: string) => body.split(";").map((d) => d.replace(/\s+/g, " ").trim()).filter(Boolean);

  it("exists, and every rule is keyed to a First Snow class or element", () => {
    expect(snowRules.length).toBeGreaterThan(15);
    for (const { selector, body } of snowRules) {
      expect(selector, selector).not.toMatch(/:has\(/);
      for (const declaration of declarations(body)) {
        expect(declaration, `${selector} { ${declaration} }`).not.toMatch(/^(position|z-index|isolation|inset|top|left|right|bottom)\s*:/);
        expect(declaration).not.toMatch(/!important/);
        expect(declaration).not.toMatch(/^--[a-z-]+\s*:/);
      }
      for (const part of topLevelSelectors(selector)) {
        const target = part.trim();
        if (SNOW.test(target)) {
          for (const declaration of declarations(body)) {
            expect(declaration, `${target} { ${declaration} }`).toMatch(/^background-(image|position|repeat|size)\s*:/);
          }
        } else if (ROW.test(target)) {
          for (const declaration of declarations(body)) {
            expect(declaration, `${target} { ${declaration} }`).toMatch(/^grid-template-areas\s*:/);
          }
        } else {
          const ownAt = target.search(OWN);
          expect(ownAt >= 0 && !/[+~]/.test(target.slice(ownAt)), target).toBe(true);
        }
      }
    }
  });

  it("draws the snow from the bundled static artwork only", () => {
    const urls = [...css.matchAll(/url\(([^)]*)\)/g)].map((m) => m[1]!.replace(/["']/g, ""));
    const snowUrls = urls.filter((u) => /first-snow/.test(u));
    expect(new Set(snowUrls)).toEqual(
      new Set([
        "../components/themes/assets/first-snow-header.svg",
        "../components/themes/assets/first-snow-drift.svg",
        "../components/themes/assets/first-snow-home.svg",
        "../components/themes/assets/first-snow-home-wide.svg",
      ]),
    );
  });
});

/** Splits a selector list on its top-level commas (not those inside :is()). */
function topLevelSelectors(selector: string): string[] {
  const parts: string[] = [];
  let depth = 0;
  let start = 0;
  for (let index = 0; index < selector.length; index += 1) {
    const char = selector[index];
    if (char === "(") depth += 1;
    else if (char === ")") depth -= 1;
    else if (char === "," && depth === 0) {
      parts.push(selector.slice(start, index));
      start = index + 1;
    }
  }
  parts.push(selector.slice(start));
  return parts;
}
