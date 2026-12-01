// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, waitFor } from "@testing-library/react";
import { renderToStaticMarkup } from "react-dom/server";
import type { ReactNode } from "react";
import { PersistentAppShell } from "../app-shell";
import { HeaderBotanical } from "../header-botanical";
import { CLASSIC_LOGO_SRC } from "../logo";
import { CHRISTMAS_LOGO_SRC, ChristmasHeaderEvergreen } from "./christmas";

// The real registry, with a switch that removes Christmas from it: the shape
// of a build without Christmas artwork (an earlier build, or any theme added
// to the server later), whose answer must still draw Classic exactly.
let buildDrawsChristmas = true;
vi.mock("./registry", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./registry")>();
  const drawable = (key: unknown) => actual.isClientSupported(key) && (buildDrawsChristmas || key !== "christmas");
  return {
    ...actual,
    isClientSupported: drawable,
    supportedTheme: (key: unknown) => (drawable(key) ? actual.supportedTheme(key) : "classic"),
    presentationFor: (key: Parameters<typeof actual.presentationFor>[0]) =>
      drawable(key) ? actual.presentationFor(key) : actual.CLASSIC_PRESENTATION,
  };
});

// Same shell harness as components/app-shell.test.tsx.
vi.mock("../around-house-dock", () => ({ AroundHouseDock: () => <aside data-testid="around-house-dock" /> }));
vi.mock("../native-biometric-offer", () => ({ NativeBiometricOffer: () => null }));
vi.mock("../notification-permission-prompt", () => ({ NotificationPermissionPrompt: () => null }));
vi.mock("../auth-provider", () => ({
  useAuth: () => ({
    user: { id: "u1", display_name: "Owner", principal_type: "adult" },
    status: "ready",
    legalStatusError: null,
    retryLegalStatus: vi.fn(),
    initialSessionLoading: false,
    sessionRefreshing: false,
    retryInitialSession: vi.fn(),
    refreshSession: vi.fn(),
    setAuthenticatedUser: vi.fn(),
    clearSession: vi.fn(),
  }),
}));
const router = { replace: vi.fn(), push: vi.fn() };
let pathname = "/home";
vi.mock("next/navigation", () => ({ usePathname: () => pathname, useRouter: () => router }));
vi.mock("../use-active-home", () => ({
  ActiveHomeProvider: ({ children }: { children: ReactNode }) => children,
  useActiveHome: () => ({
    homes: [
      {
        id: "home-1",
        name: "Hales Home",
        role: "owner",
        relationship: "home_admin",
        permission_profile: "home_admin",
        capabilities: [],
        member_count: 1,
        child_login_code: "1234",
      },
    ],
    activeHome: null,
    activeHomeId: "home-1",
    setActiveHomeId: vi.fn(),
    loading: false,
    error: null,
  }),
}));
vi.mock("@mykhaya/api-client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@mykhaya/api-client")>();
  return { ...actual, api: { ...actual.api, me: vi.fn(), renew: vi.fn(), appearance: vi.fn() } };
});
let platformControlCentre = false;
vi.mock("../native-runtime", () => ({
  isNativeShell: () => false,
  isPlatformControlCentre: () => platformControlCentre,
  nativePlatform: () => "web",
}));
vi.mock("../native-auth", () => ({
  bootstrapNativeSession: vi.fn(),
  consumeBiometricOfferAfterLogin: () => false,
}));

const { api } = await import("@mykhaya/api-client");
const appearance = api.appearance as unknown as ReturnType<typeof vi.fn>;

// The server says Christmas is in effect.
const CHRISTMAS_ANSWER = {
  seasonal_themes_enabled: true,
  seasonal_themes_entitled: true,
  selected_theme: "christmas",
  effective_theme: "christmas",
  themes: [],
  evaluated_at: "2026-12-10T09:00:00Z",
  valid_until: "2026-12-10T09:15:00Z",
  timezone: "Europe/London",
};

beforeEach(() => {
  vi.clearAllMocks();
  buildDrawsChristmas = true;
  pathname = "/home";
  platformControlCentre = false;
  (api.me as ReturnType<typeof vi.fn>).mockResolvedValue({ id: "u1", display_name: "Owner", principal_type: "adult" });
  appearance.mockResolvedValue(CHRISTMAS_ANSWER);
});

describe("app theme scope", () => {
  it.each(["/login", "/register", "/mfa", "/legal/terms", "/founding-beta", "/support", "/offline", "/wishlist/share/abc", "/"])(
    "never resolves a theme on the public/auth/excluded route %s",
    async (path) => {
      pathname = path;
      render(<PersistentAppShell><div>page</div></PersistentAppShell>);
      await new Promise((resolve) => setTimeout(resolve, 20));
      expect(appearance).not.toHaveBeenCalled();
      expect(document.querySelector(".app-header")).toBeNull();
    },
  );

  it("never resolves a theme on the Platform Control Centre surface", async () => {
    platformControlCentre = true;
    pathname = "/users";
    render(<PersistentAppShell><div>PCC</div></PersistentAppShell>);
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(appearance).not.toHaveBeenCalled();
  });

  it("resolves once, for the active Home, inside the authenticated consumer shell", async () => {
    render(<PersistentAppShell><div>Home</div></PersistentAppShell>);
    await waitFor(() => expect(appearance).toHaveBeenCalledWith("home-1"));
    expect(appearance).toHaveBeenCalledTimes(1);
  });
});

describe("Classic branding is preserved exactly", () => {
  it.each([
    ["the server reports Classic", { ...CHRISTMAS_ANSWER, selected_theme: null, effective_theme: "classic" }, true],
    ["the server reports a theme this build cannot draw", CHRISTMAS_ANSWER, false],
  ])("draws the original header watermark and mark when %s", async (_label, answer, drawsChristmas) => {
    buildDrawsChristmas = drawsChristmas;
    appearance.mockResolvedValue(answer);
    render(<PersistentAppShell><div>Home</div></PersistentAppShell>);
    await waitFor(() => expect(appearance).toHaveBeenCalled());
    await new Promise((resolve) => setTimeout(resolve, 20));
    const header = document.querySelector(".app-header");
    expect(header).not.toBeNull();
    const botanical = header?.querySelector("svg.app-header-botanical");
    expect(botanical?.outerHTML).toBe(renderToStaticMarkup(<HeaderBotanical />));
    // The botanical stays the first child, exactly where it was.
    expect(header?.firstElementChild).toBe(botanical);
    const mark = header?.querySelector(".app-header-logo img.brand-mark");
    expect(mark?.getAttribute("src")).toBe(CLASSIC_LOGO_SRC);
    // Identical to the pre-themes markup (the original JSX, client-rendered).
    const original = render(<img className="brand-mark" src="/images/mykhaya-logo.png" alt="" aria-hidden="true" />);
    expect(mark?.outerHTML).toBe(original.container.innerHTML);
    original.unmount();
    // No theme attribute or wrapper element is introduced into the shell.
    expect(document.querySelector("[data-app-theme]")).toBeNull();
    expect(document.querySelector(".app-shell")?.parentElement?.tagName).toBe("DIV");
  });
});

describe("Christmas branding", () => {
  it("draws the approved Christmas header decoration and mark in the same slots, and nothing else", async () => {
    render(<PersistentAppShell><div>Home</div></PersistentAppShell>);
    const header = await waitFor(() => {
      const found = document.querySelector(".app-header");
      expect(found?.querySelector(".app-header-logo img.brand-mark")?.getAttribute("src")).toBe(CHRISTMAS_LOGO_SRC);
      return found;
    });
    const decoration = header?.querySelector("svg.app-header-botanical");
    expect(decoration?.outerHTML).toBe(renderToStaticMarkup(<ChristmasHeaderEvergreen />));
    // Same slot: still the header's first child, with the slot's own class,
    // hidden from assistive technology and unfocusable.
    expect(header?.firstElementChild).toBe(decoration);
    expect(decoration?.getAttribute("aria-hidden")).toBe("true");
    expect(decoration?.getAttribute("focusable")).toBe("false");
    expect(header?.querySelectorAll("svg.app-header-botanical")).toHaveLength(1);
    // Only the mark's source changes: same element, class and accessibility.
    const mark = header?.querySelector(".app-header-logo img.brand-mark");
    const classic = render(<img className="brand-mark" src={CHRISTMAS_LOGO_SRC} alt="" aria-hidden="true" />);
    expect(mark?.outerHTML).toBe(classic.container.innerHTML);
    classic.unmount();
    // No theme attribute, wrapper or extra header element is introduced.
    expect(document.querySelector("[data-app-theme]")).toBeNull();
    expect(document.querySelector(".app-shell")?.parentElement?.tagName).toBe("DIV");
  });
});
