import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AppearanceWelcome } from "@mykhaya/shared-types";
import { SeasonalWelcome } from "./seasonal-welcome";
import { __resetDismissalStackForTesting, openDismissibleCount, registerDismissible } from "../dismissal-stack";
import { OneShotOverlaysSettledContext } from "../one-shot-overlays";

const theme = vi.hoisted(() => ({
  value: {} as Record<string, unknown>,
  update: vi.fn(),
}));
vi.mock("./app-theme", () => ({ useAppTheme: () => theme.value }));
vi.mock("../native-runtime", () => ({ isNativeShell: () => false }));

const AUTOMATIC: AppearanceWelcome = {
  theme: "christmas",
  season_starts_on: "2026-12-01",
  mode: "automatic",
  title: "It's Christmas! \u{1F384}",
  message: "Enjoy the Christmas Theme! \u{1F60A}",
};

// The exact announcement presented: theme, season and revision.
const ORIGINAL = { theme: "christmas", season_starts_on: "2026-12-01", revision: 0 };

function offer(welcome: AppearanceWelcome | null, extra: Record<string, unknown> = {}) {
  theme.value = {
    status: "ready",
    welcome,
    updating: false,
    update: theme.update,
    themes: [
      { key: "classic", name: "Classic MyKhaya" },
      { key: "christmas", name: "Christmas" },
    ],
    ...extra,
  };
}

beforeEach(() => {
  theme.update.mockReset();
  theme.update.mockResolvedValue({ ok: true });
});
afterEach(() => {
  cleanup();
  document.body.innerHTML = "";
  __resetDismissalStackForTesting();
});

/** Another open sheet, as every BottomSheet registers itself while open. */
function openOtherSheet(): () => void {
  let close: () => void = () => undefined;
  act(() => {
    close = registerDismissible(vi.fn());
  });
  return () => act(() => close());
}

const welcomeDialog = () => screen.queryByRole("dialog", { name: /Christmas/ });

describe("Seasonal welcome", () => {
  it("automatic: the approved wording, with Enjoy and Return to Classic, as an accessible dialog", async () => {
    offer(AUTOMATIC);
    render(<SeasonalWelcome />);
    const dialog = await screen.findByRole("dialog", { name: "It's Christmas! \u{1F384}" });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(screen.getByText("Enjoy the Christmas Theme! \u{1F60A}")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Enjoy Christmas!" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Return to Classic" })).toBeInTheDocument();
    // The artwork is decoration only.
    expect(dialog.querySelector(".seasonal-welcome-art")).toHaveAttribute("aria-hidden", "true");
  });

  it("Enjoy acknowledges only; Return to Classic also opts out (Classic for this season)", async () => {
    offer(AUTOMATIC);
    const { unmount } = render(<SeasonalWelcome />);
    fireEvent.click(await screen.findByRole("button", { name: "Enjoy Christmas!" }));
    expect(theme.update).toHaveBeenCalledWith({ acknowledgeWelcome: ORIGINAL });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    unmount();

    offer(AUTOMATIC);
    render(<SeasonalWelcome />);
    fireEvent.click(await screen.findByRole("button", { name: "Return to Classic" }));
    expect(theme.update).toHaveBeenLastCalledWith({ acknowledgeWelcome: ORIGINAL, selectedTheme: "classic" });
  });

  it("invite: Enable Christmas theme turns it on and chooses it; Maybe later only acknowledges", async () => {
    offer({ ...AUTOMATIC, mode: "invite" });
    const { unmount } = render(<SeasonalWelcome />);
    fireEvent.click(await screen.findByRole("button", { name: "Enable Christmas theme" }));
    expect(theme.update).toHaveBeenCalledWith({
      acknowledgeWelcome: ORIGINAL,
      seasonalThemesEnabled: true,
      selectedTheme: "christmas",
    });
    unmount();

    offer({ ...AUTOMATIC, mode: "invite" });
    render(<SeasonalWelcome />);
    fireEvent.click(await screen.findByRole("button", { name: "Maybe later" }));
    expect(theme.update).toHaveBeenLastCalledWith({ acknowledgeWelcome: ORIGINAL });
  });

  it("dismissing (Escape or Close) counts as seen, like Maybe later", async () => {
    offer(AUTOMATIC);
    render(<SeasonalWelcome />);
    await screen.findByRole("dialog");
    fireEvent.keyDown(document, { key: "Escape" });
    expect(theme.update).toHaveBeenCalledWith({ acknowledgeWelcome: ORIGINAL });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("shows nothing without a current offer", () => {
    offer(null);
    render(<SeasonalWelcome />);
    expect(screen.queryByRole("dialog")).toBeNull();
    offer(AUTOMATIC, { status: "loading" });
    render(<SeasonalWelcome />);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("waits while another sheet is open, then appears by itself once it closes (still on Home)", async () => {
    const closeOther = openOtherSheet();
    offer(AUTOMATIC);
    render(<SeasonalWelcome />);
    expect(welcomeDialog()).toBeNull();
    expect(theme.update).not.toHaveBeenCalled();

    closeOther();
    expect(await screen.findByRole("dialog", { name: /Christmas/ })).toBeInTheDocument();
    expect(theme.update).not.toHaveBeenCalled();
  });

  it("stays pending through several blocking sheets, nested or one after another", async () => {
    offer(null);
    const { rerender } = render(
      <OneShotOverlaysSettledContext.Provider value={false}>
        <SeasonalWelcome />
      </OneShotOverlaysSettledContext.Provider>,
    );
    // The offer arrives, then other sheets open after it (e.g. the native
    // notification prompt while the one-shot overlays are still settling).
    offer(AUTOMATIC);
    rerender(
      <OneShotOverlaysSettledContext.Provider value={false}>
        <SeasonalWelcome />
      </OneShotOverlaysSettledContext.Provider>,
    );
    const closeFirst = openOtherSheet();
    rerender(
      <OneShotOverlaysSettledContext.Provider value={true}>
        <SeasonalWelcome />
      </OneShotOverlaysSettledContext.Provider>,
    );
    const closeSecond = openOtherSheet();
    closeSecond();
    expect(welcomeDialog()).toBeNull();
    const closeThird = openOtherSheet();
    closeFirst();
    expect(welcomeDialog()).toBeNull();
    closeThird();
    expect(await screen.findByRole("dialog", { name: /Christmas/ })).toBeInTheDocument();
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
  });

  it("waits for the native one-shot overlays (biometric offer, notification prompt) to settle", async () => {
    offer(AUTOMATIC);
    const { rerender } = render(
      <OneShotOverlaysSettledContext.Provider value={false}>
        <SeasonalWelcome />
      </OneShotOverlaysSettledContext.Provider>,
    );
    expect(welcomeDialog()).toBeNull();
    rerender(
      <OneShotOverlaysSettledContext.Provider value={true}>
        <SeasonalWelcome />
      </OneShotOverlaysSettledContext.Provider>,
    );
    expect(await screen.findByRole("dialog", { name: /Christmas/ })).toBeInTheDocument();
  });

  it("never counts its own sheet as a blocking one", async () => {
    offer(AUTOMATIC);
    render(<SeasonalWelcome />);
    await screen.findByRole("dialog", { name: /Christmas/ });
    // Its own BottomSheet is registered, and it stays open regardless.
    expect(openDismissibleCount()).toBe(1);
    await act(async () => undefined);
    expect(welcomeDialog()).toBeInTheDocument();
    expect(screen.getAllByRole("dialog")).toHaveLength(1);
  });

  it("leaving Home while pending shows nothing and acknowledges nothing", () => {
    const closeOther = openOtherSheet();
    offer(AUTOMATIC);
    const { unmount } = render(<SeasonalWelcome />);
    unmount();
    closeOther();
    expect(welcomeDialog()).toBeNull();
    expect(theme.update).not.toHaveBeenCalled();
  });

  it("a reissued revision is a new offer in the same open app, acknowledged by its revision", async () => {
    offer({ ...AUTOMATIC, revision: 0 });
    const { rerender } = render(<SeasonalWelcome />);
    fireEvent.click(await screen.findByRole("button", { name: "Enjoy Christmas!" }));
    await waitFor(() => expect(welcomeDialog()).toBeNull());
    // The provider's next answer (no reload, no sign-out) carries revision 2.
    offer({ ...AUTOMATIC, revision: 2 });
    rerender(<SeasonalWelcome />);
    fireEvent.click(await screen.findByRole("button", { name: "Enjoy Christmas!" }));
    expect(theme.update).toHaveBeenLastCalledWith({
      acknowledgeWelcome: { theme: "christmas", season_starts_on: "2026-12-01", revision: 2 },
    });
    await waitFor(() => expect(welcomeDialog()).toBeNull());
    // The same revision again (a later answer) is not shown again here.
    offer({ ...AUTOMATIC, revision: 2 });
    rerender(<SeasonalWelcome />);
    await act(async () => undefined);
    expect(welcomeDialog()).toBeNull();
  });

  it("a failed acknowledgement is offered again from the next answer, never immediately", async () => {
    theme.update.mockResolvedValueOnce({ ok: false, reason: "network" });
    const presented = { ...AUTOMATIC, revision: 1 };
    offer(presented);
    const { rerender } = render(<SeasonalWelcome />);
    fireEvent.click(await screen.findByRole("button", { name: "Enjoy Christmas!" }));
    await waitFor(() => expect(welcomeDialog()).toBeNull());
    // Same answer still current: stays hidden (no loop).
    rerender(<SeasonalWelcome />);
    await act(async () => undefined);
    expect(welcomeDialog()).toBeNull();
    // A fresh answer still offering it: shown again, through the usual
    // coordination with other sheets.
    const closeOther = openOtherSheet();
    offer({ ...presented });
    rerender(<SeasonalWelcome />);
    await act(async () => undefined);
    expect(welcomeDialog()).toBeNull();
    closeOther();
    expect(await screen.findByRole("dialog", { name: /Christmas/ })).toBeInTheDocument();
  });

  it("renders PCC wording as text only", async () => {
    offer({ ...AUTOMATIC, title: "<img src=x onerror=alert(1)>", message: "<b>bold</b>" });
    render(<SeasonalWelcome />);
    const dialog = await screen.findByRole("dialog");
    expect(dialog.querySelector("img[src='x']")).toBeNull();
    expect(dialog.querySelector("b")).toBeNull();
    expect(screen.getByText("<b>bold</b>")).toBeInTheDocument();
  });
});
