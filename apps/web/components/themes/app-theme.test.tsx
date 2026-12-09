// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";
import { ApiError } from "@mykhaya/api-client";
import type { Appearance } from "@mykhaya/shared-types";
import { AppThemeProvider, useAppTheme, useThemePresentation } from "./app-theme";
import { CHRISTMAS_PRESENTATION, CLASSIC_PRESENTATION } from "./registry";

// The real registry, with a switch that removes Christmas from it: the shape
// of a build without Christmas artwork (an earlier build, or any theme the
// server adds later), which must draw Classic.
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

// --- Mocks: session, active Home, shared Home access, native runtime, API ---

let user: { id: string } | null = { id: "user-1" };
let authStatus = "ready";
vi.mock("../auth-provider", () => ({ useAuth: () => ({ user, status: authStatus }) }));

let activeHomeId: string | null = "home-1";
vi.mock("../use-active-home", () => ({ useActiveHome: () => ({ activeHomeId }) }));

type Billing = { effective_plan: string; status: string; family_access: boolean };
let billing: Billing | null = { effective_plan: "family", status: "active", family_access: true };
let appThemesFlag = true;
vi.mock("../home-access", () => ({
  featureEnabled: (features: { features: { feature: string; enabled: boolean }[] } | undefined, key: string) =>
    Boolean(features?.features.some((item) => item.feature === key && item.enabled)),
  useHomeAccess: () => ({
    access: billing
      ? {
          state: "ready",
          value: { billing, features: { features: [{ feature: "app_themes", enabled: appThemesFlag }] } },
        }
      : { state: "loading" },
    refresh: async () => undefined,
  }),
}));

let nativeShell = false;
vi.mock("../native-runtime", () => ({ isNativeShell: () => nativeShell }));

let appStateListener: ((state: { isActive: boolean }) => void) | undefined;
vi.mock("@capacitor/app", () => ({
  App: {
    addListener: (_event: string, listener: (state: { isActive: boolean }) => void) => {
      appStateListener = listener;
      return Promise.resolve({ remove: () => undefined });
    },
  },
}));

vi.mock("@mykhaya/api-client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@mykhaya/api-client")>();
  return { ...actual, api: { appearance: vi.fn(), updateAppearance: vi.fn() } };
});
const { api } = await import("@mykhaya/api-client");
const appearance = api.appearance as unknown as ReturnType<typeof vi.fn>;
const updateAppearance = api.updateAppearance as unknown as ReturnType<typeof vi.fn>;

// --- Helpers ---

const MINUTE = 60 * 1000;

function answer(overrides: Partial<Appearance> = {}, validFor = 15 * MINUTE): Appearance {
  const evaluated = new Date("2026-12-10T09:00:00Z");
  return {
    seasonal_themes_enabled: true,
    seasonal_themes_entitled: true,
    selected_theme: "christmas",
    effective_theme: "christmas",
    themes: [
      { key: "classic", name: "Classic MyKhaya", seasonal: false, available: true, available_until: null, locked: false },
      { key: "christmas", name: "Christmas", seasonal: true, available: true, available_until: "2027-01-01T00:00:00Z", locked: false },
    ],
    evaluated_at: evaluated.toISOString(),
    valid_until: new Date(evaluated.getTime() + validFor).toISOString(),
    timezone: "Europe/London",
    ...overrides,
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function Probe() {
  const theme = useAppTheme();
  const presentation = useThemePresentation();
  return (
    <>
      <output data-testid="theme">
        {JSON.stringify({
          status: theme.status,
          homeId: theme.homeId,
          effective: theme.effectiveTheme,
          server: theme.serverEffectiveTheme,
          supported: theme.clientSupported,
          entitled: theme.entitled,
          enabled: theme.seasonalThemesEnabled,
          selected: theme.selectedTheme,
          locked: theme.themes.filter((option) => option.locked).map((option) => option.key),
          native: theme.nativeIcon,
          classicAssets: presentation === CLASSIC_PRESENTATION,
          christmasAssets: presentation === CHRISTMAS_PRESENTATION,
        })}
      </output>
      <button onClick={() => void theme.refresh()}>refresh</button>
    </>
  );
}

function state() {
  return JSON.parse(screen.getByTestId("theme").textContent ?? "{}") as Record<string, unknown>;
}

async function flush(ms = 0) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

function mount() {
  return render(
    <AppThemeProvider>
      <Probe />
    </AppThemeProvider>,
  );
}

function setVisibility(value: "visible" | "hidden") {
  Object.defineProperty(document, "visibilityState", { configurable: true, get: () => value });
  document.dispatchEvent(new Event("visibilitychange"));
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date", "performance"] });
  user = { id: "user-1" };
  authStatus = "ready";
  activeHomeId = "home-1";
  billing = { effective_plan: "family", status: "active", family_access: true };
  appThemesFlag = true;
  buildDrawsChristmas = true;
  nativeShell = false;
  appStateListener = undefined;
  appearance.mockReset();
  updateAppearance.mockReset();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("AppThemeProvider — defaults and contract handling", () => {
  it("is Classic outside the provider (PCC, public pages)", () => {
    render(<Probe />);
    expect(state()).toMatchObject({ status: "inactive", effective: "classic", classicAssets: true });
  });

  it("makes no request and stays Classic without an authenticated session", async () => {
    user = null;
    authStatus = "signed_out";
    mount();
    await flush(60 * MINUTE);
    expect(appearance).not.toHaveBeenCalled();
    expect(state()).toMatchObject({ status: "inactive", effective: "classic" });
  });

  it("asks nothing until the active Home is known, then asks exactly once", async () => {
    activeHomeId = null;
    appearance.mockResolvedValue(answer());
    const view = mount();
    await flush(MINUTE);
    expect(appearance).not.toHaveBeenCalled();
    expect(state()).toMatchObject({ status: "inactive", effective: "classic" });
    activeHomeId = "home-1";
    view.rerender(<AppThemeProvider><Probe /></AppThemeProvider>);
    await flush();
    expect(appearance).toHaveBeenCalledTimes(1);
    expect(appearance).toHaveBeenCalledWith("home-1");
  });

  it("renders Classic immediately while resolving, without blocking children", async () => {
    appearance.mockReturnValue(new Promise(() => undefined));
    mount();
    expect(screen.getByTestId("theme")).toBeInTheDocument();
    expect(state()).toMatchObject({ status: "loading", effective: "classic", classicAssets: true });
    await flush();
    expect(appearance).toHaveBeenCalledWith("home-1");
  });

  it("separates preference, entitlement, availability and client support, and draws only what it can", async () => {
    buildDrawsChristmas = false; // a build without Christmas artwork
    appearance.mockResolvedValue(answer());
    mount();
    await flush();
    expect(state()).toEqual({
      status: "ready",
      homeId: "home-1",
      effective: "classic", // this build cannot draw Christmas
      server: "christmas",
      supported: false,
      entitled: true,
      enabled: true,
      selected: "christmas",
      locked: [],
      native: "not_managed",
      classicAssets: true,
      christmasAssets: false,
    });
  });

  it("draws the approved Christmas assets when the server says Christmas applies", async () => {
    appearance.mockResolvedValue(answer());
    mount();
    await flush();
    expect(state()).toEqual({
      status: "ready",
      homeId: "home-1",
      effective: "christmas",
      server: "christmas",
      supported: true,
      entitled: true,
      enabled: true,
      selected: "christmas",
      locked: [],
      native: "not_managed", // the native app icon is never touched (Phase 6)
      classicAssets: false,
      christmasAssets: true,
    });
  });

  it.each([
    ["seasonal themes are switched off", { seasonal_themes_enabled: false, effective_theme: "classic" as const }],
    ["Christmas is not selected", { selected_theme: null, effective_theme: "classic" as const }],
    ["the plan does not include it", { seasonal_themes_entitled: false, effective_theme: "classic" as const }],
  ])("draws Classic, never Christmas, when %s (the server decides, the client follows)", async (_label, overrides) => {
    appearance.mockResolvedValue(answer(overrides));
    mount();
    await flush();
    expect(state()).toMatchObject({ status: "ready", effective: "classic", classicAssets: true, christmasAssets: false });
  });

  it("reports a Free plan as not entitled with seasonal themes locked", async () => {
    appearance.mockResolvedValue(
      answer({
        seasonal_themes_entitled: false,
        selected_theme: null,
        effective_theme: "classic",
        themes: answer().themes.map((option) => ({ ...option, locked: option.seasonal })),
      }),
    );
    mount();
    await flush();
    expect(state()).toMatchObject({ status: "ready", entitled: false, locked: ["christmas"], effective: "classic" });
  });

  it("reports Family and Ultimate entitlement as entitled", async () => {
    appearance.mockResolvedValue(answer({ selected_theme: null, effective_theme: "classic" }));
    mount();
    await flush();
    expect(state()).toMatchObject({ entitled: true, locked: [], supported: true, effective: "classic" });
  });

  it("treats the feature being off (404) as expected unavailability: Classic, no retry timer", async () => {
    appearance.mockRejectedValue(new ApiError(404, "Not found"));
    mount();
    await flush();
    expect(state()).toMatchObject({ status: "unavailable", effective: "classic" });
    await flush(2 * 60 * MINUTE);
    expect(appearance).toHaveBeenCalledTimes(1);
  });

  it("leaves authentication failures to the auth layer: Classic, no retry timer", async () => {
    appearance.mockRejectedValue(new ApiError(401, "Sign in"));
    mount();
    await flush(2 * 60 * MINUTE);
    expect(state()).toMatchObject({ status: "error", effective: "classic" });
    expect(appearance).toHaveBeenCalledTimes(1);
  });

  it("falls back to Classic on a malformed answer and recovers with backoff", async () => {
    appearance
      .mockResolvedValueOnce({ effective_theme: "christmas" })
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValueOnce(answer({ effective_theme: "classic", selected_theme: null }));
    mount();
    await flush();
    expect(state()).toMatchObject({ status: "error", effective: "classic" });
    await flush(29_000);
    expect(appearance).toHaveBeenCalledTimes(1);
    await flush(1_000); // first retry after 30 s
    expect(appearance).toHaveBeenCalledTimes(2);
    await flush(59_000);
    expect(appearance).toHaveBeenCalledTimes(2);
    await flush(1_000); // second retry after 60 s
    expect(appearance).toHaveBeenCalledTimes(3);
    expect(state()).toMatchObject({ status: "ready" });
  });

  it("survives an API client without the method (older client): Classic, no crash", async () => {
    appearance.mockImplementation(() => {
      throw new TypeError("api.appearance is not a function");
    });
    mount();
    await flush();
    expect(state()).toMatchObject({ status: "error", effective: "classic" });
  });
});

describe("AppThemeProvider — session and active Home isolation", () => {
  it("re-resolves on a Home switch, shows Classic at once and ignores the old Home's late reply", async () => {
    const home1 = deferred<Appearance>();
    const home2 = deferred<Appearance>();
    appearance.mockImplementation((homeId: string) => (homeId === "home-1" ? home1.promise : home2.promise));
    const view = mount();
    await flush();
    activeHomeId = "home-2";
    view.rerender(
      <AppThemeProvider>
        <Probe />
      </AppThemeProvider>,
    );
    await flush();
    expect(appearance).toHaveBeenLastCalledWith("home-2");
    expect(state()).toMatchObject({ status: "loading", effective: "classic" });
    await act(async () => home1.resolve(answer({ seasonal_themes_entitled: true })));
    // home-1's late reply is discarded: still resolving home-2, nothing applied.
    expect(state()).toMatchObject({ status: "loading", homeId: "home-2", entitled: false, server: null });
    await act(async () => home2.resolve(answer({ seasonal_themes_entitled: false, effective_theme: "classic" })));
    expect(state()).toMatchObject({ status: "ready", homeId: "home-2", entitled: false });
  });

  it("shows Classic in an ineligible Home without losing the choice, and Christmas again on return", async () => {
    appearance.mockImplementation((homeId: string) =>
      Promise.resolve(
        homeId === "home-1"
          ? answer()
          : answer({ seasonal_themes_entitled: false, effective_theme: "classic" }), // choice kept, not shown
      ),
    );
    const view = mount();
    await flush();
    expect(state()).toMatchObject({ homeId: "home-1", effective: "christmas", christmasAssets: true });
    activeHomeId = "home-free";
    view.rerender(<AppThemeProvider><Probe /></AppThemeProvider>);
    // Classic at once, before the new Home's answer arrives.
    expect(state()).toMatchObject({ status: "loading", effective: "classic", classicAssets: true });
    await flush();
    expect(state()).toMatchObject({ homeId: "home-free", effective: "classic", selected: "christmas", entitled: false });
    expect(updateAppearance).not.toHaveBeenCalled(); // nothing was cleared
    activeHomeId = "home-1";
    view.rerender(<AppThemeProvider><Probe /></AppThemeProvider>);
    await flush();
    expect(state()).toMatchObject({ homeId: "home-1", effective: "christmas", christmasAssets: true });
  });

  it("does not let a previous Home's answer show after switching back and forth", async () => {
    appearance.mockImplementation((homeId: string) =>
      Promise.resolve(answer({ seasonal_themes_entitled: homeId === "home-1" })),
    );
    const view = mount();
    await flush();
    expect(state()).toMatchObject({ homeId: "home-1", entitled: true });
    activeHomeId = "home-free";
    view.rerender(<AppThemeProvider><Probe /></AppThemeProvider>);
    await flush();
    expect(state()).toMatchObject({ homeId: "home-free", entitled: false });
    activeHomeId = "home-1";
    view.rerender(<AppThemeProvider><Probe /></AppThemeProvider>);
    expect(state()).toMatchObject({ status: "loading", entitled: false });
    await flush();
    expect(state()).toMatchObject({ homeId: "home-1", entitled: true });
  });

  it("clears immediately on sign-out and discards the signed-out account's late reply", async () => {
    const pending = deferred<Appearance>();
    appearance.mockReturnValue(pending.promise);
    const view = mount();
    await flush();
    user = null;
    authStatus = "signed_out";
    view.rerender(<AppThemeProvider><Probe /></AppThemeProvider>);
    expect(state()).toMatchObject({ status: "inactive", effective: "classic", entitled: false });
    await act(async () => pending.resolve(answer()));
    expect(state()).toMatchObject({ status: "inactive", selected: null, enabled: false });
  });

  it("never shows a previous account's state after an account switch", async () => {
    const first = deferred<Appearance>();
    appearance.mockReturnValueOnce(first.promise).mockResolvedValueOnce(
      answer({ seasonal_themes_enabled: false, selected_theme: null, effective_theme: "classic" }),
    );
    const view = mount();
    await flush();
    user = { id: "user-2" };
    view.rerender(<AppThemeProvider><Probe /></AppThemeProvider>);
    await flush();
    await act(async () => first.resolve(answer({ seasonal_themes_enabled: true, selected_theme: "christmas" })));
    expect(state()).toMatchObject({ status: "ready", enabled: false, selected: null });
  });

  it("does not request on re-renders or page navigation within the shell", async () => {
    appearance.mockResolvedValue(answer());
    const view = mount();
    await flush();
    for (let index = 0; index < 5; index += 1) {
      view.rerender(<AppThemeProvider><Probe /></AppThemeProvider>);
    }
    await flush();
    expect(appearance).toHaveBeenCalledTimes(1);
  });
});

describe("AppThemeProvider — refresh lifecycle", () => {
  it("asks again 30 s before expiry, and still falls back to Classic at the hard boundary if unanswered", async () => {
    appearance.mockResolvedValueOnce(answer({}, 10 * MINUTE)).mockReturnValueOnce(new Promise(() => undefined));
    mount();
    await flush();
    expect(state()).toMatchObject({ status: "ready" });
    await flush(10 * MINUTE - 30_000 - 1);
    expect(appearance).toHaveBeenCalledTimes(1);
    await flush(1); // prefetch
    expect(appearance).toHaveBeenCalledTimes(2);
    expect(state()).toMatchObject({ status: "ready" }); // still within validity
    await flush(30_000); // hard boundary: never extended by the prefetch
    expect(state()).toMatchObject({ status: "expired", effective: "classic", selected: null });
    expect(appearance).toHaveBeenCalledTimes(2); // no overlapping second request
  });

  it("replaces a still-valid answer before it expires, with no Classic gap", async () => {
    appearance.mockResolvedValue(answer({}, 10 * MINUTE));
    mount();
    await flush();
    const seen: string[] = [];
    for (let step = 0; step < 30; step += 1) {
      await flush(30_000);
      seen.push(String(state().status));
    }
    expect(seen.every((status) => status === "ready")).toBe(true);
    // 15 minutes: the first answer plus one prefetch per ~9.5 minutes. No polling.
    expect(appearance).toHaveBeenCalledTimes(2);
  });

  it("keeps a valid answer through a transient prefetch failure, then honours the hard expiry", async () => {
    appearance
      .mockResolvedValueOnce(answer({}, 10 * MINUTE))
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockReturnValue(new Promise(() => undefined));
    mount();
    await flush();
    await flush(10 * MINUTE - 30_000);
    expect(appearance).toHaveBeenCalledTimes(2);
    expect(state()).toMatchObject({ status: "ready" });
    await flush(30_000);
    expect(state()).toMatchObject({ status: "expired", effective: "classic" });
  });

  it("drops to Classic at once if a refresh finds App Themes switched off (emergency disable)", async () => {
    appearance
      .mockResolvedValueOnce(answer({}, 10 * MINUTE))
      .mockRejectedValueOnce(new ApiError(404, "Not found"));
    mount();
    await flush();
    await flush(10 * MINUTE - 30_000);
    expect(state()).toMatchObject({ status: "unavailable", effective: "classic", server: null });
  });

  it("never loops on an answer that is already expired on arrival", async () => {
    appearance.mockResolvedValue(answer({}, 0));
    mount();
    await flush();
    expect(state()).toMatchObject({ status: "expired", effective: "classic" });
    await flush(29_000);
    expect(appearance).toHaveBeenCalledTimes(1);
    await flush(1_000);
    expect(appearance).toHaveBeenCalledTimes(2);
  });

  it("coalesces duplicate requests while one is in flight", async () => {
    const pending = deferred<Appearance>();
    appearance.mockReturnValue(pending.promise);
    mount();
    await flush();
    for (let index = 0; index < 3; index += 1) screen.getByText("refresh").click();
    await flush();
    expect(appearance).toHaveBeenCalledTimes(1);
  });

  it("re-resolves on foreground only when the last request is older than a minute", async () => {
    appearance.mockResolvedValue(answer());
    mount();
    await flush();
    setVisibility("visible");
    await flush();
    expect(appearance).toHaveBeenCalledTimes(1);
    await flush(MINUTE);
    setVisibility("hidden");
    setVisibility("visible");
    await flush();
    expect(appearance).toHaveBeenCalledTimes(2);
  });

  it("re-resolves when the native app becomes active", async () => {
    nativeShell = true;
    appearance.mockResolvedValue(answer());
    mount();
    await flush(2 * MINUTE);
    expect(appStateListener).toBeTypeOf("function");
    await act(async () => appStateListener?.({ isActive: true }));
    await flush();
    expect(appearance).toHaveBeenCalledTimes(2);
  });

  it("falls back to Classic offline and recovers when the connection returns", async () => {
    appearance
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValueOnce(answer({ effective_theme: "classic", selected_theme: null }));
    mount();
    await flush();
    expect(state()).toMatchObject({ status: "error", effective: "classic" });
    await flush(MINUTE);
    window.dispatchEvent(new Event("online"));
    await flush();
    expect(state()).toMatchObject({ status: "ready" });
  });

  it("re-resolves when the active Home's entitlement changes (existing billing refresh), not otherwise", async () => {
    appearance.mockResolvedValue(answer());
    const view = mount();
    await flush();
    billing = { effective_plan: "family", status: "active", family_access: true };
    view.rerender(<AppThemeProvider><Probe /></AppThemeProvider>);
    await flush();
    expect(appearance).toHaveBeenCalledTimes(1);
    billing = { effective_plan: "free", status: "active", family_access: false };
    view.rerender(<AppThemeProvider><Probe /></AppThemeProvider>);
    await flush();
    expect(appearance).toHaveBeenCalledTimes(2);
  });

  it("drops a stale entitled answer at once when the subscription is lost and the next answer says so", async () => {
    appearance
      .mockResolvedValueOnce(answer())
      .mockResolvedValueOnce(
        answer({ seasonal_themes_entitled: false, selected_theme: null, effective_theme: "classic" }),
      );
    const view = mount();
    await flush();
    expect(state()).toMatchObject({ entitled: true, server: "christmas" });
    billing = { effective_plan: "free", status: "cancelled", family_access: false };
    view.rerender(<AppThemeProvider><Probe /></AppThemeProvider>);
    await flush();
    expect(state()).toMatchObject({ entitled: false, server: "classic", effective: "classic" });
  });
});

describe("AppThemeProvider — discovering App Themes being switched on", () => {
  it("never polls a disabled feature", async () => {
    appThemesFlag = false;
    appearance.mockRejectedValue(new ApiError(404, "Not found"));
    mount();
    await flush(6 * 60 * MINUTE);
    expect(appearance).toHaveBeenCalledTimes(1);
  });

  it("re-resolves once when the shared Home access shows App Themes switched on", async () => {
    appThemesFlag = false;
    appearance.mockRejectedValueOnce(new ApiError(404, "Not found")).mockResolvedValueOnce(answer());
    const view = mount();
    await flush();
    expect(state()).toMatchObject({ status: "unavailable" });
    appThemesFlag = true; // HomeAccessProvider revalidates on every foreground
    view.rerender(<AppThemeProvider><Probe /></AppThemeProvider>);
    await flush();
    expect(appearance).toHaveBeenCalledTimes(2);
    expect(state()).toMatchObject({ status: "ready" });
  });

  it("discovers it on the next foreground without signing out", async () => {
    appearance.mockRejectedValueOnce(new ApiError(404, "Not found")).mockResolvedValueOnce(answer());
    mount();
    await flush(2 * MINUTE);
    setVisibility("visible");
    await flush();
    expect(state()).toMatchObject({ status: "ready" });
  });

  it("discovers it on a Home switch", async () => {
    appearance.mockRejectedValueOnce(new ApiError(404, "Not found")).mockResolvedValueOnce(answer());
    const view = mount();
    await flush();
    activeHomeId = "home-2";
    view.rerender(<AppThemeProvider><Probe /></AppThemeProvider>);
    await flush();
    expect(state()).toMatchObject({ status: "ready", homeId: "home-2" });
  });
});

type Change = Parameters<ReturnType<typeof useAppTheme>["update"]>[0];

function Updater({ change, onResult }: { change: Change; onResult: (result: unknown) => void }) {
  const theme = useAppTheme();
  return (
    <button onClick={() => void theme.update(change).then(onResult)} data-updating={String(theme.updating)}>
      save
    </button>
  );
}

function withUpdater(change: Change, results: unknown[]) {
  return (
    <AppThemeProvider>
      <Probe />
      <Updater change={change} onResult={(result) => results.push(result)} />
    </AppThemeProvider>
  );
}

async function click(label: string) {
  await act(async () => {
    screen.getByText(label).click();
  });
}

describe("AppThemeProvider — saving preferences", () => {
  it("saves for the active Home and applies the server's answer", async () => {
    appearance.mockResolvedValue(answer({ seasonal_themes_enabled: false, selected_theme: null, effective_theme: "classic" }));
    updateAppearance.mockResolvedValue(answer({ seasonal_themes_enabled: true, selected_theme: null, effective_theme: "classic" }));
    const results: unknown[] = [];
    render(withUpdater({ seasonalThemesEnabled: true }, results));
    await flush();
    await click("save");
    await flush();
    expect(updateAppearance).toHaveBeenCalledWith({ home_id: "home-1", seasonal_themes_enabled: true });
    expect(results).toEqual([{ ok: true }]);
    expect(state()).toMatchObject({ enabled: true, selected: null, effective: "classic" });
  });

  it("acknowledges a seasonal welcome (with a return to Classic) in one save", async () => {
    appearance.mockResolvedValue(answer());
    updateAppearance.mockResolvedValue(answer({ seasonal_themes_enabled: false, selected_theme: null, effective_theme: "classic" }));
    const results: unknown[] = [];
    render(withUpdater(
        {
          acknowledgeWelcome: { theme: "christmas", season_starts_on: "2026-12-01", revision: 3 },
          selectedTheme: "classic",
        },
        results,
      ),
    );
    await flush();
    await click("save");
    await flush();
    expect(updateAppearance).toHaveBeenCalledWith({
      home_id: "home-1",
      selected_theme: "classic",
      welcome_acknowledged: "christmas",
      welcome_season_starts_on: "2026-12-01",
      welcome_revision: 3,
    });
    expect(results).toEqual([{ ok: true }]);
  });

  it("refuses a duplicate submission while one is being saved", async () => {
    appearance.mockResolvedValue(answer());
    const pending = deferred<Appearance>();
    updateAppearance.mockReturnValue(pending.promise);
    const results: unknown[] = [];
    render(withUpdater({ selectedTheme: null }, results));
    await flush();
    await act(async () => {
      screen.getByText("save").click();
      screen.getByText("save").click();
    });
    expect(updateAppearance).toHaveBeenCalledTimes(1);
    expect(results).toEqual([{ ok: false, reason: "busy" }]);
    expect(screen.getByText("save").dataset.updating).toBe("true");
    await act(async () => pending.resolve(answer({ selected_theme: null, effective_theme: "classic" })));
    await flush();
    expect(results.at(-1)).toEqual({ ok: true });
    expect(screen.getByText("save").dataset.updating).toBe("false");
  });

  it.each([
    [new ApiError(403, "Included with Family", "plan_feature_unavailable"), "locked"],
    [new ApiError(409, "Not available"), "refused"],
    [new TypeError("Failed to fetch"), "network"],
    [new ApiError(500, "Down"), "network"],
  ])("keeps the existing preference when saving fails (%s)", async (error, reason) => {
    appearance.mockResolvedValue(answer());
    updateAppearance.mockRejectedValue(error);
    const results: unknown[] = [];
    render(withUpdater({ seasonalThemesEnabled: false }, results));
    await flush();
    await click("save");
    await flush();
    expect(results).toEqual([{ ok: false, reason }]);
    expect(state()).toMatchObject({ status: "ready", enabled: true, selected: "christmas" });
  });

  it("treats App Themes being switched off mid-save as unavailable", async () => {
    appearance.mockResolvedValue(answer());
    updateAppearance.mockRejectedValue(new ApiError(404, "Not found"));
    const results: unknown[] = [];
    render(withUpdater({ seasonalThemesEnabled: false }, results));
    await flush();
    await click("save");
    await flush();
    expect(results).toEqual([{ ok: false, reason: "unavailable" }]);
    expect(state()).toMatchObject({ status: "unavailable", effective: "classic" });
  });

  it("never applies a save that completes after an account switch", async () => {
    appearance.mockResolvedValue(answer({ seasonal_themes_enabled: false, selected_theme: null, effective_theme: "classic" }));
    const pending = deferred<Appearance>();
    updateAppearance.mockReturnValue(pending.promise);
    const results: unknown[] = [];
    const view = render(withUpdater({ seasonalThemesEnabled: true }, results));
    await flush();
    await click("save");
    user = { id: "user-2" };
    view.rerender(withUpdater({ seasonalThemesEnabled: true }, results));
    await flush();
    await act(async () => pending.resolve(answer()));
    await flush();
    expect(results).toEqual([{ ok: false, reason: "session" }]);
    expect(state()).toMatchObject({ enabled: false, selected: null });
  });

  it("never applies a save that completes after a Home switch", async () => {
    appearance.mockResolvedValue(answer({ seasonal_themes_entitled: false, selected_theme: null, effective_theme: "classic" }));
    const pending = deferred<Appearance>();
    updateAppearance.mockReturnValue(pending.promise);
    const results: unknown[] = [];
    const view = render(withUpdater({ selectedTheme: "christmas" }, results));
    await flush();
    await click("save");
    activeHomeId = "home-2";
    view.rerender(withUpdater({ selectedTheme: "christmas" }, results));
    await flush();
    await act(async () => pending.resolve(answer()));
    await flush();
    expect(results).toEqual([{ ok: false, reason: "session" }]);
    expect(state()).toMatchObject({ homeId: "home-2", entitled: false, server: "classic" });
  });

  it("ignores a read that started before a successful save", async () => {
    appearance.mockResolvedValueOnce(answer({ seasonal_themes_enabled: false, selected_theme: null, effective_theme: "classic" }));
    const slowRead = deferred<Appearance>();
    appearance.mockReturnValueOnce(slowRead.promise);
    updateAppearance.mockResolvedValue(answer({ seasonal_themes_enabled: true, selected_theme: null, effective_theme: "classic" }));
    const results: unknown[] = [];
    render(withUpdater({ seasonalThemesEnabled: true }, results));
    await flush();
    await click("refresh"); // a read is now in flight
    await click("save");
    await flush();
    await act(async () =>
      slowRead.resolve(answer({ seasonal_themes_enabled: false, selected_theme: null, effective_theme: "classic" })),
    );
    await flush();
    expect(state()).toMatchObject({ enabled: true });
  });

  it("refuses to save without an authenticated session or active Home", async () => {
    activeHomeId = null;
    const results: unknown[] = [];
    render(withUpdater({ seasonalThemesEnabled: true }, results));
    await flush();
    await click("save");
    await flush();
    expect(updateAppearance).not.toHaveBeenCalled();
    expect(results).toEqual([{ ok: false, reason: "session" }]);
  });
});
