// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";

// The desktop layer (1280px and wider, browser only): the rail presents the
// Around the house destinations and the header Add menu its create actions,
// both from the same definition the 760-1279px dock renders. Neither may
// drift from the dock's release, plan, permission or destination rules.

let wide = true;
vi.mock("./use-desktop-shell", () => ({
  useWideDesktopShellActive: () => wide,
  useDesktopShellActive: () => true,
}));
let path = "/home";
vi.mock("next/navigation", () => ({
  usePathname: () => path,
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));
vi.mock("./themes/app-theme", () => ({ useThemePresentation: () => ({ logoSrc: undefined }) }));

type TestHome = { id: string; name: string; relationship: string; capabilities: string[] };
let home: TestHome;
vi.mock("./use-active-home", () => ({ useActiveHome: () => ({ activeHomeId: home.id, activeHome: home }) }));

vi.mock("@mykhaya/api-client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@mykhaya/api-client")>();
  return {
    ...actual,
    api: { ...actual.api, billingStatus: vi.fn(), featureMatrix: vi.fn(), routines: vi.fn(), reminders: vi.fn() },
  };
});

const { api } = await import("@mykhaya/api-client");
const { AroundHouseDock } = await import("./around-house-dock");
const { DesktopNav } = await import("./desktop-nav");
const { aroundHouseActionsFor } = await import("./around-house-actions");
const { headerAddItemsFor } = await import("./header-add-menu");
const { dueNudgeCount } = await import("./use-due-nudge-count");

const ALL_FEATURES = ["calendar", "meals", "shopping", "wish_lists", "nudges"];
function billing(overrides: Record<string, unknown> = {}) {
  return {
    member_usage: { count: 1, limit: 4, over_limit: false },
    meals_enabled: true, lists_enabled: true, wishlists_enabled: true, nudges_enabled: true,
    budget_enabled: true, driveway_enabled: true, family_access: true,
    ...overrides,
  };
}
function features(enabled = ALL_FEATURES) {
  return { features: ALL_FEATURES.map((feature) => ({ feature, enabled: enabled.includes(feature) })) };
}
const today = () => {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
};

beforeEach(() => {
  vi.clearAllMocks();
  wide = true;
  path = "/home";
  home = { id: "home-1", name: "Test Home", relationship: "home_admin", capabilities: ["members.invite", "household.manage_routines", "household.manage_reminders"] };
  (api.billingStatus as ReturnType<typeof vi.fn>).mockResolvedValue(billing());
  (api.featureMatrix as ReturnType<typeof vi.fn>).mockResolvedValue(features());
  (api.routines as ReturnType<typeof vi.fn>).mockResolvedValue({ items: [{ home_occurrence_date: today(), home_completed_at: null }] });
  (api.reminders as ReturnType<typeof vi.fn>).mockResolvedValue({ items: [{ home_occurrence_date: "2000-01-01", home_completed_at: null }, { home_occurrence_date: today(), home_completed_at: "x" }] });
});

type Shortcut = { href: string | null; label: string; locked: boolean };
const dockShortcuts = (): Shortcut[] =>
  within(screen.getByRole("navigation", { name: "Household shortcuts" }))
    .getAllByRole("link")
    .map((link) => ({ href: link.getAttribute("href"), label: link.textContent!.trim(), locked: link.classList.contains("quick-action-locked") }));
const railShortcuts = (): Shortcut[] =>
  within(screen.getByRole("group", { name: "Around the house" }))
    .getAllByRole("link")
    .map((link) => ({
      href: link.getAttribute("href"),
      label: link.querySelector("span")!.textContent!.trim(),
      locked: Boolean(link.querySelector(".desktop-nav-lock")),
    }));

const SCENARIOS: [string, Record<string, unknown>, string[], string[]][] = [
  ["everything", {}, ALL_FEATURES, []],
  ["locked plan modules", { nudges_enabled: false, meals_enabled: false, lists_enabled: false, wishlists_enabled: false }, ALL_FEATURES, []],
  ["unreleased modules", {}, ["calendar", "meals"], []],
  ["no Driveway or Budget", { driveway_enabled: false, budget_enabled: false }, ALL_FEATURES, []],
  ["member limit reached", { member_usage: { count: 4, limit: 4, over_limit: false } }, ALL_FEATURES, []],
  ["no invite permission", {}, ALL_FEATURES, ["members.invite"]],
];

describe("rail and dock present the same Around the house destinations", () => {
  it.each(SCENARIOS)("%s", async (_name, plan, released, withoutCapabilities) => {
    (api.billingStatus as ReturnType<typeof vi.fn>).mockResolvedValue(billing(plan));
    (api.featureMatrix as ReturnType<typeof vi.fn>).mockResolvedValue(features(released));
    home.capabilities = home.capabilities.filter((capability) => !withoutCapabilities.includes(capability));

    const dock = render(<AroundHouseDock />);
    await screen.findByRole("navigation", { name: "Household shortcuts" });
    const fromDock = dockShortcuts();
    dock.unmount();

    render(<DesktopNav />);
    const destinations = fromDock.filter((item) => !["Add event", "Invite family"].includes(item.label));
    if (destinations.length === 0) {
      await waitFor(() => expect(screen.queryByRole("group", { name: "Around the house" })).toBeNull());
    } else {
      await screen.findByRole("group", { name: "Around the house" });
      expect(railShortcuts()).toEqual(destinations);
    }
  });

  it("puts the dock's create actions in the header Add menu, under the same rules", () => {
    for (const [name, plan, released, withoutCapabilities] of SCENARIOS) {
      const capabilities = home.capabilities.filter((capability) => !withoutCapabilities.includes(capability));
      const actions = aroundHouseActionsFor({ billing: billing(plan), features: features(released) } as never, { capabilities });
      const items = headerAddItemsFor(actions, { capabilities });
      const ids = items.map((item) => item.id);
      expect(ids.includes("event"), name).toBe(actions.some((action) => action.id === "calendar"));
      expect(ids.includes("invite"), name).toBe(actions.some((action) => action.id === "invite"));
      expect(ids.includes("meal"), name).toBe(actions.some((action) => action.id === "meals"));
      expect(ids.includes("reminder"), name).toBe(actions.some((action) => action.id === "nudges"));
    }
  });

  it("opens a locked module's page without a create intent", () => {
    const actions = aroundHouseActionsFor({ billing: billing({ nudges_enabled: false, meals_enabled: false }), features: features() } as never, home);
    const items = headerAddItemsFor(actions, home);
    for (const id of ["reminder", "routine", "todo", "meal"]) {
      const item = items.find((candidate) => candidate.id === id)!;
      expect(item.locked, id).toBe(true);
      expect(item.href, id).not.toContain("create=");
    }
    expect(items.find((item) => item.id === "event")!.href).toBe("/calendar?create=event");
  });

  it("only offers the Nudges forms the member may use", () => {
    const actions = aroundHouseActionsFor({ billing: billing(), features: features() } as never, home);
    const routinesOnly = headerAddItemsFor(actions, { capabilities: ["household.manage_routines"] }).map((item) => item.id);
    expect(routinesOnly).toContain("routine");
    expect(routinesOnly).not.toContain("reminder");
    expect(routinesOnly).not.toContain("todo");
  });
});

describe("desktop rail", () => {
  it("shows More and the member at its foot, and the due Nudges count", async () => {
    render(<DesktopNav user={{ id: "u1", display_name: "Megan Example" } as never} activeHome={home as never} />);
    const nav = screen.getByRole("navigation", { name: "Primary navigation" });
    expect(within(nav).getByRole("link", { name: "More" }).closest(".desktop-nav-foot")).not.toBeNull();
    expect(within(nav).getByRole("button", { name: /profile menu for Megan Example/ })).toHaveTextContent("Home Admin · Test Home");
    // One routine due today, one overdue reminder; the completed one is not counted.
    expect(await within(nav).findByText("due today or tomorrow", { exact: false })).toBeInTheDocument();
    expect(within(nav).getByRole("link", { name: /Nudges/ }).querySelector(".desktop-nav-count")!.firstChild!.textContent).toBe("2");
  });

  it("marks only Nudges current on the Nudges page, not More (whose page holds it)", async () => {
    path = "/settings/routines-reminders";
    render(<DesktopNav activeHome={home as never} />);
    const nav = screen.getByRole("navigation", { name: "Primary navigation" });
    await within(nav).findByRole("group", { name: "Around the house" });
    expect(within(nav).getAllByRole("link").filter((link) => link.getAttribute("aria-current") === "page").map((link) => link.getAttribute("href"))).toEqual([
      "/settings/routines-reminders",
    ]);
    path = "/settings/profile";
  });

  it("is the released rail below 1280px: no Around the house group, More in the list, no member card", async () => {
    wide = false;
    render(<DesktopNav activeHome={home as never} />);
    const nav = screen.getByRole("navigation", { name: "Primary navigation" });
    expect(within(nav).getAllByRole("link").map((link) => link.textContent)).toEqual(["Home", "Calendar", "Family", "More"]);
    expect(nav.querySelector(".desktop-nav-foot, .desktop-nav-group, .desktop-nav-member")).toBeNull();
    expect(api.routines).not.toHaveBeenCalled();
  });

  it.each([
    ["the request fails", {}, ALL_FEATURES, true, true],
    ["Nudges is not released", {}, ALL_FEATURES.filter((feature) => feature !== "nudges"), false, false],
    ["Nudges is not in the plan", { nudges_enabled: false }, ALL_FEATURES, false, true],
  ] as const)("shows no Nudges badge, and no error, when %s", async (_name, plan, released, requested, linkShown) => {
    (api.billingStatus as ReturnType<typeof vi.fn>).mockResolvedValue(billing(plan));
    (api.featureMatrix as ReturnType<typeof vi.fn>).mockResolvedValue(features([...released]));
    (api.routines as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("unavailable"));
    render(<DesktopNav activeHome={home as never} />);
    const group = await screen.findByRole("group", { name: "Around the house" });
    await waitFor(() => expect(api.routines).toHaveBeenCalledTimes(requested ? 1 : 0));
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(within(group).queryByRole("link", { name: /Nudges/ }) !== null).toBe(linkShown);
    expect(group.querySelector(".desktop-nav-count")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("counts open nudges due today or tomorrow, overdue included", () => {
    expect(
      dueNudgeCount(
        [
          { home_occurrence_date: "2026-12-16" },
          { home_occurrence_date: "2026-12-17" },
          { home_occurrence_date: "2026-12-18" },
          { home_occurrence_date: "2026-12-19" },
          { home_occurrence_date: "2026-12-17", home_completed_at: "done" },
          { home_occurrence_date: null },
        ],
        "2026-12-17",
      ),
    ).toBe(3);
  });
});
