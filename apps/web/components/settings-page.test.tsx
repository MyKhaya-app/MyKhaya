import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import type { BillingStatus } from "@mykhaya/shared-types";
import { SettingsPage } from "./settings-page";
import type { NativeIconState } from "./native-app-icon";

// Coverage for the grouped More menu (consolidating Home settings' old
// "Khaya Control Centre" entry and its standalone hub route — see
// components/khaya-control-shell.tsx and the deleted
// app/khaya-control-centre/page.tsx) into one flat set of section cards.

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  usePathname: () => "/settings",
}));

let authUser: { id: string; display_name: string; principal_type: string } | null = {
  id: "u1",
  display_name: "Megan",
  principal_type: "adult",
};
vi.mock("./auth-provider", () => ({ useAuth: () => ({ user: authUser, status: "ready" }) }));

let activeHomeValue: { id: string; name: string; relationship: string } | null = {
  id: "home-1",
  name: "Hales Home",
  relationship: "home_admin",
};
vi.mock("./use-active-home", () => ({
  useActiveHome: () => ({
    activeHome: activeHomeValue,
    activeHomeId: activeHomeValue?.id ?? null,
    homes: activeHomeValue ? [activeHomeValue] : [],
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
      featureMatrix: vi.fn(),
      billingStatus: vi.fn(),
    },
  };
});

// The native Home Screen icon (iOS only). Off by default: the web, Android
// and older iOS builds have no AppIcon plugin and make no bridge call.
let iconAvailable = false;
let deviceIcon: Promise<NativeIconState | null> = Promise.resolve({ supported: true, current: "classic" });
const readIcon = vi.fn(() => deviceIcon);
vi.mock("./native-app-icon", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./native-app-icon")>();
  return { ...actual, nativeAppIconAvailable: () => iconAvailable, readNativeAppIcon: () => readIcon() };
});

// The Christmas "First Snow" switch (Classic unless a test says otherwise).
let christmasTheme = false;
vi.mock("./themes/app-theme", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./themes/app-theme")>();
  const registry = await import("./themes/registry");
  return {
    ...actual,
    useThemePresentation: () => registry.presentationFor(christmasTheme ? "christmas" : "classic"),
  };
});

const { api } = await import("@mykhaya/api-client");

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((nextResolve) => {
    resolve = nextResolve;
  });
  return { promise, resolve };
}

// Family Home, every optional module released and entitled — the
// "everything normal" default so every pre-existing test (none of which
// care about module state specifically) sees Nudges/Lists/Meal
// Plans/Wishlists exactly as any other always-on row.
function mockModuleState(
  overrides: {
    wishlistsFeatureOn?: boolean;
    wishlistsEntitled?: boolean;
    nudgesFeatureOn?: boolean;
    nudgesEntitled?: boolean;
    listsFeatureOn?: boolean;
    listsEntitled?: boolean;
    mealsFeatureOn?: boolean;
    mealsEntitled?: boolean;
    drivewayFeatureOn?: boolean;
    drivewayEntitled?: boolean;
    appThemesFeatureOn?: boolean;
  } = {},
) {
  const {
    wishlistsFeatureOn = true,
    wishlistsEntitled = true,
    nudgesFeatureOn = true,
    nudgesEntitled = true,
    listsFeatureOn = true,
    listsEntitled = true,
    mealsFeatureOn = true,
    mealsEntitled = true,
    drivewayFeatureOn = true,
    drivewayEntitled = true,
    // Off by default: every pre-existing test sees the original More layout.
    appThemesFeatureOn = false,
  } = overrides;
  (api.featureMatrix as ReturnType<typeof vi.fn>).mockResolvedValue({
    features: [
      { feature: "wish_lists", enabled: wishlistsFeatureOn },
      { feature: "nudges", enabled: nudgesFeatureOn },
      { feature: "shopping", enabled: listsFeatureOn },
      { feature: "meals", enabled: mealsFeatureOn },
      { feature: "driveway", enabled: drivewayFeatureOn },
      { feature: "app_themes", enabled: appThemesFeatureOn },
    ],
  });
  (api.billingStatus as ReturnType<typeof vi.fn>).mockResolvedValue({
    wishlists_enabled: wishlistsEntitled,
    nudges_enabled: nudgesEntitled,
    lists_enabled: listsEntitled,
    meals_enabled: mealsEntitled,
    driveway_enabled: drivewayEntitled,
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  activeHomeValue = { id: "home-1", name: "Hales Home", relationship: "home_admin" };
  authUser = { id: "u1", display_name: "Megan", principal_type: "adult" };
  (api.billingStatus as ReturnType<typeof vi.fn>).mockReset();
  (api.featureMatrix as ReturnType<typeof vi.fn>).mockReset();
  mockModuleState();
  iconAvailable = false;
  deviceIcon = Promise.resolve({ supported: true, current: "classic" });
  global.fetch = vi.fn().mockRejectedValue(new Error("no build info in tests"));
});

// name -> [subtitle, href] for every row the approved mockup specifies —
// asserted verbatim so a future edit can't silently drift the copy.
const MOCKUP_ROWS: Record<string, [string, string]> = {
  Wishlists: [
    "Gift ideas for birthdays and Christmas, shared without spoiling the surprise",
    "/wish-lists",
  ],
  "Home settings": ["Name, details, region and ownership", "/settings/home"],
  "Members and roles": ["Relationships, invitations and access", "/settings/members"],
  "Child permissions": ["Guardians, age bands and privacy", "/khaya-control-centre/children"],
  "Calendar tags": ["Colour and organise your events", "/settings/calendar-tags"],
  "Home calendars": ["Manage shared calendars and permissions", "/calendar/calendars"],
  "Module management": [
    "Choose which MyKhaya features are available in this home",
    "/khaya-control-centre/feature-management",
  ],
  Security: ["Review account and session protection", "/settings/security"],
  "Help & Support": ["Knowledge base, support tickets and service status", "/help-support"],
  "About MyKhaya": ["Version information and useful links", "/about"],
};

describe("More — mockup-specified rows", () => {
  it.each(Object.entries(MOCKUP_ROWS))(
    "%s links to its canonical destination with the approved subtitle",
    async (name, [detail, href]) => {
      render(<SettingsPage />);
      const heading = await screen.findByRole("heading", { name });
      const row = heading.closest("a");
      expect(row).toHaveAttribute("href", href);
      expect(screen.getByText(detail)).toBeInTheDocument();
    },
  );

  it("groups every row into the approved sections, in order, mockup groups verbatim", async () => {
    const { container } = render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Home settings" });

    const groupLabels = Array.from(container.querySelectorAll(".more-group-label")).map(
      (el) => el.textContent,
    );
    expect(groupLabels).toEqual([
      "You",
      "Household tools",
      "Home & people",
      "Calendar",
      "Features",
      "Plan & billing",
      "Support",
    ]);
  });
});

describe("More — preserved existing destinations", () => {
  it("still reaches Profile, Notifications, notification settings, Nudges, Lists, Meal Plans and Plan & Billing", async () => {
    render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Home settings" });

    const expectations: [string, string][] = [
      ["Profile", "/settings/profile"],
      ["Security", "/settings/security"],
      ["Notifications", "/me/notifications"],
      ["Notification settings", "/settings/notifications"],
      ["Nudges", "/settings/routines-reminders"],
      ["Lists", "/lists"],
      ["Meal Plans", "/meal-plans"],
      ["Wishlists", "/wish-lists"],
      ["Plan & Billing", "/settings/billing"],
    ];
    for (const [name, href] of expectations) {
      const heading = screen.getByRole("heading", { name });
      expect(heading.closest("a")).toHaveAttribute("href", href);
    }
  });
});

describe("More — Security lives in You, not a separate block", () => {
  it("puts Security in the You group, between Profile and Notifications, with no separate Devices entry", async () => {
    const { container } = render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Home settings" });

    const youGroup = Array.from(container.querySelectorAll(".more-group")).find(
      (group) => group.querySelector(".more-group-label")?.textContent === "You",
    )!;
    const names = Array.from(youGroup.querySelectorAll(".more-row-text h2")).map(
      (el) => el.textContent,
    );
    expect(names).toEqual([
      "Profile",
      "Security",
      "Legal & Privacy",
      "Notifications",
      "Notification settings",
      "Calendar settings",
    ]);

    expect(screen.queryByRole("heading", { name: "Devices" })).not.toBeInTheDocument();
    expect(
      Array.from(container.querySelectorAll(".more-group-label")).some(
        (el) => el.textContent === "Account & security",
      ),
    ).toBe(false);
  });

  it("hides Security from a managed Child, same as before", async () => {
    authUser = { id: "child-1", display_name: "Riley", principal_type: "managed_child" };
    render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Help & Support" });
    expect(screen.queryByRole("heading", { name: "Security" })).not.toBeInTheDocument();
  });
});

describe("More — no Control Centre duplication", () => {
  it("does not show Khaya Control Centre as its own destination, even for a Home Admin", async () => {
    render(<SettingsPage />);

    await screen.findByRole("heading", { name: "Home settings" });
    expect(screen.queryByRole("heading", { name: "Khaya Control Centre" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /khaya control centre/i })).not.toBeInTheDocument();
  });

  it("does not render the inline version/debug footer", async () => {
    render(<SettingsPage />);

    await screen.findByRole("heading", { name: "Home settings" });
    expect(screen.queryByText(/MyKhaya \d+\.\d+\.\d+/)).not.toBeInTheDocument();
    expect(screen.queryByText(/SW: not active/)).not.toBeInTheDocument();
    expect(screen.queryByText(/\(development\)/)).not.toBeInTheDocument();
  });

  it("does not introduce any duplicate destinations", async () => {
    render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Home settings" });

    const headings = await screen.findAllByRole("heading", { level: 2 });
    const hrefs = headings.map((heading) => heading.closest("a")?.getAttribute("href"));
    const definedHrefs = hrefs.filter((href): href is string => Boolean(href));
    expect(new Set(definedHrefs).size).toBe(definedHrefs.length);
  });
});

describe("More — permission gating", () => {
  it("hides Child permissions and Module management from an adult who isn't the Home Admin", async () => {
    activeHomeValue = { id: "home-1", name: "Hales Home", relationship: "partner" };
    render(<SettingsPage />);

    await screen.findByRole("heading", { name: "Home settings" });
    expect(screen.queryByRole("heading", { name: "Child permissions" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Module management" })).not.toBeInTheDocument();
    // Still available — being a manager, not the Home Admin, is enough.
    expect(screen.getByRole("heading", { name: "Home settings" })).toBeInTheDocument();
  });

  it("hides every adult-only row for a managed Child", async () => {
    authUser = { id: "child-1", display_name: "Riley", principal_type: "managed_child" };
    render(<SettingsPage />);

    await screen.findByRole("heading", { name: "Help & Support" });
    for (const name of [
      "Home settings",
      "Members and roles",
      "Child permissions",
      "Module management",
      "Plan & Billing",
      "Security",
    ]) {
      expect(screen.queryByRole("heading", { name })).not.toBeInTheDocument();
    }
    // Not adult-gated — still available to a Child.
    expect(screen.getByRole("heading", { name: "Calendar tags" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Home calendars" })).toBeInTheDocument();
  });
});

describe("More — green hero header", () => {
  it("shows the More heading, subtitle and a decorative, assistive-technology-hidden flower", async () => {
    const { container } = render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Home settings" });

    const hero = container.querySelector(".more-hero");
    expect(hero).not.toBeNull();
    expect(within(hero as HTMLElement).getByRole("heading", { name: "More" })).toBeInTheDocument();
    expect(screen.getByText("Everything else for your home")).toBeInTheDocument();

    const flower = container.querySelector(".hero-flower");
    expect(flower).not.toBeNull();
    expect(flower).toHaveAttribute("aria-hidden", "true");
  });

  it("Classic has no snow; Christmas adds it as the hero's own background class", async () => {
    const classic = render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Home settings" });
    const classicHero = classic.container.querySelector(".more-hero");
    expect(classicHero?.className).toBe("more-hero");
    const classicChildren = [...(classicHero?.children ?? [])].map((child) => child.className);
    classic.unmount();

    christmasTheme = true;
    try {
      const { container } = render(<SettingsPage />);
      await screen.findByRole("heading", { name: "Home settings" });
      const hero = container.querySelector(".more-hero");
      expect(hero?.className).toBe("more-hero theme-first-snow");
      // No element added or moved: same children (the decoration slot keeps
      // its class), and the heading is untouched.
      expect([...(hero?.children ?? [])].map((child) => child.className)).toEqual(classicChildren);
      expect(within(hero as HTMLElement).getByRole("heading", { name: "More" })).toBeInTheDocument();
    } finally {
      christmasTheme = false;
    }
  });

  it("does not show the hero on a regular settings sub-page (children supplied)", async () => {
    const { container } = render(
      <SettingsPage title="Security">
        <p>content</p>
      </SettingsPage>,
    );
    expect(await screen.findByRole("heading", { name: "Security" })).toBeInTheDocument();
    expect(container.querySelector(".more-hero")).toBeNull();
  });

  it("renders the shared supporting description without changing the More hero", async () => {
    render(
      <SettingsPage title="Calendar tags" description="Colour and organise events across your Home calendars.">
        <p>content</p>
      </SettingsPage>,
    );

    expect(await screen.findByRole("heading", { name: "Calendar tags" })).toBeInTheDocument();
    expect(screen.getByText("Colour and organise events across your Home calendars.")).toBeInTheDocument();
  });

  // The static AppHeader (rendered by AppShell, above this component) already
  // shows the MyKhaya icon/home name/avatar — the hero must not repeat a
  // second logo/icon. See the "Simplify the green More header" fix.
  it("does not render a second MyKhaya logo/icon inside the hero", async () => {
    const { container } = render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Home settings" });

    const hero = container.querySelector(".more-hero") as HTMLElement;
    expect(hero.querySelector(".more-hero-icon")).toBeNull();
    expect(within(hero).queryByLabelText("MyKhaya")).not.toBeInTheDocument();
  });
});

// Product-consistency follow-up: Wishlists is a released optional Home
// module (see docs/architecture/commercial-entitlements.md) and must appear
// in More using the same featureMatrix/billingStatus-aware pattern the Home
// dashboard's quick actions already use for it (app/home/page.tsx) — never
// a hardcoded always-active link, and never fully hidden just because it's
// not entitled on the current plan.
describe("More — entitlement loading state", () => {
  const family = {
    ...({} as BillingStatus),
    nudges_enabled: true,
    meals_enabled: true,
    wishlists_enabled: true,
    lists_enabled: true,
  };
  const free = { ...family, nudges_enabled: false, meals_enabled: false, wishlists_enabled: false };
  const moduleRows = ["Nudges", "Lists", "Meal Plans", "Wishlists"];

  it("renders neutral placeholders, never premium rows, while entitlement is unresolved", async () => {
    const billing = deferred<BillingStatus>();
    mockModuleState();
    (api.billingStatus as ReturnType<typeof vi.fn>).mockReturnValue(billing.promise);
    const { container } = render(<SettingsPage />);

    // Feature matrix has resolved; billing has not. Module rows must stay
    // placeholders — available-looking rows here are the flash being removed.
    await screen.findByRole("heading", { name: "Help & Support" });
    await waitFor(() => expect(api.featureMatrix).toHaveBeenCalled());
    for (const name of moduleRows) expect(screen.queryByRole("heading", { name })).not.toBeInTheDocument();
    expect(container.querySelectorAll(".more-row-skeleton").length).toBeGreaterThan(0);
    expect(container.querySelectorAll(".more-row-lock")).toHaveLength(0);

    billing.resolve(family);
    await screen.findByRole("heading", { name: "Nudges" });
    expect(container.querySelectorAll(".more-row-skeleton")).toHaveLength(0);
    expect(container.querySelectorAll(".more-row-lock")).toHaveLength(0);
  });

  it("first shows module rows already locked when the plan resolves to Free", async () => {
    const billing = deferred<BillingStatus>();
    mockModuleState();
    (api.billingStatus as ReturnType<typeof vi.fn>).mockReturnValue(billing.promise);
    const { container } = render(<SettingsPage />);

    await screen.findByRole("heading", { name: "Help & Support" });
    expect(screen.queryByRole("heading", { name: "Nudges" })).not.toBeInTheDocument();
    billing.resolve(free);
    const nudges = await screen.findByRole("heading", { name: "Nudges" });
    // Locked from its very first render — no unlocked intermediate.
    expect(nudges.closest("a")?.className).toContain("more-row-locked");
    expect(container.querySelectorAll(".more-row-lock").length).toBeGreaterThan(0);
  });

  it("fails closed (hides module rows) when entitlement cannot be loaded", async () => {
    mockModuleState();
    (api.billingStatus as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("down"));
    render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Help & Support" });
    await waitFor(() => expect(document.querySelectorAll(".more-row-skeleton")).toHaveLength(0));
    for (const name of moduleRows) expect(screen.queryByRole("heading", { name })).not.toBeInTheDocument();
  });

  it("does not carry the previous Home's entitlement into the next Home", async () => {
    const familyBilling = deferred<BillingStatus>();
    const freeBilling = deferred<BillingStatus>();
    mockModuleState();
    (api.billingStatus as ReturnType<typeof vi.fn>)
      .mockReturnValueOnce(familyBilling.promise)
      .mockReturnValueOnce(freeBilling.promise);
    const { container, rerender } = render(<SettingsPage />);

    familyBilling.resolve(family);
    await screen.findByRole("heading", { name: "Nudges" });
    expect(container.querySelectorAll(".more-row-lock")).toHaveLength(0);

    activeHomeValue = { id: "home-2", name: "Other Home", relationship: "home_admin" };
    rerender(<SettingsPage />);
    // New Home unresolved: placeholders, not the old Home's Family rows.
    expect(screen.queryByRole("heading", { name: "Nudges" })).not.toBeInTheDocument();
    freeBilling.resolve(free);
    const nudges = await screen.findByRole("heading", { name: "Nudges" });
    expect(nudges.closest("a")?.className).toContain("more-row-locked");
  });

  it("shows no adult/admin rows until the signed-in user is known, then never for a Child", async () => {
    authUser = null;
    const { container } = render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Help & Support" });
    expect(screen.queryByRole("heading", { name: "Security" })).not.toBeInTheDocument();
    expect(container.querySelectorAll(".more-row-skeleton").length).toBeGreaterThan(0);
  });
});

describe("More — Wishlists module state", () => {
  it("appears in More as a normal, actionable row when the module is released and this Home's plan includes it", async () => {
    mockModuleState({ wishlistsFeatureOn: true, wishlistsEntitled: true });
    render(<SettingsPage />);
    const heading = await screen.findByRole("heading", { name: "Wishlists" });
    const row = heading.closest("a")!;
    expect(row).toHaveAttribute("href", "/wish-lists");
    expect(row.className).not.toContain("more-row-locked");
    expect(within(row).queryByText("Included with MyKhaya Family")).not.toBeInTheDocument();
    expect(
      screen.getByText("Gift ideas for birthdays and Christmas, shared without spoiling the surprise"),
    ).toBeInTheDocument();
  });

  it("shows Wishlists as locked/Family-only on Free, without presenting it as normally usable", async () => {
    mockModuleState({ wishlistsFeatureOn: true, wishlistsEntitled: false });
    render(<SettingsPage />);
    const heading = await screen.findByRole("heading", { name: "Wishlists" });
    const row = heading.closest("a")!;
    // Still visible and still a normal link to the canonical route — the
    // destination page's own FamilyUpsell gate handles the actual upgrade
    // experience, matching the Home dashboard quick action's convention.
    expect(row).toHaveAttribute("href", "/wish-lists");
    expect(row.className).toContain("more-row-locked");
    expect(within(row).getByText("Included with MyKhaya Family")).toBeInTheDocument();
    // The normal subtitle is replaced, not merely appended alongside a
    // "fully usable" presentation.
    expect(
      within(row).queryByText(
        "Gift ideas for birthdays and Christmas, shared without spoiling the surprise",
      ),
    ).not.toBeInTheDocument();
  });

  it("does not show Wishlists at all when the Home Admin has disabled the module for this Family Home", async () => {
    mockModuleState({ wishlistsFeatureOn: false, wishlistsEntitled: true });
    render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Home settings" });
    expect(screen.queryByRole("heading", { name: "Wishlists" })).not.toBeInTheDocument();
  });

  it("does not show Wishlists at all when the platform flag is off", async () => {
    mockModuleState({ wishlistsFeatureOn: false, wishlistsEntitled: false });
    render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Home settings" });
    expect(screen.queryByRole("heading", { name: "Wishlists" })).not.toBeInTheDocument();
  });

  it("leaves every other More row unaffected by the module-state fetch", async () => {
    mockModuleState({ wishlistsFeatureOn: false, wishlistsEntitled: false });
    render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Home settings" });
    for (const name of ["Profile", "Notifications", "Nudges", "Lists", "Meal Plans", "Plan & Billing"]) {
      expect(screen.getByRole("heading", { name })).toBeInTheDocument();
    }
  });

  it("still does not show Notifications, External sharing, Tasks or Plans as ordinary modules", async () => {
    render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Home settings" });
    // Notifications legitimately has its own settings row — this checks it
    // never grows a *second*, module-styled entry alongside it.
    expect(screen.getByRole("heading", { name: "Notifications" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Notification settings" })).toBeInTheDocument();
    for (const nonModule of ["External sharing", "External Sharing", "Tasks", "Plans"]) {
      expect(screen.queryByRole("heading", { name: nonModule })).not.toBeInTheDocument();
    }
  });
});

// Bringing Nudges, Lists and Meal Plans into the same module-state model
// already proven for Wishlists above — Lists differs in that it's entitled
// on both plans (Free's 2-list cap is enforced inside the Lists experience,
// not at the navigation level), so it must never show the locked treatment.
describe("More — Nudges module state", () => {
  it("shows Nudges as locked/Family-only on Free, without presenting it as normally usable", async () => {
    mockModuleState({ nudgesFeatureOn: true, nudgesEntitled: false });
    render(<SettingsPage />);
    const heading = await screen.findByRole("heading", { name: "Nudges" });
    const row = heading.closest("a")!;
    expect(row).toHaveAttribute("href", "/settings/routines-reminders");
    expect(row.className).toContain("more-row-locked");
    expect(within(row).getByText("Included with MyKhaya Family")).toBeInTheDocument();
  });

  it("appears as a normal, actionable row for a Family Home with the module enabled", async () => {
    mockModuleState({ nudgesFeatureOn: true, nudgesEntitled: true });
    render(<SettingsPage />);
    const heading = await screen.findByRole("heading", { name: "Nudges" });
    const row = heading.closest("a")!;
    expect(row.className).not.toContain("more-row-locked");
    expect(within(row).queryByText("Included with MyKhaya Family")).not.toBeInTheDocument();
    expect(screen.getByText("Routines, reminders and things to do")).toBeInTheDocument();
  });

  it("is hidden when the Home Admin has disabled the module for this Home", async () => {
    mockModuleState({ nudgesFeatureOn: false, nudgesEntitled: true });
    render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Home settings" });
    expect(screen.queryByRole("heading", { name: "Nudges" })).not.toBeInTheDocument();
  });

  it("is hidden when the platform flag is off", async () => {
    mockModuleState({ nudgesFeatureOn: false, nudgesEntitled: false });
    render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Home settings" });
    expect(screen.queryByRole("heading", { name: "Nudges" })).not.toBeInTheDocument();
  });
});

describe("More — Meal Plans module state", () => {
  it("shows Meal Plans as locked/Family-only on Free, without presenting it as normally usable", async () => {
    mockModuleState({ mealsFeatureOn: true, mealsEntitled: false });
    render(<SettingsPage />);
    const heading = await screen.findByRole("heading", { name: "Meal Plans" });
    const row = heading.closest("a")!;
    expect(row).toHaveAttribute("href", "/meal-plans");
    expect(row.className).toContain("more-row-locked");
    expect(within(row).getByText("Included with MyKhaya Family")).toBeInTheDocument();
  });

  it("appears as a normal, actionable row for a Family Home with the module enabled", async () => {
    mockModuleState({ mealsFeatureOn: true, mealsEntitled: true });
    render(<SettingsPage />);
    const heading = await screen.findByRole("heading", { name: "Meal Plans" });
    const row = heading.closest("a")!;
    expect(row.className).not.toContain("more-row-locked");
    expect(within(row).queryByText("Included with MyKhaya Family")).not.toBeInTheDocument();
    expect(screen.getByText("Plan meals together and save family favourites")).toBeInTheDocument();
  });

  it("is hidden when the Home Admin has disabled the module for this Home", async () => {
    mockModuleState({ mealsFeatureOn: false, mealsEntitled: true });
    render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Home settings" });
    expect(screen.queryByRole("heading", { name: "Meal Plans" })).not.toBeInTheDocument();
  });

  it("is hidden when the platform flag is off", async () => {
    mockModuleState({ mealsFeatureOn: false, mealsEntitled: false });
    render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Home settings" });
    expect(screen.queryByRole("heading", { name: "Meal Plans" })).not.toBeInTheDocument();
  });
});

describe("More — Lists module state", () => {
  it("appears as a normal, actionable row on Free — never locked, since Lists is included on both plans", async () => {
    // billing.lists_enabled is always true on Free too (Lists is not
    // Family-only); this asserts the row stays unlocked under that
    // real-world guarantee, not merely because the test forced it.
    mockModuleState({ listsFeatureOn: true, listsEntitled: true });
    render(<SettingsPage />);
    const heading = await screen.findByRole("heading", { name: "Lists" });
    const row = heading.closest("a")!;
    expect(row).toHaveAttribute("href", "/lists");
    expect(row.className).not.toContain("more-row-locked");
    expect(within(row).queryByText("Included with MyKhaya Family")).not.toBeInTheDocument();
    expect(screen.getByText("Shopping, chores and shared household lists")).toBeInTheDocument();
  });

  it("appears as a normal, actionable row on Family", async () => {
    mockModuleState({ listsFeatureOn: true, listsEntitled: true });
    render(<SettingsPage />);
    const heading = await screen.findByRole("heading", { name: "Lists" });
    const row = heading.closest("a")!;
    expect(row.className).not.toContain("more-row-locked");
  });

  it("is hidden when the Home Admin has disabled the module for this Home", async () => {
    mockModuleState({ listsFeatureOn: false });
    render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Home settings" });
    expect(screen.queryByRole("heading", { name: "Lists" })).not.toBeInTheDocument();
  });

  it("is hidden when the platform flag is off", async () => {
    mockModuleState({ listsFeatureOn: false, listsEntitled: false });
    render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Home settings" });
    expect(screen.queryByRole("heading", { name: "Lists" })).not.toBeInTheDocument();
  });

  // The Free plan's 2-list cap is a Lists-experience concern, not a
  // navigation one — More has no notion of list count at all, so there is
  // nothing here to assert beyond "the row never keys off it," which the
  // two tests above already establish by never varying with list count.
});

// Driveway (Phase 3) — the first module gated on the Ultimate tier rather
// than Family, exercising the data-driven requiredPlan wording added in
// Phase 1.5 (see MoreItem.requiredPlan) rather than a second hardcoded
// "locked" string.
describe("More — Driveway module state", () => {
  it("appears under Household Tools as a normal, actionable row when released and entitled on Ultimate", async () => {
    mockModuleState({ drivewayFeatureOn: true, drivewayEntitled: true });
    render(<SettingsPage />);
    const heading = await screen.findByRole("heading", { name: "Driveway" });
    const row = heading.closest("a")!;
    expect(row).toHaveAttribute("href", "/driveway");
    expect(row.className).not.toContain("more-row-locked");
    expect(within(row).queryByText("Included with MyKhaya Ultimate")).not.toBeInTheDocument();
    expect(
      screen.getByText("Vehicles, renewals, inspections, service history and documents"),
    ).toBeInTheDocument();
    // No "Ultimate" badge/tag anywhere on the row itself — only the
    // data-driven locked wording (asserted below) ever mentions the plan.
    expect(within(row).queryByText("Ultimate")).not.toBeInTheDocument();
  });

  it("shows Driveway as locked/Ultimate-only for a non-entitled Home, using the shared locked-tile treatment", async () => {
    mockModuleState({ drivewayFeatureOn: true, drivewayEntitled: false });
    render(<SettingsPage />);
    const heading = await screen.findByRole("heading", { name: "Driveway" });
    const row = heading.closest("a")!;
    expect(row).toHaveAttribute("href", "/driveway");
    expect(row.className).toContain("more-row-locked");
    expect(within(row).getByText("Included with MyKhaya Ultimate")).toBeInTheDocument();
    expect(
      within(row).queryByText("Vehicles, renewals, inspections, service history and documents"),
    ).not.toBeInTheDocument();
  });

  it("is hidden when the platform feature flag is off", async () => {
    mockModuleState({ drivewayFeatureOn: false, drivewayEntitled: true });
    render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Home settings" });
    expect(screen.queryByRole("heading", { name: "Driveway" })).not.toBeInTheDocument();
  });
});

describe("More — App Themes (Seasonal Themes Phase 3)", () => {
  function youRows(container: HTMLElement) {
    const youGroup = Array.from(container.querySelectorAll(".more-group")).find(
      (group) => group.querySelector(".more-group-label")?.textContent === "You",
    )!;
    return Array.from(youGroup.querySelectorAll(".more-row-text h2")).map((el) => el.textContent);
  }

  it("adds exactly one row, immediately after Profile and before Security, when App Themes is on", async () => {
    mockModuleState({ appThemesFeatureOn: true });
    const { container } = render(<SettingsPage />);
    await screen.findByRole("heading", { name: "App Themes" });
    expect(youRows(container)).toEqual([
      "Profile",
      "App Themes",
      "Security",
      "Legal & Privacy",
      "Notifications",
      "Notification settings",
      "Calendar settings",
    ]);
    const row = screen.getByRole("heading", { name: "App Themes" }).closest("a")!;
    expect(row).toHaveAttribute("href", "/settings/themes");
    expect(row).toHaveClass("more-row");
    expect(within(row).getByText("Personalise the look and feel of MyKhaya")).toBeInTheDocument();
    expect(row.querySelector(".more-icon-tile svg")).not.toBeNull();
    expect(row.querySelector(".more-row-lock")).toBeNull();
  });

  it("keeps the original More layout when App Themes is off", async () => {
    mockModuleState({ appThemesFeatureOn: false });
    const { container } = render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Home settings" });
    expect(screen.queryByRole("heading", { name: "App Themes" })).not.toBeInTheDocument();
    expect(youRows(container)).toEqual([
      "Profile",
      "Security",
      "Legal & Privacy",
      "Notifications",
      "Notification settings",
      "Calendar settings",
    ]);
  });

  it("does not change any other group or row", async () => {
    mockModuleState({ appThemesFeatureOn: false });
    const off = render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Home settings" });
    const before = Array.from(off.container.querySelectorAll(".more-row-text h2")).map((el) => el.textContent);
    off.unmount();
    mockModuleState({ appThemesFeatureOn: true });
    const on = render(<SettingsPage />);
    await screen.findByRole("heading", { name: "App Themes" });
    const after = Array.from(on.container.querySelectorAll(".more-row-text h2")).map((el) => el.textContent);
    expect(after.filter((name) => name !== "App Themes")).toEqual(before);
  });

  it("is never locked: Free can open App Themes to preview", async () => {
    mockModuleState({ appThemesFeatureOn: true, listsEntitled: false, mealsEntitled: false });
    render(<SettingsPage />);
    const row = (await screen.findByRole("heading", { name: "App Themes" })).closest("a")!;
    expect(row).not.toHaveClass("more-row-locked");
  });

  it("is offered to a managed Child as well (cosmetic; eligibility is decided on the page)", async () => {
    authUser = { id: "child-1", display_name: "Riley", principal_type: "managed_child" };
    mockModuleState({ appThemesFeatureOn: true });
    render(<SettingsPage />);
    expect(await screen.findByRole("heading", { name: "App Themes" })).toBeInTheDocument();
  });

  it("is hidden, not a dead link, when Home access cannot be loaded", async () => {
    (api.featureMatrix as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("down"));
    const { container } = render(<SettingsPage />);
    await waitFor(() => expect(container.querySelector(".more-row-skeleton")).toBeNull());
    expect(screen.queryByRole("heading", { name: "App Themes" })).not.toBeInTheDocument();
  });
});

describe("More — App Themes Classic icon restoration (Seasonal Themes Phase 6, Option A)", () => {
  const ORIGINAL_YOU = ["Profile", "Security", "Legal & Privacy", "Notifications", "Notification settings", "Calendar settings"];
  function youRows(container: HTMLElement) {
    const youGroup = Array.from(container.querySelectorAll(".more-group")).find(
      (group) => group.querySelector(".more-group-label")?.textContent === "You",
    )!;
    return Array.from(youGroup.querySelectorAll(".more-row-text h2")).map((el) => el.textContent);
  }
  function settled(container: HTMLElement) {
    return waitFor(() => expect(container.querySelector(".more-row-skeleton")).toBeNull());
  }

  it("keeps the existing App Themes row, in place and unchanged, while App Themes is off and this iPhone shows Christmas", async () => {
    iconAvailable = true;
    deviceIcon = Promise.resolve({ supported: true, current: "christmas" });
    const { container } = render(<SettingsPage />);
    const row = (await screen.findByRole("heading", { name: "App Themes" })).closest("a")!;
    expect(youRows(container)).toEqual(["Profile", "App Themes", ...ORIGINAL_YOU.slice(1)]);
    expect(row).toHaveAttribute("href", "/settings/themes");
    expect(row).toHaveClass("more-row");
    expect(row).not.toHaveClass("more-row-locked");
    expect(within(row).getByText("Personalise the look and feel of MyKhaya")).toBeInTheDocument();
    expect(readIcon).toHaveBeenCalledTimes(1);
  });

  it("also keeps it when Home access cannot be loaded, so a temporary failure doesn't block restoration", async () => {
    iconAvailable = true;
    deviceIcon = Promise.resolve({ supported: true, current: "christmas" });
    (api.featureMatrix as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("down"));
    render(<SettingsPage />);
    expect(await screen.findByRole("heading", { name: "App Themes" })).toBeInTheDocument();
  });

  it.each([
    ["the device shows the Classic icon", { supported: true, current: "classic" as const }],
    ["the device icon is not one this build recognises", { supported: true, current: "unknown" as const }],
    ["the device can't use alternate icons", { supported: false, current: "classic" as const }],
    ["the native read fails", null],
  ])("keeps the original More layout when App Themes is off and %s", async (_label, state) => {
    iconAvailable = true;
    deviceIcon = Promise.resolve(state);
    const { container } = render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Home settings" });
    await settled(container);
    expect(youRows(container)).toEqual(ORIGINAL_YOU);
  });

  it("makes no bridge call on the web, Android or an older iOS build, and keeps the original layout", async () => {
    const { container } = render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Home settings" });
    await settled(container);
    expect(readIcon).not.toHaveBeenCalled();
    expect(youRows(container)).toEqual(ORIGINAL_YOU);
  });

  it("holds the row as a placeholder (never a flash of the row) until iOS answers", async () => {
    iconAvailable = true;
    let answer!: (state: NativeIconState | null) => void;
    deviceIcon = new Promise((resolve) => (answer = resolve));
    const { container } = render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Home settings" });
    expect(container.querySelector(".more-group .more-row-skeleton")).not.toBeNull();
    expect(screen.queryByRole("heading", { name: "App Themes" })).not.toBeInTheDocument();
    answer({ supported: true, current: "classic" });
    await settled(container);
    expect(youRows(container)).toEqual(ORIGINAL_YOU);
  });

  it("reads the device once when More opens, not on re-render", async () => {
    iconAvailable = true;
    deviceIcon = Promise.resolve({ supported: true, current: "christmas" });
    const view = render(<SettingsPage />);
    await screen.findByRole("heading", { name: "App Themes" });
    view.rerender(<SettingsPage />);
    view.rerender(<SettingsPage />);
    expect(readIcon).toHaveBeenCalledTimes(1);
  });

  it("shows the one ordinary row when App Themes is on, and makes no bridge call on module pages", async () => {
    iconAvailable = true;
    mockModuleState({ appThemesFeatureOn: true });
    const more = render(<SettingsPage />);
    await screen.findByRole("heading", { name: "App Themes" });
    expect(screen.getAllByRole("heading", { name: "App Themes" })).toHaveLength(1);
    more.unmount();
    readIcon.mockClear();
    render(
      <SettingsPage title="Profile">
        <p>page</p>
      </SettingsPage>,
    );
    await screen.findByText("page");
    expect(readIcon).not.toHaveBeenCalled();
  });

  it("drops the row the next time More opens after Classic was restored", async () => {
    iconAvailable = true;
    deviceIcon = Promise.resolve({ supported: true, current: "christmas" });
    const first = render(<SettingsPage />);
    await screen.findByRole("heading", { name: "App Themes" });
    first.unmount();
    deviceIcon = Promise.resolve({ supported: true, current: "classic" });
    const { container } = render(<SettingsPage />);
    await screen.findByRole("heading", { name: "Home settings" });
    await settled(container);
    expect(youRows(container)).toEqual(ORIGINAL_YOU);
    expect(readIcon).toHaveBeenCalledTimes(2);
  });

  it("still hides the row from a managed Child only by the existing rules (it is gate: all)", async () => {
    authUser = { id: "child-1", display_name: "Riley", principal_type: "managed_child" };
    iconAvailable = true;
    deviceIcon = Promise.resolve({ supported: true, current: "christmas" });
    render(<SettingsPage />);
    expect(await screen.findByRole("heading", { name: "App Themes" })).toBeInTheDocument();
  });
});
