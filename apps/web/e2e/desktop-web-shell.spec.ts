import { expect, test, type Page, type Request } from "@playwright/test";
import { clickAddEvent, mock } from "./support/calendar";

// The desktop web layer (1280px and wider, browser only) on the real app with
// every API answer mocked. Crossing 1279/1280px (a window resize, a 13" iPad
// Pro rotating) changes presentation only: an open sheet stays open with its
// draft, and Home does not load its data again.

const FEATURES = ["calendar", "location_search", "app_themes", "nudges", "meals", "shopping", "wish_lists"];
// Home's summary and today's meals (the Calendar mocks answer everything else).
function homeAnswers(path: string) {
  if (path === "/homes/home-1/summary") return { home_name: "Test Home", member_count: 1, pending_invitations: 0, today_events: [], next_event: null };
  if (path.endsWith("/meal-plan/day")) return { date: "2026-12-17", entries: [] };
  return undefined;
}

// Window resizing needs a desktop browser; the phone project emulates one device.
test.skip(({ isMobile }) => isMobile, "desktop browsers only");

async function open(page: Page, path: string, width: number, height = 900) {
  await page.setViewportSize({ width, height });
  await mock(page, { features: FEATURES, answer: homeAnswers });
  await page.goto(path);
  await expect(page.locator('nav[aria-label="Primary navigation"]:visible').first()).toBeVisible();
}

const dock = (page: Page) => page.getByRole("complementary", { name: "Around the house" });
const railGroup = (page: Page) => page.getByRole("group", { name: "Around the house" });

test("the dock presents Around the house below 1280px and the rail from 1280px", async ({ page }) => {
  await open(page, "/home", 1279);
  await expect(dock(page)).toBeVisible();
  await expect(railGroup(page)).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Add", exact: true })).toHaveCount(0);

  await page.setViewportSize({ width: 1280, height: 900 });
  await expect(railGroup(page)).toBeVisible();
  await expect(dock(page)).toBeHidden();
  await expect(railGroup(page).getByRole("link", { name: "Meal plans" })).toHaveAttribute("href", "/meal-plans");
  // The page no longer reserves the dock's height.
  const padding = await page.locator(".app-main").evaluate((element) => getComputedStyle(element).paddingBottom);
  expect(parseFloat(padding)).toBeLessThanOrEqual(64);

  await page.setViewportSize({ width: 1279, height: 900 });
  await expect(dock(page)).toBeVisible();
  await expect(railGroup(page)).toHaveCount(0);
});

for (const [name, sizes] of [
  ["a window resize across 1280px", [[1279, 900], [1280, 900], [1279, 900], [1440, 900]]],
  ["a 13-inch iPad Pro rotating", [[1024, 1366], [1366, 1024], [1024, 1366]]],
] as const) {
  test(`${name} keeps the open Add event sheet and its draft`, async ({ page }) => {
    await open(page, "/calendar", sizes[0][0], sizes[0][1]);
    await clickAddEvent(page);
    const sheet = page.getByRole("dialog", { name: "Add event" });
    await expect(sheet).toBeVisible();
    const title = sheet.getByLabel("Title", { exact: false }).first();
    await title.fill("Kept draft");
    for (const [width, height] of sizes.slice(1)) {
      await page.setViewportSize({ width, height });
      await expect(sheet, `${width}x${height}`).toBeVisible();
      await expect(title, `${width}x${height}`).toHaveValue("Kept draft");
    }
  });
}

test("crossing 1280px does not load Home's data again", async ({ page }) => {
  await open(page, "/home", 1279);
  await page.waitForLoadState("networkidle");
  const after: string[] = [];
  const record = (request: Request) => {
    const url = new URL(request.url());
    if (url.pathname.startsWith("/api/v1/")) after.push(`${request.method()} ${url.pathname}`);
  };
  page.on("request", record);
  for (const width of [1280, 1279, 1280, 1279, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await page.waitForTimeout(250);
  }
  await page.waitForLoadState("networkidle");
  page.off("request", record);
  // The first time the desktop layer appears, its own data is asked for once:
  // the rail's Nudges count (routines, reminders) and Home's This week (the
  // week's events, the week-start preference) and Household lists. Nothing
  // is asked for twice, and nothing Home loaded at 1279px is loaded again.
  const firstTime = /\/(routines|reminders|events|lists|notification-preferences|preferences)$/;
  expect(after.filter((entry) => !firstTime.test(entry))).toEqual([]);
  expect(after.length).toBe(new Set(after).size);
});

test("below 1280px Home makes none of the desktop layer's requests", async ({ page }) => {
  const seen: string[] = [];
  page.on("request", (request) => seen.push(new URL(request.url()).pathname));
  await open(page, "/home", 1279);
  await page.waitForLoadState("networkidle");
  expect(seen.filter((path) => /\/homes\/home-1\/(events|lists)$/.test(path))).toEqual([]);
  await expect(page.locator(".home-this-week, .home-household-lists, .home-meals-desk, .home-hero-glance")).toHaveCount(0);
});

test("a This week day opens Calendar's Week view on that day", async ({ page }) => {
  await open(page, "/home", 1440);
  const days = page.locator(".home-week-day");
  await expect(days).toHaveCount(7);
  const href = (await days.nth(5).getAttribute("href"))!;
  const day = href.split("date=")[1]!;
  await days.nth(5).click();
  await expect(page).toHaveURL(new RegExp(`/calendar\\?view=week&date=${day}$`));
  await expect(page.getByLabel("Calendar view").first()).toHaveValue("week");
  const label = new Intl.DateTimeFormat("en-GB", { day: "numeric", timeZone: "UTC" }).format(new Date(`${day}T00:00:00Z`));
  await expect(page.locator(".calendar-page")).toContainText(label);
});

test("Nudges' floating Add gives way to the header Add from 1280px", async ({ page }) => {
  await open(page, "/settings/routines-reminders", 1279);
  const floating = page.locator(".consumer-action-dock .consumer-primary-action");
  await expect(floating).toBeVisible();
  await page.setViewportSize({ width: 1280, height: 900 });
  await expect(floating).toBeHidden();
  await expect(page.getByRole("button", { name: "Add", exact: true }).first()).toBeVisible();
  await page.setViewportSize({ width: 1279, height: 900 });
  await expect(floating).toBeVisible();
});

test("?create=event opens Add event once and leaves no history entry", async ({ page }) => {
  await open(page, "/home", 1440);
  await page.goto("/calendar?create=event");
  const sheet = page.getByRole("dialog", { name: "Add event" });
  await expect(sheet).toBeVisible();
  await expect(page).toHaveURL(/\/calendar$/);
  await sheet.getByRole("button", { name: "Cancel" }).click();
  await expect(sheet).toBeHidden();
  await page.goBack();
  await expect(page).toHaveURL(/\/home$/);
});

test("?create= ignores anything that is not a create intent", async ({ page }) => {
  for (const value of ["bogus", "invite", "%3Cscript%3E"]) {
    await open(page, `/calendar?create=${value}`, 1440);
    await page.waitForLoadState("networkidle");
    await expect(page.getByRole("dialog", { name: "Add event" }), value).toHaveCount(0);
    await expect(page, value).toHaveURL(new RegExp(`create=${value}`));
  }
});

test("the header Add menu works from the keyboard and opens the event form", async ({ page }) => {
  await open(page, "/home", 1440);
  const add = page.getByRole("button", { name: "Add", exact: true });
  await add.focus();
  await page.keyboard.press("ArrowDown");
  const menu = page.getByRole("menu", { name: "Add" });
  await expect(menu).toBeVisible();
  await expect(menu.getByRole("menuitem")).toHaveText(["Event", "Reminder", "Routine", "To-do", "Meal", "Invite family"]);
  await expect(menu.getByRole("menuitem", { name: "Event" })).toBeFocused();
  await page.keyboard.press("End");
  await expect(menu.getByRole("menuitem", { name: "Invite family" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(menu).toBeHidden();
  await expect(add).toBeFocused();

  await add.click();
  await menu.getByRole("menuitem", { name: "Event" }).click();
  await expect(page.getByRole("dialog", { name: "Add event" })).toBeVisible();
  await expect(page).toHaveURL(/\/calendar$/);
});

test("the profile moves from the header to the rail's member card", async ({ page }) => {
  await open(page, "/home", 1440);
  await expect(page.getByRole("button", { name: "Open profile menu", exact: true })).toBeHidden();
  await page.getByRole("button", { name: /Open profile menu for/ }).click();
  const menu = page.getByLabel("Account menu");
  await expect(menu).toBeVisible();
  await expect(menu.getByRole("link", { name: "Settings" })).toBeVisible();
  // Opens above the card, inside the window.
  const box = (await menu.boundingBox())!;
  expect(box.y).toBeGreaterThanOrEqual(0);
  expect(box.y + box.height).toBeLessThanOrEqual(900);

  await page.setViewportSize({ width: 1279, height: 900 });
  await expect(page.getByRole("button", { name: "Open profile menu", exact: true })).toBeVisible();
});
