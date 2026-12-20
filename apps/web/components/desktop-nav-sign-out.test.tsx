// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

// At 1280px and wider in the browser the profile menu opens from the rail's
// member card instead of the header avatar. Sign out there must behave
// exactly as the released header's (app-header.test.tsx): the same transport
// split, the same session clearing and the same failure handling.

const push = vi.fn();
vi.mock("next/navigation", () => ({
  usePathname: () => "/home",
  useRouter: () => ({ push, replace: vi.fn() }),
}));
vi.mock("@mykhaya/api-client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@mykhaya/api-client")>();
  return { ...actual, api: { ...actual.api, post: vi.fn().mockResolvedValue(undefined) } };
});
let nativeShell = false;
vi.mock("./native-runtime", () => ({ isNativeShell: () => nativeShell }));
const nativeLogout = vi.fn<() => Promise<void>>();
vi.mock("./native-auth", () => ({ nativeLogout: () => nativeLogout() }));
const clearSession = vi.fn();
vi.mock("./auth-provider", () => ({ useAuth: () => ({ clearSession }) }));
vi.mock("./use-desktop-shell", () => ({ useWideDesktopShellActive: () => true, useDesktopShellActive: () => true }));
vi.mock("./themes/app-theme", () => ({ useThemePresentation: () => ({ logoSrc: undefined }) }));
vi.mock("./around-house-actions", () => ({ useAroundHouseActions: () => [] }));
vi.mock("./use-due-nudge-count", () => ({ useDueNudgeCount: () => null }));

const { api } = await import("@mykhaya/api-client");
const { DesktopNav } = await import("./desktop-nav");

const user = {
  id: "u1",
  email: "member@example.com",
  display_name: "Test Member",
  email_verified: true,
  birth_month: null,
  birth_day: null,
  birth_year: null,
  avatar_version: null,
  principal_type: "adult",
} as const;

beforeEach(() => {
  vi.clearAllMocks();
  nativeShell = false;
  nativeLogout.mockResolvedValue(undefined);
});

async function signOutFromMemberCard() {
  render(<DesktopNav principalType="adult" user={user} />);
  const typist = userEvent.setup();
  await typist.click(screen.getByRole("button", { name: /open profile menu for test member/i }));
  await typist.click(await screen.findByRole("button", { name: /^sign out$/i }));
}

describe("DesktopNav member card — sign out", () => {
  it("browser: revokes the cookie session via /auth/logout, clears the session and goes to /login", async () => {
    await signOutFromMemberCard();

    expect(api.post).toHaveBeenCalledWith("/auth/logout", {});
    expect(nativeLogout).not.toHaveBeenCalled();
    await waitFor(() => expect(clearSession).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/login"));
    await waitFor(() => expect(screen.queryByRole("button", { name: /^sign out$/i })).toBeNull());
  });

  it("uses nativeLogout, never the cookie endpoint, if ever rendered in the native shell", async () => {
    nativeShell = true;
    await signOutFromMemberCard();

    expect(nativeLogout).toHaveBeenCalledTimes(1);
    expect(api.post).not.toHaveBeenCalledWith("/auth/logout", expect.anything());
    await waitFor(() => expect(push).toHaveBeenCalledWith("/login"));
  });

  it("keeps the user signed in and the menu open with a safe error when logout fails", async () => {
    (api.post as ReturnType<typeof vi.fn>).mockRejectedValueOnce(new Error("network down"));
    await signOutFromMemberCard();

    expect(await screen.findByRole("alert")).toHaveTextContent(/sign out failed/i);
    expect(clearSession).not.toHaveBeenCalled();
    expect(push).not.toHaveBeenCalledWith("/login");
    expect(screen.getByRole("button", { name: /^sign out$/i })).toBeInTheDocument();
  });
});
