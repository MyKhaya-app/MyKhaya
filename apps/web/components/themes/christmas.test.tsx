import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import {
  CHRISTMAS_LOGO_SRC,
  ChristmasCountdownPill,
  ChristmasHeaderEvergreen,
  ChristmasHeroTree,
  ChristmasHomeTree,
  ChristmasTreeMini,
  FIRST_SNOW_FIELD_CLASS,
  MistletoeIcon,
} from "./christmas";

/**
 * The Christmas artwork is trusted, code-controlled, static markup
 * (docs/architecture/app-themes.md, "Christmas presentation"). These checks
 * keep it that way and keep each decoration in its existing slot.
 */

const WEB_ROOT = join(__dirname, "..", "..");

const DECORATIONS = [
  ["header evergreen", ChristmasHeaderEvergreen, "app-header-botanical", "0 0 160 120"],
  ["More hero tree", ChristmasHeroTree, "hero-flower", "0 0 140 120"],
  ["Home hero tree", ChristmasHomeTree, "home-hero-decoration", "36 10 104 104"],
] as const;

describe("Christmas decorations", () => {
  it.each(DECORATIONS)("%s is static, self-contained SVG with nothing executable or external", (_name, Component) => {
    const markup = renderToStaticMarkup(<Component />).toLowerCase();
    for (const banned of ["<script", "href", "url(", "<image", "<use", "<style", "style=", "<foreignobject", "<filter", "<animate", "<set", "javascript:", "http"]) {
      expect(markup).not.toContain(banned);
    }
    expect(markup).not.toMatch(/\son[a-z]+\s*=/); // no event handlers
  });

  it.each(DECORATIONS)("%s keeps its slot's class and viewBox and is hidden from assistive technology", (_name, Component, slot, viewBox) => {
    const markup = renderToStaticMarkup(<Component />);
    const root = markup.slice(0, markup.indexOf(">") + 1);
    expect(root).toContain(`class="${slot}"`);
    expect(root).toContain(`viewBox="${viewBox}"`);
    expect(root).toContain('aria-hidden="true"');
    expect(root).toContain('focusable="false"');
  });

  it("the trees can never intercept a tap (the header slot already sets this in CSS)", () => {
    for (const Component of [ChristmasHeroTree, ChristmasHomeTree]) {
      expect(renderToStaticMarkup(<Component />)).toContain('pointer-events="none"');
    }
  });

  it("the header decoration draws only in currentColor, so the slot's colour and opacity apply", () => {
    const markup = renderToStaticMarkup(<ChristmasHeaderEvergreen />);
    expect(markup).not.toMatch(/(fill|stroke)="#/);
  });
});

describe("Christmas logo asset", () => {
  it("is a small, same-origin PNG bundled with the app", () => {
    // A static import: served from /_next/static/media in the app (any host).
    expect(CHRISTMAS_LOGO_SRC).toMatch(/^\/[^/]/);
    const bytes = readFileSync(join(__dirname, "assets", "christmas-logo.png"));
    expect([...bytes.subarray(0, 8)]).toEqual([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
    // IHDR: 256 x 256, so it stays sharp in the 44 px tile at 3x.
    expect(bytes.readUInt32BE(16)).toBe(256);
    expect(bytes.readUInt32BE(20)).toBe(256);
    expect(bytes.length).toBeLessThan(100 * 1024);
  });

  it("the supplied source artwork is never referenced by the app", () => {
    const sources = (dir: string): string[] =>
      readdirSync(dir).flatMap((name) => {
        const path = join(dir, name);
        if (["node_modules", ".next", "test-results", "public"].includes(name)) return [];
        return statSync(path).isDirectory() ? sources(path) : /\.(tsx?|css)$/.test(name) ? [path] : [];
      });
    const offenders = [...sources(join(WEB_ROOT, "app")), ...sources(join(WEB_ROOT, "components"))].filter((file) =>
      /images\/theme\/|Christmas-(Light|Dark)/.test(readFileSync(file, "utf8").replace(/\/\/.*|\/\*[\s\S]*?\*\//g, "")),
    );
    expect(offenders).toEqual([]);
  });
});

/* First Snow: visual enhancements that are part of Christmas. */

const BANNED_MARKUP = ["<script", "href", "url(", "<image", "<use", "<style", "style=", "<foreignobject", "<filter", "<animate", "<set", "javascript:", "http"];
const ASSETS = join(__dirname, "assets");
const asset = (name: string) => readFileSync(join(ASSETS, name), "utf8");

describe("First Snow artwork", () => {
  it.each([
    ["mistletoe", MistletoeIcon],
    ["Christmas Day tree", ChristmasTreeMini],
  ] as const)("%s is static, decorative and untouchable", (_name, Art) => {
    const markup = renderToStaticMarkup(<Art />);
    for (const banned of BANNED_MARKUP) expect(markup.toLowerCase()).not.toContain(banned);
    expect(markup).not.toMatch(/\son[a-z]+\s*=/);
    const root = markup.slice(0, markup.indexOf(">") + 1);
    expect(root).toContain('aria-hidden="true"');
    expect(root).toContain('focusable="false"');
    expect(root).toContain('pointer-events="none"');
  });

  it("the snow is static SVG artwork with nothing executable, external or animated", () => {
    for (const name of ["first-snow-header.svg", "first-snow-home.svg", "first-snow-home-wide.svg", "first-snow-drift.svg"]) {
      const svg = asset(name).toLowerCase();
      for (const banned of ["<script", "href", "<image", "<use", "<style", "<foreignobject", "<filter", "<animate", "<set", "javascript:", "@import"]) {
        expect(svg, `${name} ${banned}`).not.toContain(banned);
      }
      expect(svg).not.toMatch(/\son[a-z]+\s*=/);
    }
  });

  it("uses only the approved dot sizes, opacities and colour, and keeps the dots round", () => {
    const counts: Record<string, number> = {};
    for (const name of ["first-snow-header.svg", "first-snow-home.svg", "first-snow-home-wide.svg"]) {
      const svg = asset(name);
      // No viewBox: centres are percentages and radii are px, so dots stay round.
      expect(svg).not.toContain("viewBox");
      expect(svg).toContain('<g fill="#FFFFFF">');
      const dots = [...svg.matchAll(/<circle cx="([\d.]+)%" cy="([\d.]+)%" r="([\d.]+)" opacity="([\d.]+)"\/>/g)];
      counts[name] = dots.length;
      for (const [, x, y, r, opacity] of dots) {
        expect(Number(x)).toBeLessThanOrEqual(100);
        expect(Number(y)).toBeLessThanOrEqual(100);
        expect([1.2, 1.6, 2, 2.6, 3.2]).toContain(Number(r));
        expect(Number(opacity)).toBeGreaterThanOrEqual(0.35);
        expect(Number(opacity)).toBeLessThanOrEqual(0.9);
      }
      expect(svg.match(/<circle/g)?.length).toBe(dots.length);
    }
    // About 35 on a header or the More hero, 70 on the phone Home hero and
    // 95 on wider layouts (the first 70 are the phone's, so nothing moves).
    expect(counts).toEqual({ "first-snow-header.svg": 35, "first-snow-home.svg": 70, "first-snow-home-wide.svg": 95 });
    const wide = asset("first-snow-home-wide.svg");
    const phone = asset("first-snow-home.svg");
    expect(wide.startsWith(phone.slice(0, phone.indexOf("</g>")))).toBe(true);
  });

  it("draws the approved drift edge", () => {
    const drift = asset("first-snow-drift.svg");
    expect(drift).toContain('viewBox="0 0 390 40"');
    expect(drift).toContain('preserveAspectRatio="none"');
    expect(drift).toContain('d="M0 22c30-14 52-6 74 0s46 12 76-2 52-12 80 0 54 12 84-2 50-10 76 2V40H0Z"');
    expect(drift).toContain('fill="#F4F6F3"');
    expect(drift).toContain('opacity="0.95"');
  });

  it("names the green-field class the stylesheet keys the snow to", () => {
    expect(FIRST_SNOW_FIELD_CLASS).toBe("theme-first-snow");
  });
});

describe("Christmas countdown pill", () => {
  it("says 'sleeps', or '1 sleep'", () => {
    expect(renderToStaticMarkup(<ChristmasCountdownPill count={18} />)).toContain("18 sleeps till Christmas");
    expect(renderToStaticMarkup(<ChristmasCountdownPill count={1} />)).toContain("1 sleep till Christmas");
  });

  it("hides its gift icon from assistive technology", () => {
    const markup = renderToStaticMarkup(<ChristmasCountdownPill count={2} />);
    expect(markup).toMatch(/<svg class="christmas-countdown-gift"[^>]*aria-hidden="true"/);
  });
});
