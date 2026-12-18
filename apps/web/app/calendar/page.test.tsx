import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { renderWithConsumerActions } from "@/components/consumer-action-dock.testing";
import { resolveColour } from "@mykhaya/design-tokens";
import type { EventPayload, EventUpdatePayload } from "@mykhaya/shared-types";
import CalendarPage from "./page";
import { SETTLE_DURATION_MS } from "./use-month-swipe";

// Integration coverage for Month view navigation on the real, fully mounted
// calendar page — proves the existing Previous/Next buttons and the new
// swipe gesture both drive the same focusDate/heading, and that neither
// regressed the other. (Gesture-classification edge cases — short/vertical
// movement, reduced motion, mouse — are covered in isolation against
// MonthSwipeView directly in month-swipe-view.test.tsx.)

// A stable router object matters here specifically: CalendarPage's
// feature-check effect depends on `router` (via useRouter()), so a mock
// that returns a fresh object identity on every call would re-trigger that
// effect (and its "Checking Calendar access…" loading branch) on every
// unrelated re-render — including the focusDate updates this file's tests
// are asserting on — silently swapping in a brand-new heading DOM node.
const mockRouter = { replace: vi.fn(), push: vi.fn() };
const { syncWidgetSnapshotMock, openExternalUrlMock } = vi.hoisted(() => ({
  syncWidgetSnapshotMock: vi.fn(),
  openExternalUrlMock: vi.fn(),
}));
vi.mock("next/navigation", () => ({
  useRouter: () => mockRouter,
  useSearchParams: () => new URLSearchParams(),
  usePathname: () => "/calendar",
}));

// Whether the page believes it runs inside the native shell. False (the
// browser) unless a test says otherwise, as Capacitor reports in jsdom.
let nativeShell = false;
vi.mock("@/components/native-runtime", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/components/native-runtime")>()),
  isNativeShell: () => nativeShell,
}));

vi.mock("@/components/widget-bridge", () => ({
  syncWidgetSnapshot: syncWidgetSnapshotMock,
}));

// Location Services Release A map links: the page must hand external map
// URLs to the shared helper (never navigate itself), and only on a tap.
vi.mock("@/components/open-external-url", () => ({
  openExternalUrl: openExternalUrlMock,
}));

vi.mock("@/components/use-active-home", () => ({
  useActiveHome: () => ({
    // calendar.edit_all so the Edit action is reachable for the
    // Calendar/Calendar Tag edit-flow tests below — no existing test in
    // this file asserts on the Edit action being hidden.
    activeHome: {
      id: "home-1",
      name: "Hales Home",
      capabilities: ["calendar.edit_all", "calendar.delete"],
    },
    activeHomeId: "home-1",
    homes: [{ id: "home-1", name: "Hales Home" }],
    setActiveHomeId: vi.fn(),
    loading: false,
  }),
}));

vi.mock("@mykhaya/api-client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@mykhaya/api-client")>();
  return {
    ...actual,
    api: {
      ...actual.api,
      me: vi.fn(),
      featureMatrix: vi.fn(),
      listEvents: vi.fn(),
      listLabels: vi.fn(),
      members: vi.fn(),
      listCalendars: vi.fn(),
      calendarHighlightDates: vi.fn(),
      billingStatus: vi.fn(),
      birthdays: vi.fn(),
      sharedCalendars: vi.fn(),
      eventDetail: vi.fn(),
      eventSuggestions: vi.fn(),
      searchLocations: vi.fn(),
      locationAvailability: vi.fn(),
      createEvent: vi.fn(),
      updateEvent: vi.fn(),
      deleteEvent: vi.fn(),
    },
  };
});

const { api } = await import("@mykhaya/api-client");

// Calendar's initial view depends on the viewport (Agenda on phones, Month on
// the desktop/tablet shell) when nothing is saved. These suites exercise Month
// behaviour, so they run as a desktop viewport unless a test says otherwise.
function setViewport(desktop: boolean) {
  window.matchMedia = ((query: string) => ({
    matches: desktop && query.includes("min-width: 760px"),
    media: query,
    onchange: null,
    addListener: () => {},
    removeListener: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia;
}

beforeEach(() => {
  vi.clearAllMocks();
  nativeShell = false;
  setViewport(true);
  (api.me as ReturnType<typeof vi.fn>).mockResolvedValue({ id: "u1", display_name: "Megan" });
  (api.featureMatrix as ReturnType<typeof vi.fn>).mockResolvedValue({
    features: [{ feature: "calendar", enabled: true }],
  });
  (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({ items: [] });
  (api.listLabels as ReturnType<typeof vi.fn>).mockResolvedValue([]);
  (api.members as ReturnType<typeof vi.fn>).mockResolvedValue([]);
  (api.listCalendars as ReturnType<typeof vi.fn>).mockResolvedValue({
    items: [{ id: "cal-1", is_primary: true, timezone: "UTC" }],
    personal_calendar: null,
  });
  (api.billingStatus as ReturnType<typeof vi.fn>).mockResolvedValue({
    shared_events_enabled: false,
  });
  (api.birthdays as ReturnType<typeof vi.fn>).mockResolvedValue({ items: [] });
  (api.sharedCalendars as ReturnType<typeof vi.fn>).mockResolvedValue({ items: [] });
  (api.eventDetail as ReturnType<typeof vi.fn>).mockResolvedValue({
    event: null,
    activity: [],
    history: {
      status: "never_edited",
      created_by_display_name: "Megan",
      created_at: "2026-01-01T00:00:00Z",
      last_edited_by_display_name: null,
      last_edited_at: null,
    },
  });
  (api.eventSuggestions as ReturnType<typeof vi.fn>).mockResolvedValue({ items: [] });
  (api.calendarHighlightDates as ReturnType<typeof vi.fn>).mockResolvedValue({ items: [] });
});

describe("Calendar — Month view navigation", () => {
  it("the Previous/Next buttons still move the month and keep the heading in sync", async () => {
    renderWithConsumerActions(<CalendarPage />);

    const heading = await screen.findByRole("heading", { level: 1 });
    const initialLabel = heading.textContent;
    expect(initialLabel).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Next period" }));
    await waitFor(() => expect(heading.textContent).not.toBe(initialLabel));
    const afterNext = heading.textContent;

    fireEvent.click(screen.getByRole("button", { name: "Previous period" }));
    await waitFor(() => expect(heading.textContent).toBe(initialLabel));
    expect(heading.textContent).not.toBe(afterNext);
  });

  it("a left swipe on the month grid navigates forward and updates the heading, same as Next", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    renderWithConsumerActions(<CalendarPage />);

    const heading = await screen.findByRole("heading", { level: 1 });
    const initialLabel = heading.textContent;

    const swipeArea = document.querySelector(".calendar-month-swipe");
    expect(swipeArea).not.toBeNull();

    const pointerId = 1;
    const down = new Event("pointerdown", { bubbles: true, cancelable: true });
    Object.assign(down, { pointerId, pointerType: "touch", clientX: 200, clientY: 200 });
    fireEvent(swipeArea!, down);

    const move = new Event("pointermove", { bubbles: true, cancelable: true });
    Object.assign(move, { pointerId, pointerType: "touch", clientX: 80, clientY: 200 });
    fireEvent(swipeArea!, move);

    const up = new Event("pointerup", { bubbles: true, cancelable: true });
    Object.assign(up, { pointerId, pointerType: "touch", clientX: 80, clientY: 200 });
    fireEvent(swipeArea!, up);

    act(() => {
      vi.advanceTimersByTime(SETTLE_DURATION_MS);
    });
    vi.useRealTimers();

    await waitFor(() => expect(heading.textContent).not.toBe(initialLabel));
  });
});

// Month View → Day List → Event Detail: every interaction with a day cell in
// Month view (blank space, the date number, an event chip, a multi-day bar,
// the overflow indicator) opens the Day List for that date first — never the
// event detail directly. Only selecting an event from within the Day List
// opens it. See month-view.tsx's own comments for the implementation.
describe("Calendar — Month view opens Day List first", () => {
  // Thursday 15 January 2026 — a fixed "today" so the current-day and
  // adjacent-month-day cases are deterministic regardless of when this
  // suite actually runs. January 2026 starts on a Thursday, so the first
  // rendered (Monday-first) week row is 29 Dec 2025 - 4 Jan 2026 — real
  // "outside" (previous-month) cells to exercise against.
  const TODAY = new Date("2026-01-15T09:00:00Z");

  beforeEach(() => {
    // Fake only Date, not setTimeout/setInterval — RTL's findBy*/waitFor
    // polling relies on real timers to ever resolve; faking those too (the
    // bare vi.useFakeTimers() default) would hang every async query below.
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(TODAY);
    // The member-filter test below persists its choice to localStorage (same
    // as Month view does for real), which would otherwise leak into later
    // tests' fresh CalendarPage renders and filter out their events.
    window.localStorage.clear();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  function occ(overrides: Record<string, unknown> = {}) {
    return {
      occurrence_id: "occ-1",
      event_id: "occ-1",
      calendar_id: "cal-1",
      title: "Sample event",
      start_at: "2026-01-15T09:00:00Z",
      end_at: "2026-01-15T10:00:00Z",
      is_all_day: false,
      timezone: "UTC",
      description: null,
      location_text: null,
      label: null,
      calendar_color: "teal",
      member_ids: [],
      recurrence: "none",
      reminder_minutes: null,
      created_by: "u1",
      updated_at: "2026-01-01T00:00:00Z",
      ...overrides,
    };
  }

  function dayArticleFor(dateLabel: RegExp) {
    return screen.getByRole("button", { name: dateLabel });
  }

  it("1. tapping blank area of a populated day opens the Day List", async () => {
    (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({ items: [occ()] });
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });
    await screen.findByText("Sample event");

    // The day article itself (blank space) — not the chip, not the number.
    fireEvent.click(dayArticleFor(/15 January 2026, 1 events/));

    const daySheet = await screen.findByRole("dialog");
    expect(within(daySheet).getByRole("button", { name: /Sample event/ })).toBeInTheDocument();
  });

  it("2. tapping the date number opens the Day List", async () => {
    (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({ items: [occ()] });
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });
    await screen.findByText("Sample event");

    // MonthSwipeView renders the visible month plus two aria-hidden
    // peek panels, so "15" alone is ambiguous — scope through the one
    // uniquely-identified (by full date) day article instead.
    const dayNumber = dayArticleFor(/15 January 2026, 1 events/).querySelector(".day-number span")!;
    fireEvent.click(dayNumber);

    const daySheet = await screen.findByRole("dialog");
    expect(within(daySheet).getByRole("button", { name: /Sample event/ })).toBeInTheDocument();
  });

  it("3. tapping a normal event chip opens the Day List, not the event detail", async () => {
    (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({ items: [occ()] });
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });

    fireEvent.click(await screen.findByText("Sample event"));

    const daySheet = await screen.findByRole("dialog");
    // The Day List, never the event view dialog, directly from Month view.
    expect(screen.queryByRole("dialog", { name: "Sample event" })).not.toBeInTheDocument();
    expect(within(daySheet).getByRole("button", { name: /Sample event/ })).toBeInTheDocument();
  });

  it("4. tapping another event chip on the same date still opens that same date's Day List", async () => {
    (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [
        occ({ occurrence_id: "occ-1", event_id: "occ-1", title: "First event" }),
        occ({ occurrence_id: "occ-2", event_id: "occ-2", title: "Second event" }),
      ],
    });
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });

    fireEvent.click(await screen.findByText("Second event"));

    const daySheet = await screen.findByRole("dialog");
    expect(within(daySheet).getByRole("button", { name: /First event/ })).toBeInTheDocument();
    expect(within(daySheet).getByRole("button", { name: /Second event/ })).toBeInTheDocument();
  });

  it("5. selecting an event from the Day List opens Event Detail", async () => {
    (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({ items: [occ()] });
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });
    fireEvent.click(await screen.findByText("Sample event"));
    const daySheet = await screen.findByRole("dialog");

    fireEvent.click(within(daySheet).getByRole("button", { name: /Sample event/ }));

    expect(await screen.findByRole("dialog", { name: "Sample event" })).toBeInTheDocument();
  });

  it("6. tapping an empty day opens an empty Day List", async () => {
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });

    fireEvent.click(dayArticleFor(/16 January 2026, 0 events/));

    const daySheet = await screen.findByRole("dialog");
    expect(within(daySheet).getByText("No events")).toBeInTheDocument();
    expect(within(daySheet).queryByRole("heading", { name: "Calendar highlights" })).toBeNull();
  });

  it("7. Add event on this day uses the selected Day List date", async () => {
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });
    fireEvent.click(dayArticleFor(/16 January 2026, 0 events/));
    const daySheet = await screen.findByRole("dialog");

    fireEvent.click(within(daySheet).getByRole("button", { name: "Add event on this day" }));

    const addDialog = await screen.findByRole("dialog", { name: "Add event" });
    const startDateInput = within(addDialog).getByLabelText<HTMLInputElement>("Date");
    expect(startDateInput.value).toBe("2026-01-16");
  });

  it("8. tapping the current (Today-highlighted) day opens today's Day List", async () => {
    (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({ items: [occ()] });
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });

    const today = document.querySelector(".calendar-day.today") as HTMLElement;
    expect(today).not.toBeNull();
    fireEvent.click(today);

    const daySheet = await screen.findByRole("dialog");
    expect(within(daySheet).getByRole("button", { name: /Sample event/ })).toBeInTheDocument();
  });

  it("shows date highlights above unchanged events and removes the old month banner", async () => {
    (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({ items: [occ()] });
    (api.calendarHighlightDates as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [
        { kind: "birthday", date: "2026-01-15", label: "Alyssa's birthday", names: ["Alyssa"] },
        { kind: "holiday", date: "2026-01-15", label: "Summer bank holiday", flag_emoji: "🇬🇧" },
      ],
    });
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });

    expect(document.querySelector(".calendar-birthday-banner")).toBeNull();
    fireEvent.click(dayArticleFor(/15 January 2026/));
    const daySheet = await screen.findByRole("dialog");
    expect(within(daySheet).getByRole("heading", { name: "Calendar highlights" })).toBeInTheDocument();
    expect(within(daySheet).getByText("Alyssa's birthday")).toBeInTheDocument();
    expect(within(daySheet).getByText("Summer bank holiday")).toBeInTheDocument();
    expect(within(daySheet).getByRole("button", { name: /Sample event/ })).toBeInTheDocument();

  });

  it("9. tapping an adjacent-month date resolves the full correct date, not just the displayed day number", async () => {
    // 29 Dec 2025 is an "outside" cell in January's first rendered week row
    // and shares its day-of-month number (29) with nothing in January
    // 2026's own dates near it — a naive "current month + this number"
    // resolution would misresolve this to some January date instead.
    (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [occ({ start_at: "2025-12-29T09:00:00Z", end_at: "2025-12-29T10:00:00Z" })],
    });
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });
    // Not findByText("Sample event") here: MonthSwipeView's aria-hidden
    // previous-month peek panel genuinely re-renders 29 Dec in its own
    // (non-outside) grid too, and text queries — unlike getByRole, which
    // already correctly excludes aria-hidden content — don't filter that
    // out, so this waits via the same role-based, aria-hidden-safe query
    // the click itself uses.
    const cell = await screen.findByRole("button", { name: /29 December 2025, 1 events/ });

    fireEvent.click(cell);

    const daySheet = await screen.findByRole("dialog");
    expect(within(daySheet).getByRole("button", { name: /Sample event/ })).toBeInTheDocument();
  });

  it("10. tapping a multi-day event segment resolves the specific cell date clicked, not the event's start date", async () => {
    // 5-9 January 2026 (Mon-Fri) all fall in one rendered week row, so the
    // bar is one continuous element spanning 5 day columns — the exact
    // per-pixel resolution is covered directly and precisely in
    // calendar-utils.test.ts (resolveMultiDaySegmentDay); this proves the
    // wiring: clicking anywhere on the bar opens *a* Day List, never the
    // event detail directly, matching every other Month-view interaction.
    (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [
        occ({
          title: "Multi-day trip",
          start_at: "2026-01-05T00:00:00Z",
          end_at: "2026-01-10T00:00:00Z",
          is_all_day: true,
        }),
      ],
    });
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });

    fireEvent.click(await screen.findByText("Multi-day trip"));

    const daySheet = await screen.findByRole("dialog");
    expect(screen.queryByRole("dialog", { name: "Multi-day trip" })).not.toBeInTheDocument();
    expect(within(daySheet).getByRole("button", { name: /Multi-day trip/ })).toBeInTheDocument();
  });

  it("11. a recurring occurrence opens the Day List first, same as a normal event", async () => {
    (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [occ({ title: "Weekly standup", recurrence: "weekly" })],
    });
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });

    fireEvent.click(await screen.findByText("Weekly standup"));

    const daySheet = await screen.findByRole("dialog");
    expect(screen.queryByRole("dialog", { name: "Weekly standup" })).not.toBeInTheDocument();
    fireEvent.click(within(daySheet).getByRole("button", { name: /Weekly standup/ }));
    // Only after Day List selection does the recurrence-aware event detail
    // open — existing recurrence behaviour is otherwise untouched.
    expect(await screen.findByRole("dialog", { name: "Weekly standup" })).toBeInTheDocument();
  });

  it("12. clicking the date number does not open the Day List twice (no bubbling double-fire)", async () => {
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });

    const dayNumber = dayArticleFor(/15 January 2026, 0 events/).querySelector(".day-number span")!;
    fireEvent.click(dayNumber);

    await screen.findByRole("dialog");
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
  });

  it("13. the Day List reflects the same member filter currently applied to Month view", async () => {
    (api.members as ReturnType<typeof vi.fn>).mockResolvedValue([
      { user_id: "member-anthony", display_name: "Anthony", colour: null, avatar_version: null },
      { user_id: "member-megan", display_name: "Megan", colour: null, avatar_version: null },
    ]);
    (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [
        occ({
          occurrence_id: "occ-anthony",
          event_id: "occ-anthony",
          title: "Anthony's event",
          member_ids: ["member-anthony"],
        }),
        occ({
          occurrence_id: "occ-megan",
          event_id: "occ-megan",
          title: "Megan's event",
          member_ids: ["member-megan"],
        }),
      ],
    });
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });
    await screen.findByText("Anthony's event");

    fireEvent.change(screen.getByLabelText("Filter by household member"), {
      target: { value: "member-anthony" },
    });
    await waitFor(() => expect(screen.queryByText("Megan's event")).not.toBeInTheDocument());

    fireEvent.click(dayArticleFor(/15 January 2026, 1 events/));

    const daySheet = await screen.findByRole("dialog");
    expect(within(daySheet).getByRole("button", { name: /Anthony's event/ })).toBeInTheDocument();
    expect(within(daySheet).queryByRole("button", { name: /Megan's event/ })).not.toBeInTheDocument();
  });

  it("14. the day cell opens the Day List via keyboard (Enter) as well as click", async () => {
    (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({ items: [occ()] });
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });
    await screen.findByText("Sample event");

    const cell = dayArticleFor(/15 January 2026, 1 events/);
    cell.focus();
    fireEvent.keyDown(cell, { key: "Enter" });

    const daySheet = await screen.findByRole("dialog");
    expect(within(daySheet).getByRole("button", { name: /Sample event/ })).toBeInTheDocument();
  });
});

// Choosing a day in Month, in each presentation, on the real page. The
// browser's desktop layer (1280px and wider) shows the day in its side panel;
// it is gated by useWideDesktopShellActive(), which is false in the native
// shell at every size, so the native paths must behave exactly as released:
// the compact app opens the Day List sheet, and the wide app (the iPad and
// the unfolded Duo, here at 1440px, wider than the browser's 1280px) shows
// the day beside the month without a sheet or the browser's panel.
describe("Calendar — choosing a day in each presentation", () => {
  const TODAY = new Date("2026-01-15T09:00:00Z");
  const event = {
    occurrence_id: "occ-1", event_id: "occ-1", calendar_id: "cal-1", title: "Sample event",
    start_at: "2026-01-15T09:00:00Z", end_at: "2026-01-15T10:00:00Z", is_all_day: false, timezone: "UTC",
    description: null, location_text: null, label: null, calendar_color: "teal", member_ids: [],
    recurrence: "none", reminder_minutes: null, created_by: "u1", updated_at: "2026-01-01T00:00:00Z",
  };
  const PANEL = { name: "Calendar details and filters" };

  /** A screen of this width, with a mouse or a touch screen. */
  function setScreen(width: number, { fine = true, height = 900 } = {}) {
    window.matchMedia = ((query: string) => {
      const tests: boolean[] = [];
      for (const [, kind, size] of query.matchAll(/(min-width|max-width|max-height|min-height):\s*(\d+)px/g)) {
        const value = Number(size);
        tests.push(kind === "min-width" ? width >= value : kind === "max-width" ? width <= value : kind === "max-height" ? height <= value : height >= value);
      }
      if (query.includes("pointer: fine")) tests.push(fine);
      return {
        matches: tests.length > 0 && tests.every(Boolean),
        media: query, onchange: null, addListener: () => {}, removeListener: () => {},
        addEventListener: () => {}, removeEventListener: () => {}, dispatchEvent: () => false,
      };
    }) as unknown as typeof window.matchMedia;
  }

  async function chooseDay() {
    (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({ items: [event] });
    const view = renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });
    await screen.findAllByText("Sample event");
    fireEvent.click(screen.getByRole("button", { name: /15 January 2026(, selected)?, 1 events/ }));
    return view;
  }

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(TODAY);
    window.localStorage.clear();
    window.localStorage.setItem("mykhaya.calendar.view", "month");
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("native app, phone: the day opens the Day List sheet, and there is no desktop panel", async () => {
    nativeShell = true;
    setScreen(393, { fine: false, height: 852 });
    await chooseDay();
    const daySheet = await screen.findByRole("dialog");
    expect(within(daySheet).getByRole("button", { name: /Sample event/ })).toBeInTheDocument();
    expect(screen.queryByRole("complementary", PANEL)).toBeNull();
  });

  it("native app, wide, even at 1440px: the day shows beside the month with no sheet and no desktop panel", async () => {
    nativeShell = true;
    setScreen(1440, { fine: false, height: 1024 });
    const { container } = await chooseDay();
    await waitFor(() => expect(container.querySelector(".calendar-expanded-agenda")).not.toBeNull());
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByRole("complementary", PANEL)).toBeNull();
    expect(within(container.querySelector(".calendar-expanded-agenda") as HTMLElement).getByText("Sample event")).toBeInTheDocument();
  });

  it("native app with a mouse or trackpad attached, at 1440px: still no desktop panel", async () => {
    nativeShell = true;
    setScreen(1440, { fine: true, height: 1024 });
    await chooseDay();
    expect(screen.queryByRole("complementary", PANEL)).toBeNull();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("browser, 760 to 1279px: the day opens the Day List sheet, as released", async () => {
    setScreen(1279);
    await chooseDay();
    const daySheet = await screen.findByRole("dialog");
    expect(within(daySheet).getByRole("button", { name: /Sample event/ })).toBeInTheDocument();
    expect(screen.queryByRole("complementary", PANEL)).toBeNull();
  });

  it("browser, 1280px and wider: the day shows in the side panel, not a sheet", async () => {
    setScreen(1280);
    await chooseDay();
    const panel = await screen.findByRole("complementary", PANEL);
    expect(within(panel).getByRole("button", { name: /Sample event/ })).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

// Regression coverage for the Calendars visibility/filter sheet's row layout
// (see app/styles.css's .calendar-visibility-* rules) — the calendar name
// previously used `overflow-wrap: anywhere`, which on a content-sized flex
// item collapses to a near-one-character-wide column instead of growing to
// fill the row (see the CSS comment for the exact mechanism). JSDOM doesn't
// compute real layout, so these assert the *structural* fix instead: each
// row is a fixed-dot / flexible-name / fixed-switch triple, the name is a
// single, ellipsis-truncatable element (not a wrapping one), and the native
// checkbox was replaced with the app's existing `.switch` control.
describe("Calendar — Calendars visibility sheet", () => {
  beforeEach(() => {
    // Visibility toggles persist to localStorage (see HIDDEN_CALENDARS_STORAGE
    // in app/calendar/page.tsx) — cleared per test so one test's toggle can
    // never leak into the next test's initial state.
    window.localStorage.clear();
  });

  async function openCalendarsSheet() {
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });
    fireEvent.click(screen.getByRole("button", { name: "Calendars" }));
    return screen.findByRole("dialog", { name: "Calendars" });
  }

  it("renders Home and Personal calendars as horizontal rows with a switch, not a bare checkbox", async () => {
    (api.listCalendars as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [{ id: "cal-1", name: "Hales Home", is_primary: true, timezone: "UTC", color: "teal" }],
      personal_calendar: { id: "cal-personal", owner_user_id: "u1", is_primary: false, timezone: "UTC", color: "sage" },
    });

    const dialog = await openCalendarsSheet();
    const homeRow = within(dialog).getByText("Hales Home").closest("label");
    const personalRow = within(dialog).getByText("Personal calendar").closest("label");
    expect(homeRow).not.toBeNull();
    expect(personalRow).not.toBeNull();

    for (const row of [homeRow!, personalRow!]) {
      expect(row.className).toContain("calendar-visibility-row");
      const dot = row.querySelector(".calendar-visibility-dot");
      const name = row.querySelector(".calendar-visibility-name");
      const toggle = within(row as HTMLElement).getByRole("switch");
      expect(dot).not.toBeNull();
      expect(name).not.toBeNull();
      // The switch (not a bare checkbox) is the reused MyKhaya toggle — see
      // EventForm's "All day" control, same className/role/aria-checked shape.
      expect(toggle).toHaveClass("switch");
      expect(toggle).toHaveAttribute("type", "checkbox");
    }
  });

  it("keeps the calendar name on a single, ellipsis-truncatable line rather than wrapping", async () => {
    const longName = "A very long shared family calendar name that should truncate cleanly";
    (api.sharedCalendars as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [
        {
          id: "share-1",
          calendar_name: longName,
          calendar_color: "rose",
          source_group_name: "Smith Home",
          permission: "view",
        },
      ],
    });

    const dialog = await openCalendarsSheet();
    const nameEl = await within(dialog).findByText(longName);
    // The single-line ellipsis class, not a wrapping/overflow-wrap one —
    // this is the actual regression fix: see the CSS comment on
    // .calendar-visibility-name for why `overflow-wrap: anywhere` could
    // collapse this element to ~1 character wide.
    expect(nameEl).toHaveClass("calendar-visibility-name-primary");
    const container = nameEl.closest(".calendar-visibility-name");
    expect(container?.className).not.toMatch(/overflow-wrap/);
  });

  it("shows a 'Shared with you' section only when the user has shared calendars, alongside My calendars", async () => {
    (api.listCalendars as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [{ id: "cal-1", name: "Hales Home", is_primary: true, timezone: "UTC", color: "teal" }],
      personal_calendar: null,
    });
    (api.sharedCalendars as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [
        {
          id: "share-1",
          calendar_name: "Mum & Dad",
          calendar_color: "rose",
          source_group_name: "Smith Home",
          permission: "view",
        },
      ],
    });

    const dialog = await openCalendarsSheet();
    expect(within(dialog).getByText("My calendars")).toBeInTheDocument();
    expect(within(dialog).getByText("Shared with you")).toBeInTheDocument();
    expect(within(dialog).getByText("Mum & Dad")).toBeInTheDocument();
    expect(within(dialog).getByText("Smith Home")).toBeInTheDocument();
  });

  it("omits the 'Shared with you' section entirely when nothing is shared", async () => {
    const dialog = await openCalendarsSheet();
    expect(within(dialog).queryByText("Shared with you")).not.toBeInTheDocument();
  });

  it("toggling one calendar's visibility does not affect the others", async () => {
    (api.listCalendars as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [{ id: "cal-1", name: "Hales Home", is_primary: true, timezone: "UTC", color: "teal" }],
      personal_calendar: { id: "cal-personal", owner_user_id: "u1", is_primary: false, timezone: "UTC", color: "sage" },
    });

    const dialog = await openCalendarsSheet();
    const homeToggle = within(
      within(dialog).getByText("Hales Home").closest("label") as HTMLElement,
    ).getByRole("switch");
    const personalToggle = within(
      within(dialog).getByText("Personal calendar").closest("label") as HTMLElement,
    ).getByRole("switch");
    expect(homeToggle).toBeChecked();
    expect(personalToggle).toBeChecked();

    fireEvent.click(homeToggle);
    await waitFor(() => expect(homeToggle).not.toBeChecked());
    expect(personalToggle).toBeChecked();
  });
});

// The Tags filter (Everyone / Month.../ Tags pill row) — a third pill added
// alongside the pre-existing member/view selectors, reusing the same
// bottom-sheet multi-select pattern as the Calendars sheet above (coloured
// dot + switch per row) rather than a bespoke dropdown, per the visibility
// sheet's own established convention.
describe("Calendar — Tags filter", () => {
  // Fixture events below are dated 15 Jan 2026 — pin "today" there so Month
  // view's displayed grid actually spans that date (otherwise the real
  // system date would render a September 2026 grid these events fall
  // outside of, and none of them would ever appear as a chip).
  const TODAY = new Date("2026-01-15T09:00:00Z");

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(TODAY);
    // Selected tags persist to localStorage (mirrors member-filter
    // persistence) — cleared per test so one test's selection never leaks
    // into the next test's initial render.
    window.localStorage.clear();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  const schoolTag = {
    id: "label-school",
    name: "School",
    color: "amber",
    is_active: true,
    sort_order: 0,
    commercial_access: "normal" as const,
  };
  const clubsTag = {
    id: "label-clubs",
    name: "Clubs",
    color: "violet",
    is_active: true,
    sort_order: 1,
    commercial_access: "normal" as const,
  };

  function taggedEvent(overrides: Record<string, unknown> = {}) {
    return {
      occurrence_id: "occ-1",
      event_id: "occ-1",
      calendar_id: "cal-1",
      title: "Event",
      start_at: "2026-01-15T09:00:00Z",
      end_at: "2026-01-15T10:00:00Z",
      is_all_day: false,
      timezone: "UTC",
      description: null,
      location_text: null,
      label: null,
      calendar_color: "teal",
      member_ids: [],
      recurrence: "none",
      reminder_minutes: null,
      created_by: "u1",
      updated_at: "2026-01-01T00:00:00Z",
      ...overrides,
    };
  }

  async function openTagsSheet() {
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });
    fireEvent.click(screen.getByRole("button", { name: "Filter by Calendar Tags" }));
    return screen.findByRole("dialog", { name: "Tags" });
  }

  it("shows the plain 'Tags' label as its own pill, matching Everyone/Month, when no tag is selected", async () => {
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });
    const trigger = screen.getByRole("button", { name: "Filter by Calendar Tags" });
    expect(trigger).toHaveTextContent("Tags");
    expect(trigger.className).toContain("calendar-selector");
  });

  it("opens the same bottom-sheet multi-select pattern as Calendars: coloured dot + switch per tag", async () => {
    (api.listLabels as ReturnType<typeof vi.fn>).mockResolvedValue([schoolTag, clubsTag]);
    const dialog = await openTagsSheet();
    const schoolRow = within(dialog).getByText("School").closest("label") as HTMLElement;
    expect(schoolRow.className).toContain("calendar-visibility-row");
    expect(schoolRow.querySelector(".calendar-visibility-dot")).not.toBeNull();
    const toggle = within(schoolRow).getByRole("switch");
    expect(toggle).toHaveClass("switch");
    expect(toggle).not.toBeChecked();
  });

  it("selecting one tag reads 'Tags · 1' and filters events down to that tag", async () => {
    (api.listLabels as ReturnType<typeof vi.fn>).mockResolvedValue([schoolTag, clubsTag]);
    (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [
        taggedEvent({ title: "Maths class", label: schoolTag }),
        taggedEvent({ occurrence_id: "occ-2", event_id: "occ-2", title: "Football club", label: clubsTag }),
      ],
    });
    const dialog = await openTagsSheet();
    await screen.findByText("Maths class");

    fireEvent.click(within(dialog).getByRole("switch", { name: "Filter by School" }));

    expect(screen.getByRole("button", { name: "Filter by Calendar Tags" })).toHaveTextContent("Tags · 1");
    expect(screen.getByText("Maths class")).toBeInTheDocument();
    expect(screen.queryByText("Football club")).not.toBeInTheDocument();
  });

  it("selecting multiple tags matches events under ANY of them (OR) and reads 'Tags · 2'", async () => {
    (api.listLabels as ReturnType<typeof vi.fn>).mockResolvedValue([schoolTag, clubsTag]);
    (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [
        taggedEvent({ title: "Maths class", label: schoolTag }),
        taggedEvent({ occurrence_id: "occ-2", event_id: "occ-2", title: "Football club", label: clubsTag }),
        taggedEvent({ occurrence_id: "occ-3", event_id: "occ-3", title: "Untagged errand", label: null }),
      ],
    });
    const dialog = await openTagsSheet();
    await screen.findByText("Maths class");

    fireEvent.click(within(dialog).getByRole("switch", { name: "Filter by School" }));
    fireEvent.click(within(dialog).getByRole("switch", { name: "Filter by Clubs" }));

    expect(screen.getByRole("button", { name: "Filter by Calendar Tags" })).toHaveTextContent("Tags · 2");
    expect(screen.getByText("Maths class")).toBeInTheDocument();
    expect(screen.getByText("Football club")).toBeInTheDocument();
    expect(screen.queryByText("Untagged errand")).not.toBeInTheDocument();
  });

  it("composes with the member filter: Alyssa + School shows only her School-tagged event", async () => {
    (api.listLabels as ReturnType<typeof vi.fn>).mockResolvedValue([schoolTag]);
    (api.members as ReturnType<typeof vi.fn>).mockResolvedValue([
      { user_id: "member-alyssa", display_name: "Alyssa", colour: null, avatar_version: null },
    ]);
    (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [
        taggedEvent({
          title: "Alyssa's maths class",
          label: schoolTag,
          member_ids: ["member-alyssa"],
        }),
        taggedEvent({
          occurrence_id: "occ-2",
          event_id: "occ-2",
          title: "Someone else's maths class",
          label: schoolTag,
          member_ids: [],
        }),
      ],
    });
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });
    await screen.findByText("Alyssa's maths class");

    fireEvent.change(screen.getByLabelText("Filter by household member"), {
      target: { value: "member-alyssa" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Filter by Calendar Tags" }));
    const dialog = await screen.findByRole("dialog", { name: "Tags" });
    fireEvent.click(within(dialog).getByRole("switch", { name: "Filter by School" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Close dialog" }));

    await waitFor(() =>
      expect(screen.queryByText("Someone else's maths class")).not.toBeInTheDocument(),
    );
    expect(screen.getByText("Alyssa's maths class")).toBeInTheDocument();
  });

  it("Clear tag filter removes only the tag filter — the member filter stays applied", async () => {
    (api.listLabels as ReturnType<typeof vi.fn>).mockResolvedValue([schoolTag]);
    (api.members as ReturnType<typeof vi.fn>).mockResolvedValue([
      { user_id: "member-alyssa", display_name: "Alyssa", colour: null, avatar_version: null },
    ]);
    (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [
        taggedEvent({ title: "Alyssa's maths class", label: schoolTag, member_ids: ["member-alyssa"] }),
        taggedEvent({
          occurrence_id: "occ-2",
          event_id: "occ-2",
          title: "Alyssa's football club",
          label: null,
          member_ids: ["member-alyssa"],
        }),
      ],
    });
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });
    await screen.findByText("Alyssa's maths class");
    fireEvent.change(screen.getByLabelText("Filter by household member"), {
      target: { value: "member-alyssa" },
    });

    fireEvent.click(screen.getByRole("button", { name: "Filter by Calendar Tags" }));
    const dialog = await screen.findByRole("dialog", { name: "Tags" });
    fireEvent.click(within(dialog).getByRole("switch", { name: "Filter by School" }));
    await waitFor(() => expect(screen.queryByText("Alyssa's football club")).not.toBeInTheDocument());

    fireEvent.click(within(dialog).getByRole("button", { name: "Clear tag filter" }));

    expect(screen.getByRole("button", { name: "Filter by Calendar Tags" })).toHaveTextContent("Tags");
    expect(screen.getByText("Alyssa's maths class")).toBeInTheDocument();
    expect(screen.getByText("Alyssa's football club")).toBeInTheDocument();
  });

  it("switching the Calendar view (Month -> Schedule) does not clear the selected tags", async () => {
    (api.listLabels as ReturnType<typeof vi.fn>).mockResolvedValue([schoolTag]);
    const dialog = await openTagsSheet();
    fireEvent.click(within(dialog).getByRole("switch", { name: "Filter by School" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Close dialog" }));
    expect(screen.getByRole("button", { name: "Filter by Calendar Tags" })).toHaveTextContent("Tags · 1");

    fireEvent.change(screen.getByLabelText("Calendar view"), { target: { value: "agenda" } });

    expect(screen.getByRole("button", { name: "Filter by Calendar Tags" })).toHaveTextContent("Tags · 1");
  });

  it("switching the member selector does not clear the selected tags", async () => {
    (api.listLabels as ReturnType<typeof vi.fn>).mockResolvedValue([schoolTag]);
    (api.members as ReturnType<typeof vi.fn>).mockResolvedValue([
      { user_id: "member-alyssa", display_name: "Alyssa", colour: null, avatar_version: null },
    ]);
    const dialog = await openTagsSheet();
    fireEvent.click(within(dialog).getByRole("switch", { name: "Filter by School" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Close dialog" }));
    expect(screen.getByRole("button", { name: "Filter by Calendar Tags" })).toHaveTextContent("Tags · 1");

    fireEvent.change(screen.getByLabelText("Filter by household member"), {
      target: { value: "member-alyssa" },
    });

    expect(screen.getByRole("button", { name: "Filter by Calendar Tags" })).toHaveTextContent("Tags · 1");
  });

  it("an empty filtered result uses the existing Schedule empty-state styling, not a bespoke one", async () => {
    (api.listLabels as ReturnType<typeof vi.fn>).mockResolvedValue([schoolTag]);
    (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [taggedEvent({ title: "Football club", label: clubsTag })],
    });
    const dialog = await openTagsSheet();
    fireEvent.click(within(dialog).getByRole("switch", { name: "Filter by School" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Close dialog" }));

    fireEvent.change(screen.getByLabelText("Calendar view"), { target: { value: "agenda" } });

    const empty = await screen.findByText("No upcoming events in School.");
    expect(empty).toHaveClass("hint");
  });

  it("selecting a tag with commercial_access omitted still filters correctly when Calendar Tags list is empty", async () => {
    (api.listLabels as ReturnType<typeof vi.fn>).mockResolvedValue([]);
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });
    fireEvent.click(screen.getByRole("button", { name: "Filter by Calendar Tags" }));
    const dialog = await screen.findByRole("dialog", { name: "Tags" });
    expect(within(dialog).getByText("No Calendar Tags yet.")).toBeInTheDocument();
  });
});

// Calendar vs Calendar Tag on Add/Edit Event — regression coverage for the
// terminology/UI split: "Calendar" (where the event lives — Home Calendar,
// a secondary Home calendar like GFOAT, Personal calendar, a writable
// shared calendar) is a completely separate control from "Calendar Tag"
// (CalendarEventLabel — a colour/category tag), and only actual writable
// calendars ever appear as Calendar destinations.
describe("Calendar — Add/Edit Event: Calendar vs Calendar Tag", () => {
  const primaryCalendar = {
    id: "cal-1",
    name: "Home Calendar",
    timezone: "UTC",
    is_primary: true,
    owner_user_id: null,
    color: "teal",
    commercial_access: "normal" as const,
  };
  const secondaryCalendar = {
    id: "cal-2",
    name: "GFOAT",
    timezone: "UTC",
    is_primary: false,
    owner_user_id: null,
    color: "coral",
    commercial_access: "normal" as const,
  };
  const personalCalendar = {
    id: "cal-personal",
    name: "Personal calendar",
    timezone: "UTC",
    is_primary: false,
    owner_user_id: "u1",
    color: "sage",
    commercial_access: "normal" as const,
  };
  const activityTag = {
    id: "label-activity",
    name: "Activity",
    color: "violet",
    is_active: true,
    sort_order: 1,
    commercial_access: "normal" as const,
  };

  function existingEvent(overrides: Record<string, unknown> = {}) {
    const start = new Date();
    return {
      occurrence_id: "occ-1",
      event_id: "event-1",
      calendar_id: secondaryCalendar.id,
      title: "Football",
      start_at: start.toISOString(),
      end_at: new Date(start.getTime() + 3_600_000).toISOString(),
      is_all_day: false,
      timezone: "UTC",
      description: null,
      location_text: null,
      label: activityTag,
      calendar_color: secondaryCalendar.color,
      member_ids: [],
      recurrence: "none",
      reminder_minutes: null,
      created_by: "u1",
      updated_at: "2026-08-01T00:00:00Z",
      ...overrides,
    };
  }

  beforeEach(() => {
    (api.listCalendars as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [primaryCalendar, secondaryCalendar],
      personal_calendar: personalCalendar,
    });
    (api.listLabels as ReturnType<typeof vi.fn>).mockResolvedValue([activityTag]);
    (api.members as ReturnType<typeof vi.fn>).mockResolvedValue([
      { user_id: "member-anthony", display_name: "Anthony", colour: null, avatar_version: null },
    ]);
  });

  async function openAddEventSheet() {
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });
    fireEvent.click(await screen.findByRole("button", { name: "Add calendar event" }));
    return screen.findByRole("dialog", { name: "Add event" });
  }

  // Month view → Day List → Event Detail: the "Football" month chip now
  // opens the Day List first (see month-view.tsx), not the event directly —
  // this helper follows the same two-step path a real user takes, rather
  // than reaching into the event view dialog in one click as it used to.
  async function openEditEventSheet() {
    const viewDialog = await openViewEventSheet();
    fireEvent.click(within(viewDialog).getByRole("button", { name: "Edit" }));
    return screen.findByRole("dialog", { name: "Edit event" });
  }

  async function openViewEventSheet(overrides: Record<string, unknown> = {}) {
    (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [existingEvent(overrides)],
    });
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });
    // MonthSwipeView intentionally renders the previous/current/next month
    // in three panels at once for the swipe-preview animation; the adjacent
    // panels are marked aria-hidden="true" but an event landing in their
    // padding days still matches a plain text query across all three.
    // getByRole respects aria-hidden (unlike getByText), so scope on role +
    // accessible name instead of matching on visible text alone.
    fireEvent.click(await screen.findByRole("button", { name: /Football/ }));
    const daySheet = await screen.findByRole("dialog");
    fireEvent.click(within(daySheet).getByRole("button", { name: /Football/ }));
    return screen.findByRole("dialog", { name: "Football" });
  }

  it("shows separate Calendar and Calendar Tag fields when adding an event", async () => {
    const dialog = await openAddEventSheet();
    expect(within(dialog).getByLabelText("Calendar")).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Calendar Tag")).toBeInTheDocument();
  });

  it("reuses a matching event's safe fields without submitting until the user saves", async () => {
    (api.eventSuggestions as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [
        {
          source_event_id: "event-history-1",
          title: "Swimming lesson",
          start_at: "2026-11-14T18:30:00Z",
          end_at: "2026-11-14T20:00:00Z",
          is_all_day: false,
          timezone: "UTC",
          description: "Bring goggles",
          location_text: "Leisure centre",
          calendar_id: secondaryCalendar.id,
          label_id: activityTag.id,
          reminder_minutes: 15,
        },
      ],
    });
    const dialog = await openAddEventSheet();

    fireEvent.change(within(dialog).getByLabelText("Title"), {
      target: { value: "Swim" },
    });

    const suggestion = await within(dialog).findByRole("option", { name: /Swimming lesson/ });
    expect(api.createEvent).not.toHaveBeenCalled();
    fireEvent.click(suggestion);

    expect(within(dialog).getByLabelText<HTMLInputElement>("Title").value).toBe(
      "Swimming lesson",
    );
    expect(within(dialog).getByLabelText<HTMLInputElement>("Location").value).toBe(
      "Leisure centre",
    );
    expect(within(dialog).getByLabelText<HTMLSelectElement>("Reminder").value).toBe("15");
    expect(within(dialog).getByLabelText<HTMLTextAreaElement>("Notes").value).toBe(
      "Bring goggles",
    );
    expect(within(dialog).getByLabelText<HTMLSelectElement>("Calendar").value).toBe(
      secondaryCalendar.id,
    );
    expect(within(dialog).getByLabelText<HTMLSelectElement>("Calendar Tag").value).toBe(
      activityTag.id,
    );
    expect(within(dialog).queryByRole("listbox")).toBeNull();
  });

  it("shows separate Calendar and Calendar Tag fields when editing an event", async () => {
    const dialog = await openEditEventSheet();
    const calendarSelect = within(dialog).getByLabelText<HTMLSelectElement>("Calendar");
    const tagSelect = within(dialog).getByLabelText<HTMLSelectElement>("Calendar Tag");
    expect(calendarSelect.value).toBe(secondaryCalendar.id);
    expect(tagSelect.value).toBe(activityTag.id);
  });

  it("the Calendar picker lists Home Calendar and a secondary Home calendar like GFOAT", async () => {
    const dialog = await openAddEventSheet();
    const calendarSelect = within(dialog).getByLabelText("Calendar");
    expect(within(calendarSelect).getByText("Home calendar")).toBeInTheDocument();
    expect(within(calendarSelect).getByText("GFOAT")).toBeInTheDocument();
  });

  it("the Calendar picker lists Personal calendar for its owner", async () => {
    const dialog = await openAddEventSheet();
    const calendarSelect = within(dialog).getByLabelText("Calendar");
    expect(within(calendarSelect).getByText("Personal calendar")).toBeInTheDocument();
  });

  it("a writable (manage) shared calendar appears in the Calendar picker", async () => {
    (api.sharedCalendars as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [
        {
          id: "share-1",
          calendar_name: "Grandma's calendar",
          calendar_color: "rose",
          source_group_name: "Smith Home",
          permission: "manage",
        },
      ],
    });
    const dialog = await openAddEventSheet();
    const calendarSelect = within(dialog).getByLabelText("Calendar");
    expect(within(calendarSelect).getByText(/Grandma's calendar.*Smith Home/)).toBeInTheDocument();
  });

  it("a read-only (view) shared calendar never appears as a writable destination", async () => {
    (api.sharedCalendars as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [
        {
          id: "share-2",
          calendar_name: "Read-only calendar",
          calendar_color: "rose",
          source_group_name: "Smith Home",
          permission: "view",
        },
      ],
    });
    const dialog = await openAddEventSheet();
    const calendarSelect = within(dialog).getByLabelText("Calendar");
    expect(within(calendarSelect).queryByText(/Read-only calendar/)).not.toBeInTheDocument();
  });

  it("household member names never appear in the Calendar picker merely because they are members", async () => {
    const dialog = await openAddEventSheet();
    const calendarSelect = within(dialog).getByLabelText("Calendar");
    expect(within(calendarSelect).queryByText("Anthony")).not.toBeInTheDocument();
  });

  it("existing Calendar Tags appear in the Calendar Tag picker", async () => {
    const dialog = await openAddEventSheet();
    const tagSelect = within(dialog).getByLabelText("Calendar Tag");
    expect(within(tagSelect).getByText("No tag")).toBeInTheDocument();
    expect(within(tagSelect).getByText("Activity")).toBeInTheDocument();
  });

  it("selecting a Calendar persists the correct calendar_id, independent of the Calendar Tag", async () => {
    const dialog = await openAddEventSheet();
    fireEvent.change(within(dialog).getByLabelText("Title"), { target: { value: "Match day" } });
    fireEvent.change(within(dialog).getByLabelText("Calendar"), {
      target: { value: secondaryCalendar.id },
    });
    fireEvent.change(within(dialog).getByLabelText("Calendar Tag"), {
      target: { value: activityTag.id },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: /save event/i }));

    await waitFor(() => expect(api.createEvent).toHaveBeenCalled());
    const [, payload] = (api.createEvent as ReturnType<typeof vi.fn>).mock.calls[0]! as [
      string,
      EventPayload,
    ];
    expect(payload).toMatchObject({ calendar_id: secondaryCalendar.id, label_id: activityTag.id });
  });

  describe("Location Services Release B: the location field", () => {
    function enableLocationSearch() {
      (api.featureMatrix as ReturnType<typeof vi.fn>).mockResolvedValue({
        features: [
          { feature: "calendar", enabled: true },
          { feature: "location_search", enabled: true },
        ],
      });
      (api.locationAvailability as ReturnType<typeof vi.fn>).mockResolvedValue({
        available: true,
        min_query_length: 3,
        debounce_ms: 450,
        max_results: 5,
        coverage: "worldwide",
        attribution: [
          { text: "© OpenStreetMap contributors", url: "https://www.openstreetmap.org/copyright" },
        ],
      });
    }

    async function savedPayload(): Promise<EventPayload> {
      await waitFor(() => expect(api.createEvent).toHaveBeenCalled());
      return (api.createEvent as ReturnType<typeof vi.fn>).mock.calls.at(-1)![1] as EventPayload;
    }

    it("with location search off, saving sends exactly the legacy location payload", async () => {
      const dialog = await openAddEventSheet();
      expect(within(dialog).queryByRole("button", { name: /Search for a place/ })).toBeNull();
      fireEvent.change(within(dialog).getByLabelText("Title"), { target: { value: "Swim" } });
      fireEvent.change(within(dialog).getByLabelText("Location"), {
        target: { value: "Leisure centre" },
      });
      fireEvent.click(within(dialog).getByRole("button", { name: /save event/i }));
      const payload = await savedPayload();
      expect(payload.location_text).toBe("Leisure centre");
      expect(payload).not.toHaveProperty("location_intent");
      expect(payload).not.toHaveProperty("location_selection");
      expect(api.searchLocations).not.toHaveBeenCalled();
    });

    it("with location search on, typed text saves as manual and a chosen place by reference", async () => {
      enableLocationSearch();
      const dialog = await openAddEventSheet();
      fireEvent.change(within(dialog).getByLabelText("Title"), { target: { value: "Swim" } });
      fireEvent.change(within(dialog).getByLabelText("Location"), {
        target: { value: "Grandma's house" },
      });
      fireEvent.click(within(dialog).getByRole("button", { name: /save event/i }));
      expect(await savedPayload()).toMatchObject({
        location_text: "Grandma's house",
        location_intent: "manual",
      });
      expect(api.searchLocations).not.toHaveBeenCalled();
    });

    it("a place chosen from search is saved by its reference, never by coordinates", async () => {
      enableLocationSearch();
      (api.searchLocations as ReturnType<typeof vi.fn>).mockResolvedValue({
        state: "ok",
        results: [
          {
            reference: "ref-riverside",
            name: "Riverside Leisure Centre",
            address: "1 River Lane, Leeds",
            country: "United Kingdom",
            precision: "exact",
            latitude: 53.8,
            longitude: -1.55,
          },
        ],
        attribution: [],
        retry_after: null,
      });
      const dialog = await openAddEventSheet();
      fireEvent.change(within(dialog).getByLabelText("Title"), { target: { value: "Swim" } });
      // Release B.1: suggestions appear as the person types (no extra step).
      const combobox = await within(dialog).findByRole("combobox", { name: "Location" });
      fireEvent.focus(combobox);
      fireEvent.change(combobox, { target: { value: "riverside" } });
      const places = await within(dialog).findByRole("listbox", { name: "Locations" }, { timeout: 2000 });
      const option = within(places).getByRole("option", { name: /Riverside Leisure Centre/ });
      fireEvent.click(option);
      expect(within(dialog).getByText("Place: Riverside Leisure Centre")).toBeInTheDocument();
      fireEvent.click(within(dialog).getByRole("button", { name: /save event/i }));
      const payload = await savedPayload();
      expect(payload).toMatchObject({
        location_text: "Riverside Leisure Centre",
        location_intent: "select",
        location_selection: "ref-riverside",
      });
      expect(JSON.stringify(payload)).not.toContain("53.8");
    });

    it("reusing a previous event keeps its place, saved by the reference the suggestion carried", async () => {
      enableLocationSearch();
      (api.eventSuggestions as ReturnType<typeof vi.fn>).mockResolvedValue({
        items: [
          {
            source_event_id: "event-history-place",
            title: "Swimming lesson",
            start_at: "2026-11-14T18:30:00Z",
            end_at: "2026-11-14T20:00:00Z",
            is_all_day: false,
            timezone: "UTC",
            description: null,
            location_text: "Riverside pool",
            calendar_id: secondaryCalendar.id,
            label_id: null,
            reminder_minutes: null,
            location_snapshot: {
              name: "Riverside Leisure Centre",
              address: "1 River Lane, Leeds",
              latitude: 53.8,
              longitude: -1.55,
              precision: "exact",
              provider: "photon",
              attribution: [
                { text: "© OpenStreetMap contributors", url: "https://www.openstreetmap.org/copyright" },
              ],
            },
            location_selection: "ref-reuse",
          },
        ],
      });
      const dialog = await openAddEventSheet();
      fireEvent.change(within(dialog).getByLabelText("Title"), { target: { value: "Swim" } });
      fireEvent.click(await within(dialog).findByRole("option", { name: /Swimming lesson/ }));
      expect(await within(dialog).findByText("Place: Riverside Leisure Centre")).toBeInTheDocument();
      fireEvent.click(within(dialog).getByRole("button", { name: /save event/i }));
      const payload = await savedPayload();
      expect(payload).toMatchObject({
        location_text: "Riverside pool",
        location_intent: "select",
        location_selection: "ref-reuse",
      });
      expect(JSON.stringify(payload)).not.toContain("53.8");
      expect(api.searchLocations).not.toHaveBeenCalled();
    });

    it("reusing an event without a reference carries the label only", async () => {
      enableLocationSearch();
      (api.eventSuggestions as ReturnType<typeof vi.fn>).mockResolvedValue({
        items: [
          {
            source_event_id: "event-history-text",
            title: "Swimming lesson",
            start_at: "2026-11-14T18:30:00Z",
            end_at: "2026-11-14T20:00:00Z",
            is_all_day: false,
            timezone: "UTC",
            description: null,
            location_text: "Town baths",
            calendar_id: secondaryCalendar.id,
            label_id: null,
            reminder_minutes: null,
            location_snapshot: null,
            location_selection: null,
          },
        ],
      });
      const dialog = await openAddEventSheet();
      fireEvent.change(within(dialog).getByLabelText("Title"), { target: { value: "Swim" } });
      fireEvent.click(await within(dialog).findByRole("option", { name: /Swimming lesson/ }));
      expect(within(dialog).queryByText(/^Place:/)).toBeNull();
      fireEvent.click(within(dialog).getByRole("button", { name: /save event/i }));
      expect(await savedPayload()).toMatchObject({ location_text: "Town baths", location_intent: "manual" });
    });
  });

  it("selecting Personal calendar together with a Calendar Tag keeps both — a tag never changes calendar access", async () => {
    const dialog = await openAddEventSheet();
    fireEvent.change(within(dialog).getByLabelText("Title"), { target: { value: "Nap time" } });
    fireEvent.change(within(dialog).getByLabelText("Calendar"), {
      target: { value: "__personal__" },
    });
    fireEvent.change(within(dialog).getByLabelText("Calendar Tag"), {
      target: { value: activityTag.id },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: /save event/i }));

    await waitFor(() => expect(api.createEvent).toHaveBeenCalled());
    const [, payload] = (api.createEvent as ReturnType<typeof vi.fn>).mock.calls[0]! as [
      string,
      EventPayload,
    ];
    expect(payload).toMatchObject({
      calendar_id: personalCalendar.id,
      label_id: activityTag.id,
      member_ids: [],
    });
  });

  it("the Calendar field is fixed (disabled) when editing — only Calendar Tag can change", async () => {
    const dialog = await openEditEventSheet();
    const calendarSelect = within(dialog).getByLabelText<HTMLSelectElement>("Calendar");
    expect(calendarSelect).toBeDisabled();

    fireEvent.change(within(dialog).getByLabelText("Calendar Tag"), { target: { value: "" } });
    fireEvent.click(within(dialog).getByRole("button", { name: /save changes/i }));

    await waitFor(() => expect(api.updateEvent).toHaveBeenCalled());
    const [, , payload] = (api.updateEvent as ReturnType<typeof vi.fn>).mock.calls[0]! as [
      string,
      string,
      EventUpdatePayload,
    ];
    expect(payload).toMatchObject({ label_id: null });
    expect(payload).not.toHaveProperty("calendar_id");
  });

  it("opens existing events in view mode with only Edit and Close actions", async () => {
    const dialog = await openViewEventSheet();
    const editButton = within(dialog).getByRole("button", { name: "Edit" });
    expect(editButton).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Close" })).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: /Save changes/i })).toBeNull();
    expect(within(dialog).queryByRole("button", { name: "Cancel" })).toBeNull();
    expect(within(dialog).queryByRole("button", { name: "Close dialog" })).toBeNull();
    expect(within(dialog).queryByRole("button", { name: "Edit event" })).toBeNull();

    fireEvent.pointerDown(editButton);
    fireEvent.pointerUp(editButton);
    fireEvent.click(editButton);
    const editDialog = await screen.findByRole("dialog", { name: "Edit event" });
    // The view/edit transition changes only the contents and title of the
    // existing sheet.  This catches the iOS regression where the editor
    // appeared briefly and the outer dialog was then dismissed/unmounted.
    expect(editDialog).toBe(dialog);
    expect(screen.getByRole("button", { name: /Save changes/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeInTheDocument();
    expect(api.updateEvent).not.toHaveBeenCalled();
  });

  describe("Location Services Release A: map links", () => {
    beforeEach(() => {
      openExternalUrlMock.mockReset();
    });

    it("shows no map actions when the event has no location", async () => {
      const dialog = await openViewEventSheet();
      expect(within(dialog).queryByText("Location")).toBeNull();
      expect(within(dialog).queryByRole("link", { name: /Maps/ })).toBeNull();
    });

    it("keeps the location text and adds Apple Maps and Google Maps search links", async () => {
      const dialog = await openViewEventSheet({ location_text: "Grandma's house & garden" });
      expect(within(dialog).getByText("Location")).toBeInTheDocument();
      expect(within(dialog).getByText("Grandma's house & garden")).toBeInTheDocument();

      const apple = within(dialog).getByRole("link", { name: /Search Apple Maps for Grandma's house/ });
      const google = within(dialog).getByRole("link", { name: /Search Google Maps for Grandma's house/ });
      expect(apple).toHaveTextContent("Apple Maps");
      expect(google).toHaveTextContent("Google Maps");
      expect(new URL(apple.getAttribute("href")!).host).toBe("maps.apple.com");
      expect(new URL(apple.getAttribute("href")!).searchParams.get("q")).toBe("Grandma's house & garden");
      expect(new URL(google.getAttribute("href")!).host).toBe("www.google.com");
      expect(new URL(google.getAttribute("href")!).searchParams.get("query")).toBe(
        "Grandma's house & garden",
      );
      for (const link of [apple, google]) {
        expect(link).toHaveAttribute("target", "_blank");
        expect(link).toHaveAttribute("rel", "noopener noreferrer");
        // No event metadata beyond the location text ever reaches the URL.
        expect(link.getAttribute("href")).not.toMatch(/Football|event-1|occ-1|home-1/);
        expect(link).toHaveAccessibleDescription(/isn't a verified address/);
      }
      expect(within(dialog).getByText(/isn't a verified address/)).toBeInTheDocument();
    });

    it("opens nothing until the person taps a link, then hands that one URL to openExternalUrl", async () => {
      const dialog = await openViewEventSheet({ location_text: "Leisure centre" });
      expect(openExternalUrlMock).not.toHaveBeenCalled();

      const google = within(dialog).getByRole("link", { name: /Search Google Maps/ });
      const clicked = fireEvent.click(google);
      // preventDefault: the page itself never navigates (or opens a second
      // tab); the shared helper decides how to open it in browser and shell.
      expect(clicked).toBe(false);
      expect(openExternalUrlMock).toHaveBeenCalledTimes(1);
      expect(openExternalUrlMock).toHaveBeenCalledWith(
        "https://www.google.com/maps/search/?api=1&query=Leisure%20centre",
      );
      // The sheet stays open on the same event.
      expect(screen.getByRole("dialog", { name: "Football" })).toBe(dialog);
    });

    it("does not change the existing view-mode actions", async () => {
      const dialog = await openViewEventSheet({ location_text: "Leisure centre" });
      expect(within(dialog).getByRole("button", { name: "Edit" })).toBeInTheDocument();
      expect(within(dialog).getByRole("button", { name: "Close" })).toBeInTheDocument();
      expect(within(dialog).queryByRole("button", { name: /Save changes/i })).toBeNull();
    });

    it("leaves the location field in the event editor unchanged", async () => {
      const viewDialog = await openViewEventSheet({ location_text: "Leisure centre" });
      fireEvent.click(within(viewDialog).getByRole("button", { name: "Edit" }));
      const editDialog = await screen.findByRole("dialog", { name: "Edit event" });
      expect(within(editDialog).getByDisplayValue("Leisure centre")).toBeInTheDocument();
      expect(within(editDialog).queryByRole("link", { name: /Maps/ })).toBeNull();
    });
  });

  it("shows the scoped event history without changing the existing actions", async () => {
    (api.eventDetail as ReturnType<typeof vi.fn>).mockResolvedValue({
      event: null,
      activity: [],
      history: {
        status: "available",
        created_by_display_name: "Megan",
        created_at: "2026-01-01T00:00:00Z",
        last_edited_by_display_name: "Anthony",
        last_edited_at: "2026-02-01T00:00:00Z",
      },
    });

    const dialog = await openViewEventSheet();
    expect(within(dialog).getByText("Event history")).toBeInTheDocument();
    expect(within(dialog).getByText("Created by Megan")).toBeInTheDocument();
    expect(within(dialog).getByText("Last edited by Anthony")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Edit" })).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Close" })).toBeInTheDocument();
  });

  it("keeps event details usable when history retrieval fails", async () => {
    (api.eventDetail as ReturnType<typeof vi.fn>).mockRejectedValueOnce(new Error("history unavailable"));

    const dialog = await openViewEventSheet();
    expect(await within(dialog).findByText("Historical information unavailable")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Edit" })).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Close" })).toBeInTheDocument();
  });

  it("keeps the same event sheet open after Edit through a delayed refresh window", async () => {
    const dialog = await openViewEventSheet();
    fireEvent.click(within(dialog).getByRole("button", { name: "Edit" }));

    const editDialog = await screen.findByRole("dialog", { name: "Edit event" });
    await new Promise((resolve) => window.setTimeout(resolve, 1100));

    expect(editDialog).toBeInTheDocument();
    expect(editDialog).toBe(dialog);
    expect(screen.getByRole("button", { name: /Save changes/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeInTheDocument();
    expect(api.updateEvent).not.toHaveBeenCalled();
  });

  it("does not trigger the native widget refresh when the Calendar is read or Edit is pressed", async () => {
    const dialog = await openViewEventSheet();
    expect(syncWidgetSnapshotMock).not.toHaveBeenCalled();

    fireEvent.click(within(dialog).getByRole("button", { name: "Edit" }));
    await screen.findByRole("dialog", { name: "Edit event" });
    await new Promise((resolve) => window.setTimeout(resolve, 100));

    expect(syncWidgetSnapshotMock).not.toHaveBeenCalled();
  });

  it("enters edit mode without saving, and Cancel returns to the original view", async () => {
    const viewDialog = await openViewEventSheet();
    fireEvent.click(within(viewDialog).getByRole("button", { name: "Edit" }));
    const editDialog = await screen.findByRole("dialog", { name: "Edit event" });
    fireEvent.change(within(editDialog).getByLabelText("Title"), { target: { value: "Unsaved title" } });
    expect(api.updateEvent).not.toHaveBeenCalled();
    expect(within(editDialog).getByRole("button", { name: /Save changes/i })).toBeInTheDocument();
    expect(within(editDialog).getByRole("button", { name: "Cancel" })).toBeInTheDocument();
    expect(within(editDialog).queryByRole("button", { name: "Edit" })).toBeNull();
    expect(within(editDialog).queryByRole("button", { name: "Close" })).toBeNull();

    fireEvent.click(within(editDialog).getByRole("button", { name: "Cancel" }));
    const returnedDialog = await screen.findByRole("dialog", { name: "Football" });
    expect(within(returnedDialog).getByText("Football")).toBeInTheDocument();
    expect(within(returnedDialog).queryByDisplayValue("Unsaved title")).toBeNull();
    expect(within(returnedDialog).getByRole("button", { name: "Edit" })).toBeInTheDocument();
    expect(within(returnedDialog).getByRole("button", { name: "Close" })).toBeInTheDocument();
    expect(api.updateEvent).not.toHaveBeenCalled();
  });

  it("closes the view sheet without saving when Close is pressed", async () => {
    const dialog = await openViewEventSheet();
    fireEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(api.updateEvent).not.toHaveBeenCalled();
  });

  it("the event chip's colour comes from its Calendar Tag, not the calendar it lives on", async () => {
    (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({ items: [existingEvent()] });
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("button", { name: /Football/ });

    const chip = document.querySelector(".month-event") as HTMLElement;
    expect(chip).not.toBeNull();
    const eventColour = chip.style.getPropertyValue("--event-color");
    expect(eventColour).toBe(resolveColour(activityTag.color));
    expect(eventColour).not.toBe(resolveColour(secondaryCalendar.color));
  });

  // Standard MyKhaya sheet-action behaviour (see components/bottom-sheet.tsx
  // usage across the app): a successful Save dismisses the sheet
  // immediately and refreshes the underlying view — the user should never
  // need to tap Cancel/X/swipe after a save that already succeeded. This is
  // the regression the Calendar edit sheet previously had (it returned to a
  // read-only View of the freshly saved event instead of closing).
  describe("Save changes — sheet dismissal", () => {
    it("a successful save dismisses the Edit event sheet automatically and refreshes the calendar", async () => {
      (api.updateEvent as ReturnType<typeof vi.fn>).mockResolvedValue(existingEvent());
      const dialog = await openEditEventSheet();
      const listEventsCallsBefore = (api.listEvents as ReturnType<typeof vi.fn>).mock.calls.length;

      fireEvent.click(within(dialog).getByRole("button", { name: /save changes/i }));

      // Gone entirely — not lingering as a read-only View of the same event.
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
      // The underlying Month view is refreshed, not left showing stale data.
      await waitFor(() =>
        expect((api.listEvents as ReturnType<typeof vi.fn>).mock.calls.length).toBeGreaterThan(
          listEventsCallsBefore,
        ),
      );
    });

    it("Save changes is disabled and shows the loading label while the request is in flight, preventing duplicate submissions", async () => {
      let resolveUpdate!: (value: unknown) => void;
      (api.updateEvent as ReturnType<typeof vi.fn>).mockReturnValue(
        new Promise((resolve) => {
          resolveUpdate = resolve;
        }),
      );
      const dialog = await openEditEventSheet();
      const saveButton = within(dialog).getByRole("button", { name: /save changes/i });

      fireEvent.click(saveButton);
      await waitFor(() => expect(saveButton).toBeDisabled());
      expect(saveButton).toHaveTextContent(/saving/i);

      // A second tap while disabled must not fire a second request.
      fireEvent.click(saveButton);
      expect(api.updateEvent).toHaveBeenCalledTimes(1);

      resolveUpdate(existingEvent());
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    });

    it("a failed save keeps the sheet open, shows the error, and preserves the entered data", async () => {
      (api.updateEvent as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("network down"));
      const dialog = await openEditEventSheet();
      fireEvent.change(within(dialog).getByLabelText("Calendar Tag"), { target: { value: "" } });

      fireEvent.click(within(dialog).getByRole("button", { name: /save changes/i }));

      // Still open — the fix must never close before the mutation actually succeeds.
      expect(await screen.findByRole("alert")).toBeInTheDocument();
      expect(screen.getByRole("dialog", { name: "Edit event" })).toBeInTheDocument();
      // The user's in-progress edit (clearing the Calendar Tag) is untouched.
      expect(within(dialog).getByLabelText<HTMLSelectElement>("Calendar Tag").value).toBe("");
    });
  });
});

// Phase 2D: the Calendar picker must never offer a calendar the backend has
// already marked read_only_due_to_plan (preserved past a Family-to-Free
// downgrade — see mykhaya.routers.calendar._calendar_access/
// _personal_calendar_access) as a *new* destination, matching the same
// "locked, disabled option" pattern this file already covers for a
// view-only externally shared calendar. An event already assigned to a
// now-restricted calendar must still show that assignment — the Calendar
// field is disabled entirely on edit (see "the Calendar field is fixed"
// above), so the value is preserved without offering a mutation.
describe("Calendar — Add/Edit Event: plan-restricted calendars are not offered", () => {
  const primaryCalendar = {
    id: "cal-1",
    name: "Home Calendar",
    timezone: "UTC",
    is_primary: true,
    owner_user_id: null,
    color: "teal",
    commercial_access: "normal" as const,
  };
  const secondaryCalendar = {
    id: "cal-2",
    name: "GFOAT",
    timezone: "UTC",
    is_primary: false,
    owner_user_id: null,
    color: "coral",
    commercial_access: "normal" as const,
  };
  const personalCalendar = {
    id: "cal-personal",
    name: "Personal calendar",
    timezone: "UTC",
    is_primary: false,
    owner_user_id: "u1",
    color: "sage",
    commercial_access: "normal" as const,
  };

  beforeEach(() => {
    (api.listLabels as ReturnType<typeof vi.fn>).mockResolvedValue([]);
    (api.members as ReturnType<typeof vi.fn>).mockResolvedValue([
      { user_id: "member-anthony", display_name: "Anthony", colour: null, avatar_version: null },
    ]);
  });

  async function openAddEventSheet() {
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });
    fireEvent.click(await screen.findByRole("button", { name: "Add calendar event" }));
    return screen.findByRole("dialog", { name: "Add event" });
  }

  it("a read-only (plan-restricted) Personal Calendar cannot be selected", async () => {
    (api.listCalendars as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [primaryCalendar],
      personal_calendar: { ...personalCalendar, commercial_access: "read_only_due_to_plan" },
    });
    const dialog = await openAddEventSheet();
    const calendarSelect = within(dialog).getByLabelText("Calendar");
    const option = within(calendarSelect).getByText(/Personal calendar/).closest("option")!;
    expect(option).toBeDisabled();
    expect(option.textContent).toContain("(Family)");
  });

  it("a read-only (plan-restricted) Home calendar cannot be selected", async () => {
    (api.listCalendars as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [primaryCalendar, { ...secondaryCalendar, commercial_access: "read_only_due_to_plan" }],
      personal_calendar: personalCalendar,
    });
    const dialog = await openAddEventSheet();
    const calendarSelect = within(dialog).getByLabelText("Calendar");
    const option = within(calendarSelect).getByText(/GFOAT/).closest("option")!;
    expect(option).toBeDisabled();
    expect(option.textContent).toContain("(Family)");
  });

  it("a writable Personal Calendar and writable Home calendar both stay selectable (Family/unrestricted behaviour unchanged)", async () => {
    (api.listCalendars as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [primaryCalendar, secondaryCalendar],
      personal_calendar: personalCalendar,
    });
    const dialog = await openAddEventSheet();
    const calendarSelect = within(dialog).getByLabelText("Calendar");
    expect(within(calendarSelect).getByText("Home calendar").closest("option")).not.toBeDisabled();
    expect(within(calendarSelect).getByText("GFOAT").closest("option")).not.toBeDisabled();
    expect(
      within(calendarSelect).getByText(/Personal calendar/).closest("option"),
    ).not.toBeDisabled();
  });

  it("defaults a new event to the Personal Calendar when the primary Home calendar is read-only due to plan (Free retained-member behaviour)", async () => {
    (api.listCalendars as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [{ ...primaryCalendar, commercial_access: "read_only_due_to_plan" }],
      personal_calendar: personalCalendar,
    });
    const dialog = await openAddEventSheet();
    const calendarSelect = within(dialog).getByLabelText<HTMLSelectElement>("Calendar");
    expect(calendarSelect.value).toBe("__personal__");
  });

  it("editing an existing event on a now-read-only calendar still shows it as the current selection, without allowing a new invalid target", async () => {
    (api.listCalendars as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [primaryCalendar, { ...secondaryCalendar, commercial_access: "read_only_due_to_plan" }],
      personal_calendar: personalCalendar,
    });
    const restrictedEvent = {
      occurrence_id: "occ-1",
      event_id: "event-1",
      calendar_id: secondaryCalendar.id,
      title: "Football",
      start_at: new Date().toISOString(),
      end_at: new Date(Date.now() + 3_600_000).toISOString(),
      is_all_day: false,
      timezone: "UTC",
      description: null,
      location_text: null,
      label: null,
      calendar_color: secondaryCalendar.color,
      member_ids: [],
      recurrence: "none",
      reminder_minutes: null,
      created_by: "u1",
      updated_at: "2026-08-01T00:00:00Z",
    };
    (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({ items: [restrictedEvent] });
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });
    // MonthSwipeView intentionally renders the previous/current/next month
    // in three panels at once for the swipe-preview animation; the adjacent
    // panels are marked aria-hidden="true" but an event landing in their
    // padding days still matches a plain text query across all three.
    // getByRole respects aria-hidden (unlike getByText), so scope on role +
    // accessible name instead of matching on visible text alone.
    fireEvent.click(await screen.findByRole("button", { name: /Football/ }));
    const daySheet = await screen.findByRole("dialog");
    fireEvent.click(within(daySheet).getByRole("button", { name: /Football/ }));
    const viewDialog = await screen.findByRole("dialog", { name: "Football" });
    fireEvent.click(within(viewDialog).getByRole("button", { name: "Edit" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit event" });

    const calendarSelect = within(dialog).getByLabelText<HTMLSelectElement>("Calendar");
    // Still shown as the event's current calendar — never silently moved —
    // and the whole field stays disabled on edit (its own dedicated test
    // above), so there is no path to re-submit it against a new, invalid
    // target either.
    expect(calendarSelect.value).toBe(secondaryCalendar.id);
    expect(calendarSelect).toBeDisabled();
  });
});

// Coverage for the recurring-event edit/delete scope chooser: an occurrence
// belonging to a recurring series must offer "This occurrence only / This
// and future occurrences / Entire series" (edit) or the matching delete
// wording, before anything is sent to the API — while a non-recurring event
// keeps its old, immediate Save/Delete behaviour untouched.
describe("Calendar — Recurring event scope chooser", () => {
  const primaryCalendar = {
    id: "cal-1",
    name: "Home Calendar",
    timezone: "UTC",
    is_primary: true,
    owner_user_id: null,
    color: "teal",
    commercial_access: "normal" as const,
  };

  beforeEach(() => {
    // Calendar visibility (and the other calendar-page prefs below) persist
    // in localStorage — jsdom does not reset it between tests, so an
    // earlier describe block's "hide this calendar" toggle would otherwise
    // silently hide cal-1's events here too.
    window.localStorage.clear();
    (api.listCalendars as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [primaryCalendar],
      personal_calendar: null,
    });
    (api.listLabels as ReturnType<typeof vi.fn>).mockResolvedValue([]);
    (api.members as ReturnType<typeof vi.fn>).mockResolvedValue([]);
    window.confirm = vi.fn(() => true);
    // The fixtures below are in September 2026 and each test reaches its
    // event through the month view, which opens on "today". Pin today inside
    // the fixtures' month, as the other blocks in this file do, so the tests
    // do not depend on the real date. Only Date is faked: real timers keep
    // every async query working.
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-09-14T09:00:00Z"));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  // A moved+overridden occurrence: its canonical identity ("occurrence_start")
  // is 2026-09-15T18:00:00Z, but it now displays at a different effective
  // time/title ("start_at" / "title") after a prior "This occurrence only"
  // edit — exactly the re-edit scenario the task calls out explicitly.
  function movedOccurrence(overrides: Record<string, unknown> = {}) {
    return {
      occurrence_id: "occ-2026-09-15",
      event_id: "event-swim",
      calendar_id: primaryCalendar.id,
      title: "Family Swimming",
      start_at: "2026-09-16T19:00:00Z",
      end_at: "2026-09-16T20:00:00Z",
      occurrence_start: "2026-09-15T18:00:00Z",
      is_overridden: true,
      is_all_day: false,
      timezone: "UTC",
      description: null,
      location_text: null,
      label: null,
      calendar_color: primaryCalendar.color,
      member_ids: [],
      recurrence: "weekly",
      recurrence_interval: 1,
      reminder_minutes: null,
      created_by: "u1",
      updated_at: "2026-08-01T00:00:00Z",
      ...overrides,
    };
  }

  function nonRecurringEvent(overrides: Record<string, unknown> = {}) {
    return {
      occurrence_id: "occ-solo",
      event_id: "event-solo",
      calendar_id: primaryCalendar.id,
      title: "Dentist",
      start_at: "2026-09-10T09:00:00Z",
      end_at: "2026-09-10T10:00:00Z",
      occurrence_start: "2026-09-10T09:00:00Z",
      is_overridden: false,
      is_all_day: false,
      timezone: "UTC",
      description: null,
      location_text: null,
      label: null,
      calendar_color: primaryCalendar.color,
      member_ids: [],
      recurrence: "none",
      reminder_minutes: null,
      created_by: "u1",
      updated_at: "2026-08-01T00:00:00Z",
      ...overrides,
    };
  }

  // Month view → Day List → Event Detail: the chip no longer opens the
  // event dialog directly (see month-view.tsx) — go via the Day List, same
  // as a real user, rather than reaching the dialog in one click.
  async function openEventDialog(event: Record<string, unknown>) {
    (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({ items: [event] });
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });
    fireEvent.click(await screen.findByText(event.title as string));
    const daySheet = await screen.findByRole("dialog");
    fireEvent.click(within(daySheet).getByRole("button", { name: new RegExp(event.title as string) }));
    return screen.findByRole("dialog", { name: event.title as string });
  }

  it("a non-recurring event's Save/Delete are unaffected — no chooser appears", async () => {
    const viewDialog = await openEventDialog(nonRecurringEvent());
    fireEvent.click(within(viewDialog).getByRole("button", { name: "Edit" }));
    const editDialog = await screen.findByRole("dialog", { name: "Edit event" });

    fireEvent.click(within(editDialog).getByRole("button", { name: /save changes/i }));
    await waitFor(() => expect(api.updateEvent).toHaveBeenCalledTimes(1));
    const [, , payload] = (api.updateEvent as ReturnType<typeof vi.fn>).mock.calls[0]! as [
      string,
      string,
      EventUpdatePayload,
    ];
    expect(payload).not.toHaveProperty("scope");
    expect(payload).not.toHaveProperty("occurrence_start");
    expect(screen.queryByRole("dialog", { name: "Apply changes to" })).toBeNull();
  });

  it("a non-recurring event's Delete still uses the existing confirm() flow, no scope chooser", async () => {
    const viewDialog = await openEventDialog(nonRecurringEvent());
    fireEvent.click(within(viewDialog).getByRole("button", { name: /delete event/i }));

    expect(window.confirm).toHaveBeenCalled();
    await waitFor(() => expect(api.deleteEvent).toHaveBeenCalledTimes(1));
    expect(api.deleteEvent).toHaveBeenCalledWith("home-1", "event-solo");
    expect(screen.queryByRole("dialog", { name: "Delete recurring event" })).toBeNull();
  });

  it("Save on a recurring occurrence opens the scope chooser and sends no request before a choice", async () => {
    const viewDialog = await openEventDialog(movedOccurrence());
    fireEvent.click(within(viewDialog).getByRole("button", { name: "Edit" }));
    const editDialog = await screen.findByRole("dialog", { name: "Edit event" });

    fireEvent.click(within(editDialog).getByRole("button", { name: /save changes/i }));

    const chooser = await screen.findByRole("dialog", { name: "Apply changes to" });
    expect(api.updateEvent).not.toHaveBeenCalled();
    expect(within(chooser).getByRole("button", { name: "This occurrence only" })).toBeInTheDocument();
    expect(
      within(chooser).getByRole("button", { name: "This and future occurrences" }),
    ).toBeInTheDocument();
    expect(within(chooser).getByRole("button", { name: "Entire series" })).toBeInTheDocument();

    // Cancel makes no API request and returns to the editor's edits intact.
    fireEvent.click(within(chooser).getByRole("button", { name: "Cancel" }));
    expect(api.updateEvent).not.toHaveBeenCalled();
    await screen.findByRole("dialog", { name: "Edit event" });
  });

  it("choosing 'This occurrence only' sends the canonical occurrence_start, not the moved start_at", async () => {
    (api.updateEvent as ReturnType<typeof vi.fn>).mockResolvedValue(movedOccurrence());
    const viewDialog = await openEventDialog(movedOccurrence());
    fireEvent.click(within(viewDialog).getByRole("button", { name: "Edit" }));
    const editDialog = await screen.findByRole("dialog", { name: "Edit event" });
    fireEvent.click(within(editDialog).getByRole("button", { name: /save changes/i }));

    const chooser = await screen.findByRole("dialog", { name: "Apply changes to" });
    fireEvent.click(within(chooser).getByRole("button", { name: "This occurrence only" }));

    await waitFor(() => expect(api.updateEvent).toHaveBeenCalledTimes(1));
    const [, , payload] = (api.updateEvent as ReturnType<typeof vi.fn>).mock.calls[0]! as [
      string,
      string,
      EventUpdatePayload,
    ];
    expect(payload.scope).toBe("occurrence");
    // Canonical identity, never the effective/moved start_at.
    expect(payload.occurrence_start).toBe("2026-09-15T18:00:00Z");
    expect(payload.occurrence_start).not.toBe("2026-09-16T19:00:00Z");
  });

  it("choosing 'This and future occurrences' sends scope=future with the canonical occurrence_start", async () => {
    (api.updateEvent as ReturnType<typeof vi.fn>).mockResolvedValue(movedOccurrence());
    const viewDialog = await openEventDialog(movedOccurrence());
    fireEvent.click(within(viewDialog).getByRole("button", { name: "Edit" }));
    const editDialog = await screen.findByRole("dialog", { name: "Edit event" });
    fireEvent.click(within(editDialog).getByRole("button", { name: /save changes/i }));

    const chooser = await screen.findByRole("dialog", { name: "Apply changes to" });
    fireEvent.click(within(chooser).getByRole("button", { name: "This and future occurrences" }));

    await waitFor(() => expect(api.updateEvent).toHaveBeenCalledTimes(1));
    const [, , payload] = (api.updateEvent as ReturnType<typeof vi.fn>).mock.calls[0]! as [
      string,
      string,
      EventUpdatePayload,
    ];
    expect(payload.scope).toBe("future");
    expect(payload.occurrence_start).toBe("2026-09-15T18:00:00Z");
  });

  it("choosing 'Entire series' sends scope=series", async () => {
    (api.updateEvent as ReturnType<typeof vi.fn>).mockResolvedValue(movedOccurrence());
    const viewDialog = await openEventDialog(movedOccurrence());
    fireEvent.click(within(viewDialog).getByRole("button", { name: "Edit" }));
    const editDialog = await screen.findByRole("dialog", { name: "Edit event" });
    fireEvent.click(within(editDialog).getByRole("button", { name: /save changes/i }));

    const chooser = await screen.findByRole("dialog", { name: "Apply changes to" });
    fireEvent.click(within(chooser).getByRole("button", { name: "Entire series" }));

    await waitFor(() => expect(api.updateEvent).toHaveBeenCalledTimes(1));
    const [, , payload] = (api.updateEvent as ReturnType<typeof vi.fn>).mock.calls[0]! as [
      string,
      string,
      EventUpdatePayload,
    ];
    // "series" is the backend's default scope, so toEventUpdatePayload omits
    // it rather than sending it redundantly — either an explicit "series" or
    // no scope field at all is a correct payload for this choice.
    expect(payload.scope === undefined || payload.scope === "series").toBe(true);
    expect(payload).not.toHaveProperty("occurrence_start");
  });

  it("a successful scoped save dismisses the whole event sheet, not just the scope chooser", async () => {
    (api.updateEvent as ReturnType<typeof vi.fn>).mockResolvedValue(movedOccurrence());
    const viewDialog = await openEventDialog(movedOccurrence());
    fireEvent.click(within(viewDialog).getByRole("button", { name: "Edit" }));
    const editDialog = await screen.findByRole("dialog", { name: "Edit event" });
    fireEvent.click(within(editDialog).getByRole("button", { name: /save changes/i }));

    const chooser = await screen.findByRole("dialog", { name: "Apply changes to" });
    fireEvent.click(within(chooser).getByRole("button", { name: "This occurrence only" }));

    await waitFor(() => expect(api.updateEvent).toHaveBeenCalledTimes(1));
    // Both the scope chooser and the underlying Edit/View event sheet are
    // gone — the standard "successful save closes the sheet" behaviour
    // applies once the user has also confirmed which occurrences it covers,
    // not just to the chooser layered on top.
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("Delete on a recurring occurrence opens a matching delete chooser, no request before a choice, and Cancel sends none", async () => {
    const viewDialog = await openEventDialog(movedOccurrence());
    fireEvent.click(within(viewDialog).getByRole("button", { name: /delete event/i }));

    const chooser = await screen.findByRole("dialog", { name: "Delete recurring event" });
    expect(api.deleteEvent).not.toHaveBeenCalled();
    expect(window.confirm).not.toHaveBeenCalled();
    expect(within(chooser).getByRole("button", { name: "Delete this occurrence" })).toBeInTheDocument();
    expect(
      within(chooser).getByRole("button", { name: "Delete this and future occurrences" }),
    ).toBeInTheDocument();
    expect(within(chooser).getByRole("button", { name: "Delete entire series" })).toBeInTheDocument();

    fireEvent.click(within(chooser).getByRole("button", { name: "Cancel" }));
    expect(api.deleteEvent).not.toHaveBeenCalled();
    await screen.findByRole("dialog", { name: "Family Swimming" });
  });

  it("the delete chooser's destructive options carry the recurrence-delete-menu contrast fix, Cancel does not", async () => {
    // button.danger (global) gives .sheet-menu-item.danger buttons a dark
    // red background; without the .recurrence-delete-menu scoped override
    // in styles.css, their text stays the low-contrast --colour-danger red
    // instead of white. This asserts the markup that override targets is
    // actually present, so a future refactor can't silently drop it.
    const viewDialog = await openEventDialog(movedOccurrence());
    fireEvent.click(within(viewDialog).getByRole("button", { name: /delete event/i }));
    const chooser = await screen.findByRole("dialog", { name: "Delete recurring event" });

    const nav = chooser.querySelector("nav.sheet-menu");
    expect(nav).not.toBeNull();
    expect(nav).toHaveClass("recurrence-delete-menu");

    for (const label of [
      "Delete this occurrence",
      "Delete this and future occurrences",
      "Delete entire series",
    ]) {
      const button = within(chooser).getByRole("button", { name: label });
      expect(button).toHaveClass("sheet-menu-item", "danger");
    }
    const cancelButton = within(chooser).getByRole("button", { name: "Cancel" });
    expect(cancelButton).toHaveClass("sheet-menu-item");
    expect(cancelButton).not.toHaveClass("danger");
  });

  it("choosing 'Delete this occurrence' sends scope=occurrence with the canonical occurrence_start", async () => {
    const viewDialog = await openEventDialog(movedOccurrence());
    fireEvent.click(within(viewDialog).getByRole("button", { name: /delete event/i }));
    const chooser = await screen.findByRole("dialog", { name: "Delete recurring event" });
    fireEvent.click(within(chooser).getByRole("button", { name: "Delete this occurrence" }));

    await waitFor(() => expect(api.deleteEvent).toHaveBeenCalledTimes(1));
    expect(api.deleteEvent).toHaveBeenCalledWith(
      "home-1",
      "event-swim",
      "occurrence",
      "2026-09-15T18:00:00Z",
    );
  });

  it("a failed occurrence edit keeps the chooser recoverable and does not silently fall back to series scope", async () => {
    (api.updateEvent as ReturnType<typeof vi.fn>)
      .mockRejectedValueOnce(new Error("network down"))
      .mockResolvedValueOnce(movedOccurrence());
    const viewDialog = await openEventDialog(movedOccurrence());
    fireEvent.click(within(viewDialog).getByRole("button", { name: "Edit" }));
    const editDialog = await screen.findByRole("dialog", { name: "Edit event" });
    fireEvent.click(within(editDialog).getByRole("button", { name: /save changes/i }));

    const chooser = await screen.findByRole("dialog", { name: "Apply changes to" });
    fireEvent.click(within(chooser).getByRole("button", { name: "This occurrence only" }));

    await waitFor(() => expect(api.updateEvent).toHaveBeenCalledTimes(1));
    // The chooser is still open (not silently dismissed/escalated) and the
    // user can retry the same choice.
    const reopenedChooser = await screen.findByRole("dialog", { name: "Apply changes to" });
    await waitFor(() => expect(within(reopenedChooser).getByRole("alert")).toBeInTheDocument());

    fireEvent.click(within(reopenedChooser).getByRole("button", { name: "This occurrence only" }));
    await waitFor(() => expect(api.updateEvent).toHaveBeenCalledTimes(2));
    const [, , secondPayload] = (api.updateEvent as ReturnType<typeof vi.fn>).mock.calls[1]! as [
      string,
      string,
      EventUpdatePayload,
    ];
    expect(secondPayload.scope).toBe("occurrence");
  });

  it("disables the scope options once a choice is submitted, preventing a double DELETE", async () => {
    let resolveDelete: () => void = () => {};
    (api.deleteEvent as ReturnType<typeof vi.fn>).mockReturnValue(
      new Promise<void>((resolve) => {
        resolveDelete = resolve;
      }),
    );
    const viewDialog = await openEventDialog(movedOccurrence());
    fireEvent.click(within(viewDialog).getByRole("button", { name: /delete event/i }));
    const chooser = await screen.findByRole("dialog", { name: "Delete recurring event" });

    const occurrenceButton = within(chooser).getByRole("button", { name: "Delete this occurrence" });
    fireEvent.click(occurrenceButton);
    fireEvent.click(occurrenceButton);
    fireEvent.click(occurrenceButton);

    expect(occurrenceButton).toBeDisabled();
    expect(api.deleteEvent).toHaveBeenCalledTimes(1);

    resolveDelete();
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Delete recurring event" })).toBeNull());
  });

  // An occurrence whose canonical identity is the last evening of a month or
  // a year, moved into the first day of the next. Viewed on that first day,
  // every scoped action must still name the canonical occurrence_start in
  // the previous month or year, never the moved start_at.
  describe.each([
    { boundary: "month", today: "2026-11-01T09:00:00Z", canonical: "2026-10-31T18:00:00Z", moved: "2026-11-01T19:00:00Z" },
    { boundary: "year", today: "2027-01-01T09:00:00Z", canonical: "2026-12-31T18:00:00Z", moved: "2027-01-01T19:00:00Z" },
  ])("across a $boundary boundary", ({ today, canonical, moved }) => {
    const crossing = () => movedOccurrence({
      occurrence_id: `occ-${canonical}`,
      start_at: moved,
      end_at: moved.replace("T19:", "T20:"),
      occurrence_start: canonical,
    });

    beforeEach(() => {
      vi.setSystemTime(new Date(today));
    });

    // On the boundary day the event is also listed under "today", so open it
    // from its month-view chip specifically: Month view → Day List → Event.
    async function openFromMonthChip() {
      const event = crossing();
      (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({ items: [event] });
      renderWithConsumerActions(<CalendarPage />);
      await screen.findByRole("heading", { level: 1 });
      const chip = await waitFor(() => {
        const found = Array.from(document.querySelectorAll<HTMLElement>(".month-event")).find((element) => element.textContent?.includes(event.title));
        if (!found) throw new Error("No month-view chip for the event");
        return found;
      });
      fireEvent.click(chip);
      const daySheet = await screen.findByRole("dialog");
      fireEvent.click(within(daySheet).getByRole("button", { name: new RegExp(event.title) }));
      return screen.findByRole("dialog", { name: event.title });
    }

    it.each([
      ["This occurrence only", "occurrence"],
      ["This and future occurrences", "future"],
    ] as const)("'%s' sends the canonical occurrence_start", async (choice, scope) => {
      (api.updateEvent as ReturnType<typeof vi.fn>).mockResolvedValue(crossing());
      const view = await openFromMonthChip();
      fireEvent.click(within(view).getByRole("button", { name: "Edit" }));
      const editDialog = await screen.findByRole("dialog", { name: "Edit event" });
      fireEvent.click(within(editDialog).getByRole("button", { name: /save changes/i }));
      const chooser = await screen.findByRole("dialog", { name: "Apply changes to" });
      fireEvent.click(within(chooser).getByRole("button", { name: choice }));
      await waitFor(() => expect(api.updateEvent).toHaveBeenCalledTimes(1));
      const [, , payload] = (api.updateEvent as ReturnType<typeof vi.fn>).mock.calls[0]! as [string, string, EventUpdatePayload];
      expect(payload.scope).toBe(scope);
      expect(payload.occurrence_start).toBe(canonical);
      expect(payload.occurrence_start).not.toBe(moved);
    });

    it("'Delete this occurrence' sends the canonical occurrence_start", async () => {
      const view = await openFromMonthChip();
      fireEvent.click(within(view).getByRole("button", { name: /delete event/i }));
      const chooser = await screen.findByRole("dialog", { name: "Delete recurring event" });
      fireEvent.click(within(chooser).getByRole("button", { name: "Delete this occurrence" }));
      await waitFor(() => expect(api.deleteEvent).toHaveBeenCalledTimes(1));
      expect(api.deleteEvent).toHaveBeenCalledWith("home-1", "event-swim", "occurrence", canonical);
    });
  });
});

describe("Calendar — initial view", () => {
  const VIEW_KEY = "mykhaya.calendar.view";
  beforeEach(() => {
    window.localStorage.clear();
  });

  it("opens a new phone user in Agenda without rendering the month grid first", async () => {
    setViewport(false);
    renderWithConsumerActions(<CalendarPage />);
    expect(await screen.findByRole("region", { name: "Upcoming events" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Month view" })).not.toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Calendar view" })).toHaveValue("agenda");
    // Resolving the default does not save it: only an explicit choice persists.
    expect(window.localStorage.getItem(VIEW_KEY)).toBeNull();
  });

  it("keeps Month as the desktop default for a new user", async () => {
    setViewport(true);
    renderWithConsumerActions(<CalendarPage />);
    expect(await screen.findByRole("region", { name: "Month view" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Upcoming events" })).not.toBeInTheDocument();
  });

  it("honours a returning phone user's saved Month choice", async () => {
    setViewport(false);
    window.localStorage.setItem(VIEW_KEY, "month");
    renderWithConsumerActions(<CalendarPage />);
    expect(await screen.findByRole("region", { name: "Month view" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Upcoming events" })).not.toBeInTheDocument();
  });

  it("honours a returning desktop user's saved Agenda choice", async () => {
    setViewport(true);
    window.localStorage.setItem(VIEW_KEY, "agenda");
    renderWithConsumerActions(<CalendarPage />);
    expect(await screen.findByRole("region", { name: "Upcoming events" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Month view" })).not.toBeInTheDocument();
  });

  it("keeps an explicit choice made on a phone", async () => {
    setViewport(false);
    renderWithConsumerActions(<CalendarPage />);
    const select = await screen.findByRole("combobox", { name: "Calendar view" });
    await screen.findByRole("region", { name: "Upcoming events" });
    fireEvent.change(select, { target: { value: "week" } });
    expect(await screen.findByRole("region", { name: "Week view" })).toBeInTheDocument();
    expect(window.localStorage.getItem(VIEW_KEY)).toBe("week");
  });

  it("treats an unrecognised saved value as no preference", async () => {
    setViewport(false);
    window.localStorage.setItem(VIEW_KEY, "timeline");
    renderWithConsumerActions(<CalendarPage />);
    expect(await screen.findByRole("region", { name: "Upcoming events" })).toBeInTheDocument();
  });
});

// The event editor on the shared form primitives (components/form-layout.tsx,
// docs/design/forms.md). Its layout is measured in a real browser by the
// responsive audit; these cover the structure, the accessible wiring and that
// the payload it submits is unchanged by the move.
describe("Calendar — event editor on the shared form layout", () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-01-15T10:00:00Z"));
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  async function openAddEventSheet() {
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });
    fireEvent.click(await screen.findByRole("button", { name: "Add calendar event" }));
    return screen.findByRole("dialog", { name: "Add event" });
  }

  it("labels every field and keeps the browser's own required checks", async () => {
    const dialog = await openAddEventSheet();
    for (const label of ["Title", "Date", "Start time", "End time", "Calendar", "Calendar Tag", "Location"]) {
      expect(within(dialog).getByLabelText(label)).toBeInTheDocument();
    }
    const form = dialog.querySelector("form.calendar-event-form")!;
    expect(form).not.toHaveAttribute("novalidate");
    expect(within(dialog).getByLabelText("Title")).toBeRequired();
    expect(within(dialog).getByRole("group", { name: "When" })).toBeInTheDocument();
    // Start and End share one row, which stacks when the sheet is narrow.
    expect(within(dialog).getByLabelText("Start time").closest(".form-row")).toBe(
      within(dialog).getByLabelText("End time").closest(".form-row"),
    );
  });

  it("swaps the date and time fields for All day and multi-day events", async () => {
    const dialog = await openAddEventSheet();
    fireEvent.click(within(dialog).getByRole("button", { name: "Ends on another day" }));
    expect(within(dialog).getByLabelText("Starts")).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Ends")).toBeInTheDocument();
    expect(within(dialog).queryByLabelText("Date")).toBeNull();

    fireEvent.click(within(dialog).getByRole("switch", { name: "All day" }));
    expect(within(dialog).queryByLabelText("Start time")).toBeNull();
    expect(within(dialog).queryByLabelText("End time")).toBeNull();

    fireEvent.click(within(dialog).getByRole("button", { name: "Same day event" }));
    expect(within(dialog).getByLabelText("Date")).toBeInTheDocument();
    expect(within(dialog).queryByLabelText("Ends")).toBeNull();
  });

  it("describes an End time correction on the End time field", async () => {
    const dialog = await openAddEventSheet();
    fireEvent.change(within(dialog).getByLabelText("Start time"), { target: { value: "14:00" } });
    fireEvent.change(within(dialog).getByLabelText("End time"), { target: { value: "13:00" } });
    const end = within(dialog).getByLabelText<HTMLInputElement>("End time");
    expect(end.value).toBe("15:00");
    expect(end).toHaveAccessibleDescription("End adjusted to stay after Start.");
  });

  it("shows a recurrence end before the start as an error on the End date field", async () => {
    const dialog = await openAddEventSheet();
    fireEvent.change(within(dialog).getByLabelText("Title"), { target: { value: "Swimming" } });
    fireEvent.change(within(dialog).getByLabelText("Date"), { target: { value: "2026-01-20" } });
    fireEvent.change(within(dialog).getByLabelText("Repeat"), { target: { value: "weekly" } });
    fireEvent.change(within(dialog).getByLabelText("Ends"), { target: { value: "on_date" } });
    fireEvent.change(within(dialog).getByLabelText("End date"), { target: { value: "2026-01-10" } });
    // Submitted directly: the browser's own min check would stop a real
    // submit first; this is the editor's own guard behind it.
    fireEvent.submit(dialog.querySelector("form")!);

    const endDate = within(dialog).getByLabelText("End date");
    expect(endDate).toHaveAttribute("aria-invalid", "true");
    expect(endDate).toHaveAccessibleDescription("End date must be on or after the event start date.");
    expect(api.createEvent).not.toHaveBeenCalled();
  });

  it("submits the same payload as before the move", async () => {
    (api.createEvent as ReturnType<typeof vi.fn>).mockResolvedValue({});
    const dialog = await openAddEventSheet();
    await waitFor(() =>
      expect(within(dialog).getByLabelText<HTMLSelectElement>("Calendar").value).toBe("cal-1"),
    );
    fireEvent.change(within(dialog).getByLabelText("Title"), { target: { value: "Swimming" } });
    fireEvent.change(within(dialog).getByLabelText("Date"), { target: { value: "2026-01-20" } });
    fireEvent.change(within(dialog).getByLabelText("Start time"), { target: { value: "09:00" } });
    fireEvent.change(within(dialog).getByLabelText("End time"), { target: { value: "10:30" } });
    fireEvent.change(within(dialog).getByLabelText("Location"), { target: { value: "Leisure Centre" } });
    fireEvent.change(within(dialog).getByLabelText("Reminder"), { target: { value: "15" } });
    fireEvent.change(within(dialog).getByLabelText("Repeat"), { target: { value: "weekly" } });
    fireEvent.change(within(dialog).getByLabelText("Ends"), { target: { value: "on_date" } });
    fireEvent.change(within(dialog).getByLabelText("End date"), { target: { value: "2026-03-01" } });
    fireEvent.change(within(dialog).getByLabelText("Notes"), { target: { value: "Bring goggles" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save event" }));

    await waitFor(() => expect(api.createEvent).toHaveBeenCalled());
    const [, payload] = (api.createEvent as ReturnType<typeof vi.fn>).mock.calls[0]! as [string, EventPayload];
    expect(payload).toEqual({
      title: "Swimming",
      start_at: "2026-01-20T09:00:00.000Z",
      end_at: "2026-01-20T10:30:00.000Z",
      timezone: "UTC",
      is_all_day: false,
      member_ids: [],
      label_id: null,
      calendar_id: "cal-1",
      location_text: "Leisure Centre",
      reminder_minutes: 15,
      recurrence: "weekly",
      recurrence_interval: 1,
      recurrence_until: null,
      recurrence_end_date: "2026-03-01",
      recurrence_count: null,
      description: "Bring goggles",
    });
  });

  it("does not submit before calendars load, then selects the loaded primary calendar", async () => {
    const calendarsResponse = {
      items: [{ id: "cal-1", is_primary: true, timezone: "UTC" }],
      personal_calendar: null,
    };
    let releaseCalendars!: (value: typeof calendarsResponse) => void;
    (api.listCalendars as ReturnType<typeof vi.fn>).mockReturnValue(
      new Promise<typeof calendarsResponse>((resolve) => {
        releaseCalendars = resolve;
      }),
    );
    (api.createEvent as ReturnType<typeof vi.fn>).mockResolvedValue({});

    const dialog = await openAddEventSheet();
    fireEvent.change(within(dialog).getByLabelText("Title"), { target: { value: "Swimming" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save event" }));

    await waitFor(() => {
      expect(api.createEvent).not.toHaveBeenCalled();
      expect(within(dialog).getByText("Calendar options are still loading. Please try again.")).toBeInTheDocument();
    });

    releaseCalendars(calendarsResponse);
    await waitFor(() =>
      expect(within(dialog).getByLabelText<HTMLSelectElement>("Calendar").value).toBe("cal-1"),
    );
    await waitFor(() =>
      expect(
        within(dialog).queryByText("Calendar options are still loading. Please try again."),
      ).toBeNull(),
    );

    fireEvent.change(within(dialog).getByLabelText("Calendar"), {
      target: { value: "cal-1" },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save event" }));
    await waitFor(() => expect(api.createEvent).toHaveBeenCalled());
    const [, payload] = (api.createEvent as ReturnType<typeof vi.fn>).mock.calls[0]! as [string, EventPayload];
    expect(payload.calendar_id).toBe("cal-1");
  });

  it("cancels without saving, and locks every dismissal while a save is in flight", async () => {
    const dialog = await openAddEventSheet();
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Add event" })).toBeNull());
    expect(api.createEvent).not.toHaveBeenCalled();

    (api.createEvent as ReturnType<typeof vi.fn>).mockReturnValue(new Promise(() => {}));
    fireEvent.click(await screen.findByRole("button", { name: "Add calendar event" }));
    const reopened = await screen.findByRole("dialog", { name: "Add event" });
    fireEvent.change(within(reopened).getByLabelText("Title"), { target: { value: "Swimming" } });
    fireEvent.click(within(reopened).getByRole("button", { name: "Save event" }));
    expect(await within(reopened).findByRole("button", { name: "Saving…" })).toBeDisabled();
    expect(within(reopened).getByRole("button", { name: "Cancel" })).toBeDisabled();
  });

  it("keeps the Edit footer: Save changes, and Cancel back to the event", async () => {
    const start = new Date("2026-01-15T12:00:00Z");
    (api.listEvents as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [{
        occurrence_id: "occ-1", event_id: "event-1", calendar_id: "cal-1", title: "Football",
        start_at: start.toISOString(), end_at: new Date(start.getTime() + 3_600_000).toISOString(),
        is_all_day: false, timezone: "UTC", description: null, location_text: null, label: null,
        calendar_color: "teal", member_ids: [], recurrence: "none", reminder_minutes: null,
        created_by: "u1", updated_at: "2026-01-01T00:00:00Z",
      }],
    });
    renderWithConsumerActions(<CalendarPage />);
    await screen.findByRole("heading", { level: 1 });
    fireEvent.click(await screen.findByRole("button", { name: /Football/ }));
    const daySheet = await screen.findByRole("dialog");
    fireEvent.click(within(daySheet).getByRole("button", { name: /Football/ }));
    const view = await screen.findByRole("dialog", { name: "Football" });
    fireEvent.click(within(view).getByRole("button", { name: "Edit" }));

    const edit = await screen.findByRole("dialog", { name: "Edit event" });
    expect(within(edit).getByLabelText<HTMLInputElement>("Title").value).toBe("Football");
    expect(within(edit).getByLabelText("Calendar")).toBeDisabled();
    expect(within(edit).getByRole("button", { name: "Save changes" })).toHaveAttribute("form", "calendar-edit-event-form");
    fireEvent.click(within(edit).getByRole("button", { name: "Cancel" }));
    expect(await screen.findByRole("dialog", { name: "Football" })).toBeInTheDocument();
  });
});
