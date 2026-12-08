// @vitest-environment jsdom
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { NativeBiometricOffer } from "./native-biometric-offer";
import { NotificationPermissionPrompt } from "./notification-permission-prompt";
import { OneShotOverlaysSettledContext } from "./one-shot-overlays";
import { __resetDismissalStackForTesting } from "./dismissal-stack";
import { SeasonalWelcome } from "./themes/seasonal-welcome";

/**
 * The real biometric offer, notification permission prompt and seasonal
 * welcome, wired exactly as AppShell wires them (app-shell.tsx), with only
 * the native plugins and the theme answer mocked. Proves that neither a
 * successful nor a failed native lookup can hold the welcome back, and that
 * the prompts behave as before when no welcome is offered.
 */

type Capability = { kind: string; label: string; available: boolean; lockedOut: boolean; notEnrolled: boolean; reason: string };
type Status = "unsupported" | "not_requested" | "granted" | "denied" | "restricted";
const native = vi.hoisted(() => ({
  capability: vi.fn<() => Promise<Capability>>(),
  preference: vi.fn<() => Promise<"enabled" | "declined" | "undecided">>(),
  status: vi.fn<() => Promise<Status>>(),
  request: vi.fn<() => Promise<Status>>(),
}));
const theme = vi.hoisted(() => ({ value: {} as Record<string, unknown>, update: vi.fn() }));

vi.mock("./native-runtime", () => ({ isNativeShell: () => true }));
vi.mock("./native-auth", () => ({ consumeBiometricOfferAfterLogin: () => true }));
vi.mock("./native-biometric", () => ({
  getBiometricCapability: () => native.capability(),
  authenticateWithBiometrics: vi.fn(),
  isBiometricCancellation: () => false,
}));
vi.mock("./native-biometric-preference", () => ({
  getBiometricPreference: () => native.preference(),
  setBiometricSignInEnabled: vi.fn(),
  declineBiometricSignIn: vi.fn(async () => undefined),
}));
vi.mock("./notification-permission", () => ({
  getNotificationPermissionAdapter: () => ({
    getPermissionStatus: () => native.status(),
    requestPermission: () => native.request(),
    openSystemNotificationSettings: vi.fn(async () => undefined),
    refreshPermissionStatus: async () => "granted",
  }),
}));
vi.mock("./notification-permission-state", () => ({ wasRecentlyDismissed: () => false, recordDismissal: vi.fn() }));
vi.mock("@capacitor/app", () => ({ App: { addListener: vi.fn(async () => ({ remove: vi.fn() })) } }));
vi.mock("./themes/app-theme", () => ({ useAppTheme: () => theme.value }));

const FACE_ID = { kind: "faceId", label: "Face ID", available: true, lockedOut: false, notEnrolled: false, reason: "" };

function offerWelcome(on: boolean) {
  theme.value = {
    status: "ready",
    welcome: on
      ? { theme: "christmas", season_starts_on: "2026-12-01", mode: "automatic", title: "It's Christmas! \u{1F384}", message: "Enjoy the Christmas Theme! \u{1F60A}" }
      : null,
    updating: false,
    update: theme.update,
    themes: [{ key: "christmas", name: "Christmas" }],
  };
}

/** AppShell's sequencing, verbatim, around Home's welcome. */
function Shell() {
  const [biometricSettled, setBiometricSettled] = useState(false);
  const [settled, setSettled] = useState(false);
  return (
    <OneShotOverlaysSettledContext.Provider value={settled}>
      <NativeBiometricOffer onSettled={() => setBiometricSettled(true)} />
      {biometricSettled && <NotificationPermissionPrompt onSettled={() => setSettled(true)} />}
      <SeasonalWelcome />
    </OneShotOverlaysSettledContext.Provider>
  );
}

const welcome = () => screen.queryByRole("dialog", { name: /Christmas/ });
const prompt = () => screen.queryByRole("dialog", { name: "Stay in the loop" });

beforeEach(() => {
  native.capability.mockReset().mockResolvedValue(FACE_ID);
  native.preference.mockReset().mockResolvedValue("declined");
  native.status.mockReset().mockResolvedValue("not_requested");
  native.request.mockReset().mockResolvedValue("granted");
  theme.update.mockReset().mockResolvedValue({ ok: true });
  offerWelcome(true);
});
afterEach(() => {
  cleanup();
  __resetDismissalStackForTesting();
});

describe("Native one-shot prompts, then the seasonal welcome", () => {
  it("successful journey: biometric offer, then the notification prompt, then the welcome", async () => {
    native.preference.mockResolvedValue("undecided");
    render(<Shell />);
    expect(await screen.findByRole("dialog", { name: /Enable Face ID/ })).toBeInTheDocument();
    expect(prompt()).toBeNull();
    expect(welcome()).toBeNull();

    screen.getByRole("button", { name: "Not now" }).click();
    expect(await screen.findByRole("dialog", { name: "Stay in the loop" })).toBeInTheDocument();
    expect(welcome()).toBeNull();

    screen.getByRole("button", { name: "Enable notifications" }).click();
    expect(await screen.findByRole("dialog", { name: /Christmas/ })).toBeInTheDocument();
    expect(native.request).toHaveBeenCalledTimes(1);
    expect(prompt()).toBeNull();
  });

  for (const [label, fail] of [
    ["capability", () => native.capability.mockRejectedValue(new Error("plugin unavailable"))],
    ["preference", () => native.preference.mockRejectedValue(new Error("secure storage unavailable"))],
  ] as const) {
    it(`a failed biometric ${label} lookup: the notification prompt still follows, then the welcome`, async () => {
      fail();
      render(<Shell />);
      expect(await screen.findByRole("dialog", { name: "Stay in the loop" })).toBeInTheDocument();
      expect(welcome()).toBeNull();
      screen.getByRole("button", { name: "Not now" }).click();
      expect(await screen.findByRole("dialog", { name: /Christmas/ })).toBeInTheDocument();
    });
  }

  it("a failed notification permission check: no prompt, and the welcome follows", async () => {
    native.status.mockRejectedValue(new Error("plugin unavailable"));
    render(<Shell />);
    expect(await screen.findByRole("dialog", { name: /Christmas/ })).toBeInTheDocument();
    expect(prompt()).toBeNull();
  });

  it("skipped, unavailable or denied: each settles, and the welcome follows", async () => {
    for (const status of ["granted", "unsupported", "denied"] as const) {
      native.status.mockResolvedValue(status);
      const { unmount } = render(<Shell />);
      if (status === "denied") {
        expect(await screen.findByRole("dialog", { name: "Notifications are turned off" })).toBeInTheDocument();
        expect(welcome()).toBeNull();
        screen.getByRole("button", { name: "Maybe later" }).click();
      }
      expect(await screen.findByRole("dialog", { name: /Christmas/ })).toBeInTheDocument();
      unmount();
      __resetDismissalStackForTesting();
    }
  });

  it("with no welcome (Christmas off, unavailable or not entitled) the prompts work exactly as before", async () => {
    offerWelcome(false);
    native.preference.mockResolvedValue("undecided");
    render(<Shell />);
    expect(await screen.findByRole("dialog", { name: /Enable Face ID/ })).toBeInTheDocument();
    screen.getByRole("button", { name: "Not now" }).click();
    expect(await screen.findByRole("dialog", { name: "Stay in the loop" })).toBeInTheDocument();
    screen.getByRole("button", { name: "Not now" }).click();
    await waitFor(() => expect(prompt()).toBeNull());
    expect(welcome()).toBeNull();
    expect(theme.update).not.toHaveBeenCalled();
  });
});
