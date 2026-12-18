import { expect, test, type Page } from "@playwright/test";
import { clickAddEvent, mock } from "./support/calendar";

// Calendar in the browser desktop layer (1280px and wider), on the real app
// with every API answer mocked: the side panel, the Week and Day time grid,
// the Month grid's busy days, the keyboard, the Add event form's two columns,
// and touch swiping on a 13" iPad Pro in landscape.

// The phone project is out of scope; touch screens at 1280px and wider are
// covered below by their own describe.
test.skip(({ viewport }) => (viewport?.width ?? 0) < 760, "phones");

const day = (offset: number, hour: number, minute = 0) => {
  const date = new Date();
  date.setUTCDate(date.getUTCDate() + offset);
  date.setUTCHours(hour, minute, 0, 0);
  return date.toISOString();
};
const midnight = (offset: number) => day(offset, 0);
const occurrence = (id: string, start: string, end: string, extra: Record<string, unknown> = {}) => ({
  occurrence_id: id, event_id: id, calendar_id: "cal-1", title: id, start_at: start, end_at: end, is_all_day: false,
  timezone: "UTC", description: null, location_text: null, label: null, calendar_color: "teal", member_ids: [],
  recurrence: "none", reminder_minutes: null, created_by: "u1", updated_at: start, occurrence_start: start, ...extra,
});

const members = ["Megan", "Tom", "Joshua"].map((display_name, index) => ({
  user_id: `u${index + 1}`, display_name, role: "member", colour: "teal", avatar_version: null, principal_type: "adult",
}));

const EVENTS = [
  occurrence("Swimming", day(0, 9), day(0, 10)),
  occurrence("Call", day(0, 9, 30), day(0, 10, 30)),
  occurrence("Lunch", day(0, 12), day(0, 13)),
  occurrence("Trip", midnight(-1), midnight(2), { is_all_day: true }),
  ...Array.from({ length: 8 }, (_, index) => occurrence(`Busy ${index + 1}`, day(1, 8 + index), day(1, 8 + index, 30))),
];

async function calendar(page: Page, width = 1440, height = 900, view?: string) {
  await page.setViewportSize({ width, height });
  if (view) await page.addInitScript((saved) => window.localStorage.setItem("mykhaya.calendar.view", saved), view);
  const mocked = await mock(page, {
    features: ["calendar", "location_search", "app_themes"],
    members,
    answer: (path, method) => (method === "GET" && path === "/homes/home-1/events" ? { items: EVENTS } : undefined),
  });
  await page.goto("/calendar");
  await expect(page.locator('nav[aria-label="Primary navigation"]:visible').first()).toBeVisible();
  return mocked;
}
const side = (page: Page) => page.getByRole("complementary", { name: "Calendar details and filters" });

test("the side panel shows the selected day, Who and Calendars, and stays in view", async ({ page }) => {
  await calendar(page, 1440, 700);
  await expect(side(page)).toBeVisible();
  await expect(side(page).getByRole("radio", { name: "Everyone" })).toBeChecked();
  await expect(side(page).getByRole("group", { name: "Calendars" })).toBeVisible();
  await expect(side(page).getByText("Lunch")).toBeVisible();
  const before = (await side(page).boundingBox())!.y;
  await page.mouse.wheel(0, 400);
  await page.waitForTimeout(200);
  const after = (await side(page).boundingBox())!.y;
  expect(after).toBeGreaterThan(0);
  expect(after).toBeLessThanOrEqual(before);
  await expect(side(page)).toBeInViewport();
});

test("an event's details show in the panel; Edit is the released sheet; Cancel comes back", async ({ page }) => {
  await calendar(page);
  await side(page).getByText("Lunch").click();
  const details = side(page).getByRole("region", { name: "Lunch" });
  await expect(details).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await details.getByRole("button", { name: "Edit", exact: true }).click();
  const edit = page.getByRole("dialog", { name: "Edit event" });
  await expect(edit).toBeVisible();
  await edit.getByRole("button", { name: "Cancel" }).click();
  await expect(edit).toHaveCount(0);
  await expect(details).toBeVisible();
});

test("narrowing below 1280px turns the panel's event into its sheet, nothing lost", async ({ page }) => {
  await calendar(page);
  await side(page).getByText("Lunch").click();
  await page.setViewportSize({ width: 1279, height: 900 });
  await expect(page.getByRole("dialog", { name: "Lunch" })).toBeVisible();
});

test("Week puts overlapping events side by side and a multi-day event as one bar", async ({ page }) => {
  await calendar(page, 1440, 900, "week");
  const swim = page.locator(".time-grid-event", { hasText: "Swimming" });
  const call = page.locator(".time-grid-event", { hasText: "Call" });
  const [a, b] = [(await swim.boundingBox())!, (await call.boundingBox())!];
  expect(a.x + a.width).toBeLessThanOrEqual(b.x + 1);
  expect(Math.abs(a.width - b.width)).toBeLessThan(2);
  await expect(page.locator(".time-grid-all-day-event", { hasText: "Trip" })).toHaveCount(1);
  await expect(page.locator(".time-grid-now")).toHaveCount(1);
});

test("Day uses the same grid for one day", async ({ page }) => {
  await calendar(page, 1440, 900, "day");
  await expect(page.locator(".time-grid-day")).toHaveCount(1);
  await expect(page.locator(".time-grid-event", { hasText: "Call" })).toBeVisible();
});

test("a busy day shows four lanes and +N more; the panel lists them all", async ({ page }) => {
  await calendar(page, 1440, 900, "month");
  // Tomorrow has the Trip bar and eight events: four lanes, then "+5 more".
  await expect(page.getByText("+5 more").first()).toBeVisible();
  await page.getByText("+5 more").first().click();
  for (let index = 1; index <= 8; index += 1) await expect(side(page).getByText(`Busy ${index}`)).toBeVisible();
});

test("each day's + shows on hover and on keyboard focus, follows its day in the tab order and adds on that day", async ({ page }) => {
  await calendar(page, 1440, 900, "month");
  const live = page.locator(".calendar-month-swipe-panel:not([aria-hidden])");
  const day = live.locator(".calendar-day:not(.outside)").first();
  const add = live.locator(".calendar-day:not(.outside) + .calendar-day-add").first();
  const first = new Date();
  const expected = `${first.getUTCFullYear()}-${String(first.getUTCMonth() + 1).padStart(2, "0")}-01`;
  await expect(add).toHaveAccessibleName(/^Add event on \w+,? 1 \w+ \d{4}$/);
  await expect(add).toHaveCSS("opacity", "0");
  await day.hover();
  await expect(add).toHaveCSS("opacity", "1");
  await page.mouse.move(5, 5);
  await expect(add).toHaveCSS("opacity", "0");
  // By keyboard: the + appears with its day's focus and is the next stop.
  await day.focus();
  await page.keyboard.press("Shift+Tab");
  await page.keyboard.press("Tab");
  await expect(day).toBeFocused();
  await expect(add).toHaveCSS("opacity", "1");
  await page.keyboard.press("Tab");
  await expect(add).toBeFocused();
  await page.keyboard.press("Enter");
  const sheet = page.getByRole("dialog", { name: "Add event" });
  await expect(sheet.getByLabel("Date", { exact: true })).toHaveValue(expected);
});

test("Left and Right change the period only while the grid has focus", async ({ page }) => {
  await calendar(page, 1440, 900, "month");
  const title = page.locator(".calendar-month-label");
  const start = await title.textContent();
  await page.locator("body").press("ArrowRight");
  await expect(title).toHaveText(start!);
  await page.getByRole("button", { name: "Search events" }).click();
  await page.getByRole("searchbox", { name: "Search events by title" }).press("ArrowRight");
  await expect(title).toHaveText(start!);
  const grid = page.getByRole("group", { name: /Month grid/ });
  await grid.focus();
  await page.keyboard.press("ArrowRight");
  await expect(title).not.toHaveText(start!);
  await page.keyboard.press("ArrowLeft");
  await expect(title).toHaveText(start!);
  // No single-key shortcuts.
  for (const key of ["t", "m", "w", "d", "n"]) await page.keyboard.press(key);
  await expect(title).toHaveText(start!);
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("the Add form is two columns from 1280px and saves with Ctrl+Enter", async ({ page }) => {
  const { saved } = await calendar(page);
  await clickAddEvent(page);
  const sheet = page.getByRole("dialog", { name: "Add event" });
  const title = sheet.getByLabel("Title", { exact: true });
  const people = sheet.locator("fieldset", { hasText: "People" }).first();
  const [t, p] = [(await title.boundingBox())!, (await people.boundingBox())!];
  expect(p.x).toBeGreaterThan(t.x + t.width);
  expect(p.y).toBeLessThan(t.y + t.height + 40);
  await title.fill("Saved by keyboard");
  await title.press("Control+Enter");
  await expect.poll(() => saved.length).toBe(1);
  expect(saved[0]!.title).toBe("Saved by keyboard");
});

test("below 1280px the Add form keeps its released layout", async ({ page }) => {
  await calendar(page, 1279);
  await clickAddEvent(page);
  const sheet = page.getByRole("dialog", { name: "Add event" });
  const title = (await sheet.getByLabel("Title", { exact: true }).boundingBox())!;
  const people = (await sheet.locator("fieldset", { hasText: "People" }).first().boundingBox())!;
  expect(people.y).toBeGreaterThan(title.y + title.height);
});

test.describe("13-inch iPad Pro in landscape", () => {
  test.use({ hasTouch: true });
  test("swiping the month still changes it", async ({ page }) => {
    await calendar(page, 1366, 1024, "month");
    const title = page.locator(".calendar-month-label");
    const start = await title.textContent();
    const grid = page.locator(".calendar-desk-grid");
    const box = (await grid.boundingBox())!;
    const y = box.y + box.height / 2;
    await grid.evaluate(
      (element, { from, to, y }) => {
        const target = element.querySelector(".calendar-weeks") ?? element;
        const fire = (type: string, x: number) =>
          target.dispatchEvent(new PointerEvent(type, { bubbles: true, cancelable: true, pointerId: 7, pointerType: "touch", isPrimary: true, clientX: x, clientY: y }));
        fire("pointerdown", from);
        for (let step = 1; step <= 10; step += 1) fire("pointermove", from + ((to - from) * step) / 10);
        fire("pointerup", to);
      },
      { from: box.x + box.width * 0.8, to: box.x + box.width * 0.1, y },
    );
    await expect(title).not.toHaveText(start!);
  });
});

// A touch screen at 1280px and wider (here a 13-inch iPad Pro in landscape)
// gets the desktop layout, but its forms and sheets stay as released: Add is
// the bottom sheet in its released layout, and an event's details are their
// sheet. Only a mouse or trackpad gets the dialog's columns and the panel card.
test.describe("touch screen at 1280px and wider", () => {
  test.use({ hasTouch: true, isMobile: true });

  test("has the desktop layout, with the released Add sheet and event sheet", async ({ page }) => {
    await calendar(page, 1366, 1024, "month");
    await expect(side(page)).toBeVisible();
    expect(await page.evaluate(() => matchMedia("(hover: hover) and (pointer: fine)").matches)).toBe(false);

    await clickAddEvent(page);
    const sheet = page.getByRole("dialog", { name: "Add event" });
    await expect(sheet).toBeVisible();
    const placed = await page.evaluate(() => {
      const box = (element: Element) => element.getBoundingClientRect();
      const legend = (name: string) => [...document.querySelectorAll(".form-section")].find((section) => section.querySelector("legend")!.textContent === name)!;
      const title = [...document.querySelectorAll(".form-field-label")].find((label) => label.textContent === "Title")!.parentElement!;
      return {
        bottomSheet: box(document.querySelector(".bottom-sheet")!).bottom >= window.innerHeight - 1,
        whenBesidePeople: Math.abs(box(legend("When")).top - box(legend("People")).top) < 1,
        peopleBelowTitle: box(legend("People")).top > box(title).bottom,
      };
    });
    expect(placed).toEqual({ bottomSheet: true, whenBesidePeople: true, peopleBelowTitle: true });
    await sheet.getByRole("button", { name: "Cancel" }).click();
    await expect(sheet).toHaveCount(0);

    await side(page).getByText("Lunch").click();
    await expect(page.getByRole("dialog", { name: "Lunch" })).toBeVisible();
    await expect(side(page).getByRole("region", { name: "Lunch" })).toHaveCount(0);
  });
});
