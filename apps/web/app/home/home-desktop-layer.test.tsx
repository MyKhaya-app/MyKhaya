import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import HomePage from "./page";

// Home on each presentation: the Around the House card on mobile and in the
// native app, the dock (not this page) from 760 to 1279px in the browser, and
// from 1280px in the browser the desktop layer's glance tiles, This week,
// Today's meals and Household lists. The desktop layer's requests are never
// made below 1280px or in the native app; each of its sections fails on its
// own; each respects its module's release and plan.

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  usePathname: () => "/home",
}));

let native = false;
vi.mock("@/components/native-runtime", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/components/native-runtime")>();
  return { ...actual, isNativeShell: () => native };
});

vi.mock("@/components/use-active-home", () => ({
  useActiveHome: () => ({
    activeHome: { id: "home-1", name: "Test Home", capabilities: ["members.invite"] },
    activeHomeId: "home-1",
    homes: [{ id: "home-1", name: "Test Home" }],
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
      me: vi.fn(), birthdays: vi.fn(), billingStatus: vi.fn(), featureMatrix: vi.fn(), members: vi.fn(),
      homeSummary: vi.fn(), listEvents: vi.fn(), listUpcomingEvents: vi.fn(), listCalendars: vi.fn(),
      sharedCalendars: vi.fn(), listUpcomingSharedEvents: vi.fn(), routines: vi.fn(), reminders: vi.fn(),
      mealPlanDay: vi.fn(), lists: vi.fn(), notificationPreferences: vi.fn(),
    },
  };
});

const { api } = await import("@mykhaya/api-client");
const mocked = (fn: unknown) => fn as ReturnType<typeof vi.fn>;

const ALL = ["calendar", "meals", "shopping", "nudges", "wish_lists"];
function access({ plan = {}, released = ALL }: { plan?: Record<string, unknown>; released?: string[] } = {}) {
  mocked(api.billingStatus).mockResolvedValue({
    member_usage: { count: 1, limit: 4, over_limit: false },
    meals_enabled: true, lists_enabled: true, wishlists_enabled: true, nudges_enabled: true,
    budget_enabled: false, driveway_enabled: false, family_access: true,
    ...plan,
  });
  mocked(api.featureMatrix).mockResolvedValue({ features: ALL.map((feature) => ({ feature, enabled: released.includes(feature) })) });
}

/** The viewport, as useDesktopShellActive (760) and useWideDesktopShellActive (1280) read it. */
let width = 390;
const original = window.matchMedia;
function viewport(next: number) {
  width = next;
  window.matchMedia = ((query: string) => ({
    matches: width >= Number(/min-width:\s*(\d+)px/.exec(query)?.[1] ?? Infinity),
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
  })) as unknown as typeof window.matchMedia;
}

const at = (hour: number, minute = 0) => {
  const date = new Date();
  date.setUTCHours(hour, minute, 0, 0);
  return date.toISOString();
};
const event = (id: string, start: string, end: string, extra: Record<string, unknown> = {}) => ({
  occurrence_id: id, event_id: id, title: `Event ${id}`, start_at: start, end_at: end, is_all_day: false,
  timezone: "UTC", member_ids: [], location_text: null, ...extra,
});

beforeEach(() => {
  vi.clearAllMocks();
  native = false;
  viewport(1440);
  access();
  mocked(api.me).mockResolvedValue({ id: "u1", display_name: "Megan" });
  mocked(api.birthdays).mockResolvedValue({ items: [] });
  mocked(api.members).mockResolvedValue([]);
  mocked(api.homeSummary).mockResolvedValue({ today_events: [], next_event: null });
  mocked(api.listUpcomingEvents).mockResolvedValue({ items: [], next_page: null });
  mocked(api.listCalendars).mockResolvedValue({ items: [{ is_primary: true, timezone: "UTC" }], personal_calendar: null });
  mocked(api.sharedCalendars).mockResolvedValue({ items: [] });
  mocked(api.listUpcomingSharedEvents).mockResolvedValue({ items: [], next_page: null });
  mocked(api.routines).mockResolvedValue({ items: [] });
  mocked(api.reminders).mockResolvedValue({ items: [] });
  mocked(api.mealPlanDay).mockResolvedValue({ date: "2026-12-17", entries: [] });
  mocked(api.listEvents).mockResolvedValue({ items: [] });
  mocked(api.notificationPreferences).mockResolvedValue({ week_starts_on: "monday" });
  mocked(api.lists).mockResolvedValue({
    items: [
      { id: "l1", name: "Groceries", icon: "groceries", item_count: 5, remaining_count: 4, scope: "household" },
      { id: "l2", name: "School", icon: "school", item_count: 2, remaining_count: 0, scope: "household" },
    ],
  });
});
afterEach(() => {
  window.matchMedia = original;
  vi.useRealTimers();
});

async function home() {
  const view = render(<HomePage />);
  await screen.findByRole("heading", { name: "Megan" });
  await waitFor(() => expect(api.routines).toHaveBeenCalled());
  return view.container;
}
const KNOWN = ["home-today-card", "home-this-week", "home-todo-section", "home-meals-card", "home-meals-desk", "home-coming-up-card", "home-household-lists", "home-around-house-card"];
const sections = (container: HTMLElement) =>
  [...container.querySelectorAll(".home-page > section")].map((section) => KNOWN.find((name) => section.classList.contains(name)) ?? section.className);

describe("Home on each presentation", () => {
  it("mobile: the Around the House card, no desktop sections and none of their requests", async () => {
    viewport(390);
    const container = await home();
    expect(container.querySelector(".home-around-house-card")).not.toBeNull();
    expect(container.querySelector(".home-this-week, .home-household-lists, .home-meals-desk, .home-hero-glance, .home-now-line")).toBeNull();
    expect(api.listEvents).not.toHaveBeenCalled();
    expect(api.lists).not.toHaveBeenCalled();
    expect(api.notificationPreferences).not.toHaveBeenCalled();
  });

  it("760 to 1279px: the card is hidden (the dock has it), still no desktop sections or requests", async () => {
    for (const tablet of [768, 1180, 1279]) {
      viewport(tablet);
      const { container, unmount } = render(<HomePage />);
      await screen.findByRole("heading", { name: "Megan" });
      await waitFor(() => expect(api.routines).toHaveBeenCalled());
      expect(container.querySelector(".home-around-house-card"), `${tablet}px`).toBeNull();
      expect(container.querySelector(".home-this-week, .home-household-lists, .home-meals-desk, .home-hero-glance"), `${tablet}px`).toBeNull();
      unmount();
    }
    expect(api.listEvents).not.toHaveBeenCalled();
    expect(api.lists).not.toHaveBeenCalled();
  });

  it("1280px and wider: card hidden; glance, This week, Today's meals and Household lists in order", async () => {
    const container = await home();
    await screen.findByRole("heading", { name: "This week" });
    await screen.findByRole("heading", { name: "Household lists" });
    expect(container.querySelector(".home-around-house-card")).toBeNull();
    expect(sections(container)).toEqual([
      "home-today-card", "home-this-week", "home-meals-desk", "home-coming-up-card", "home-household-lists",
    ]);
    const glance = screen.getByRole("list", { name: "At a glance" });
    expect(within(glance).getAllByRole("link").map((link) => link.textContent)).toEqual([
      "0events today", "0nudges due", "4items on household lists",
    ]);
    expect(api.lists).toHaveBeenCalledWith("home-1", { scope: "household" });
    expect(api.listEvents).toHaveBeenCalledTimes(1);
  });

  it("native app at 1440px: the card, never the desktop layer", async () => {
    native = true;
    const container = await home();
    expect(container.querySelector(".home-around-house-card")).not.toBeNull();
    expect(container.querySelector(".home-this-week, .home-household-lists, .home-meals-desk, .home-hero-glance")).toBeNull();
    expect(api.listEvents).not.toHaveBeenCalled();
    expect(api.lists).not.toHaveBeenCalled();
  });
});

describe("desktop sections respect release and plan", () => {
  it("Lists not released: no Household lists, no list tile, no request", async () => {
    access({ released: ALL.filter((feature) => feature !== "shopping") });
    const container = await home();
    await screen.findByRole("heading", { name: "This week" });
    expect(container.querySelector(".home-household-lists")).toBeNull();
    expect(screen.queryByText(/on household lists/)).toBeNull();
    expect(api.lists).not.toHaveBeenCalled();
  });

  it("Lists not in the plan: no Household lists and no request", async () => {
    access({ plan: { lists_enabled: false } });
    const container = await home();
    await screen.findByRole("heading", { name: "This week" });
    expect(container.querySelector(".home-household-lists")).toBeNull();
    expect(api.lists).not.toHaveBeenCalled();
  });

  it("Calendar not released: no This week, no events tile, no request", async () => {
    access({ released: ALL.filter((feature) => feature !== "calendar") });
    const container = await home();
    await screen.findByRole("heading", { name: "Household lists" });
    expect(container.querySelector(".home-this-week")).toBeNull();
    expect(screen.queryByText(/events? today/)).toBeNull();
    expect(api.listEvents).not.toHaveBeenCalled();
  });

  it("Meal plans not in the plan, or not released: no Today's meals", async () => {
    access({ plan: { meals_enabled: false } });
    const first = await home();
    await screen.findByRole("heading", { name: "This week" });
    expect(first.querySelector(".home-meals-desk")).toBeNull();
  });

  it("Meal plans not released: no Today's meals", async () => {
    access({ released: ALL.filter((feature) => feature !== "meals") });
    const container = await home();
    await screen.findByRole("heading", { name: "This week" });
    expect(container.querySelector(".home-meals-desk")).toBeNull();
  });

  it("Nudges not in the plan: no nudges tile", async () => {
    access({ plan: { nudges_enabled: false } });
    await home();
    await screen.findByRole("list", { name: "At a glance" });
    expect(screen.queryByText(/nudges? due/)).toBeNull();
  });
});

describe("each desktop section fails on its own", () => {
  it("This week", async () => {
    mocked(api.listEvents).mockRejectedValue(new Error("down"));
    await home();
    expect(await screen.findByText(/This week could not be loaded/)).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Household lists" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Today's meals" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("Household lists, and its tile is left out rather than showing 0", async () => {
    mocked(api.lists).mockRejectedValue(new Error("down"));
    await home();
    expect(await screen.findByText(/Your lists could not be loaded/)).toBeInTheDocument();
    expect(screen.queryByText(/on household lists/)).toBeNull();
    expect(screen.getByRole("heading", { name: "This week" })).toBeInTheDocument();
  });

  it("Today's meals", async () => {
    mocked(api.mealPlanDay).mockRejectedValue(new Error("down"));
    await home();
    expect(await screen.findByText(/Today's meals could not be loaded/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "This week" })).toBeInTheDocument();
  });

  it("Nudges: the tile is left out rather than showing 0", async () => {
    mocked(api.reminders).mockRejectedValue(new Error("down"));
    await home();
    await screen.findByRole("list", { name: "At a glance" });
    expect(screen.queryByText(/nudges? due/)).toBeNull();
  });
});

describe("Today's Now line and This week", () => {
  it("places Now between past and coming events, in the Home's timezone", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date(at(18, 37)));
    mocked(api.listCalendars).mockResolvedValue({ items: [{ is_primary: true, timezone: "America/New_York" }], personal_calendar: null });
    mocked(api.homeSummary).mockResolvedValue({
      today_events: [event("a", at(14), at(15)), event("b", at(20), at(21))],
      next_event: null,
    });
    const container = await home();
    await waitFor(() => expect(container.querySelector(".home-now-line")).not.toBeNull());
    // 18:37 UTC is 13:37 in New York.
    await waitFor(() => expect(container.querySelector(".home-now-line")!.textContent).toBe("Now 13:37"));
    const order = [...container.querySelectorAll(".home-today-card .home-event-list > *")].map((node) =>
      node.classList.contains("home-now-line") ? "now" : node.querySelector("strong")!.textContent,
    );
    expect(order).toEqual(["Event a", "now", "Event b"]);
  });

  it("Today's meals gives each empty slot its own Add for that slot today", async () => {
    mocked(api.mealPlanDay).mockResolvedValue({
      date: "2026-12-17",
      entries: [{ id: "e1", meal_slot: "dinner", meal_name: "Pie", quick_meal_name: null, member_ids: [] }],
    });
    await home();
    const meals = (await screen.findByRole("heading", { name: "Today's meals" })).closest("section")!;
    const now = new Date();
    const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
    expect(within(meals).getByRole("link", { name: "Add breakfast for today" })).toHaveAttribute("href", `/meal-plans?create=meal&slot=breakfast&date=${today}`);
    expect(within(meals).getByRole("link", { name: "Add lunch for today" })).toHaveAttribute("href", `/meal-plans?create=meal&slot=lunch&date=${today}`);
    expect(within(meals).queryByRole("link", { name: "Add dinner for today" })).toBeNull();
    expect(within(meals).getByText("Pie")).toBeInTheDocument();
  });

  it("opens Calendar's Week view on the day clicked", async () => {
    await home();
    const days = await waitFor(() => {
      const links = document.querySelectorAll<HTMLAnchorElement>(".home-week-day");
      expect(links).toHaveLength(7);
      return [...links];
    });
    for (const day of days) expect(day.getAttribute("href")).toMatch(/^\/calendar\?view=week&date=\d{4}-\d{2}-\d{2}$/);
    expect(days.filter((day) => day.classList.contains("is-today"))).toHaveLength(1);
  });
});
