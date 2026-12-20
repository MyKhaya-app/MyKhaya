import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

// Normalise line endings: a Windows checkout (core.autocrlf) has CRLF, which
// would otherwise break the "\n}\n" block slicing below.
const css = readFileSync(join(process.cwd(), "app", "styles.css"), "utf8").replace(/\r\n/g, "\n");
const home = readFileSync(join(process.cwd(), "app", "home", "page.tsx"), "utf8");
const W = ".app-shell.native-shell-app.native-wide-viewport";
// Rules shared with the Duo outer-screen rail layout.
const R = ".app-shell.native-shell-app:is(.native-wide-viewport, .native-compact-rail)";
const rule = (selector: string) => {
  const start = css.indexOf(`${selector} {`);
  expect(start, selector).toBeGreaterThan(-1);
  return css.slice(start, css.indexOf("}", start));
};

describe("native expanded Home presentation (iPhone Duo mockup page 3)", () => {
  it("keeps the compact native shell as the base", () => {
    expect(css).toMatch(/html\.native-shell \.bottom-nav\s*\{[\s\S]*?position:\s*static;/);
    expect(css).toMatch(/\.home-hero \.home-hero-logo,\s*\.home-hero \.home-hero-home-name\s*\{\s*display:\s*none;/);
  });

  it("puts notifications/profile and the rail in a right-hand column that clears the safe area", () => {
    expect(rule(R)).toContain("--native-rail-column: 4.75rem;");
    // Header and hero rows sit beside the status column and clear the full inset.
    expect(rule(R)).toContain("--native-status-inset: max(var(--native-rail-column), var(--safe-right));");
    expect(rule(`${R} .app-header`)).toContain("var(--native-status-inset)");
    // The previous version positioned the pill at top: 100% of the shell,
    // which put notifications and profile off-screen.
    // Below the clock/Wi-Fi/battery column (~106pt on the unfolded Duo, measured).
    expect(rule(`${R} .app-header-actions`)).toMatch(/position:\s*fixed;[\s\S]*top:\s*calc\(var\(--safe-top\) \+ 8rem\)/);
    expect(rule(`${R} .bottom-nav`)).toContain("position: fixed;");
    expect(rule(`${R} .bottom-nav`)).toContain("bottom: calc(var(--safe-bottom) + 0.75rem);");
    // Content is padded on .app-main, not the scroll region (whose green
    // background used to show as a strip down the right-hand side).
    expect(rule(`${R} .app-main`)).toContain("padding-right: var(--native-rail-column)");
    expect(css).not.toMatch(/native-wide-viewport \.app-content-scroll-region \{\s*padding-right/);
  });

  it("uses a shallow one-row hero with real Home data", () => {
    expect(rule(`${W} .home-hero`)).toMatch(/grid-template-areas:\s*"logo eyebrow eyebrow strip"\s*"logo name date strip"/);
    expect(home).toContain('<span className="home-hero-home-name"> · {activeHome.name}</span>');
    // Elsewhere than the Duo (an iPad): the Duo keeps its header bar.
    expect(rule(`${W}:not(.native-status-column):has(.home-hero) .app-header`)).toContain("height: 0");
  });

  it("places Today, Nudges and Meals left, Coming up and Around the House right", () => {
    // Two independent stacks in page order, breaking before Coming up.
    expect(rule(`${W} .home-page`)).toContain("columns: 2;");
    expect(css).toMatch(/native-wide-viewport \.home-page > \.home-coming-up-card,[\s\S]*?\{\s*break-before: column;/);
    const order = ["home-today-card", "home-todo-section", "<MealPlansTodayCard", "home-coming-up-card", "home-around-house-card"].map((m) => home.indexOf(m));
    expect(order.every((index, i) => index > -1 && (i === 0 || index > order[i - 1]!))).toBe(true);
  });
});

describe("iPhone Duo outer screen (mockup pages 1-2)", () => {
  const layout = readFileSync(join(process.cwd(), "components", "native-layout.ts"), "utf8");
  const shell = readFileSync(join(process.cwd(), "components", "app-shell.tsx"), "utf8");
  const C = ".app-shell.native-shell-app.native-compact-rail";

  it("only targets a screen wider than any iPhone in portrait and smaller than any iPad", () => {
    expect(layout).toContain(
      '"(min-width: 450px) and (max-width: 759px) and (min-height: 450px) and (max-height: 800px)"',
    );
    // Set only inside the native shell, and never together with the wide class.
    expect(shell).toContain("const compact = !wide.matches && compactRail.matches;");
    expect(shell).toContain("setNativeCompactRail(compact);");
    expect(shell).toMatch(/if \(!isNativeShell\(\)\) return;\s*const wide = window\.matchMedia\(NATIVE_WIDE_QUERY\)/);
  });

  it("shares the right-hand rail and pill with the expanded layout", () => {
    expect(rule(`${R} .bottom-nav`)).toContain("position: fixed;");
    expect(rule(`${R} .app-header-actions`)).toContain("position: fixed;");
    expect(rule(`${R} .app-main`)).toContain("padding-right: var(--native-rail-column)");
  });

  it("lays the hero out as on page 1 and moves the Calendar tools into the column", () => {
    expect(rule(`${C} .home-hero`)).toMatch(/grid-template-areas:\s*"eyebrow eyebrow"\s*"name name"\s*"date strip"/);
    expect(rule(`${C} .calendar-page .calendar-month-row-actions`)).toContain("position: fixed;");
    expect(rule(`${C} .calendar-page .calendar-add-desktop`)).toContain("order: -1;");
    expect(rule(`${C} .calendar-fab`)).toContain("display: none;");
  });
});

describe("notifications/profile pill overlays", () => {
  it("keeps the tray and profile sheet (rendered inside the header) when the Home header collapses", () => {
    expect(css).toContain(
      ".app-shell.native-shell-app.native-wide-viewport:not(.native-status-column):has(.home-hero) .app-header > :is(.app-header-logo, .app-header-home, .app-header-botanical) {",
    );
    expect(css).not.toContain(".app-header > :not(.app-header-actions)");
  });

  it("stacks the header (and the sheets inside it) above the fixed rail", () => {
    const R = ".app-shell.native-shell-app:is(.native-wide-viewport, .native-compact-rail)";
    expect(rule(`${R} .app-header`)).toContain("z-index: 25;");
    expect(rule(`${R} .bottom-nav`)).toContain("z-index: 19;");
  });
});

describe("native right-hand column system (Duo outer and unfolded, iPad)", () => {
  const S = ".app-shell.native-shell-app.native-right-column";
  const C = `${S}.native-compact-rail`;
  const layout = readFileSync(join(process.cwd(), "components", "native-layout.ts"), "utf8");
  const shell = readFileSync(join(process.cwd(), "components", "app-shell.tsx"), "utf8");

  it("is an explicit layout state no iPhone gets", () => {
    // iPhones in landscape are at most ~440pt tall; the compact rail's own
    // query already excludes every iPhone.
    expect(layout).toContain('export const NATIVE_RIGHT_COLUMN_QUERY = "(min-height: 521px)";');
    expect(shell).toContain("const column = compact || (wide.matches && rightColumn.matches);");
    expect(shell).toContain("setNativeRightColumn(column);");
    expect(shell).toContain('${nativeRightColumn ? " native-right-column" : ""}');
    expect(shell).toMatch(/if \(!isNativeShell\(\)\) return;\s*const wide = window\.matchMedia\(NATIVE_WIDE_QUERY\)/);
    // The phone-landscape rules are untouched and never see the system.
    const short = css.slice(css.indexOf("@media (min-width: 760px) and (max-height: 520px) {"));
    expect(short.slice(0, short.indexOf("\n}\n"))).not.toContain("native-right-column");
  });

  it("derives every column position from one set of variables", () => {
    const vars = rule(S);
    expect(vars).toContain("--native-status-centre: calc(var(--safe-right) / 2);");
    expect(vars).toContain(
      "--native-rail-centre: max(calc(var(--native-rail-width) / 2 + 0.5rem), var(--native-status-centre));",
    );
    expect(vars).toContain("--native-rail-inset: calc(var(--native-rail-centre) - var(--native-rail-width) / 2);");
    expect(vars).toContain("--native-rail-gap: 12px;");
    expect(vars).toMatch(/--native-rail-column: max\(4\.75rem, calc\(var\(--native-rail-centre\) \+ var\(--native-rail-width\) \/ 2 \+ var\(--native-rail-gap\)\)\);/);
    expect(vars).toMatch(/--native-upper-max: calc\(100dvh - var\(--native-rail-top\) - var\(--native-dock-top\) - var\(--native-rail-gap\) - var\(--native-action-reserve\)\);/);
    // The compact rail no longer carries its own offsets.
    expect(css).not.toMatch(/native-compact-rail \.app-header-actions \{\s*[^}]*top:/);
    expect(rule(`.app-shell.native-shell-app.native-compact-rail .calendar-page .calendar-month-row-actions`)).not.toContain("top:");
    // The status indicator does not grow with the text size: px, not rem.
    expect(vars).toContain("--native-status-clearance: 120px;");
    expect(rule(C)).toContain("--native-status-clearance: 184px;");
  });

  it("keeps the upper group, Calendar tools included, a gap above the rail", () => {
    expect(rule(`${S} .app-header-actions`)).toContain("top: var(--native-rail-top);");
    expect(rule(`${S} .app-header-actions`)).toContain("max-height: var(--native-upper-max);");
    const tools = rule(`${C} .calendar-page .calendar-month-row-actions`);
    expect(tools).toContain("max-height: var(--native-upper-max);");
    expect(tools).toContain("right: var(--native-rail-inset);");
    expect(rule(C)).toContain("--native-tool-size: clamp(36px,");
    // Calendar's four tools fill the room left; at least one stays in view.
    expect(rule(C)).toContain("/ 4), 40px);");
    expect(tools).toContain("min-height: calc(var(--native-tool-size) + 0.75rem + 2px);");
    expect(tools).toContain("overflow-y: auto;");
  });

  it("reserves the page actions' room above the rail, so the upper group never covers them", () => {
    const vars = rule(S);
    expect(vars).toContain("--native-action-size: 44px;");
    expect(vars).toContain("--native-action-gap: 0.5rem;");
    expect(vars).toContain("--native-action-reserve: 0px;");
    // One action, then two (Back and Add): each with the column's gap.
    expect(rule(`${S}:has(> .consumer-action-dock > .consumer-action)`)).toContain(
      "--native-action-reserve: calc(var(--native-action-size) + var(--native-rail-gap));",
    );
    expect(rule(`${S}:has(> .consumer-action-dock > .consumer-action + .consumer-action)`)).toContain(
      "--native-action-reserve: calc(2 * var(--native-action-size) + var(--native-action-gap) + var(--native-rail-gap));",
    );
    // The actions are that size and spacing, on the rail's centre line.
    const dock = rule(".app-shell.native-right-column .consumer-action-dock");
    expect(dock).toContain("bottom: calc(var(--native-dock-top) + var(--native-rail-gap));");
    expect(dock).toContain("gap: var(--native-action-gap);");
    expect(dock).toContain("right: var(--native-rail-inset);");
    expect(dock).toContain("width: var(--native-rail-width);");
    const action = rule(".app-shell.native-right-column .consumer-action");
    for (const property of ["height", "min-height", "min-width", "width"]) {
      expect(action).toContain(`${property}: var(--native-action-size);`);
    }
    // Never sized from the upper group's room, which is sized from theirs.
    expect(action).not.toContain("--native-tool-size");
  });

  it("puts floating Add buttons in the column, the gap above the rail", () => {
    const fab = rule(`${S} .rr-fab`);
    expect(fab).toContain("bottom: calc(var(--native-dock-top) + var(--native-rail-gap));");
    expect(fab).toContain("right: var(--native-rail-inset);");
    expect(fab).toContain("width: var(--native-rail-width);");
    expect(rule(`${S} .rr-fab.drv-fab span`)).toContain("clip: rect(0 0 0 0);");
    // The rail is measured wherever the system applies.
    expect(shell).toContain("if (!nativeRightColumn || keyboardOpen || !shellElement) return;");
    expect(shell).toContain('shellElement.style.setProperty("--native-dock-height"');
  });

  it("puts the pill in the shell's header bar on every Duo route, and only on the Duo", () => {
    const D = ".app-shell.native-shell-app.native-status-column";
    // Set only with the right-hand column and a right safe-area inset: never
    // an iPad (no inset) or an iPhone (no right-hand column).
    expect(shell).toContain("setNativeStatusColumn(column && hasRightSafeAreaInset());");
    expect(shell).toContain('${nativeStatusColumn ? " native-status-column" : ""}');
    expect(layout).toContain("padding-right: var(--safe-right);");
    // One placement, not keyed to any page: a static row at the header bar's
    // right-hand end (the bar sits outside the scroll region, so it stays
    // put while content scrolls and content never passes under it).
    const pill = rule(`${D} .app-header-actions`);
    expect(pill).toContain("position: static;");
    expect(pill).toContain("flex-direction: row;");
    expect(pill).toContain("margin-block: -4px;");
    expect(rule(`${D} .app-header`)).toContain("grid-template-columns: auto minmax(0, 1fr) auto;");
    // No Duo rule is keyed to a page.
    expect(css).not.toMatch(/\.native-status-column(?!\))[^{]*:has\(/);
    // Unfolded Home keeps the bar; its hero drops the copied icon and name.
    expect(css).toContain(".app-shell.native-shell-app.native-wide-viewport:not(.native-status-column):has(.home-hero) .app-header {");
    expect(rule(`${D}.native-wide-viewport .home-hero`)).toMatch(/"eyebrow eyebrow strip"\s*"name date strip"/);
    expect(rule(`${D}.native-wide-viewport .home-hero :is(.home-hero-logo, .home-hero-home-name)`)).toContain("display: none;");
    // Calendar's transparent in-bar variant is for other compact screens.
    expect(css).toContain(".app-shell.native-shell-app.native-compact-rail:not(.native-status-column):has(.calendar-page .calendar-month-row-actions) .app-header-actions {");
    // The pill is never moved out of the header or duplicated.
    expect(shell).not.toContain("actionsTarget");
    expect(home).not.toContain("HeaderActionsSlot");
  });

  it("gives every rail label room and never lets it overflow", () => {
    expect(rule(S)).toContain("--native-rail-width: 4.25rem;");
    expect(rule(C)).toContain("--native-rail-width: 4rem;");
    expect(rule(`${S} .bottom-nav a span`)).toContain("text-overflow: ellipsis;");
  });
});
