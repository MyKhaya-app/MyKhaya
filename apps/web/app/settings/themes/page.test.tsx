// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, within } from "@testing-library/react";
import type { AppearanceThemeOption } from "@mykhaya/shared-types";
import type { AppThemeContextValue } from "@/components/themes/app-theme";
import AppThemesPage from "./page";
import { CHRISTMAS_LOGO_SRC } from "@/components/themes/christmas";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  usePathname: () => "/settings/themes",
}));

let principalType: "adult" | "managed_child" = "adult";
vi.mock("@/components/auth-provider", () => ({
  useAuth: () => ({ user: { id: "u1", display_name: "Megan", principal_type: principalType }, status: "ready" }),
}));

vi.mock("@/components/use-active-home", () => ({
  useActiveHome: () => ({
    activeHome: { id: "home-1", name: "Hales Home", relationship: "home_admin" },
    activeHomeId: "home-1",
    homes: [],
    setActiveHomeId: vi.fn(),
    loading: false,
  }),
}));

type Access = { state: "loading" } | { state: "error" } | { state: "ready"; value: unknown };
let access: Access;
vi.mock("@/components/home-access", () => ({
  featureEnabled: (features: { features: { feature: string; enabled: boolean }[] } | undefined, key: string) =>
    Boolean(features?.features.some((item) => item.feature === key && item.enabled)),
  useHomeAccess: () => ({ access, refresh: async () => undefined }),
}));

// The iOS Home Screen icon bridge: unavailable (web) unless a test says otherwise.
let nativeIcon: { supported: boolean; current: "classic" | "christmas" } | null = null;
const applyNativeAppIcon = vi.fn<(icon: string) => Promise<unknown>>();
vi.mock("@/components/native-app-icon", () => ({
  nativeAppIconAvailable: () => nativeIcon !== null,
  readNativeAppIcon: async () => nativeIcon,
  applyNativeAppIcon: (icon: string) => applyNativeAppIcon(icon),
}));

let theme: AppThemeContextValue;
vi.mock("@/components/themes/app-theme", async () => {
  const registry = await import("@/components/themes/registry");
  return {
    useAppTheme: () => theme,
    useThemePresentation: () => registry.CLASSIC_PRESENTATION,
  };
});

// By default these tests model a build that can only draw Classic (an
// earlier build, or a theme the server adds later), so the honest
// "not in this version" wording stays covered. Tests for this build's
// Christmas artwork add "christmas" (the real registry has it).
const supported = new Set<string>(["classic"]);
vi.mock("@/components/themes/registry", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/components/themes/registry")>();
  return { ...actual, isClientSupported: (key: unknown) => typeof key === "string" && supported.has(key) };
});

const CLASSIC: AppearanceThemeOption = {
  key: "classic",
  name: "Classic MyKhaya",
  seasonal: false,
  available: true,
  available_until: null,
  locked: false,
};
function christmas(overrides: Partial<AppearanceThemeOption> = {}): AppearanceThemeOption {
  return {
    key: "christmas",
    name: "Christmas",
    seasonal: true,
    available: true,
    available_until: "2027-01-01T00:00:00Z",
    locked: false,
    ...overrides,
  };
}

const update = vi.fn();
const refresh = vi.fn();

function setTheme(overrides: Partial<AppThemeContextValue> = {}) {
  theme = {
    status: "ready",
    homeId: "home-1",
    seasonalThemesEnabled: false,
    seasonalThemesSource: "user",
    selectedTheme: null,
    entitled: true,
    themes: [CLASSIC, christmas()],
    serverEffectiveTheme: "classic",
    clientSupported: true,
    effectiveTheme: "classic",
    timezone: "Europe/London",
    activation: null,
    welcome: null,
    nativeIcon: "not_managed",
    refresh,
    update,
    updating: false,
    ...overrides,
  };
}

let canManageBilling = true;
function featuresOn(on = true) {
  access = {
    state: "ready",
    value: {
      billing: { can_manage_billing: canManageBilling },
      features: { features: [{ feature: "app_themes", enabled: on }] },
    },
  };
}

/** A theme's card (Standard) or row (Seasonal), found by its h3 name. */
function option(name: string) {
  return screen.getByRole("heading", { name, level: 3 }).closest<HTMLElement>("li, .app-themes-standard-card")!;
}

function group(name: "Standard themes" | "Seasonal themes") {
  return screen.getByRole("region", { name });
}

function showingNow() {
  return screen.getByRole("region", { name: "Showing now" });
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-12-10T09:00:00Z"));
  principalType = "adult";
  canManageBilling = true;
  nativeIcon = null;
  applyNativeAppIcon.mockReset();
  supported.clear();
  supported.add("classic");
  update.mockReset().mockResolvedValue({ ok: true });
  refresh.mockReset();
  featuresOn(true);
  setTheme();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("App Themes — availability of the page itself", () => {
  it("shows the standard settings heading and back link", () => {
    render(<AppThemesPage />);
    expect(screen.getByRole("heading", { level: 1, name: "App Themes" })).toBeInTheDocument();
    expect(screen.getByText("Personalise the look and feel of MyKhaya.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Back to More/ })).toHaveAttribute("href", "/settings");
  });

  it("handles direct access while App Themes is off: calm, no controls, no upgrade prompt", () => {
    featuresOn(false);
    render(<AppThemesPage />);
    expect(screen.getByText("App Themes isn't available yet. Please check back soon.")).toBeInTheDocument();
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.queryByText(/View plans/)).not.toBeInTheDocument();
  });

  it("treats the server reporting App Themes off the same way", () => {
    setTheme({ status: "unavailable" });
    render(<AppThemesPage />);
    expect(screen.getByText("App Themes isn't available yet. Please check back soon.")).toBeInTheDocument();
  });

  it("distinguishes a temporary failure from the feature being off, and offers a retry", () => {
    setTheme({ status: "error" });
    render(<AppThemesPage />);
    expect(screen.getByText(/couldn't load your themes right now/)).toBeInTheDocument();
    screen.getByRole("button", { name: "Try again" }).click();
    expect(refresh).toHaveBeenCalled();
  });

  it("shows a loading state while eligibility is unresolved", () => {
    setTheme({ status: "loading" });
    render(<AppThemesPage />);
    expect(screen.getByRole("status")).toHaveTextContent("Loading your themes");
  });

  it("shows the same loading state while Home access is unresolved", () => {
    access = { state: "loading" };
    render(<AppThemesPage />);
    expect(screen.getByRole("status")).toHaveTextContent("Loading your themes");
  });

  it("shows a calm message if Home access itself cannot be loaded", () => {
    access = { state: "error" };
    render(<AppThemesPage />);
    expect(screen.getByText(/couldn't load App Themes right now/)).toBeInTheDocument();
  });
});

describe("App Themes — Classic", () => {
  it("is shown as the standard theme, selected, with the existing logo and no catalogue description", () => {
    render(<AppThemesPage />);
    expect(within(showingNow()).getByText("Classic MyKhaya")).toBeInTheDocument();
    expect(within(showingNow()).getByText("Your standard theme.")).toBeInTheDocument();
    const classic = option("Classic MyKhaya");
    expect(within(classic).queryByText(/The standard MyKhaya look/)).not.toBeInTheDocument();
    expect(within(classic).getByRole("img", { name: "Classic MyKhaya logo" })).toHaveAttribute(
      "src",
      "/images/mykhaya-logo.png",
    );
    expect(within(classic).getAllByText("In use")).toHaveLength(1);
    expect(classic).toHaveClass("is-selected");
    const button = within(classic).getByRole("button", { name: "Classic MyKhaya" });
    expect(button).toHaveAttribute("aria-pressed", "true");
    // Pressing the theme already drawn changes nothing.
    button.click();
    expect(update).not.toHaveBeenCalled();
  });

  it("is selectable on every plan, and restores Classic", async () => {
    setTheme({ entitled: false, seasonalThemesEnabled: true, selectedTheme: "christmas", serverEffectiveTheme: "christmas" });
    render(<AppThemesPage />);
    const button = within(option("Classic MyKhaya")).getByRole("button", { name: "Classic MyKhaya" });
    expect(button).toHaveAttribute("aria-pressed", "false");
    expect(button).toBeEnabled();
    await act(async () => button.click());
    expect(update).toHaveBeenCalledWith({ selectedTheme: null });
  });
});

describe("App Themes — Christmas and lock states", () => {
  it("Free: locked, previewable, explains Family and Ultimate, links to the existing plans page", () => {
    setTheme({ entitled: false, themes: [CLASSIC, christmas({ locked: true })] });
    render(<AppThemesPage />);
    const card = option("Christmas");
    expect(within(card).getByText("Preview coming soon")).toBeInTheDocument();
    // A preview only: lock + "Preview", no Choose button; the group's locked
    // block carries the explanation and the plan link.
    expect(within(card).queryByRole("button")).not.toBeInTheDocument();
    expect(within(card).getByText("Preview")).toBeInTheDocument();
    expect(within(card).getByText("Preview").closest(".app-themes-badge")).toHaveTextContent(
      "Preview only. Included with Family and Ultimate.",
    );
    expect(within(card).queryByText("Included with Family and Ultimate.")).not.toBeInTheDocument();
    expect(within(group("Seasonal themes")).getAllByText("Included with Family and Ultimate.")).toHaveLength(1);
    // One plan link for the whole locked group, never repeated per row.
    expect(screen.getAllByRole("link", { name: "View plans" })).toHaveLength(1);
    expect(within(group("Seasonal themes")).getByRole("link", { name: "View plans" })).toHaveAttribute(
      "href",
      "/settings/billing",
    );
    expect(within(card).queryByRole("link", { name: "View plans" })).not.toBeInTheDocument();
    expect(screen.getByText(/aren't included with this Home's plan/)).toBeInTheDocument();
    const toggle = screen.getByRole("switch", { name: "Use seasonal themes" });
    expect(toggle).toBeDisabled();
    // Still announced as disabled, with the locked explanation linked.
    expect(toggle).toHaveAccessibleDescription(/Limited-time looks.*Included with Family and Ultimate\./);
    expect(toggle.getAttribute("aria-describedby")?.split(" ")).toEqual([
      "app-themes-seasonal-subtext",
      "app-themes-locked",
    ]);
    // Locked rows stay previewable inside the Seasonal group, never behind "turn on".
    expect(group("Seasonal themes")).toContainElement(card);
    expect(screen.queryByText("Turn on to choose seasonal themes")).not.toBeInTheDocument();
    expect(within(group("Seasonal themes")).getByText(/Personal to you/)).toHaveTextContent(
      "Personal to you: it doesn't change MyKhaya for others in your Home. Included with Family and Ultimate.",
    );
    // Classic stays choosable on every plan.
    expect(within(option("Classic MyKhaya")).getByRole("button", { name: "Classic MyKhaya" })).toBeEnabled();
  });

  it("managed child without sponsorship: locked, and never sent into a purchase flow", () => {
    principalType = "managed_child";
    canManageBilling = false;
    featuresOn(true);
    setTheme({ entitled: false, themes: [CLASSIC, christmas({ locked: true })] });
    render(<AppThemesPage />);
    expect(screen.queryByRole("link", { name: "View plans" })).not.toBeInTheDocument();
    expect(screen.getAllByText(/Ask a parent or Home Admin/).length).toBeGreaterThan(0);
    expect(screen.getByText(/aren't available to you in this Home/)).toBeInTheDocument();
  });

  it.each(["Family", "Ultimate", "Founding Beta Ultimate", "complimentary or trial"])(
    "%s (entitled): no lock and no upgrade prompt",
    () => {
      setTheme({ entitled: true });
      render(<AppThemesPage />);
      expect(screen.queryByText("Included with Family and Ultimate.")).not.toBeInTheDocument();
      expect(screen.queryByRole("link", { name: "View plans" })).not.toBeInTheDocument();
      expect(screen.getByRole("switch")).toBeEnabled();
    },
  );

  it("shows the availability end date in the person's timezone (last inclusive day)", () => {
    setTheme({ seasonalThemesEnabled: true });
    render(<AppThemesPage />);
    expect(within(option("Christmas")).getByText("Available until 31 December.")).toBeInTheDocument();
  });

  it("with the switch off, shows one muted line instead of the rows, and never auto-selects", () => {
    setTheme({ entitled: true, seasonalThemesEnabled: false });
    render(<AppThemesPage />);
    const seasonal = group("Seasonal themes");
    expect(within(seasonal).getByText("Turn on to choose seasonal themes")).toBeInTheDocument();
    expect(within(seasonal).queryByRole("heading", { name: "Christmas", level: 3 })).not.toBeInTheDocument();
    expect(within(seasonal).queryByRole("button", { name: "Choose Christmas" })).not.toBeInTheDocument();
    expect(update).not.toHaveBeenCalled();
  });

  it("is honest that this version cannot show Christmas yet (no false activation)", () => {
    setTheme({ entitled: true, seasonalThemesEnabled: true });
    render(<AppThemesPage />);
    const card = option("Christmas");
    expect(within(card).getByText("Coming soon to this version of MyKhaya.")).toBeInTheDocument();
    expect(within(card).getByRole("button", { name: "Choose Christmas" })).toBeDisabled();
  });

  it("shows a saved choice that is not currently shown, without claiming it is active", () => {
    setTheme({
      entitled: true,
      seasonalThemesEnabled: true,
      selectedTheme: "christmas",
      serverEffectiveTheme: "christmas",
      effectiveTheme: "classic",
      clientSupported: false,
    });
    render(<AppThemesPage />);
    expect(within(option("Christmas")).getByText("Chosen. Coming soon to this version of MyKhaya.")).toBeInTheDocument();
    expect(screen.getByText(/Your choice is saved/)).toBeInTheDocument();
    expect(within(showingNow()).getByText("Classic MyKhaya")).toBeInTheDocument();
    expect(within(showingNow()).getByText("Your standard theme.")).toBeInTheDocument();
    // Nothing seasonal is drawn, so there is nothing to switch away from;
    // choosing Classic is how the saved choice is cleared.
    expect(screen.queryByRole("button", { name: "Show my standard theme instead" })).not.toBeInTheDocument();
    expect(within(option("Classic MyKhaya")).getByRole("button", { name: "Classic MyKhaya" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
  });

  it("scheduled for later: not in season, with the server's next date", () => {
    setTheme({
      entitled: true,
      seasonalThemesEnabled: true,
      themes: [
        CLASSIC,
        christmas({ available: false, available_until: null, availability_reason: "scheduled", available_from: "2027-12-01" }),
      ],
    });
    render(<AppThemesPage />);
    const card = option("Christmas");
    expect(within(card).getByText("Not in season right now.")).toBeInTheDocument();
    expect(within(card).getByText("Available from 1 December.")).toBeInTheDocument();
  });

  it("follows the server's reason, never the device's month", () => {
    // A device in December (and one in June) both show what the server says.
    for (const deviceTime of ["2026-12-10T09:00:00Z", "2027-06-10T09:00:00Z"]) {
      vi.setSystemTime(new Date(deviceTime));
      setTheme({
        entitled: true,
        seasonalThemesEnabled: true,
        themes: [CLASSIC, christmas({ available: false, available_until: null, availability_reason: "theme_disabled" })],
      });
      const { unmount } = render(<AppThemesPage />);
      expect(within(option("Christmas")).getByText("Not available at the moment.")).toBeInTheDocument();
      expect(within(option("Christmas")).queryByText(/Available from/)).not.toBeInTheDocument();
      unmount();
    }
  });

  it.each(["outside_window", undefined, "something_new"])(
    "reason %s (including a missing or unknown one) reads as not available at the moment",
    (reason) => {
      setTheme({
        entitled: true,
        seasonalThemesEnabled: true,
        themes: [CLASSIC, christmas({ available: false, available_until: null, availability_reason: reason })],
      });
      render(<AppThemesPage />);
      expect(within(option("Christmas")).getByText("Not available at the moment.")).toBeInTheDocument();
    },
  );

  it("a subscription restriction is shown as included with Family and Ultimate", () => {
    setTheme({
      entitled: true,
      seasonalThemesEnabled: true,
      themes: [CLASSIC, christmas({ availability_reason: "subscription_restricted" })],
    });
    render(<AppThemesPage />);
    expect(within(option("Christmas")).getAllByText("Included with Family and Ultimate.").length).toBeGreaterThan(0);
    // Only this row is restricted (no group-level lock), so the row carries the plan link.
    expect(within(option("Christmas")).getByRole("link", { name: "View plans" })).toHaveAttribute(
      "href",
      "/settings/billing",
    );
    expect(screen.getAllByRole("link", { name: "View plans" })).toHaveLength(1);
  });

  it("never lists themes this build does not know about", () => {
    setTheme({
      themes: [CLASSIC, christmas(), { ...christmas(), key: "spring" as never, name: "Spring" }],
    });
    render(<AppThemesPage />);
    expect(screen.queryByRole("heading", { name: "Spring" })).not.toBeInTheDocument();
  });

  it("never shows internal keys, codes or HTTP details", () => {
    setTheme({ entitled: false, themes: [CLASSIC, christmas({ locked: true })] });
    const { container } = render(<AppThemesPage />);
    expect(container.textContent).not.toMatch(/christmas\b|seasonal_themes|plan_feature_unavailable|\b40[34]\b/);
  });
});

describe("App Themes — choosing (a build that can draw Christmas, as this one can)", () => {
  beforeEach(() => {
    supported.add("christmas");
    setTheme({ entitled: true, seasonalThemesEnabled: true });
  });

  it("offers Choose and saves the personal choice for the active Home", async () => {
    render(<AppThemesPage />);
    const button = within(option("Christmas")).getByRole("button", { name: "Choose Christmas" });
    expect(button).toBeEnabled();
    await act(async () => button.click());
    expect(update).toHaveBeenCalledWith({ selectedTheme: "christmas" });
    expect(screen.getAllByRole("status").some((node) => node.textContent === "Christmas chosen.")).toBe(true);
  });

  it("shows Christmas as in use only when it is really what is drawn", () => {
    setTheme({
      entitled: true,
      seasonalThemesEnabled: true,
      selectedTheme: "christmas",
      serverEffectiveTheme: "christmas",
      effectiveTheme: "christmas",
    });
    render(<AppThemesPage />);
    expect(within(option("Christmas")).getAllByText("In use").length).toBeGreaterThan(0);
    expect(within(option("Christmas")).queryByRole("button", { name: "Choose Christmas" })).not.toBeInTheDocument();
    expect(within(showingNow()).getByText("Christmas")).toBeInTheDocument();
  });

  it.each([
    ["locked", "Seasonal themes are included with Family and Ultimate."],
    ["refused", "That theme can't be chosen right now."],
    ["network", "We couldn't save your change. Please try again."],
  ])("explains a failed save (%s) in plain words and keeps the existing choice", async (reason, message) => {
    update.mockResolvedValue({ ok: false, reason });
    render(<AppThemesPage />);
    await act(async () => within(option("Christmas")).getByRole("button", { name: "Choose Christmas" }).click());
    expect(screen.getByRole("alert")).toHaveTextContent(message);
    expect(within(showingNow()).getByText("Classic MyKhaya")).toBeInTheDocument();
  });

  it("prevents duplicate submissions while saving", () => {
    setTheme({ entitled: true, seasonalThemesEnabled: true, updating: true });
    render(<AppThemesPage />);
    expect(within(option("Christmas")).getByRole("button", { name: "Choose Christmas" })).toBeDisabled();
    expect(screen.getByRole("switch")).toBeDisabled();
  });
  it("previews the approved Christmas logo in the existing tile, in place of the placeholder", () => {
    render(<AppThemesPage />);
    const card = option("Christmas");
    const logo = within(card).getByAltText("Christmas MyKhaya logo");
    expect(logo).toHaveAttribute("src", CHRISTMAS_LOGO_SRC);
    expect(logo.parentElement).toHaveClass("app-themes-preview");
    expect(logo.parentElement).not.toHaveClass("app-themes-preview-placeholder");
    expect(within(card).queryByText("Preview coming soon")).not.toBeInTheDocument();
    // Classic keeps its exact original preview.
    expect(within(option("Classic MyKhaya")).getByAltText("Classic MyKhaya logo")).toHaveAttribute(
      "src",
      "/images/mykhaya-logo.png",
    );
  });

  it("Free can preview Christmas but cannot choose it", () => {
    setTheme({ entitled: false, themes: [CLASSIC, christmas({ locked: true })] });
    render(<AppThemesPage />);
    const card = option("Christmas");
    expect(within(card).getByAltText("Christmas MyKhaya logo")).toBeInTheDocument();
    expect(within(card).queryByRole("button", { name: "Choose Christmas" })).not.toBeInTheDocument();
    expect(within(card).getByText("Preview")).toBeInTheDocument();
  });

  it.each([
    ["out of season", { available: false, available_until: null, availability_reason: "scheduled", available_from: "2027-12-01" }],
    ["switched off in PCC", { available: false, available_until: null, availability_reason: "theme_disabled" }],
  ] as const)("cannot be chosen when %s, even though this build can draw it", (_label, overrides) => {
    setTheme({ entitled: true, seasonalThemesEnabled: true, themes: [CLASSIC, christmas(overrides)] });
    render(<AppThemesPage />);
    expect(within(option("Christmas")).getByRole("button", { name: "Choose Christmas" })).toBeDisabled();
  });

  it("returns to Classic by choosing it, keeping seasonal themes switched on", async () => {
    setTheme({
      entitled: true,
      seasonalThemesEnabled: true,
      selectedTheme: "christmas",
      serverEffectiveTheme: "christmas",
      effectiveTheme: "christmas",
    });
    render(<AppThemesPage />);
    await act(async () => within(option("Classic MyKhaya")).getByRole("button", { name: "Classic MyKhaya" }).click());
    expect(update).toHaveBeenCalledWith({ selectedTheme: null });
    expect(update).not.toHaveBeenCalledWith(expect.objectContaining({ seasonalThemesEnabled: false }));
  });

  describe("Christmas in use (a person's own choice)", () => {
    beforeEach(() => {
      setTheme({
        entitled: true,
        seasonalThemesEnabled: true,
        selectedTheme: "christmas",
        serverEffectiveTheme: "christmas",
        effectiveTheme: "christmas",
        activation: "selection",
      });
    });

    it("Showing now: the Christmas preview, and when it ends from the server's date", () => {
      render(<AppThemesPage />);
      const now = showingNow();
      expect(within(now).getByAltText("Christmas MyKhaya logo")).toHaveAttribute("src", CHRISTMAS_LOGO_SRC);
      expect(within(now).getByText("Seasonal, until 31 December. Then back to Classic MyKhaya.")).toBeInTheDocument();
      // A person's own choice is simply cleared; no season-long opt-out is claimed.
      expect(now.textContent).not.toMatch(/rest of the season/);
    });

    it("Classic is not pressed while Christmas is drawn", () => {
      render(<AppThemesPage />);
      const classic = option("Classic MyKhaya");
      expect(within(classic).getByRole("button", { name: "Classic MyKhaya" })).toHaveAttribute("aria-pressed", "false");
      expect(classic).not.toHaveClass("is-selected");
    });

    it("Show my standard theme instead clears the seasonal selection (the same call as choosing Classic)", async () => {
      render(<AppThemesPage />);
      const button = within(group("Seasonal themes")).getByRole("button", { name: "Show my standard theme instead" });
      await act(async () => button.click());
      expect(update).toHaveBeenCalledTimes(1);
      expect(update).toHaveBeenCalledWith({ selectedTheme: null });
      expect(screen.getAllByRole("status").some((node) => node.textContent === "Classic MyKhaya chosen.")).toBe(true);
    });

    it("explains a failed return in plain words", async () => {
      update.mockResolvedValue({ ok: false, reason: "network" });
      render(<AppThemesPage />);
      await act(async () => screen.getByRole("button", { name: "Show my standard theme instead" }).click());
      expect(screen.getByRole("alert")).toHaveTextContent("We couldn't save your change. Please try again.");
    });

    it("is disabled while saving", () => {
      setTheme({ ...theme, updating: true });
      render(<AppThemesPage />);
      expect(screen.getByRole("button", { name: "Show my standard theme instead" })).toBeDisabled();
    });
  });

  it("automatic activation: says the theme stays off for the season only here, and returns the same way", async () => {
    setTheme({
      entitled: true,
      seasonalThemesEnabled: true,
      selectedTheme: null,
      serverEffectiveTheme: "christmas",
      effectiveTheme: "christmas",
      activation: "automatic",
      seasonalThemesSource: "platform_default",
    });
    render(<AppThemesPage />);
    const now = showingNow();
    expect(within(now).getByText("Seasonal, until 31 December. Then back to Classic MyKhaya.")).toBeInTheDocument();
    expect(within(now).getByText(/MyKhaya has switched Christmas on for this season/)).toHaveTextContent(
      "Christmas then stays off for the rest of the season.",
    );
    expect(now.textContent).not.toMatch(/Use Classic/);
    expect(within(option("Christmas")).getByText("On for this season")).toBeInTheDocument();
    await act(async () => screen.getByRole("button", { name: "Show my standard theme instead" }).click());
    expect(update).toHaveBeenCalledWith({ selectedTheme: null });
  });

  it("no button to show the standard theme while it is already shown", () => {
    render(<AppThemesPage />);
    expect(screen.queryByRole("button", { name: "Show my standard theme instead" })).not.toBeInTheDocument();
    expect(within(showingNow()).getByText("Your standard theme.")).toBeInTheDocument();
  });
});

describe("App Themes — grouped layout", () => {
  it("has one h1, an h2 per group and h3 theme names, each group labelled", () => {
    render(<AppThemesPage />);
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    const standard = group("Standard themes");
    const seasonal = group("Seasonal themes");
    expect(within(standard).getByRole("heading", { level: 2, name: "Standard themes" })).toBeInTheDocument();
    expect(within(standard).getByText("Your everyday look. Always available, on every plan.")).toBeInTheDocument();
    expect(within(seasonal).getByRole("heading", { level: 2, name: "Seasonal themes" })).toBeInTheDocument();
    expect(within(standard).getByRole("heading", { level: 3, name: "Classic MyKhaya" })).toBeInTheDocument();
  });

  it("splits themes by the server's seasonal flag, in server order", () => {
    setTheme({ seasonalThemesEnabled: true, themes: [christmas(), CLASSIC] });
    render(<AppThemesPage />);
    const standard = group("Standard themes");
    const seasonal = group("Seasonal themes");
    expect(within(standard).getAllByRole("heading", { level: 3 }).map((node) => node.textContent)).toEqual([
      "Classic MyKhaya",
    ]);
    expect(within(seasonal).getAllByRole("heading", { level: 3 }).map((node) => node.textContent)).toEqual([
      "Christmas",
    ]);
    // Standard cards carry no seasonal state, and seasonal rows no pressed state.
    expect(within(standard).queryByRole("button", { name: /Choose/ })).not.toBeInTheDocument();
    expect(within(seasonal).queryByRole("button", { pressed: false })).not.toBeInTheDocument();
  });

  it("a new seasonal key from the server appears in the Seasonal group (once this build registers it)", async () => {
    // A theme registered in a later build: simulate it being in the catalogue.
    const status = await import("@/components/themes/theme-status");
    const catalogue = status.THEME_CATALOGUE as Record<string, unknown>;
    catalogue.spring = { description: "A fresh look for spring." };
    try {
      setTheme({
        seasonalThemesEnabled: true,
        themes: [CLASSIC, christmas(), christmas({ key: "spring" as never, name: "Spring", available_until: null })],
      });
      render(<AppThemesPage />);
      const seasonal = group("Seasonal themes");
      expect(within(seasonal).getAllByRole("heading", { level: 3 }).map((node) => node.textContent)).toEqual([
        "Christmas",
        "Spring",
      ]);
      expect(within(group("Standard themes")).queryByText("Spring")).not.toBeInTheDocument();
      // This test build cannot draw it: honest wording and a neutral preview.
      expect(within(option("Spring")).getByText("Coming soon to this version of MyKhaya.")).toBeInTheDocument();
      expect(within(option("Spring")).getByText("Preview coming soon")).toBeInTheDocument();
    } finally {
      delete catalogue.spring;
    }
  });

  it("switch on shows the rows; switch off shows only the muted line", () => {
    supported.add("christmas");
    setTheme({ seasonalThemesEnabled: true });
    const { unmount } = render(<AppThemesPage />);
    expect(within(group("Seasonal themes")).getByRole("button", { name: "Choose Christmas" })).toBeEnabled();
    expect(screen.queryByText("Turn on to choose seasonal themes")).not.toBeInTheDocument();
    unmount();

    setTheme({ seasonalThemesEnabled: false });
    render(<AppThemesPage />);
    const seasonal = group("Seasonal themes");
    expect(within(seasonal).getByText("Turn on to choose seasonal themes")).toBeInTheDocument();
    expect(within(seasonal).queryByRole("list")).not.toBeInTheDocument();
    expect(within(seasonal).getByRole("switch", { name: "Use seasonal themes" })).toBeEnabled();
  });

  // Safeguard: the server reports the switch on in these cases, but if it
  // ever reads off, a drawn or saved seasonal theme is still listed, and the
  // off line and the rows are never shown together.
  it.each([
    ["drawn (automatic activation)", { effectiveTheme: "christmas", serverEffectiveTheme: "christmas", activation: "automatic" }],
    ["drawn (own choice)", { selectedTheme: "christmas", effectiveTheme: "christmas", serverEffectiveTheme: "christmas", activation: "selection" }],
    ["saved but not shown in this version", { selectedTheme: "christmas", effectiveTheme: "classic", serverEffectiveTheme: "christmas" }],
  ] as const)("switch reads off, seasonal theme %s: rows only, never the off line", (_label, overrides) => {
    if (overrides.effectiveTheme === "christmas") supported.add("christmas");
    setTheme({ seasonalThemesEnabled: false, ...overrides });
    render(<AppThemesPage />);
    const seasonal = group("Seasonal themes");
    expect(within(seasonal).queryByText("Turn on to choose seasonal themes")).not.toBeInTheDocument();
    expect(within(seasonal).getByRole("heading", { level: 3, name: "Christmas" })).toBeInTheDocument();
  });

  it.each([true, false])(
    "the off line and the rows are mutually exclusive (entitled: %s, every switch/saved/drawn combination)",
    (entitled) => {
      supported.add("christmas");
      for (const seasonalThemesEnabled of [true, false]) {
        for (const selectedTheme of [null, "christmas"] as const) {
          for (const effectiveTheme of ["classic", "christmas"] as const) {
            setTheme({ entitled, seasonalThemesEnabled, selectedTheme, effectiveTheme, serverEffectiveTheme: effectiveTheme });
            const { unmount } = render(<AppThemesPage />);
            const seasonal = group("Seasonal themes");
            const offLine = within(seasonal).queryAllByText("Turn on to choose seasonal themes").length;
            const rows = within(seasonal).queryAllByRole("heading", { level: 3 }).length;
            expect([offLine, rows]).toContain(0);
            expect(offLine + rows).toBeGreaterThan(0);
            unmount();
          }
        }
      }
    },
  );

  it("with no seasonal themes listed, shows only the header, switch and footer (no filler)", () => {
    setTheme({ seasonalThemesEnabled: true, themes: [CLASSIC] });
    render(<AppThemesPage />);
    const seasonal = group("Seasonal themes");
    expect(within(seasonal).queryByRole("list")).not.toBeInTheDocument();
    expect(within(seasonal).queryByRole("heading", { level: 3 })).not.toBeInTheDocument();
    expect(within(seasonal).getByRole("switch")).toBeInTheDocument();
    expect(seasonal.textContent).not.toMatch(/coming soon|no seasonal/i);
  });

  it("lists only the standard themes the server sends: no placeholder tiles", () => {
    render(<AppThemesPage />);
    expect(within(group("Standard themes")).getAllByRole("button")).toHaveLength(1);
    expect(group("Standard themes").textContent).not.toMatch(/coming soon/i);
  });

  it("a build that can't draw a seasonal theme: honest status, placeholder preview, Classic shown now", () => {
    setTheme({ seasonalThemesEnabled: true });
    render(<AppThemesPage />);
    const row = option("Christmas");
    expect(within(row).getByText("Coming soon to this version of MyKhaya.")).toBeInTheDocument();
    expect(within(row).getByText("Preview coming soon")).toBeInTheDocument();
    expect(within(row).getByRole("button", { name: "Choose Christmas" })).toBeDisabled();
    expect(within(showingNow()).getByText("Your standard theme.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show my standard theme instead" })).not.toBeInTheDocument();
  });
});

describe("App Themes — the seasonal themes preference", () => {
  it("is an accessible switch that saves only the master preference (never a theme)", async () => {
    setTheme({ entitled: true, seasonalThemesEnabled: false });
    render(<AppThemesPage />);
    const toggle = screen.getByRole("switch", { name: "Use seasonal themes" });
    expect(toggle).toHaveAttribute("aria-checked", "false");
    // Inline in the Seasonal themes header: described by the section's own subtext.
    expect(toggle).toHaveAccessibleDescription(
      "Limited-time looks. When a season ends, MyKhaya goes back to your standard theme.",
    );
    expect(group("Seasonal themes")).toContainElement(toggle);
    await act(async () => toggle.click());
    expect(update).toHaveBeenCalledWith({ seasonalThemesEnabled: true });
  });

  it("can always be switched off, even where the Home's plan no longer includes it", async () => {
    setTheme({ entitled: false, seasonalThemesEnabled: true });
    render(<AppThemesPage />);
    const toggle = screen.getByRole("switch");
    expect(toggle).toBeEnabled();
    await act(async () => toggle.click());
    expect(update).toHaveBeenCalledWith({ seasonalThemesEnabled: false });
  });

  it("explains a failed save without changing the switch", async () => {
    update.mockResolvedValue({ ok: false, reason: "network" });
    setTheme({ entitled: true, seasonalThemesEnabled: false });
    render(<AppThemesPage />);
    await act(async () => screen.getByRole("switch").click());
    expect(screen.getByRole("alert")).toHaveTextContent("We couldn't save your change. Please try again.");
    expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "false");
  });
});

describe("App Themes — plan links follow the existing billing authority (billing.manage)", () => {
  it("an adult without billing.manage is told to ask the Home Admin, with no plan link", () => {
    canManageBilling = false;
    featuresOn(true);
    setTheme({ entitled: false, themes: [CLASSIC, christmas({ locked: true })] });
    render(<AppThemesPage />);
    expect(screen.queryByRole("link", { name: "View plans" })).not.toBeInTheDocument();
    // Said once, by the group's locked block, not repeated in the row.
    expect(screen.getAllByText("Ask your Home Admin about Family or Ultimate.")).toHaveLength(1);
    expect(within(option("Christmas")).queryByText("Ask your Home Admin about Family or Ultimate.")).not.toBeInTheDocument();
    expect(within(option("Christmas")).getByText("Preview")).toBeInTheDocument();
  });

  it("an entitled Home with one restricted option: the row keeps its own status, ask line and disabled Choose", () => {
    canManageBilling = false;
    featuresOn(true);
    setTheme({ entitled: true, seasonalThemesEnabled: true, themes: [CLASSIC, christmas({ availability_reason: "subscription_restricted" })] });
    render(<AppThemesPage />);
    const row = option("Christmas");
    expect(within(row).getByText("Included with Family and Ultimate.")).toBeInTheDocument();
    expect(within(row).getByText("Ask your Home Admin about Family or Ultimate.")).toBeInTheDocument();
    expect(within(row).getByRole("button", { name: "Choose Christmas" })).toBeDisabled();
    expect(within(row).queryByText("Preview")).not.toBeInTheDocument();
  });

  it("offers the plan link only to someone who can manage billing", () => {
    setTheme({ entitled: false, themes: [CLASSIC, christmas({ locked: true })] });
    render(<AppThemesPage />);
    for (const link of screen.getAllByRole("link", { name: "View plans" })) {
      expect(link).toHaveAttribute("href", "/settings/billing");
    }
  });

  it("fails closed (no plan link) while billing authority is unresolved", () => {
    access = { state: "loading" };
    setTheme({ entitled: false, themes: [CLASSIC, christmas({ locked: true })] });
    render(<AppThemesPage />);
    expect(screen.queryByRole("link", { name: "View plans" })).not.toBeInTheDocument();
  });
});

describe("App Themes — Home Screen icon (iOS)", () => {
  it("is absent on the web and in builds without the native capability", () => {
    render(<AppThemesPage />);
    expect(screen.queryByRole("heading", { name: "Home Screen icon" })).not.toBeInTheDocument();
  });

  it("appears below the themes, without changing the rest of the page", async () => {
    nativeIcon = { supported: true, current: "classic" };
    render(<AppThemesPage />);
    expect(await screen.findByRole("heading", { name: "Home Screen icon" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Showing now" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Standard themes" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Seasonal themes" })).toBeInTheDocument();
    // Below both groups.
    const icon = screen.getByRole("heading", { name: "Home Screen icon" });
    expect(group("Seasonal themes").compareDocumentPosition(icon) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("still lets a device switch its icon back to Classic while App Themes is off", async () => {
    featuresOn(false);
    nativeIcon = { supported: true, current: "christmas" };
    applyNativeAppIcon.mockResolvedValue({ ok: true, changed: true, state: { supported: true, current: "classic" } });
    render(<AppThemesPage />);
    expect(screen.getByText("App Themes isn't available yet. Please check back soon.")).toBeInTheDocument();
    const restore = await screen.findByRole("button", { name: "Use Classic icon" });
    // Restoration only: no theme, seasonal or upgrade controls come back.
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Christmas/ })).not.toBeInTheDocument();
    expect(screen.queryByText(/View plans/)).not.toBeInTheDocument();
    await act(async () => restore.click());
    expect(applyNativeAppIcon).toHaveBeenCalledWith("classic");
  });

  it.each([
    ["Home access could not be loaded", () => (access = { state: "error" }), "We couldn't load App Themes right now."],
    ["the theme answer failed", () => setTheme({ status: "error" }), "We couldn't load your themes right now."],
  ])("a temporary failure (%s) does not block Classic restoration", async (_label, fail, message) => {
    fail();
    nativeIcon = { supported: true, current: "christmas" };
    applyNativeAppIcon.mockResolvedValue({ ok: true, changed: true, state: { supported: true, current: "classic" } });
    render(<AppThemesPage />);
    expect(screen.getByText(new RegExp(message.replace(/[.']/g, ".")))).toBeInTheDocument();
    const restore = await screen.findByRole("button", { name: "Use Classic icon" });
    expect(screen.queryByRole("button", { name: /Christmas/ })).not.toBeInTheDocument();
    await act(async () => restore.click());
    expect(applyNativeAppIcon).toHaveBeenCalledWith("classic");
    // Success stays on screen for this visit.
    expect(await screen.findByText("On this device")).toBeInTheDocument();
  });

  it("shows nothing extra while App Themes is off if the device already has the Classic icon", async () => {
    featuresOn(false);
    nativeIcon = { supported: true, current: "classic" };
    render(<AppThemesPage />);
    await Promise.resolve();
    expect(screen.queryByRole("heading", { name: "Home Screen icon" })).not.toBeInTheDocument();
  });
});
