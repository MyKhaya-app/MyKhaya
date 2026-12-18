import { expect, test, type Page } from "@playwright/test";
import { inspectLayoutInPage, INTENDED_HORIZONTAL_SCROLLERS } from "../scripts/layout-inspector.mjs";
import { keyboard, mock, openAdd, openDetails, openEdit } from "./support/calendar";

// The wide layout of Add and Edit event on the real Calendar page, with every
// API answer mocked (docs/design/responsive-forms.md). Simulated screens: this
// is not evidence of behaviour on a physical device.

const members = ["Megan", "Tom", "Alexandra Montgomery-Fitzgerald", "Joshua", "Grandma Jean"].map((display_name, index) => ({
  user_id: `u${index + 1}`, display_name, role: "member", colour: "teal", avatar_version: null, principal_type: "adult",
}));
const EDITORS = { Add: openAdd, Edit: openEdit } as const;

/** An event with everything its details can show. */
const FULL_EVENT = {
  title: "Swimming lesson", location_text: "Riverside Leisure Centre and Community Swimming Pool, Long Meadow Lane",
  member_ids: members.map((member) => member.user_id), reminder_minutes: 60, recurrence: "weekly", recurrence_end_date: "2030-01-31",
  description: "Bring goggles, a towel and the membership card.\nMeet by the front desk.",
  label: { id: "l1", name: "Sport and exercise", color: "teal" },
};

/** Which fields share a line, and what the sheet looks like. */
const arrangement = (page: Page) => page.evaluate(() => {
  const box = (element: Element) => element.getBoundingClientRect();
  const field = (name: string) => {
    const label = [...document.querySelectorAll(".form-field-label")].find((element) => element.textContent === name);
    return label ? box(label.parentElement!) : null;
  };
  const section = (name: string) =>
    box([...document.querySelectorAll(".form-section")].find((element) => element.querySelector("legend")!.textContent === name)!);
  const beside = (a: DOMRect | null, b: DOMRect | null) => Boolean(a && b && Math.abs(a.top - b.top) < 1 && b.left >= a.right);
  const rows = [...document.querySelectorAll(".member-row")].map(box);
  const body = document.querySelector(".sheet-content")!;
  const sheet = box(document.querySelector(".bottom-sheet")!);
  return {
    dateAndTimes: beside(field("Date"), field("Start time")),
    times: beside(field("Start time"), field("End time")),
    whenAndPeople: beside(section("When"), section("People")),
    people: beside(rows[0]!, rows[1]!) ? 2 : 1,
    calendarAndTag: beside(field("Calendar"), field("Calendar Tag")),
    title: Number.parseFloat(getComputedStyle(document.querySelector("#sheet-title")!).fontSize),
    label: Number.parseFloat(getComputedStyle(document.querySelector(".form-field-label")!).fontSize),
    sheetWidth: Math.round(sheet.width),
    centred: sheet.bottom < window.innerHeight - 1,
    sideways: document.documentElement.scrollWidth > window.innerWidth || body.scrollWidth > body.clientWidth,
    smallTargets: [...body.querySelectorAll(".member-row, .calendar-event-all-day, button, select, input:not(.switch, [type=checkbox])")]
      .filter((element) => box(element).height > 0 && box(element).height < 43).length,
  };
});

const ONE_COLUMN = { dateAndTimes: false, times: true, whenAndPeople: false, people: 1, calendarAndTag: false, title: 15.75, label: 13.2, centred: false, sideways: false, smallTargets: 0 };
const TWO_COLUMNS = { ...ONE_COLUMN, dateAndTimes: true, people: 2, calendarAndTag: true, title: 18 };
const SIDE_BY_SIDE = { ...TWO_COLUMNS, dateAndTimes: false, whenAndPeople: true };
// From 1280px in the browser with a mouse or trackpad (the desktop layer), Add
// event only: People in a column of its own beside Title and When, which
// therefore do not share a top; Calendar and Tag share a line in the left
// column. Edit keeps SIDE_BY_SIDE, and a touch screen keeps the released form.
const DESKTOP_ADD = { ...SIDE_BY_SIDE, whenAndPeople: false };

const TOUCH = [
  { name: "small iPhone", width: 320, height: 568, sheetWidth: 320, expected: ONE_COLUMN },
  { name: "iPhone", width: 393, height: 852, sheetWidth: 393, expected: ONE_COLUMN },
  // As wide as the Duo, but a phone: the released layout, to the pixel.
  { name: "iPhone landscape", width: 852, height: 393, sheetWidth: 720, expected: ONE_COLUMN },
  { name: "largest iPhone landscape", width: 956, height: 440, sheetWidth: 720, expected: ONE_COLUMN },
  { name: "Duo outer", width: 512, height: 740, sheetWidth: 512, expected: ONE_COLUMN },
  { name: "Duo inner, beside its status column", width: 951, height: 740, right: 93, sheetWidth: 858, expected: TWO_COLUMNS },
  { name: "iPad portrait", width: 820, height: 1180, sheetWidth: 820, expected: TWO_COLUMNS },
  { name: "iPad landscape", width: 1180, height: 820, sheetWidth: 1020, expected: SIDE_BY_SIDE },
  { name: "iPad split view", width: 507, height: 1180, sheetWidth: 507, expected: ONE_COLUMN },
  { name: "Android phone", width: 412, height: 915, sheetWidth: 412, expected: ONE_COLUMN },
  { name: "Android tablet portrait", width: 800, height: 1280, sheetWidth: 800, expected: TWO_COLUMNS },
  { name: "Android tablet landscape", width: 1280, height: 800, sheetWidth: 1020, expected: SIDE_BY_SIDE },
];
const expectedFor = (editor: "Add" | "Edit", screen: { expected: object; add?: object }) =>
  editor === "Add" && screen.add ? screen.add : screen.expected;

test.describe("on a touch screen", () => {
  test.use({ hasTouch: true, isMobile: true });

  for (const screen of TOUCH) {
    for (const editor of ["Add", "Edit"] as const) {
      for (const theme of ["classic", "christmas"]) {
        test(`${editor} event, ${screen.name}, ${theme}`, async ({ page }, info) => {
          await page.setViewportSize({ width: screen.width, height: screen.height });
          await mock(page, { members, theme });
          const sheet = await EDITORS[editor](page);
          if (screen.right) await page.addStyleTag({ content: `:root { --safe-right: ${screen.right}px }` });
          await expect(sheet).toBeVisible();
          expect(await arrangement(page)).toEqual({ ...screen.expected, sheetWidth: screen.sheetWidth });
          await expect(sheet.getByRole("button", { name: /^Save/ })).toBeInViewport({ ratio: 1 });
          await expect(sheet.getByRole("button", { name: "Cancel" })).toBeInViewport({ ratio: 1 });
          await page.screenshot({ path: `test-results/event-form/${theme}-${editor}-${screen.name}-${info.project.name}.png`.replaceAll(/[ ,]+/g, "-") });
        });
      }
    }
  }

  test("folding, unfolding and rotating keep the draft and the focus", async ({ page }) => {
    await page.setViewportSize({ width: 951, height: 740 });
    await mock(page, { members });
    const sheet = await openAdd(page);
    const title = sheet.getByRole("combobox", { name: "Title" });
    await title.fill("Unsaved draft");
    await sheet.getByRole("checkbox", { name: "Include Tom" }).check();
    await sheet.getByLabel("Start time").fill("11:15");
    const location = sheet.getByRole("combobox", { name: "Location" });
    await location.fill("The old barn");
    await location.evaluate((element) => { element.dataset.same = "yes"; });
    for (const size of [{ width: 512, height: 740 }, { width: 951, height: 740 }, { width: 740, height: 951 }, { width: 393, height: 852 }]) {
      await page.setViewportSize(size);
      await expect(title).toHaveValue("Unsaved draft");
      await expect(sheet.getByRole("checkbox", { name: "Include Tom" })).toBeChecked();
      await expect(sheet.getByLabel("Start time")).toHaveValue("11:15");
      await expect(location).toHaveValue("The old barn");
      await expect(location).toHaveAttribute("data-same", "yes");
      await expect(location).toBeFocused();
    }
  });

  // Android shortens the window for its keyboard. The form must not change
  // shape under someone who has just tapped a field.
  test("a tablet's keyboard that shortens the window does not re-lay the form", async ({ page }, info) => {
    test.skip(info.project.name !== "chromium", "needs a window shorter than its screen");
    await page.setViewportSize({ width: 1280, height: 800 });
    await mock(page, { members });
    await openAdd(page);
    expect((await arrangement(page)).whenAndPeople).toBe(true);
    const session = await page.context().newCDPSession(page);
    await session.send("Emulation.setDeviceMetricsOverride", {
      width: 1280, height: 380, screenWidth: 1280, screenHeight: 800, deviceScaleFactor: 1, mobile: true,
    });
    await expect.poll(() => page.evaluate(() => window.innerHeight)).toBe(380);
    expect(await arrangement(page)).toMatchObject({ whenAndPeople: true, people: 2, calendarAndTag: true, sheetWidth: 1020 });
  });

  test("Save and Cancel stay above the keyboard in the wide form", async ({ page }) => {
    for (const screen of [{ width: 951, height: 740, keys: 330 }, { width: 1180, height: 820, keys: 430 }, { width: 820, height: 1180, keys: 380 }]) {
      await page.setViewportSize(screen);
      await mock(page, { members });
      const sheet = await openAdd(page);
      await sheet.getByRole("combobox", { name: "Title" }).tap();
      await keyboard(page, screen.keys);
      for (const name of ["Save event", "Cancel"]) {
        const box = (await sheet.getByRole("button", { name, exact: true }).boundingBox())!;
        expect(box.y + box.height).toBeLessThanOrEqual(screen.height - screen.keys);
      }
    }
  });
});

test.describe("text a person has enlarged", () => {
  test.use({ hasTouch: true, isMobile: true });
  // Safari and Android enlarge the text itself, not the rem, so the sheet's own
  // text is what is enlarged here; then the root, as a browser's setting does.
  for (const [name, css] of [["the text alone", ".bottom-sheet { font-size: 28px }"], ["the root size", "html { font-size: 24px }"]] as const) {
    test(`returns the form to one column, ${name}`, async ({ page }) => {
      await page.setViewportSize({ width: 951, height: 740 });
      await mock(page, { members });
      await openAdd(page);
      await page.addStyleTag({ content: `:root { --safe-right: 93px } ${css}` });
      expect(await arrangement(page)).toMatchObject({ dateAndTimes: false, people: 1, calendarAndTag: false, sideways: false });
    });
  }
});

test("moderately enlarged text still fits the wide form", async ({ page }) => {
  for (const width of [640, 858, 1180]) {
    await page.setViewportSize({ width, height: 820 });
    await mock(page, { members });
    await openAdd(page);
    await page.addStyleTag({ content: ".bottom-sheet, .bottom-sheet :is(label, input, select, button, legend, summary) { font-size: 19px !important }" });
    expect((await arrangement(page)).sideways).toBe(false);
    const cut = await page.locator(".sheet-content").evaluate((body) =>
      [...body.querySelectorAll(".form-field-label, .member-row-name, button, .calendar-event-all-day")]
        .filter((element) => element.scrollWidth > element.clientWidth + 1).map((element) => element.textContent));
    expect(cut).toEqual([]);
  }
});

test.describe("with a mouse", () => {
  test.skip(({ isMobile }) => isMobile, "a touch screen");
  const WINDOWS = [
    { name: "desktop", width: 1440, height: 900, expected: { ...SIDE_BY_SIDE, sheetWidth: 1020, centred: true }, add: { ...DESKTOP_ADD, sheetWidth: 1020, centred: true } },
    { name: "laptop", width: 1280, height: 720, expected: { ...SIDE_BY_SIDE, sheetWidth: 1020, centred: true }, add: { ...DESKTOP_ADD, sheetWidth: 1020, centred: true } },
    { name: "window just below the desktop layer", width: 1279, height: 720, expected: { ...SIDE_BY_SIDE, sheetWidth: 1020, centred: true } },
    { name: "narrow window", width: 700, height: 900, expected: { ...TWO_COLUMNS, sheetWidth: 700 } },
    { name: "very narrow window", width: 420, height: 900, expected: { ...ONE_COLUMN, sheetWidth: 420 } },
    // 1280x720 at 200% browser zoom.
    { name: "200% zoom", width: 640, height: 360, expected: { ...ONE_COLUMN, sheetWidth: 640 } },
  ];
  for (const size of WINDOWS) {
    for (const editor of ["Add", "Edit"] as const) {
      test(`${editor} event, ${size.name}`, async ({ page }, info) => {
        await page.setViewportSize({ width: size.width, height: size.height });
        await mock(page, { members });
        const sheet = await EDITORS[editor](page);
        await expect(sheet).toBeVisible();
        expect(await arrangement(page)).toEqual(expectedFor(editor, size));
        await page.screenshot({ path: `test-results/event-form/${editor}-${size.name}-${info.project.name}.png`.replaceAll(/[ ,]+/g, "-") });
      });
    }
  }

  test("fields are reached in the order they are read", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await mock(page, { members });
    const sheet = await openAdd(page);
    const order = await sheet.evaluate((element) =>
      [...element.querySelectorAll<HTMLElement>(".form-layout :is(input, select, button, summary)")]
        .filter((control) => control.offsetParent)
        .map((control) => {
          const box = control.getBoundingClientRect();
          const section = control.closest(".form-section")?.querySelector("legend")?.textContent ?? "";
          return { section, top: Math.round(box.top + box.height / 2), left: Math.round(box.left) };
        }));
    const sections = [...new Set(order.map((control) => control.section))];
    expect(sections).toEqual(["", "When", "People"]);
    for (const section of sections) {
      const inside = order.filter((control) => control.section === section);
      const read = [...inside].sort((a, b) => (Math.abs(a.top - b.top) > 8 ? a.top - b.top : a.left - b.left));
      expect(inside).toEqual(read);
    }
  });

  test("a multi-day event puts its dates and its times side by side", async ({ page }) => {
    for (const width of [800, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      await mock(page, { members });
      const sheet = await openAdd(page);
      await sheet.getByRole("button", { name: "Ends on another day" }).click();
      const at = async (label: string) => (await sheet.getByLabel(label, { exact: true }).boundingBox())!;
      const [starts, ends, start, end] = [await at("Starts"), await at("Ends"), await at("Start time"), await at("End time")];
      expect(ends.y).toBe(starts.y);
      expect(end.y).toBe(start.y);
      expect(start.y).toBeGreaterThan(starts.y + starts.height);
      expect(Math.abs(start.x - starts.x)).toBeLessThan(1);
    }
  });

  test("an event shared from another Home leaves no empty row for its hidden fields", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await mock(page, { members, event: { share_id: "s1", share_permission: "manage", shared_by_home_name: "Other Home" } });
    const sheet = await openEdit(page);
    await expect(sheet.getByText(/Shared by Other Home/)).toBeVisible();
    await expect(sheet.getByLabel("Calendar", { exact: true })).toHaveCount(0);
    const gap = await sheet.evaluate((element) => {
      const shared = [...element.querySelectorAll(".form-field-hint")].find((hint) => hint.textContent!.startsWith("Shared by"))!;
      const location = element.querySelector(".location-field")?.closest(".form-field") ?? [...element.querySelectorAll(".form-field-label")].find((label) => label.textContent === "Location")!.parentElement!;
      return location.getBoundingClientRect().top - shared.getBoundingClientRect().bottom;
    });
    expect(gap).toBeCloseTo(15, 0);
  });

  // From 1280px with a mouse the details are the side panel's card, not a
  // sheet (calendar-desktop.spec.ts).
  test("Escape closes the centred details", async ({ page }) => {
    await page.setViewportSize({ width: 1279, height: 900 });
    await mock(page, { members });
    await openDetails(page);
    await page.keyboard.press("Escape");
    await expect(page.locator(".bottom-sheet")).toHaveCount(0);
  });
});

// Viewing and editing are one sheet: pressing Edit changes what is in it, not
// where it is, how wide it is or how large its text is. From 1280px in the
// browser with a mouse or trackpad the details are the side panel's card
// instead, and Edit its own sheet (calendar-desktop.spec.ts).
const DETAILS = [
  ...TOUCH.map((screen) => ({ ...screen, touch: true, columns: screen.expected.calendarAndTag ? 2 : 1 })),
  { name: "desktop just below the desktop layer", width: 1279, height: 900, touch: false, sheetWidth: 1020, columns: 2, right: undefined },
  { name: "very narrow window", width: 420, height: 900, touch: false, sheetWidth: 420, columns: 1, right: undefined },
];
for (const touch of [true, false]) {
  test.describe(`an event's details, ${touch ? "touch screen" : "mouse"}`, () => {
    if (touch) test.use({ hasTouch: true, isMobile: true });
    for (const screen of DETAILS.filter((item) => item.touch === touch)) {
      for (const theme of ["classic", "christmas"]) {
        test(`keep their place when Edit is pressed and cancelled, ${screen.name}, ${theme}`, async ({ page }, info) => {
          test.skip(!touch && info.project.name === "mobile", "a touch screen");
          await page.setViewportSize({ width: screen.width, height: screen.height });
          await mock(page, { members, theme, event: FULL_EVENT });
          const sheet = await openDetails(page);
          if (screen.right) await page.addStyleTag({ content: `:root { --safe-right: ${screen.right}px }` });
          const look = () => page.evaluate(() => {
            const box = (selector: string) => {
              const { left, top, width, height } = document.querySelector(selector)!.getBoundingClientRect();
              return [left, top, width, height].map(Math.round);
            };
            return {
              sheet: box(".bottom-sheet"), footer: box(".sheet-footer"),
              title: getComputedStyle(document.querySelector("#sheet-title")!).fontSize,
              adjust: getComputedStyle(document.querySelector(".bottom-sheet")!).getPropertyValue("-webkit-text-size-adjust"),
            };
          });
          const viewing = await look();
          expect(viewing.sheet[2]).toBe(screen.sheetWidth);
          const columns = await page.locator(".event-view").evaluate((element) => getComputedStyle(element).gridTemplateColumns.split(" ").length);
          expect(columns).toBe(screen.columns);
          // Information, not a form with its fields switched off.
          await expect(sheet.locator("input, select, textarea")).toHaveCount(0);
          await page.screenshot({ path: `test-results/event-form/${theme}-Details-${screen.name}-${info.project.name}.png`.replaceAll(/[ ,]+/g, "-") });
          await sheet.getByRole("button", { name: "Edit", exact: true }).click();
          await expect(page.getByRole("dialog", { name: "Edit event" })).toBeVisible();
          expect(await look()).toEqual(viewing);
          await page.getByRole("button", { name: "Cancel", exact: true }).click();
          await expect(page.locator(".event-view")).toBeVisible();
          expect(await look()).toEqual(viewing);
        });
      }
    }
  });
}

// The signed-in audit's own inspector: nothing outside its container, cut off,
// overlapping or out of reach. The names do not fit a 320px
// row.
test.describe("layout inspection with long names", () => {
  test.use({ hasTouch: true, isMobile: true });
  const LONG = ["Megan", "Alexandra Montgomery-Fitzgerald", "Wolfeschlegelsteinhausenbergerdorff", "Tom"]
    .map((display_name, index) => ({ ...members[0]!, user_id: `u${index + 1}`, display_name }));
  const VIEWPORTS = [
    { width: 320, height: 568, keys: 253, insets: { top: 20 } },
    { width: 375, height: 667, keys: 260, insets: { top: 20 } },
    { width: 393, height: 852, keys: 336, insets: { top: 59, bottom: 34 } },
    { width: 430, height: 932, keys: 346, insets: { top: 59, bottom: 34 } },
    { width: 852, height: 393, keys: 0, insets: { left: 59, right: 59, bottom: 21 } },
    { width: 512, height: 740, keys: 300, insets: { top: 20, right: 93 }, overlay: { right: 93, top: 165 } },
    { width: 900, height: 740, keys: 330, insets: { top: 20, right: 93 }, overlay: { right: 93, top: 106 } },
    { width: 768, height: 1024, keys: 380, insets: {} },
    { width: 1024, height: 768, keys: 400, insets: {} },
    { width: 1280, height: 800, keys: 0, insets: {} },
    { width: 1440, height: 900, keys: 0, insets: {} },
  ];
  for (const { width, height, keys, insets, overlay } of VIEWPORTS) {
    for (const state of ["Details", "Add", "Edit", "Add, multi-day and open", "Add, keyboard"]) {
      test(`${state}, ${width}x${height}`, async ({ page }, info) => {
        test.skip(state.endsWith("keyboard") && !keys, "no room for a form above a keyboard (location-services.md §21.18), or none");
        await page.setViewportSize({ width, height });
        await mock(page, { members: LONG, event: { ...FULL_EVENT, member_ids: LONG.map((member) => member.user_id) } });
        const open = state === "Details" ? openDetails : state === "Edit" ? openEdit : openAdd;
        const sheet = await open(page);
        await page.addStyleTag({ content: `:root { ${Object.entries(insets).map(([side, size]) => `--safe-${side}: ${size}px`).join("; ")} } .event-advanced * { transition: none !important } .calendar-toolbar-compact { display: none }` });
        // The page's toolbar is out of the way: its member picker is widened by
        // a long name at 320px, an older defect the audit reports by itself.
        if (state.endsWith("open")) {
          await sheet.getByRole("button", { name: "Ends on another day" }).click();
          await page.locator("details.event-advanced").evaluate((details: HTMLDetailsElement) => { details.open = true; });
          await sheet.getByLabel("Repeat").selectOption("weekly");
        }
        if (state.endsWith("keyboard")) await keyboard(page, keys);
        const report = await page.evaluate(inspectLayoutInPage, {
          rootSelector: ".bottom-sheet", checkReachability: true, overlay: overlay ?? null,
          intendedScrollers: INTENDED_HORIZONTAL_SCROLLERS, visibleHeight: state.endsWith("keyboard") ? height - keys : null,
          minimumControlFontSize: 16,
        });
        expect(report.issues.map((issue) => `${issue.kind} ${issue.element} ${issue.message}`)).toEqual([]);
        // Whole names, in rows that are still comfortable to tap.
        const names = await page.evaluate(() => [...document.querySelectorAll(".member-row")].map((row) => {
          const name = row.querySelector(".member-row-name")!;
          const tick = row.querySelector("input")!.getBoundingClientRect();
          const box = row.getBoundingClientRect();
          return {
            whole: name.scrollWidth <= name.clientWidth && name.scrollHeight <= name.clientHeight + 1,
            tall: box.height >= 44, tickInside: tick.right <= box.right + 0.5, apart: name.getBoundingClientRect().right <= tick.left,
          };
        }));
        expect(names).toEqual(names.map(() => ({ whole: true, tall: true, tickInside: true, apart: true })));
        if (state !== "Details") expect(names).toHaveLength(LONG.length);
        expect(await page.locator(".sheet-content").evaluate((body) => body.scrollWidth <= body.clientWidth)).toBe(true);
        if (width === 320) await page.screenshot({ path: `test-results/event-form/long-names-${state}-${info.project.name}.png`.replaceAll(/[ ,]+/g, "-") });
      });
    }
  }
});
