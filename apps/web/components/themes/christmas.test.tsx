import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import {
  CHRISTMAS_LOGO_SRC,
  ChristmasHeaderEvergreen,
  ChristmasHeroTree,
  ChristmasHomeTree,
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
