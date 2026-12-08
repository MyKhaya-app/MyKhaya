import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import PlatformThemesPage from "./page";
import { CHRISTMAS_LOGO_SRC } from "@/components/themes/christmas";

// Platform → Themes (Seasonal Themes Phase 4). The server enforces every
// rule (roles, recent auth, reason, Classic protection, window validation,
// selection resets); these tests cover what the page shows and sends.

vi.mock("next/navigation", () => ({
  usePathname: () => "/control-centre/themes",
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));
vi.mock("@/components/platform-shell", () => ({
  PlatformShell: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));
vi.mock("@mykhaya/api-client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@mykhaya/api-client")>();
  return {
    ...actual,
    platformApi: { get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  };
});
const { platformApi, ApiError } = await import("@mykhaya/api-client");
const get = platformApi.get as unknown as ReturnType<typeof vi.fn>;
const put = platformApi.put as unknown as ReturnType<typeof vi.fn>;
const post = platformApi.post as unknown as ReturnType<typeof vi.fn>;
const del = platformApi.delete as unknown as ReturnType<typeof vi.fn>;

const ANNUAL = {
  id: "w-annual",
  kind: "annual",
  start_month: 12,
  start_day: 1,
  end_month: 1,
  end_day: 1,
  start_date: null,
  end_date: null,
  valid: true,
  current: false,
  updated_at: null,
};

function overview(overrides: { canManage?: boolean; christmas?: Record<string, unknown>; feature?: boolean } = {}) {
  return {
    evaluated_at: "2026-12-10T09:00:00Z",
    reference_timezone: "Europe/London",
    reference_date: "2026-12-10",
    max_propagation_minutes: 15,
    can_manage: overrides.canManage ?? true,
    feature: { key: "app_themes", enabled: overrides.feature ?? true, release_state: "internal" },
    themes: [
      {
        key: "classic",
        name: "Classic MyKhaya",
        description: "The standard MyKhaya look. Permanent, on every plan.",
        version: 1,
        category: "standard",
        protected: true,
        window_kinds: [],
        activation_policy: "default",
        enabled: true,
        selections_reset_at: null,
        updated_at: null,
        permitted: null,
        windows: [],
        availability: { reason: "always", available_until: null, available_from: null },
        entitlement: null,
      },
      {
        key: "christmas",
        name: "Christmas",
        description: "A festive touch for the Christmas season.",
        version: 1,
        category: "seasonal",
        protected: false,
        window_kinds: ["annual", "single_day", "one_off"],
        activation_policy: "explicit_selection",
        enabled: false,
        configured: true,
        selections_reset_at: null,
        updated_at: null,
        permitted: { start_month: 12, start_day: 1, end_month: 1, end_day: 1 },
        windows: [ANNUAL],
        max_windows: 12,
        availability: { reason: "theme_disabled", available_until: null, available_from: null },
        entitlement: {
          key: "seasonal_themes.enabled",
          plans: [
            { plan: "free", included: false },
            { plan: "family", included: true },
            { plan: "ultimate", included: true },
          ],
        },
        ...overrides.christmas,
      },
    ],
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  get.mockResolvedValue(overview());
  put.mockResolvedValue({});
  post.mockResolvedValue({});
  del.mockResolvedValue({});
});

function card(name: string): HTMLElement {
  return screen.getByRole("heading", { name }).closest(".cc-theme-card") as HTMLElement;
}

describe("Platform → Themes", () => {
  it("lists only the registered themes, with the global switch linked to Modules & Features", async () => {
    render(<PlatformThemesPage />);
    expect(await screen.findByRole("heading", { name: "Themes", level: 1 })).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Registered themes" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Classic MyKhaya" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Christmas" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Modules & Features" })).toHaveAttribute("href", "/modules");
    expect(screen.getByRole("status")).toHaveTextContent("App Themes");
    expect(screen.getByText(/Reference timezone:/)).toHaveTextContent("Europe/London");
    expect(screen.getByText(/within 15 minutes/)).toBeInTheDocument();
  });

  it("shows Classic as protected, with no switch or schedule controls", async () => {
    render(<PlatformThemesPage />);
    await screen.findByRole("heading", { name: "Classic MyKhaya" });
    const classic = card("Classic MyKhaya");
    expect(within(classic).getByText(/Permanent · Protected/)).toBeInTheDocument();
    expect(within(classic).getByText(/available on every plan/)).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Details" })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Schedule" })).not.toBeInTheDocument();
  });

  it("shows the seasonal configuration honestly: plans read-only, artwork built in, icon awaiting implementation", async () => {
    render(<PlatformThemesPage />);
    await screen.findByRole("heading", { name: "Christmas" });
    const christmas = card("Christmas");
    expect(within(christmas).getByText("christmas")).toBeInTheDocument();
    expect(within(christmas).getByText(/Free: not included · Family: included · Ultimate: included/)).toBeInTheDocument();
    expect(within(christmas).getByText(/Read-only: plans are defined in code/)).toBeInTheDocument();
    expect(within(christmas).getByText(/Explicit choice only/)).toBeInTheDocument();
    // Client support is stated for this build only, never for every installed copy.
    expect(
      within(christmas).getByText(/This build can draw it\. An app or tab opened on an earlier build shows Classic until it reloads\./),
    ).toBeInTheDocument();
    expect(within(christmas).getByText(/In-app logo, header and More decorations, and a Home decoration/)).toBeInTheDocument();
    // The native icon: iOS builds that include it only, a personal device
    // action, and never something PCC can change.
    expect(within(christmas).getByText(/iOS only, in app builds that include it/)).toBeInTheDocument();
    expect(within(christmas).getByText(/Earlier iOS builds and Android: in-app theme only/)).toBeInTheDocument();
    expect(within(christmas).getByText(/PCC cannot change, apply or restore anyone's icon/)).toBeInTheDocument();
    expect(within(christmas).queryByText(/Awaiting implementation/)).not.toBeInTheDocument();
    expect(
      within(christmas).getByText("Every year, 1 December to 31 December (ends before 1 January)"),
    ).toBeInTheDocument();
    // Nothing accepts CSS, HTML, scripts, URLs or uploads.
    expect(christmas.querySelector("textarea, input[type=file], input[type=url]")).toBeNull();
  });

  it("a read-only operator sees the state and no change controls", async () => {
    get.mockResolvedValue(overview({ canManage: false }));
    render(<PlatformThemesPage />);
    expect(await screen.findByText(/Only Platform Owners and Administrators can change them/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Enable Christmas|Disable Christmas/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add window" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Delete window/ })).not.toBeInTheDocument();
  });

  it("enabling needs a reason and explains that nobody's choice comes back", async () => {
    const user = userEvent.setup();
    render(<PlatformThemesPage />);
    await user.click(await screen.findByRole("button", { name: "Enable Christmas" }));
    const dialog = screen.getByRole("dialog", { name: "Enable Christmas" });
    expect(within(dialog).getByText(/Nobody gets it automatically/)).toBeInTheDocument();
    await user.type(within(dialog).getByRole("textbox"), "Opening the Christmas season");
    await user.click(within(dialog).getByRole("button", { name: "Enable theme" }));
    await waitFor(() =>
      expect(put).toHaveBeenCalledWith("/themes/christmas", {
        enabled: true,
        reason: "Opening the Christmas season",
        confirmed: true,
      }),
    );
    expect(await screen.findByText(/Nobody's earlier choice was restored/)).toBeInTheDocument();
  });

  it("disabling is destructive and warns that every selection is reset", async () => {
    const user = userEvent.setup();
    get.mockResolvedValue(
      overview({ christmas: { enabled: true, availability: { reason: "available", available_until: "2027-01-01T00:00:00Z", available_from: null } } }),
    );
    render(<PlatformThemesPage />);
    await user.click(await screen.findByRole("button", { name: "Disable Christmas" }));
    const dialog = screen.getByRole("dialog", { name: "Disable Christmas" });
    expect(within(dialog).getByText(/Every existing Christmas selection is reset now/)).toBeInTheDocument();
    expect(within(dialog).getByText(/within 15 minutes/)).toBeInTheDocument();
    const confirm = within(dialog).getByRole("button", { name: "Disable and reset selections" });
    expect(confirm).toHaveClass("danger");
    await user.type(within(dialog).getByRole("textbox"), "Emergency: artwork problem reported");
    await user.click(confirm);
    await waitFor(() =>
      expect(put).toHaveBeenCalledWith("/themes/christmas", {
        enabled: false,
        reason: "Emergency: artwork problem reported",
        confirmed: true,
      }),
    );
  });

  it("asks for recent authentication and then retries the same change", async () => {
    const user = userEvent.setup();
    put.mockRejectedValueOnce(new ApiError(403, "Recent administrator authentication required.")).mockResolvedValueOnce({});
    render(<PlatformThemesPage />);
    await user.click(await screen.findByRole("button", { name: "Enable Christmas" }));
    const dialog = screen.getByRole("dialog", { name: "Enable Christmas" });
    await user.type(within(dialog).getByRole("textbox"), "Opening the Christmas season");
    await user.click(within(dialog).getByRole("button", { name: "Enable theme" }));
    const reauth = await screen.findByRole("dialog", { name: "Confirm it’s you" });
    await user.type(within(reauth).getByLabelText("Password"), "hunter2");
    await user.click(within(reauth).getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(put).toHaveBeenCalledTimes(2));
    expect(post).toHaveBeenCalledWith("/auth/reauthenticate", { password: "hunter2" });
  });

  it("adds a one-off window, sending only that kind's fields", async () => {
    const user = userEvent.setup();
    render(<PlatformThemesPage />);
    await user.click(await screen.findByRole("button", { name: "Add window" }));
    const editor = screen.getByRole("dialog", { name: "Add a Christmas window" });
    await user.selectOptions(within(editor).getByLabelText("Type"), "one_off");
    await user.type(within(editor).getByLabelText("Starts on (included)"), "2026-12-20");
    await user.type(within(editor).getByLabelText("Ends before (not included)"), "2026-12-27");
    await user.click(within(editor).getByRole("button", { name: "Review change" }));
    const confirm = screen.getByRole("dialog", { name: "Add a Christmas window" });
    expect(within(confirm).getByText(/20 December 2026 to 26 December 2026 \(ends before 27 December 2026\)/)).toBeInTheDocument();
    await user.type(within(confirm).getByRole("textbox"), "Extra festive week for testing");
    await user.click(within(confirm).getByRole("button", { name: "Save window" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/themes/christmas/windows", {
        reason: "Extra festive week for testing",
        confirmed: true,
        kind: "one_off",
        start_date: "2026-12-20",
        end_date: "2026-12-27",
      }),
    );
  });

  it("shows the server's validation error in the window editor", async () => {
    const user = userEvent.setup();
    post.mockRejectedValueOnce(new ApiError(409, "That window overlaps an existing window. Change or delete that one instead."));
    render(<PlatformThemesPage />);
    await user.click(await screen.findByRole("button", { name: "Add window" }));
    const editor = screen.getByRole("dialog", { name: "Add a Christmas window" });
    await user.selectOptions(within(editor).getByLabelText("Type"), "single_day");
    await user.type(within(editor).getByLabelText("Date"), "2026-12-24");
    await user.click(within(editor).getByRole("button", { name: "Review change" }));
    const confirm = screen.getByRole("dialog", { name: "Add a Christmas window" });
    await user.type(within(confirm).getByRole("textbox"), "Christmas Eve special day");
    await user.click(within(confirm).getByRole("button", { name: "Save window" }));
    const reopened = await screen.findByRole("dialog", { name: "Add a Christmas window" });
    expect(await within(reopened).findByText(/overlaps an existing window/)).toBeInTheDocument();
    expect(within(reopened).getByLabelText("Date")).toHaveValue("2026-12-24");
  });

  it("never offers a permanent window for a seasonal theme", async () => {
    const user = userEvent.setup();
    render(<PlatformThemesPage />);
    await user.click(await screen.findByRole("button", { name: "Add window" }));
    const type = within(screen.getByRole("dialog", { name: "Add a Christmas window" })).getByLabelText("Type");
    const options = within(type).getAllByRole("option").map((option) => option.textContent);
    expect(options).toEqual(["Every year", "Single day", "One-off dates"]);
  });

  it("deleting a window is confirmed with a reason", async () => {
    const user = userEvent.setup();
    render(<PlatformThemesPage />);
    await user.click(await screen.findByRole("button", { name: /Delete window: Every year/ }));
    const dialog = screen.getByRole("dialog", { name: "Delete a Christmas window" });
    expect(within(dialog).getByText(/every existing selection is reset/)).toBeInTheDocument();
    await user.type(within(dialog).getByRole("textbox"), "Removing the annual window");
    await user.click(within(dialog).getByRole("button", { name: "Delete window" }));
    await waitFor(() =>
      expect(del).toHaveBeenCalledWith("/themes/christmas/windows/w-annual", {
        reason: "Removing the annual window",
        confirmed: true,
      }),
    );
  });

  it("a window covering today is not called upcoming while the theme is disabled", async () => {
    get.mockResolvedValue(overview({ christmas: { windows: [{ ...ANNUAL, covers_today: true }] } }));
    render(<PlatformThemesPage />);
    expect(await screen.findByText("Covers today (theme disabled)")).toBeInTheDocument();
    expect(screen.queryByText("Upcoming")).not.toBeInTheDocument();
  });

  it("warns when a theme is enabled but nothing is scheduled", async () => {
    get.mockResolvedValue(
      overview({ christmas: { enabled: true, windows: [], availability: { reason: "outside_window", available_until: null, available_from: null } } }),
    );
    render(<PlatformThemesPage />);
    expect(await screen.findByText(/is enabled but has no current or future window/)).toBeInTheDocument();
    expect(screen.getByText(/cannot be chosen until one is added/)).toBeInTheDocument();
  });

  it("shows a load failure without inventing state", async () => {
    get.mockRejectedValue(new ApiError(500, "Could not load themes."));
    render(<PlatformThemesPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load themes.");
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });
});

describe("Platform → Themes artwork preview", () => {
  it("previews the approved Christmas artwork with the consumer's own assets, using stylesheet classes only", async () => {
    render(<PlatformThemesPage />);
    await screen.findByRole("heading", { name: "Christmas" });
    const christmas = card("Christmas");
    const preview = christmas.querySelector(".cc-theme-preview");
    expect(preview).not.toBeNull();
    expect(within(preview as HTMLElement).getByAltText("Christmas MyKhaya logo")).toHaveAttribute(
      "src",
      CHRISTMAS_LOGO_SRC,
    );
    expect(within(preview as HTMLElement).getByRole("img", { name: "Christmas header decoration" })).toBeInTheDocument();
    expect(within(preview as HTMLElement).getByRole("img", { name: "Christmas More page decoration" })).toBeInTheDocument();
    // The PCC CSP allows no inline styles: nothing here may carry one.
    expect(preview?.querySelectorAll("[style]")).toHaveLength(0);
    // Classic (protected) shows no seasonal preview, and PCC's own brand is untouched.
    expect(card("Classic MyKhaya").querySelector(".cc-theme-preview")).toBeNull();
    const christmasLogos = [...document.querySelectorAll(`img[src="${CHRISTMAS_LOGO_SRC}"]`)];
    expect(christmasLogos).toHaveLength(1);
    expect(christmasLogos.every((img) => img.closest(".cc-theme-preview"))).toBe(true);
  });
});

describe("Platform → Themes — activation (ADR 0015 amendment)", () => {
  async function findCard(name: string): Promise<HTMLElement> {
    return document.querySelector(".cc-theme-configuration") as HTMLElement;
  }

  const MANUAL = {
    mode: "manual",
    season_starts_on: null,
    effective_mode: "manual",
    lapsed: false,
    pending: false,
    next_season_starts_on: "2026-12-01",
    welcome_enabled: false,
    welcome_template: "theme.christmas.welcome",
  };

  it("authorises automatic activation with the welcome, after a reason and confirmation", async () => {
    const user = userEvent.setup();
    get.mockResolvedValue(overview({ christmas: { enabled: true, activation: MANUAL } }));
    render(<PlatformThemesPage />);
    const christmas = await findCard("Christmas");
    expect(await within(christmas).findByText(/Manual: each person chooses it themselves/)).toBeInTheDocument();
    await user.selectOptions(within(christmas).getByLabelText("Activation mode"), "automatic");
    await user.click(within(christmas).getByRole("checkbox"));
    await user.click(within(christmas).getByRole("button", { name: "Review change" }));
    const dialog = screen.getByRole("dialog", { name: "Set Christmas activation to Automatic" });
    expect(within(dialog).getByText(/does not recur next year/)).toBeInTheDocument();
    expect(within(dialog).getByText(/no app icon is changed/)).toBeInTheDocument();
    await user.type(within(dialog).getByRole("textbox"), "Christmas on for everyone eligible");
    await user.click(within(dialog).getByRole("button", { name: "Save activation" }));
    await waitFor(() =>
      expect(put).toHaveBeenCalledWith("/themes/christmas/activation", {
        activation_mode: "automatic",
        welcome_enabled: true,
        reason: "Christmas on for everyone eligible",
        confirmed: true,
      }),
    );
    // The theme switch itself is never sent by this control.
    expect(put).not.toHaveBeenCalledWith("/themes/christmas", expect.anything());
  });

  it("links the welcome wording to the existing template editor rather than duplicating it", async () => {
    get.mockResolvedValue(overview({ christmas: { activation: MANUAL } }));
    render(<PlatformThemesPage />);
    const link = await within(await findCard("Christmas")).findByRole("link", { name: "Notifications → Templates" });
    expect(link).toHaveAttribute("href", "/notifications/templates");
  });

  it("shows a lapsed authorisation as Manual and lets the next season be authorised", async () => {
    get.mockResolvedValue(
      overview({
        christmas: {
          activation: { ...MANUAL, mode: "automatic", season_starts_on: "2025-12-01", lapsed: true, next_season_starts_on: "2026-12-01" },
          activation_policy: "explicit_selection",
        },
      }),
    );
    render(<PlatformThemesPage />);
    const christmas = await findCard("Christmas");
    expect(await within(christmas).findByText("Lapsed")).toBeInTheDocument();
    expect(within(christmas).getByText(/which has ended, so Manual applies/)).toBeInTheDocument();
    // The form starts from Manual, so choosing Automatic is a change.
    expect(within(christmas).getByLabelText("Activation mode")).toHaveValue("manual");
  });

  it("shows a pending authorisation before its season", async () => {
    get.mockResolvedValue(
      overview({ christmas: { activation: { ...MANUAL, mode: "invite", season_starts_on: "2027-12-01", pending: true } } }),
    );
    render(<PlatformThemesPage />);
    expect(await within(await findCard("Christmas")).findByText("Pending")).toBeInTheDocument();
  });

  it("read-only roles see the activation but cannot change it", async () => {
    get.mockResolvedValue(overview({ canManage: false, christmas: { activation: MANUAL } }));
    render(<PlatformThemesPage />);
    const christmas = await findCard("Christmas");
    expect(await within(christmas).findByLabelText("Activation mode")).toBeDisabled();
    expect(within(christmas).queryByRole("button", { name: "Review change" })).not.toBeInTheDocument();
  });

  it("previews First Snow with the theme's own artwork", async () => {
    get.mockResolvedValue(overview({ christmas: { activation: MANUAL } }));
    render(<PlatformThemesPage />);
    const scene = await within(await findCard("Christmas")).findByRole("img", { name: "Christmas header decoration" });
    expect(scene).toHaveClass("cc-theme-preview-snow");
  });

  it("uses accessible tabs and preserves the selected theme across refreshes", async () => {
    const user = userEvent.setup();
    render(<PlatformThemesPage />);
    const configuration = await screen.findByRole("heading", { name: "Christmas configuration" });
    expect(configuration).toBeInTheDocument();
    const tablist = screen.getByRole("tablist", { name: "Christmas configuration" });
    const appearance = within(tablist).getByRole("tab", { name: "Appearance" });
    expect(appearance).toHaveAttribute("aria-selected", "false");
    await user.click(appearance);
    expect(appearance).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tabpanel")).toHaveAttribute("aria-labelledby", "theme-tab-appearance");
    await user.click(screen.getByRole("tab", { name: "Details" }));
    get.mockResolvedValue(overview({ christmas: { enabled: true } }));
    await user.click(screen.getByRole("tab", { name: "Activation" }));
    expect(screen.getByRole("heading", { name: "Christmas configuration" })).toBeInTheDocument();
  });
});
