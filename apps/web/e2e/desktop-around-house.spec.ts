import { expect, test, type Page, type Request } from "@playwright/test";
import { mock } from "./support/calendar";

// Nudges, Meal plans, Lists and Wishlists in the browser's desktop layer
// (1280px and wider), on the real app with every API answer mocked: the open
// list or wishlist in the URL (links, Back and old links), the week of meals
// as a grid from the week the page already loads, and Nudges' row actions.
// Below 1280px each page is as released.

test.skip(({ viewport }) => (viewport?.width ?? 0) < 760, "phones");

const FEATURES = ["calendar", "app_themes", "nudges", "meals", "shopping", "wish_lists"];
const at = "2026-12-01T09:00:00Z";
const today = (() => {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
})();

const list = (id: string, name: string, items: string[]) => ({
  id, name, icon: null, item_count: items.length, remaining_count: items.length, created_by: "u1", scope: "personal",
  created_at: at, updated_at: at, commercial_access: "normal",
});
const LISTS = [list("l1", "Groceries", ["Milk", "Bread"]), list("l2", "Packing", ["Passport"])];
const listDetail = (id: string) => {
  const summary = LISTS.find((row) => row.id === id)!;
  const texts = id === "l1" ? ["Milk", "Bread"] : ["Passport"];
  return {
    ...summary, sections: [], source_template_id: null, source_template_name: null,
    items: texts.map((text, index) => ({
      id: `${id}-i${index}`, position: index, section_id: null, text, quantity: null, note: null,
      assigned_member_id: null, is_checked: false, completed_at: null, completed_by: null,
    })),
  };
};

const wishlist = (id: string, title: string, owner: boolean) => ({
  id, home_id: "home-1", title, occasion: "birthday", occasion_date: null, description: null,
  owner_user_id: owner ? "u1" : "u2", owner_display_name: owner ? "Megan" : "Tom", item_count: 1,
  is_owner: owner, home_visible: true, share_count: 0, created_at: at, updated_at: at,
});
const WISHLISTS = [wishlist("w1", "Birthday ideas", true), wishlist("w2", "Tom's Christmas", false)];
const wishlistDetail = (id: string) => {
  const summary = WISHLISTS.find((row) => row.id === id)!;
  const item = { id: `${id}-g1`, name: id === "w1" ? "Book" : "Board game", url: null, price: null, currency: null, note: null, image_url: null, quantity: 1, sort_order: 0, created_at: at, updated_at: at };
  return summary.is_owner
    ? { ...summary, items: [item] }
    : { ...summary, items: [{ ...item, reservation_status: "available", reserved_by_display_name: null }] };
};

function answers(path: string, method: string) {
  if (method !== "GET") return undefined;
  if (path === "/homes/home-1/lists") return { items: LISTS };
  const listMatch = /^\/homes\/home-1\/lists\/(l\d)$/.exec(path);
  if (listMatch) return listDetail(listMatch[1]!);
  if (path === "/homes/home-1/wishlists") return { items: WISHLISTS };
  if (path === "/wishlists/shared-with-me") return { items: [] };
  const wishMatch = /^\/wishlists\/(w\d)$/.exec(path);
  if (wishMatch) return wishlistDetail(wishMatch[1]!);
  if (path === "/homes/home-1/meal-plan/week") {
    const start = new Date(`${today}T00:00:00Z`);
    start.setUTCDate(start.getUTCDate() - ((start.getUTCDay() + 6) % 7));
    const days = Array.from({ length: 7 }, (_, index) => {
      const date = new Date(start);
      date.setUTCDate(start.getUTCDate() + index);
      return date.toISOString().slice(0, 10);
    });
    return {
      start_date: days[0], days: days.map((date, index) => ({
        date,
        entries: index === 1 ? [{
          id: "m1", meal_id: null, meal_name: null, quick_meal_name: "Vegetable lasagne with a Wolfeschlegelsteinhausenbergerdorff", meal_image_url: null, is_favourite: false,
          date, meal_slot: "dinner", time: null, member_ids: [], cook_member_id: null, makes_leftovers: false, created_by: "u1", updated_at: at,
        }] : [],
      })),
    };
  }
  if (path === "/homes/home-1/meal-plan/day") return { date: today, entries: [] };
  if (path === "/homes/home-1/meals") {
    return { items: [{ id: "fav1", name: "Roast chicken", description: null, image_url: null, meal_type: "dinner", prep_minutes: null, cook_minutes: null, servings: null, is_favourite: true, tags: [], ingredient_count: 0, created_at: at, updated_at: at }] };
  }
  if (path === "/homes/home-1/todos") {
    return { items: [{ id: "t1", title: "Water the plants", description: null, scope: "personal", owner_user_id: "u1", category: null, due_date: today, completed_at: null, completed_by: null, member_ids: [], overdue: false, created_by: "u1", updated_at: at }] };
  }
  return undefined;
}

async function open(page: Page, path: string, width = 1440, height = 900, before?: (page: Page) => Promise<void>) {
  await page.setViewportSize({ width, height });
  const requests: string[] = [];
  page.on("request", (request: Request) => {
    const url = new URL(request.url());
    if (url.pathname.startsWith("/api/v1/")) requests.push(url.pathname.replace(/^\/api\/v1/, ""));
  });
  await mock(page, { features: FEATURES, answer: answers });
  if (before) await before(page);
  await page.goto(path);
  await expect(page.locator('nav[aria-label="Primary navigation"]:visible').first()).toBeVisible();
  return requests;
}
const pane = (page: Page, name: string) => page.getByRole("region", { name, exact: true });

test.describe("Lists", () => {
  test("opens the first list beside the index, keeps the choice in the URL, and Back returns", async ({ page }) => {
    await open(page, "/lists");
    // The first list shows without being written into the URL.
    await expect(page).toHaveURL(/\/lists$/);
    await expect(pane(page, "Groceries")).toBeVisible();
    await expect(pane(page, "Groceries").getByText("Milk")).toBeVisible();
    await page.getByRole("link", { name: /Packing/ }).click();
    await expect(page).toHaveURL(/\/lists\?list=l2$/);
    await expect(pane(page, "Packing").getByText("Passport")).toBeVisible();
    await expect(page.getByRole("link", { name: /Packing/ })).toHaveAttribute("aria-current", "true");
    await page.goBack();
    await expect(page).toHaveURL(/\/lists$/);
    await expect(pane(page, "Groceries")).toBeVisible();
  });

  test("arriving never navigates again once loaded, so leaving at once is not pulled back", async ({ page }) => {
    await open(page, "/lists");
    await expect(pane(page, "Groceries")).toBeVisible();
    const navigations: string[] = [];
    page.on("framenavigated", (frame) => { if (frame === page.mainFrame()) navigations.push(frame.url()); });
    await page.waitForTimeout(500);
    expect(navigations).toEqual([]);
  });

  test("a link to a list opens it, and the old link to its own page still works", async ({ page }) => {
    await open(page, "/lists?list=l2");
    await expect(pane(page, "Packing")).toBeVisible();
    await page.goto("/lists/l2");
    await expect(page.getByRole("heading", { level: 1, name: "Packing" })).toBeVisible();
  });

  test("ignores a malformed choice in the URL", async ({ page }) => {
    await open(page, "/lists?list=..%2F..%2Fx");
    await expect(pane(page, "Groceries")).toBeVisible();
  });

  test("below 1280px rows open the list's own page as released, and a ?list= link lands there", async ({ page }) => {
    await open(page, "/lists", 1279);
    await expect(page.locator(".lists-main").getByRole("link", { name: /Groceries/ })).toHaveAttribute("href", "/lists/l1");
    await expect(page.getByRole("region", { name: "Groceries" })).toHaveCount(0);
    await page.goto("/lists?list=l2");
    await expect(page).toHaveURL(/\/lists\/l2$/);
    await expect(page.getByRole("heading", { level: 1, name: "Packing" })).toBeVisible();
  });

  test("narrowing below 1280px with an item open keeps its sheet and draft", async ({ page }) => {
    await open(page, "/lists?list=l1");
    await pane(page, "Groceries").getByRole("button", { name: "Milk" }).click();
    const sheet = page.getByRole("dialog", { name: "Edit item" });
    await sheet.getByLabel("Note (optional)").fill("Semi-skimmed");
    await page.setViewportSize({ width: 1024, height: 768 });
    await expect(sheet).toBeVisible();
    await expect(sheet.getByLabel("Note (optional)")).toHaveValue("Semi-skimmed");
  });
});

test.describe("Wishlists", () => {
  test("opens the first wishlist beside the index, keeps the choice in the URL, and Back returns", async ({ page }) => {
    await open(page, "/wish-lists");
    await expect(page).toHaveURL(/\/wish-lists$/);
    await expect(pane(page, "Birthday ideas").getByText("Book")).toBeVisible();
    await page.getByRole("link", { name: /Tom's Christmas/ }).click();
    await expect(page).toHaveURL(/\/wish-lists\?wishlist=w2$/);
    // Another member's wishlist: Reserve, as on its own page.
    await expect(pane(page, "Tom's Christmas").getByText("Board game")).toBeVisible();
    await page.goBack();
    await expect(page).toHaveURL(/\/wish-lists$/);
    await expect(pane(page, "Birthday ideas")).toBeVisible();
  });

  test("below 1280px a ?wishlist= link lands on the wishlist's own page, which still works", async ({ page }) => {
    await open(page, "/wish-lists?wishlist=w2", 1279);
    await expect(page).toHaveURL(/\/wish-lists\/w2$/);
    await expect(page.getByRole("heading", { level: 1, name: "Tom's Christmas" })).toBeVisible();
  });
});

test.describe("Meal plans", () => {
  test("opens on the week as a grid, from the week request alone, and an empty cell adds that meal", async ({ page }) => {
    const requests = await open(page, "/meal-plans");
    const grid = page.getByRole("region", { name: "Week of meals" });
    await expect(grid.getByText("1 of 21 meals planned")).toBeVisible();
    await expect(grid.getByRole("button", { name: /^Vegetable lasagne with a Wolfeschlegelsteinhausenbergerdorff, dinner on / })).toBeVisible();
    expect(requests.filter((path) => path.endsWith("/meal-plan/week")).length).toBeGreaterThan(0);
    expect(requests.filter((path) => path.endsWith("/meal-plan/day"))).toEqual([]);
    await grid.getByRole("button", { name: /^Add breakfast on / }).first().click();
    await expect(page.getByRole("dialog").filter({ hasText: /Breakfast/ }).first()).toBeVisible();
  });

  test("a meal's name wraps only at its spaces; a word too long ends in an ellipsis, with the full name kept", async ({ page }) => {
    await open(page, "/meal-plans", 1280);
    const entry = page.getByRole("region", { name: "Week of meals" }).locator(".meal-week-grid-entry").first();
    await expect(entry).toHaveAttribute("title", "Vegetable lasagne with a Wolfeschlegelsteinhausenbergerdorff");
    const name = entry.locator("strong");
    await expect(name).toHaveCSS("overflow-wrap", "normal");
    await expect(name).toHaveCSS("word-break", "normal");
    await expect(name).toHaveCSS("text-overflow", "ellipsis");
    await expect(name).toHaveCSS("overflow-x", "hidden");
    // Nothing spills out of the cell.
    const [cell, text] = [(await entry.boundingBox())!, (await name.boundingBox())!];
    expect(text.x + text.width).toBeLessThanOrEqual(cell.x + cell.width + 0.5);
  });

  test("the side column sits below the week from 1280 to 1439px and beside it from 1440px", async ({ page }) => {
    await open(page, "/meal-plans", 1280);
    const grid = page.getByRole("region", { name: "Week of meals" });
    const side = page.getByRole("complementary", { name: "Meal planning shortcuts" });
    const [gridBox, sideBox] = [(await grid.boundingBox())!, (await side.boundingBox())!];
    expect(sideBox.y).toBeGreaterThan(gridBox.y + gridBox.height);
    await page.setViewportSize({ width: 1440, height: 900 });
    await expect.poll(async () => (await side.boundingBox())!.x).toBeGreaterThan((await grid.boundingBox())!.x + (await grid.boundingBox())!.width);
  });

  test("Family favourites: the saved-meals request once, favourites only, and a favourite opens Plan this meal", async ({ page }) => {
    const requests: string[] = [];
    await open(page, "/meal-plans", 1440, 900, async (target) => {
      target.on("request", (request) => {
        const url = new URL(request.url());
        if (url.pathname.endsWith("/homes/home-1/meals")) requests.push(url.search);
      });
    });
    const favourites = page.getByRole("region", { name: "Family favourites" });
    await expect(favourites.getByRole("button", { name: "Plan Roast chicken" })).toBeVisible();
    // Crossing 1280px and back, and Day and Week, do not ask again.
    await page.setViewportSize({ width: 1279, height: 900 });
    await expect(favourites).toHaveCount(0);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.getByRole("tab", { name: "Day" }).click();
    await expect(favourites).toBeVisible();
    expect(requests).toEqual(["?favourite=true"]);
    await favourites.getByRole("button", { name: "Plan Roast chicken" }).click();
    await expect(page.getByRole("dialog").filter({ hasText: "Roast chicken" }).first()).toBeVisible();
  });

  test("Family favourites: hidden if the request fails, and never asked for below 1280px", async ({ page }) => {
    const failing = async (target: Page) => {
      await target.route("**/api/v1/homes/home-1/meals*", (route) => route.fulfill({ status: 500, contentType: "application/json", body: "{}" }));
    };
    await open(page, "/meal-plans", 1440, 900, failing);
    await expect(page.getByRole("region", { name: "Week of meals" })).toBeVisible();
    await expect(page.getByRole("complementary", { name: "Meal planning shortcuts" }).getByText("Shopping list")).toBeVisible();
    await expect(page.getByRole("region", { name: "Family favourites" })).toHaveCount(0);

    const narrow = await open(page, "/meal-plans", 1279);
    await expect(page.getByRole("tab", { name: "Day" })).toHaveAttribute("aria-selected", "true");
    expect(narrow.filter((path) => path.endsWith("/homes/home-1/meals"))).toEqual([]);
  });

  test("below 1280px opens on the day as released", async ({ page }) => {
    const requests = await open(page, "/meal-plans", 1279);
    await expect(page.getByRole("region", { name: "Week of meals" })).toHaveCount(0);
    await expect(page.getByRole("tab", { name: "Day" })).toHaveAttribute("aria-selected", "true");
    await expect.poll(() => requests.filter((path) => path.endsWith("/meal-plan/day")).length).toBeGreaterThan(0);
  });
});

test.describe("Nudges", () => {
  test("with a mouse, a row's Edit and Delete show on hover and on keyboard focus", async ({ page }) => {
    await open(page, "/settings/routines-reminders");
    const card = page.locator(".rr-card", { hasText: "Water the plants" });
    const actions = card.locator(".rr-card-actions");
    await expect(actions).toHaveCSS("opacity", "0");
    await card.hover();
    await expect(actions).toHaveCSS("opacity", "1");
    await page.mouse.move(5, 5);
    await expect(actions).toHaveCSS("opacity", "0");
    await card.getByRole("button", { name: /Complete Water the plants/ }).focus();
    await expect(actions).toHaveCSS("opacity", "1");
    await page.keyboard.press("Tab");
    await expect(card.getByRole("button", { name: "Edit" })).toBeFocused();
  });

  test.describe("on a touch screen at 1366px", () => {
    test.use({ hasTouch: true, isMobile: true });
    test("keeps the released Edit and Delete strip, always shown", async ({ page }) => {
      await open(page, "/settings/routines-reminders", 1366, 1024);
      const actions = page.locator(".rr-card", { hasText: "Water the plants" }).locator(".rr-card-actions");
      await expect(actions).toHaveCSS("opacity", "1");
      await expect(actions).toHaveCSS("border-top-width", "1px");
    });
  });
});
