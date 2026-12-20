import { expect, test, type Page } from "@playwright/test";
import { mock } from "./support/calendar";

// Family, Driveway, Budget and More in the browser's desktop layer (1280px
// and wider), on the real app with every API answer mocked. Family leads with
// its member cards (from the data it already loads); Driveway, Budget and
// More only get the desktop frame. Below 1280px each is as released.

test.skip(({ viewport }) => (viewport?.width ?? 0) < 760, "phones");

const members = ["Megan", "Tom", "Joshua"].map((display_name, index) => ({
  user_id: `u${index + 1}`, display_name, role: index === 0 ? "owner" : "member", relationship: index === 0 ? "home_admin" : "child",
  colour: "teal", avatar_version: null, principal_type: index === 0 ? "adult" : "child",
}));

function answers(path: string) {
  if (path === "/homes/home-1/summary") return { home_name: "Test Home", member_count: 3, pending_invitations: 0, today_events: [], next_event: null };
  if (path.endsWith("/meal-plan/day")) return { date: "2026-12-18", entries: [] };
  return undefined;
}

async function open(page: Page, path: string, width: number) {
  await page.setViewportSize({ width, height: 900 });
  await mock(page, { members, features: ["calendar", "app_themes", "nudges", "meals", "driveway", "budget"], answer: answers });
  // Budget's own "not available" state: the frame is the same main.budget-page.
  await page.route("**/api/v1/homes/home-1/budget", (route) => route.fulfill({ status: 404, contentType: "application/json", body: "{}" }));
  await page.goto(path);
  await expect(page.locator('nav[aria-label="Primary navigation"]:visible').first()).toBeVisible();
}

test("Family leads with its member cards, an Invite tile and Invite family from 1280px", async ({ page }) => {
  await open(page, "/people", 1440);
  const cards = page.locator(".family-everyone-card");
  await expect(cards).toHaveCount(3);
  await expect(page.getByRole("link", { name: "Invite family" })).toHaveAttribute("href", "/settings/members");
  await expect(page.getByRole("link", { name: "Invite someone" })).toBeVisible();
  await expect(cards.first().getByText("Member colour")).toBeVisible();
  // The cards come first, four to a row at 1440px.
  const [first, second] = [(await cards.nth(0).boundingBox())!, (await cards.nth(1).boundingBox())!];
  expect(Math.abs(first.y - second.y)).toBeLessThan(1);
  const feed = (await page.locator(".family-feed-card").boundingBox())!;
  expect(feed.y).toBeGreaterThan(first.y + first.height);
});

test.describe("below 1280px", () => {
  // The window starts at this size rather than being resized to it.
  test.use({ viewport: { width: 1279, height: 900 } });
  test("Family is as released", async ({ page }) => {
  await open(page, "/people", 1279);
  // The page's own; below 1280px the Around the house dock has its own Invite family.
  await expect(page.locator("main").getByRole("link", { name: "Invite family" })).toHaveCount(0);
  await expect(page.locator("main").getByRole("link", { name: "Invite someone" })).toHaveCount(0);
  await expect(page.locator(".family-everyone-summary").first()).toBeVisible();
  await expect(page.locator(".family-status-row")).toBeVisible();
  });
});

for (const [name, path, selector, released] of [
  ["Driveway", "/driveway", "main.drv-page", "1040px"],
  ["Budget", "/budget", "main.budget-page", "1100px"],
] as const) {
  test(`${name} gets the wider desktop frame from 1280px and keeps its released width below`, async ({ page }) => {
    await open(page, path, 1279);
    const main = page.locator(selector).first();
    await expect(main).toHaveCSS("max-width", released);
    await page.setViewportSize({ width: 1440, height: 900 });
    await expect(main).toHaveCSS("max-width", "1320px");
    expect((await main.boundingBox())!.width).toBeGreaterThan(Number.parseFloat(released));
  });
}

test("More lays out its groups in two columns from 1280px, one below", async ({ page }) => {
  await open(page, "/settings", 1440);
  const groups = page.locator(".more-group");
  await expect(groups.nth(1)).toBeVisible();
  const [a, b] = [(await groups.nth(0).boundingBox())!, (await groups.nth(1).boundingBox())!];
  expect(Math.abs(a.y - b.y)).toBeLessThan(1);
  await page.setViewportSize({ width: 1279, height: 900 });
  await expect.poll(async () => (await groups.nth(1).boundingBox())!.y).toBeGreaterThan(a.y + 10);
});
