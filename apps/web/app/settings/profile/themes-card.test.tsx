// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import type { AppThemeContextValue } from "@/components/themes/app-theme";
import Profile from "./page";

// The Profile "Seasonal themes" card (Seasonal Themes Phase 3). Same page
// harness as ./page.test.tsx; Home access and the theme provider are
// controlled here.

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  usePathname: () => "/settings/profile",
}));

let principalType: "adult" | "managed_child" = "adult";
vi.mock("@/components/auth-provider", () => ({
  useAuth: () => ({ user: { id: "u1", principal_type: principalType }, status: "ready" }),
}));

vi.mock("@/components/use-active-home", () => ({
  useActiveHome: () => ({
    activeHome: { id: "home-1", name: "Hales Home" },
    activeHomeId: "home-1",
    homes: [{ id: "home-1", name: "Hales Home" }],
    setActiveHomeId: vi.fn(),
    loading: false,
  }),
}));

let appThemesOn = true;
let canManageBilling = true;
vi.mock("@/components/home-access", () => ({
  featureEnabled: (features: { features: { feature: string; enabled: boolean }[] } | undefined, key: string) =>
    Boolean(features?.features.some((item) => item.feature === key && item.enabled)),
  useHomeAccess: () => ({
    access: {
      state: "ready",
      value: {
        billing: { can_manage_billing: canManageBilling },
        features: { features: [{ feature: "app_themes", enabled: appThemesOn }] },
      },
    },
    refresh: async () => undefined,
  }),
}));

let theme: AppThemeContextValue;
const update = vi.fn();
vi.mock("@/components/themes/app-theme", async () => {
  const registry = await import("@/components/themes/registry");
  return { useAppTheme: () => theme, useThemePresentation: () => registry.CLASSIC_PRESENTATION };
});

vi.mock("@mykhaya/api-client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@mykhaya/api-client")>();
  return {
    ...actual,
    api: {
      ...actual.api,
      me: vi.fn(),
      externalIdentities: vi.fn(),
      members: vi.fn(),
    },
  };
});
const { api } = await import("@mykhaya/api-client");

vi.mock("@/components/native-runtime", () => ({ isNativeShell: () => false, nativePlatform: () => "web" }));
vi.mock("@/components/native-auth", () => ({
  fetchNativeImage: vi.fn().mockRejectedValue(new Error("not available in tests")),
}));

function setTheme(overrides: Partial<AppThemeContextValue> = {}) {
  theme = {
    status: "ready",
    homeId: "home-1",
    seasonalThemesEnabled: false,
    seasonalThemesSource: "user",
    selectedTheme: null,
    entitled: true,
    themes: [],
    serverEffectiveTheme: "classic",
    clientSupported: true,
    effectiveTheme: "classic",
    timezone: "Europe/London",
    activation: null,
    welcome: null,
    nativeIcon: "not_managed",
    refresh: vi.fn(),
    update,
    updating: false,
    ...overrides,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  principalType = "adult";
  appThemesOn = true;
  canManageBilling = true;
  update.mockResolvedValue({ ok: true });
  setTheme();
  (api.me as ReturnType<typeof vi.fn>).mockResolvedValue({
    id: "u1",
    display_name: "Megan",
    email: "megan@example.com",
    email_verified: true,
    principal_type: "adult",
    avatar_version: null,
    birth_month: null,
    birth_day: null,
    birth_year: null,
  });
  (api.externalIdentities as ReturnType<typeof vi.fn>).mockResolvedValue({ password_available: true, identities: [] });
  (api.members as ReturnType<typeof vi.fn>).mockResolvedValue([{ user_id: "u1", relationship: "home_admin", colour: "sage" }]);
});

function cardHeadings(container: HTMLElement) {
  return Array.from(container.querySelectorAll("section.card")).map(
    (section) => section.querySelector("h2")?.textContent ?? section.getAttribute("aria-label"),
  );
}

describe("Profile — Seasonal themes card", () => {
  it("sits after Your colour and before Sign-in methods, linking to App Themes", async () => {
    const { container } = render(<Profile />);
    await screen.findByRole("heading", { name: "Sign-in methods" });
    await screen.findByRole("heading", { name: "Your colour" });
    const headings = cardHeadings(container);
    const colour = headings.indexOf("Your colour");
    expect(headings[colour + 1]).toBe("Seasonal themes");
    expect(headings[colour + 2]).toBe("Sign-in methods");
    const card = screen.getByRole("heading", { name: "Seasonal themes" }).closest("section")!;
    expect(within(card).getByText("Allow seasonal themes to personalise your MyKhaya experience.")).toBeInTheDocument();
    expect(within(card).getByRole("link", { name: /App Themes/ })).toHaveAttribute("href", "/settings/themes");
  });

  it("leaves Profile exactly as it was when App Themes is off", async () => {
    appThemesOn = false;
    const { container } = render(<Profile />);
    await screen.findByRole("heading", { name: "Sign-in methods" });
    await screen.findByRole("heading", { name: "Your colour" });
    expect(screen.queryByRole("heading", { name: "Seasonal themes" })).not.toBeInTheDocument();
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    const headings = cardHeadings(container);
    expect(headings[headings.indexOf("Your colour") + 1]).toBe("Sign-in methods");
  });

  it("is the same server-backed setting as App Themes (one shared control)", async () => {
    setTheme({ seasonalThemesEnabled: true });
    render(<Profile />);
    const toggle = await screen.findByRole("switch", { name: /Use seasonal themes/ });
    expect(toggle).toHaveAttribute("aria-checked", "true");
    await act(async () => toggle.click());
    expect(update).toHaveBeenCalledWith({ seasonalThemesEnabled: false });
  });

  it.each([
    ["the platform default", "platform_default"],
    ["PCC's one-time enablement", "administrative_enablement"],
  ] as const)("shows the switch on when it is on through %s, and can switch it off", async (_label, source) => {
    // The server reports the effective switch; the card never says "off"
    // while seasonal themes are on, whatever made them so.
    setTheme({ seasonalThemesEnabled: true, seasonalThemesSource: source });
    render(<Profile />);
    const toggle = await screen.findByRole("switch", { name: /Use seasonal themes/ });
    expect(toggle).toHaveAttribute("aria-checked", "true");
    expect(toggle).not.toBeDisabled();
    await act(async () => toggle.click());
    expect(update).toHaveBeenCalledWith({ seasonalThemesEnabled: false });
  });

  it("does not imply Free can activate premium themes", async () => {
    setTheme({ entitled: false });
    render(<Profile />);
    const card = (await screen.findByRole("heading", { name: "Seasonal themes" })).closest("section")!;
    expect(within(card).getByRole("switch")).toBeDisabled();
    expect(within(card).getByText("Included with Family and Ultimate.")).toBeInTheDocument();
    expect(within(card).getByRole("link", { name: "View plans" })).toHaveAttribute("href", "/settings/billing");
  });

  it("never offers a purchase flow to a managed child", async () => {
    principalType = "managed_child";
    canManageBilling = false;
    setTheme({ entitled: false });
    render(<Profile />);
    const card = (await screen.findByRole("heading", { name: "Seasonal themes" })).closest("section")!;
    expect(within(card).queryByRole("link", { name: "View plans" })).not.toBeInTheDocument();
    expect(within(card).getByText(/Ask a parent or Home Admin/)).toBeInTheDocument();
  });

  it("shows a placeholder while unresolved and a retry after a failure", async () => {
    setTheme({ status: "loading" });
    const view = render(<Profile />);
    await waitFor(() => expect(screen.getByText("Loading your theme settings…")).toBeInTheDocument());
    setTheme({ status: "error" });
    view.rerender(<Profile />);
    await act(async () => screen.getByRole("button", { name: "Try again" }).click());
    expect(theme.refresh).toHaveBeenCalled();
  });
});

describe("Profile — Seasonal themes plan link authority", () => {
  it("an adult without billing.manage gets no plan link and is pointed to the Home Admin", async () => {
    canManageBilling = false;
    setTheme({ entitled: false });
    render(<Profile />);
    const card = (await screen.findByRole("heading", { name: "Seasonal themes" })).closest("section")!;
    expect(within(card).queryByRole("link", { name: "View plans" })).not.toBeInTheDocument();
    expect(within(card).getByText("Ask your Home Admin about Family or Ultimate.")).toBeInTheDocument();
  });
});
