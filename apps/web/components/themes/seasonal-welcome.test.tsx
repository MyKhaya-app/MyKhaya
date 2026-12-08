import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AppearanceWelcome } from "@mykhaya/shared-types";
import { SeasonalWelcome } from "./seasonal-welcome";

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
});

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
    expect(theme.update).toHaveBeenCalledWith({ acknowledgeWelcome: "christmas" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    unmount();

    offer(AUTOMATIC);
    render(<SeasonalWelcome />);
    fireEvent.click(await screen.findByRole("button", { name: "Return to Classic" }));
    expect(theme.update).toHaveBeenLastCalledWith({ acknowledgeWelcome: "christmas", selectedTheme: "classic" });
  });

  it("invite: Enable Christmas theme turns it on and chooses it; Maybe later only acknowledges", async () => {
    offer({ ...AUTOMATIC, mode: "invite" });
    const { unmount } = render(<SeasonalWelcome />);
    fireEvent.click(await screen.findByRole("button", { name: "Enable Christmas theme" }));
    expect(theme.update).toHaveBeenCalledWith({
      acknowledgeWelcome: "christmas",
      seasonalThemesEnabled: true,
      selectedTheme: "christmas",
    });
    unmount();

    offer({ ...AUTOMATIC, mode: "invite" });
    render(<SeasonalWelcome />);
    fireEvent.click(await screen.findByRole("button", { name: "Maybe later" }));
    expect(theme.update).toHaveBeenLastCalledWith({ acknowledgeWelcome: "christmas" });
  });

  it("dismissing (Escape or Close) counts as seen, like Maybe later", async () => {
    offer(AUTOMATIC);
    render(<SeasonalWelcome />);
    await screen.findByRole("dialog");
    fireEvent.keyDown(document, { key: "Escape" });
    expect(theme.update).toHaveBeenCalledWith({ acknowledgeWelcome: "christmas" });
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

  it("waits rather than stacking on another open sheet", () => {
    const other = document.createElement("div");
    other.className = "sheet-backdrop";
    document.body.append(other);
    offer(AUTOMATIC);
    render(<SeasonalWelcome />);
    expect(screen.queryByRole("dialog", { name: /Christmas/ })).toBeNull();
    expect(theme.update).not.toHaveBeenCalled();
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
