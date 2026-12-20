import { expect, test, type Page } from "@playwright/test";
import { mock, openDetails } from "./support/calendar";

// The sheet sizes outside the event form, on real pages with every API answer
// mocked (docs/design/responsive-forms.md). Simulated screens: this is not
// evidence of behaviour on a physical device.

const members = ["Megan", "Tom", "Joshua"].map((display_name, index) => ({
  user_id: `u${index + 1}`, display_name, role: "member", colour: "teal", avatar_version: null, principal_type: "adult",
}));
const NUDGES = { members, features: ["calendar", "nudges", "app_themes"] };
const sheetOf = (page: Page) => page.locator(".bottom-sheet").last();
const box = async (page: Page) => (await sheetOf(page).boundingBox())!;

async function openNudge(page: Page, kind: "Routine" | "Reminder" | "To-do") {
  await page.goto("/settings/routines-reminders");
  await page.locator("button.consumer-primary-action").click();
  await expect(page.getByRole("dialog", { name: "Add" })).toBeVisible();
  const menu = await box(page);
  await page.getByRole("button", { name: `New ${kind}`, exact: true }).click();
  const sheet = page.getByRole("dialog", { name: `New ${kind === "To-do" ? "To-do" : kind.toLowerCase()}` });
  await expect(sheet).toBeVisible();
  return { sheet, menu };
}

test.describe("on a touch screen", () => {
  test.use({ hasTouch: true, isMobile: true });
  const SCREENS = [
    { name: "iPhone", width: 393, height: 852, compact: 393, standard: 393, wide: 393, roomy: false },
    { name: "iPhone landscape", width: 852, height: 393, compact: 720, standard: 720, wide: 720, roomy: false },
    { name: "Duo inner", width: 951, height: 740, compact: 450, standard: 660, wide: 951, roomy: true },
    { name: "iPad landscape", width: 1180, height: 820, compact: 450, standard: 660, wide: 1020, roomy: true },
  ];
  for (const screen of SCREENS) for (const theme of ["classic", "christmas"]) {
    test(`a menu, a To-do and a Reminder take their sizes, ${screen.name}, ${theme}`, async ({ page }) => {
      await page.setViewportSize({ width: screen.width, height: screen.height });
      await mock(page, { ...NUDGES, theme });
      const todo = await openNudge(page, "To-do");
      expect(Math.round(todo.menu.width)).toBe(screen.compact);
      expect(Math.round((await box(page)).width)).toBe(screen.standard);
      const { sheet } = await openNudge(page, "Reminder");
      expect(Math.round((await box(page)).width)).toBe(screen.wide);
      const title = (await sheet.getByLabel("Title", { exact: true }).boundingBox())!;
      const notes = (await sheet.getByLabel("Notes (optional)", { exact: true }).boundingBox())!;
      expect(Math.abs(title.y - notes.y) < 1).toBe(screen.roomy);
      // Still a bottom sheet under the thumb, not a dialog.
      const at = await box(page);
      expect(Math.round(at.y + at.height)).toBe(screen.height);
      await expect(sheet.getByRole("button", { name: "Save", exact: true })).toBeInViewport({ ratio: 1 });
      await page.screenshot({ path: `test-results/sheet-sizes/${theme}-${screen.name}-${test.info().project.name}.png`.replaceAll(/ +/g, "-") });
    });
  }

  test("unfolding and folding keeps an unsaved Reminder and Routine", async ({ page }) => {
    for (const kind of ["Reminder", "Routine"] as const) {
      await page.setViewportSize({ width: 512, height: 740 });
      await mock(page, NUDGES);
      const { sheet } = await openNudge(page, kind);
      await sheet.getByLabel("Title", { exact: true }).fill("Unsaved draft");
      const other = sheet.getByLabel(kind === "Reminder" ? "Due date" : "Starts", { exact: true });
      await other.fill("2030-02-03");
      await other.focus();
      for (const size of [{ width: 951, height: 740 }, { width: 740, height: 951 }, { width: 512, height: 740 }]) {
        await page.setViewportSize(size);
        await expect(sheet.getByLabel("Title", { exact: true })).toHaveValue("Unsaved draft");
        await expect(other).toHaveValue("2030-02-03");
        await expect(other).toBeFocused();
      }
    }
  });
});

// The tray hangs from its bell instead of taking a size. It must still keep out
// of the side safe areas: the Duo's status column, a landscape iPhone's sensors.
test.describe("the notifications tray", () => {
  test.use({ hasTouch: true, isMobile: true });
  const PLACES = [
    { name: "Duo inner", width: 900, height: 740, top: 20, right: 93, left: 0, expected: 93 },
    { name: "iPhone landscape", width: 852, height: 393, top: 0, right: 59, left: 59, expected: 59 },
    // No side insets: exactly where it was.
    { name: "iPad portrait", width: 820, height: 1180, top: 24, right: 0, left: 0, expected: 15 },
    { name: "iPad landscape", width: 1180, height: 820, top: 24, right: 0, left: 0, expected: 15 },
    { name: "iPhone, as a bottom sheet", width: 393, height: 852, top: 59, right: 0, left: 0, expected: 0 },
  ];
  for (const place of PLACES) {
    test(`keeps its close button clear and reachable, ${place.name}`, async ({ page }) => {
      await page.setViewportSize({ width: place.width, height: place.height });
      await mock(page);
      await page.goto("/calendar");
      await page.addStyleTag({ content: `:root { --safe-top: ${place.top}px; --safe-right: ${place.right}px; --safe-left: ${place.left}px }` });
      await page.getByRole("button", { name: /^Notifications/ }).tap();
      const sheet = page.getByRole("dialog", { name: "Notifications" });
      await expect(sheet).toBeVisible();
      const tray = await box(page);
      expect(Math.round(place.width - tray.x - tray.width)).toBe(place.expected);
      const close = sheet.getByRole("button", { name: "Close dialog" });
      const at = (await close.boundingBox())!;
      expect(at.x + at.width).toBeLessThanOrEqual(place.width - place.right);
      await close.tap();
      await expect(sheet).toHaveCount(0);
    });
  }
});

test.describe("with a mouse", () => {
  test.skip(({ isMobile }) => isMobile, "a touch screen");
  // The widest window where Nudges still has its floating Add and its Add
  // menu; from 1280px the header Add menu replaces them (case below).
  test.beforeEach(({ page }) => page.setViewportSize({ width: 1279, height: 900 }));

  test("a menu and a form are centred dialogs", async ({ page }) => {
    await mock(page, NUDGES);
    const { menu } = await openNudge(page, "Reminder");
    for (const dialog of [menu, await box(page)]) {
      expect(Math.abs(dialog.x + dialog.width / 2 - 1279 / 2)).toBeLessThan(1);
      expect(dialog.y).toBeGreaterThan(16);
      expect(dialog.y + dialog.height).toBeLessThan(900 - 15);
    }
  });

  test("a short form is as tall as its content, not as the window", async ({ page }) => {
    await mock(page, NUDGES);
    const { sheet } = await openNudge(page, "Reminder");
    expect((await box(page)).height).toBeLessThan(560);
    const empty = await sheet.locator(".sheet-content").evaluate((body) => body.getBoundingClientRect().bottom - body.firstElementChild!.getBoundingClientRect().bottom);
    expect(empty).toBeLessThan(40);
  });

  test("from 1280px, a form opened from Quick add is the same centred, content-height dialog", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await mock(page, NUDGES);
    await page.goto("/settings/routines-reminders");
    await expect(page.locator("button.consumer-primary-action")).toBeHidden();
    await page.getByRole("button", { name: "Add reminder" }).click();
    await expect(page.getByRole("dialog", { name: "New reminder" })).toBeVisible();
    const dialog = await box(page);
    expect(Math.abs(dialog.x + dialog.width / 2 - 720)).toBeLessThan(1);
    expect(dialog.y).toBeGreaterThan(16);
    expect(dialog.height).toBeLessThan(560);
  });

  test("a Reminder's fields are reached in the order they are read", async ({ page }) => {
    await mock(page, NUDGES);
    const { sheet } = await openNudge(page, "Reminder");
    const sections = await sheet.evaluate((element) =>
      [...element.querySelectorAll(".form-section")].map((section) => {
        const controls = [...section.querySelectorAll("input, select")].map((control) => {
          const at = control.getBoundingClientRect();
          return [Math.round(at.top), Math.round(at.left)] as const;
        });
        return { controls, read: [...controls].sort((a, b) => (Math.abs(a[0] - b[0]) > 8 ? a[0] - b[0] : a[1] - b[1])) };
      }));
    expect(sections).toHaveLength(3);
    for (const { controls, read } of sections) expect(controls).toEqual(read);
  });

  test("the notifications tray stays attached to its bell", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await mock(page);
    await page.goto("/calendar");
    const bell = page.getByRole("button", { name: /^Notifications/ });
    await bell.click();
    await expect(page.getByRole("dialog", { name: "Notifications" })).toBeVisible();
    const tray = await box(page);
    expect(Math.round(tray.width)).toBe(380);
    expect(tray.x + tray.width).toBe(1440 - 15);
    expect(tray.y - (await bell.boundingBox())!.y).toBeLessThan(120);
  });

  test("Copy event opens over the details as a standard dialog, with its date beside its times", async ({ page }) => {
    await mock(page, { members });
    await (await openDetails(page)).getByRole("button", { name: "Copy event" }).click();
    const sheet = page.getByRole("dialog", { name: "Copy event" });
    expect(Math.round((await sheet.boundingBox())!.width)).toBe(660);
    const date = (await sheet.getByLabel("Date", { exact: true }).boundingBox())!;
    const start = (await sheet.getByLabel("Start time", { exact: true }).boundingBox())!;
    expect(start.y).toBe(date.y);
    await sheet.getByLabel("Date", { exact: true }).fill("2030-02-03");
    await expect(sheet.getByRole("button", { name: "Copy event", exact: true })).toBeEnabled();
  });
});
