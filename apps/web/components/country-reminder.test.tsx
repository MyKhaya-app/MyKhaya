import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const { dismissCountryReminder, authState } = vi.hoisted(() => ({
  dismissCountryReminder: vi.fn(),
  authState: { value: null as unknown },
}));

vi.mock("@mykhaya/api-client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@mykhaya/api-client")>();
  return { ...actual, api: { ...actual.api, dismissCountryReminder } };
});
vi.mock("./auth-provider", () => ({ useOptionalAuth: () => authState.value }));

import { CountryReminder } from "./country-reminder";

function signedIn(user: Record<string, unknown>) {
  authState.value = { user: { id: "u1", principal_type: "adult", ...user } };
}

describe("CountryReminder (D-28 as amended)", () => {
  beforeEach(() => {
    dismissCountryReminder.mockReset();
    dismissCountryReminder.mockResolvedValue({});
    authState.value = null;
  });

  it("shows once for an adult without a country and links to Profile", () => {
    signedIn({ country_code: null, country_reminder_due: true });
    render(<CountryReminder />);
    expect(screen.getByRole("heading", { name: /Add your country or region/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Choose country" })).toHaveAttribute("href", "/settings/profile");
  });

  it("dismisses server-side and disappears", async () => {
    signedIn({ country_code: null, country_reminder_due: true });
    const user = userEvent.setup();
    render(<CountryReminder />);
    await user.click(screen.getByRole("button", { name: "Not now" }));
    expect(dismissCountryReminder).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("heading", { name: /Add your country or region/ })).not.toBeInTheDocument();
  });

  it.each([
    ["not due", { country_code: null, country_reminder_due: false }],
    ["has a country", { country_code: "GB", country_reminder_due: false }],
    ["managed child", { principal_type: "managed_child", country_reminder_due: true }],
    ["older API", { country_code: null }],
  ])("renders nothing when %s", (_label, user) => {
    signedIn(user);
    const { container } = render(<CountryReminder />);
    expect(container).toBeEmptyDOMElement();
  });

  it("renders nothing outside the signed-in app", () => {
    const { container } = render(<CountryReminder />);
    expect(container).toBeEmptyDOMElement();
  });
});
