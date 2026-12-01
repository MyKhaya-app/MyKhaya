// @vitest-environment jsdom
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import type { AppThemeContextValue } from "./app-theme";
import type { NativeIconResult, NativeIconState } from "../native-app-icon";

let available = true;
let device: NativeIconState | null = { supported: true, current: "classic" };
const apply = vi.fn<(icon: string) => Promise<NativeIconResult>>();
const readIcon = vi.fn(async () => device);
vi.mock("../native-app-icon", () => ({
  nativeAppIconAvailable: () => available,
  readNativeAppIcon: () => readIcon(),
  applyNativeAppIcon: (icon: string) => apply(icon),
}));

let theme: Partial<AppThemeContextValue>;
vi.mock("./app-theme", () => ({ useAppTheme: () => theme }));

const { HomeScreenIcon } = await import("./home-screen-icon");

// Christmas applies right now (server-verified, every rule satisfied).
const ELIGIBLE: Partial<AppThemeContextValue> = {
  status: "ready",
  effectiveTheme: "christmas",
  serverEffectiveTheme: "christmas",
  selectedTheme: "christmas",
  clientSupported: true,
  entitled: true,
  seasonalThemesEnabled: true,
};
const CLASSIC: Partial<AppThemeContextValue> = { ...ELIGIBLE, effectiveTheme: "classic", serverEffectiveTheme: "classic" };

function option(name: string) {
  return screen.getByRole("article", { name });
}

beforeEach(() => {
  available = true;
  device = { supported: true, current: "classic" };
  theme = { ...ELIGIBLE };
  apply.mockReset();
  readIcon.mockClear();
});

describe("Home Screen icon — where it appears", () => {
  it("renders nothing and calls nothing on the web, Android or an older iOS build", () => {
    available = false;
    const { container } = render(<HomeScreenIcon />);
    expect(container).toBeEmptyDOMElement();
    expect(readIcon).not.toHaveBeenCalled();
  });

  it("renders nothing on a device without alternate icon support", async () => {
    device = { supported: false, current: "classic" };
    const { container } = render(<HomeScreenIcon />);
    await waitFor(() => expect(readIcon).toHaveBeenCalledTimes(1));
    expect(container).toBeEmptyDOMElement();
  });

  it("reads the device once, not on every render", async () => {
    const view = render(<HomeScreenIcon />);
    await screen.findByRole("heading", { name: "Home Screen icon" });
    view.rerender(<HomeScreenIcon />);
    view.rerender(<HomeScreenIcon />);
    expect(readIcon).toHaveBeenCalledTimes(1);
  });

  it("explains that it is optional, device-only and confirmed by iOS", async () => {
    render(<HomeScreenIcon />);
    expect(await screen.findByText(/optional, changes only this device's Home Screen/)).toBeInTheDocument();
    expect(screen.getByText(/doesn't change anything for anyone else/)).toBeInTheDocument();
  });
});

describe("Home Screen icon — applying", () => {
  it("shows the actual icon and lets an eligible person apply Christmas", async () => {
    apply.mockResolvedValue({ ok: true, changed: true, state: { supported: true, current: "christmas" } });
    render(<HomeScreenIcon />);
    expect(await within(await screen.findByRole("article", { name: "Classic icon" })).findByText("On this device")).toBeInTheDocument();
    await act(async () => within(option("Christmas icon")).getByRole("button", { name: "Use Christmas icon" }).click());
    expect(apply).toHaveBeenCalledWith("christmas");
    expect(within(option("Christmas icon")).getByText("On this device")).toBeInTheDocument();
    expect(within(option("Classic icon")).getByRole("button", { name: "Use Classic icon" })).toBeEnabled();
    expect(screen.getAllByRole("status").some((n) => n.textContent === "Home Screen icon: Christmas.")).toBe(true);
  });

  it("shows a pending state and blocks a second change while iOS answers", async () => {
    let finish!: (result: NativeIconResult) => void;
    apply.mockReturnValue(new Promise((resolve) => (finish = resolve)));
    render(<HomeScreenIcon />);
    const button = await within(await screen.findByRole("article", { name: "Christmas icon" })).findByRole("button");
    await act(async () => button.click());
    expect(button).toHaveTextContent("Changing…");
    expect(button).toHaveAttribute("aria-busy", "true");
    expect(button).toBeDisabled();
    await act(async () => finish({ ok: true, changed: true, state: { supported: true, current: "christmas" } }));
  });

  it("on failure shows what iOS really applied, explains it, keeps the in-app theme and allows a retry", async () => {
    apply.mockResolvedValue({ ok: false, reason: "failed" });
    render(<HomeScreenIcon />);
    const card = await screen.findByRole("article", { name: "Christmas icon" });
    await act(async () => within(card).getByRole("button", { name: "Use Christmas icon" }).click());
    expect(screen.getByRole("alert")).toHaveTextContent("We couldn't change the Home Screen icon. Please try again.");
    expect(readIcon).toHaveBeenCalledTimes(2); // re-read from iOS
    expect(within(option("Classic icon")).getByText("On this device")).toBeInTheDocument();
    expect(within(option("Christmas icon")).getByRole("button", { name: "Use Christmas icon" })).toBeEnabled();
    expect(theme.effectiveTheme).toBe("christmas");
  });

  it("asks to retry from the foreground when iOS refuses a background change", async () => {
    apply.mockResolvedValue({ ok: false, reason: "not_active" });
    render(<HomeScreenIcon />);
    const button = within(await screen.findByRole("article", { name: "Christmas icon" })).getByRole("button");
    await act(async () => button.click());
    expect(screen.getByRole("alert")).toHaveTextContent("Open MyKhaya and try again");
  });
});

describe("Home Screen icon — eligibility (the server's verified answer decides)", () => {
  it.each([
    ["Free (not included)", { ...CLASSIC, entitled: false }],
    ["Christmas not selected", { ...CLASSIC, selectedTheme: null }],
    ["seasonal themes off", { ...CLASSIC, seasonalThemesEnabled: false }],
    ["out of season or switched off in PCC", { ...CLASSIC }],
    ["the answer has expired", { ...ELIGIBLE, status: "expired" as const }],
    ["still resolving", { ...ELIGIBLE, status: "loading" as const }],
    ["could not resolve", { ...ELIGIBLE, status: "error" as const }],
    ["App Themes switched off", { ...ELIGIBLE, status: "unavailable" as const }],
    ["this build cannot draw it", { ...ELIGIBLE, effectiveTheme: "classic" as const, clientSupported: false }],
  ])("%s: Christmas cannot be applied; Classic stays the only option", async (_label, state) => {
    theme = state;
    render(<HomeScreenIcon />);
    await screen.findByRole("heading", { name: "Home Screen icon" });
    expect(screen.queryByRole("article", { name: "Christmas icon" })).not.toBeInTheDocument();
    expect(option("Classic icon")).toBeInTheDocument();
  });

  it("Family, Ultimate, Founding Beta and sponsored children are eligible exactly when the server says Christmas applies", async () => {
    // Every one of those plans arrives here as the same verified answer.
    render(<HomeScreenIcon />);
    expect(await screen.findByRole("button", { name: "Use Christmas icon" })).toBeEnabled();
  });
});

describe("Home Screen icon — restoration", () => {
  it("when Christmas no longer applies but the device still shows it: says so, offers Classic, can be dismissed", async () => {
    device = { supported: true, current: "christmas" };
    theme = { ...CLASSIC, entitled: false }; // e.g. downgrade, expiry, PCC disable or another Home
    apply.mockResolvedValue({ ok: true, changed: true, state: { supported: true, current: "classic" } });
    render(<HomeScreenIcon />);
    const note = await screen.findByRole("note");
    expect(note).toHaveTextContent("your Home Screen icon is still Christmas");
    // The current icon is shown accurately, with no way to re-apply it.
    expect(within(option("Christmas icon")).getByText("On this device")).toBeInTheDocument();
    expect(within(option("Christmas icon")).queryByRole("button")).not.toBeInTheDocument();
    await act(async () => within(note).getByRole("button", { name: "Not now" }).click());
    expect(screen.queryByRole("note")).not.toBeInTheDocument();
    await act(async () => within(option("Classic icon")).getByRole("button", { name: "Use Classic icon" }).click());
    expect(apply).toHaveBeenCalledWith("classic");
  });

  it("restore-only (App Themes off): shows the actual icon, explains, and offers only Classic", async () => {
    theme = { status: "unavailable" };
    device = { supported: true, current: "christmas" };
    apply.mockResolvedValue({ ok: true, changed: true, state: { supported: true, current: "classic" } });
    render(<HomeScreenIcon restoreOnly />);
    await screen.findByRole("heading", { name: "Home Screen icon" });
    expect(screen.getByRole("note")).toHaveTextContent(
      "Seasonal themes aren't available right now, but your Home Screen icon is still Christmas.",
    );
    // Not dismissible here: restoring is the only thing this card is for.
    expect(within(screen.getByRole("note")).queryByRole("button")).not.toBeInTheDocument();
    // The actual icon is shown, with no way to apply it.
    expect(within(option("Christmas icon")).getByText("On this device")).toBeInTheDocument();
    expect(within(option("Christmas icon")).queryByRole("button")).not.toBeInTheDocument();
    await act(async () => within(option("Classic icon")).getByRole("button", { name: "Use Classic icon" }).click());
    expect(apply).toHaveBeenCalledWith("classic");
    expect(within(option("Classic icon")).getByText("On this device")).toBeInTheDocument();
    expect(screen.getAllByRole("status").some((n) => n.textContent === "Home Screen icon: Classic.")).toBe(true);
  });

  it("restore-only: no theme, seasonal, plan or upgrade control of any kind", async () => {
    theme = { status: "unavailable" };
    device = { supported: true, current: "christmas" };
    render(<HomeScreenIcon restoreOnly />);
    await screen.findByRole("heading", { name: "Home Screen icon" });
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["Use Classic icon"]);
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
  });

  it.each([
    ["App Themes switched off", { status: "unavailable" as const }, true],
    ["the theme answer failed to load", { status: "error" as const }, true],
    ["Free, out of season, nothing selected", { ...CLASSIC, entitled: false, selectedTheme: null, seasonalThemesEnabled: false }, false],
  ])("Classic restoration needs no plan, season, selection or server answer (%s)", async (_label, state, restoreOnly) => {
    theme = state;
    device = { supported: true, current: "christmas" };
    apply.mockResolvedValue({ ok: true, changed: true, state: { supported: true, current: "classic" } });
    render(<HomeScreenIcon restoreOnly={restoreOnly} />);
    const button = await within(await screen.findByRole("article", { name: "Classic icon" })).findByRole("button");
    await act(async () => button.click());
    expect(apply).toHaveBeenCalledWith("classic");
  });

  it("restore-only: a failed restoration says so, re-reads iOS and allows a retry", async () => {
    theme = { status: "unavailable" };
    device = { supported: true, current: "christmas" };
    apply.mockResolvedValue({ ok: false, reason: "failed" });
    render(<HomeScreenIcon restoreOnly />);
    const button = await within(await screen.findByRole("article", { name: "Classic icon" })).findByRole("button");
    await act(async () => button.click());
    expect(screen.getByRole("alert")).toHaveTextContent("We couldn't change the Home Screen icon. Please try again.");
    expect(readIcon).toHaveBeenCalledTimes(2);
    expect(within(option("Christmas icon")).getByText("On this device")).toBeInTheDocument();
    expect(within(option("Classic icon")).getByRole("button", { name: "Use Classic icon" })).toBeEnabled();
  });

  it("an icon this build doesn't recognise: says 'a seasonal icon', offers only Classic", async () => {
    theme = { status: "unavailable" };
    device = { supported: true, current: "unknown" };
    render(<HomeScreenIcon restoreOnly />);
    expect(await screen.findByRole("note")).toHaveTextContent("your Home Screen icon is still a seasonal icon.");
    expect(screen.getAllByRole("article")).toHaveLength(1);
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["Use Classic icon"]);
  });

  it("renders nothing when the native read fails", async () => {
    theme = { status: "unavailable" };
    device = null;
    const { container } = render(<HomeScreenIcon restoreOnly />);
    await waitFor(() => expect(readIcon).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("restore-only shows nothing when the device already has the Classic icon", async () => {
    theme = { status: "unavailable" };
    const { container } = render(<HomeScreenIcon restoreOnly />);
    await waitFor(() => expect(readIcon).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  it("restore-only never offers Christmas, even to an eligible person", async () => {
    device = { supported: true, current: "unknown" };
    render(<HomeScreenIcon restoreOnly />);
    await screen.findByRole("heading", { name: "Home Screen icon" });
    expect(screen.getAllByRole("article").map((a) => a.getAttribute("aria-labelledby"))).toEqual(["app-themes-icon-classic-name"]);
    expect(screen.queryByRole("button", { name: "Use Christmas icon" })).not.toBeInTheDocument();
  });
});

describe("Home Screen icon — never automatic", () => {
  it("changes nothing on mount, re-render, Home or account switch, logout, expiry or the feature switching off", async () => {
    device = { supported: true, current: "christmas" };
    const view = render(<HomeScreenIcon />);
    await screen.findByRole("heading", { name: "Home Screen icon" });
    for (const next of [
      { ...CLASSIC, homeId: "home-2", entitled: false }, // Home switch to an ineligible Home
      { ...ELIGIBLE, status: "expired" as const }, // expiry
      { status: "unavailable" as const }, // App Themes switched off
      { status: "inactive" as const }, // signed out / another account
    ]) {
      theme = next;
      view.rerender(<HomeScreenIcon />);
    }
    expect(apply).not.toHaveBeenCalled();
  });

  it("only the Home Screen icon section can ask iOS to change the icon", () => {
    const root = join(__dirname, "..", "..");
    const files = (dir: string): string[] =>
      readdirSync(dir).flatMap((name) => {
        const path = join(dir, name);
        if (["node_modules", ".next", "test-results", "public"].includes(name)) return [];
        return statSync(path).isDirectory() ? files(path) : /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : [];
      });
    const callers = [...files(join(root, "app")), ...files(join(root, "components"))]
      .filter((file) => readFileSync(file, "utf8").includes("applyNativeAppIcon"))
      .map((file) => file.slice(root.length + 1).replace(/\\/g, "/"))
      .sort();
    expect(callers).toEqual(["components/native-app-icon.ts", "components/themes/home-screen-icon.tsx"]);
  });
});

describe("Home Screen icon — operation and session safety", () => {
  it("once eligibility expires, Christmas can no longer be started", async () => {
    const view = render(<HomeScreenIcon />);
    await screen.findByRole("button", { name: "Use Christmas icon" });
    theme = { ...ELIGIBLE, status: "expired" };
    view.rerender(<HomeScreenIcon />);
    expect(screen.queryByRole("button", { name: "Use Christmas icon" })).not.toBeInTheDocument();
    expect(apply).not.toHaveBeenCalled();
  });

  it("an accepted change is not presented as cancellable", async () => {
    let finish!: (result: NativeIconResult) => void;
    apply.mockReturnValue(new Promise((resolve) => (finish = resolve)));
    render(<HomeScreenIcon />);
    const button = await screen.findByRole("button", { name: "Use Christmas icon" });
    await act(async () => button.click());
    expect(screen.queryByRole("button", { name: /cancel|stop|undo/i })).not.toBeInTheDocument();
    expect(screen.getAllByRole("button").every((b) => (b as HTMLButtonElement).disabled)).toBe(true);
    await act(async () => finish({ ok: true, changed: true, state: { supported: true, current: "christmas" } }));
  });

  it.each([
    ["an account switch", { ...CLASSIC, entitled: false, selectedTheme: null, homeId: "home-other" }],
    ["a Home switch to a Home without Christmas", { ...CLASSIC, entitled: false, homeId: "home-2" }],
  ])("%s during a change: the late answer only updates the device icon; the new session decides what is offered", async (_label, next) => {
    let finish!: (result: NativeIconResult) => void;
    apply.mockReturnValue(new Promise((resolve) => (finish = resolve)));
    const update = vi.fn();
    theme = { ...ELIGIBLE, homeId: "home-1", update };
    const view = render(<HomeScreenIcon />);
    const button = await screen.findByRole("button", { name: "Use Christmas icon" });
    await act(async () => button.click());
    theme = { ...next, update };
    view.rerender(<HomeScreenIcon />);
    await act(async () => finish({ ok: true, changed: true, state: { supported: true, current: "christmas" } }));
    // iOS applied Christmas: shown accurately, never offered again in this session.
    expect(within(option("Christmas icon")).getByText("On this device")).toBeInTheDocument();
    expect(within(option("Christmas icon")).queryByRole("button")).not.toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent("your Home Screen icon is still Christmas");
    // No preference or in-app theme was touched.
    expect(update).not.toHaveBeenCalled();
    expect(apply).toHaveBeenCalledTimes(1);
  });

  it("a late answer after leaving the page changes nothing and throws nothing", async () => {
    let finish!: (result: NativeIconResult) => void;
    apply.mockReturnValue(new Promise((resolve) => (finish = resolve)));
    const view = render(<HomeScreenIcon />);
    const button = await screen.findByRole("button", { name: "Use Christmas icon" });
    await act(async () => button.click());
    view.unmount();
    await act(async () => finish({ ok: false, reason: "failed" }));
    expect(readIcon).toHaveBeenCalledTimes(1); // no re-read for a page that has gone
  });
});
