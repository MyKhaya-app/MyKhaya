import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Register from "./page";
import { socialRegistrationStartUrl } from "./registration-urls";

const { push, post, publicLegalDocuments, publicSignupState, authProviders, nativeRegister, nativeShellState, searchParams } = vi.hoisted(() => ({
  push: vi.fn(),
  post: vi.fn(),
  publicLegalDocuments: vi.fn(),
  publicSignupState: vi.fn(),
  authProviders: vi.fn(),
  nativeRegister: vi.fn(),
  nativeShellState: { value: false },
  searchParams: { value: "" },
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push }),
  useSearchParams: () => new URLSearchParams(searchParams.value),
}));

vi.mock("@/components/native-runtime", () => ({
  isNativeShell: () => nativeShellState.value,
  nativePlatform: () => "ios",
}));

vi.mock("@/components/native-auth", () => ({
  nativeRegister,
}));

vi.mock("@mykhaya/api-client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@mykhaya/api-client")>();
  return {
    ...actual,
    api: {
      ...actual.api,
      post,
      publicLegalDocuments,
      publicSignupState,
      authProviders,
    },
  };
});

beforeEach(() => {
  vi.clearAllMocks();
  nativeShellState.value = false;
  searchParams.value = "";
  nativeRegister.mockResolvedValue({ message: "Check your inbox.", verification_required: true });
  post.mockResolvedValue({ message: "Check your inbox.", verification_required: true });
  publicLegalDocuments.mockResolvedValue([]);
  publicSignupState.mockResolvedValue({
    signup_mode: "normal",
    registration_open: true,
    invitation_required: false,
    normal_signup_available: true,
    beta_joining_available: false,
    waitlist_available: false,
    joinable_count: null,
  });
  authProviders.mockResolvedValue({ providers: [] });
});

const termsDocument = {
  key: "terms_nov26",
  purpose: "terms",
  display_name: "MyKhaya Terms & Conditions",
  scope: "global",
  audience: "adult",
  action_verb: "accept",
  acceptance_required: true,
  current_version: "1.0",
  current_version_id: "terms-v1",
};

const betaTermsDocument = {
  key: "founding_beta_terms",
  purpose: "founding_beta_terms",
  display_name: "Founding Beta Terms",
  scope: "founding_beta",
  audience: "adult",
  action_verb: "accept",
  acceptance_required: true,
  current_version: "1.1",
  current_version_id: "beta-v1",
};

const informationalDocuments = [
  {
    key: "privacy",
    purpose: "privacy",
    display_name: "Privacy Notice",
    scope: "global",
    audience: "adult",
    action_verb: "acknowledge",
    acceptance_required: false,
    current_version: "1.0",
    current_version_id: "privacy-v1",
  },
  {
    key: "children_privacy",
    purpose: "children_privacy",
    display_name: "Family & Children's Privacy Notice",
    scope: "global",
    audience: "adult",
    action_verb: "acknowledge",
    acceptance_required: false,
    current_version: "1.0",
    current_version_id: "children-v1",
  },
  {
    key: "cookies",
    purpose: "cookies",
    display_name: "Cookie Policy",
    scope: "global",
    audience: "adult",
    action_verb: "acknowledge",
    acceptance_required: false,
    current_version: "1.0",
    current_version_id: "cookies-v1",
  },
];

async function submitRegistration() {
  const user = userEvent.setup();
  render(<Register />);
  await user.type(screen.getByLabelText("Your name"), "New User");
  await user.type(screen.getByLabelText("Email"), "new@example.com");
  await user.type(
    screen.getByLabelText("Password", { exact: false, selector: 'input[name="password"]' }),
    "correct horse battery staple",
  );
  await user.type(screen.getByLabelText("Confirm password"), "correct horse battery staple");
  await user.click(screen.getByRole("button", { name: "Create account" }));
}

describe("registration transport", () => {
  it("uses the native unauthenticated registration path when the shell has no session", async () => {
    nativeShellState.value = true;
    await submitRegistration();

    await waitFor(() => expect(nativeRegister).toHaveBeenCalled());
    expect(post).not.toHaveBeenCalledWith("/auth/register", expect.anything());
    expect(push).toHaveBeenCalledWith("/verify-email");
  });

  it("keeps browser registration on the cookie transport", async () => {
    await submitRegistration();

    await waitFor(() => expect(post).toHaveBeenCalledWith("/auth/register", expect.objectContaining({
      email: "new@example.com",
      display_name: "New User",
    })));
    expect(nativeRegister).not.toHaveBeenCalled();
    expect(push).toHaveBeenCalledWith("/verify-email");
  });
});

describe("social registration OAuth start paths", () => {
  beforeEach(() => {
    authProviders.mockResolvedValue({
      providers: [
        { provider: "apple", enabled: true },
        { provider: "google", enabled: true },
      ],
    });
  });

  it.each([
    ["Apple", "apple"],
    ["Google", "google"],
  ])("uses the auth-prefixed %s OAuth route for standard registration", async (_label, provider) => {
    expect(socialRegistrationStartUrl(provider as "apple" | "google", "/register")).toBe(
      `/api/v1/auth/${provider}/start?next_path=%2Fregister`,
    );
  });

  it.each([
    ["Apple", "apple"],
    ["Google", "google"],
  ])("preserves Beta context on the %s OAuth route", async (_label, provider) => {
    const token = "i".repeat(40);
    expect(
      socialRegistrationStartUrl(
        provider as "apple" | "google",
        `/register?beta=1&beta_invitation=${token}`,
      ),
    ).toBe(
      `/api/v1/auth/${provider}/start?next_path=${encodeURIComponent(`/register?beta=1&beta_invitation=${token}`)}`,
    );
  });
});

describe("Founding Beta registration availability", () => {
  it("shows an explicit closed-registration experience instead of an account form", async () => {
    publicSignupState.mockResolvedValue({
      signup_mode: "closed",
      registration_open: false,
      invitation_required: false,
      normal_signup_available: false,
      beta_joining_available: false,
      waitlist_available: false,
      joinable_count: null,
    });
    render(<Register />);

    expect(await screen.findByRole("heading", { name: "Registration is currently closed" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Create account" })).not.toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Sign in" })[0]).toHaveAttribute("href", "/login");
  });

  it("keeps the normal Beta registration form open for an invitation while general registration is closed", async () => {
    searchParams.value = "beta=1&beta_invitation=invitation-token";
    publicSignupState.mockResolvedValue({
      signup_mode: "closed",
      registration_open: false,
      invitation_required: false,
      normal_signup_available: false,
      beta_joining_available: false,
      waitlist_available: false,
      joinable_count: null,
    });
    render(<Register />);

    expect(await screen.findByRole("button", { name: "Create account and continue" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Registration is currently closed" })).not.toBeInTheDocument();
  });

  it("shows Beta registration when Beta joining is available in beta-only mode", async () => {
    searchParams.value = "beta=1";
    publicSignupState.mockResolvedValue({
      signup_mode: "beta_only",
      registration_open: true,
      invitation_required: false,
      normal_signup_available: false,
      beta_joining_available: true,
      waitlist_available: false,
      joinable_count: 4,
      beta_terms_version: "2026-01",
    });
    render(<Register />);

    // Phone card (benefits) and the wide one-line summary are both rendered;
    // CSS shows one per layout.
    expect(await screen.findByRole("region", { name: "Founding Beta" })).toBeInTheDocument();
    expect(screen.getByText(/Verify your email to unlock complimentary Ultimate access/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create account and continue" })).toBeInTheDocument();
    expect(screen.queryByText(/can.t be created from this page/)).not.toBeInTheDocument();
  });
});

describe("Founding Beta registration availability — Beta only via the normal card", () => {
  it("Beta full, waitlist off: no usable form, an honest notice and the way on to the Founding Beta page", async () => {
    publicSignupState.mockResolvedValue({
      signup_mode: "beta_only",
      registration_open: true,
      invitation_required: false,
      normal_signup_available: false,
      beta_joining_available: false,
      waitlist_available: false,
      joinable_count: null,
    });
    render(<Register />);

    expect(await screen.findByText(/New accounts can.t be created from this page right now/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Continue to Founding Beta" })).toHaveAttribute("href", "/founding-beta");
    expect(screen.getByRole("button", { name: "Create account" })).toBeDisabled();
  });
});

describe("Founding Beta registration with a valid Beta invitation, past a non-empty waitlist", () => {
  const token = "t".repeat(40);
  it.each([
    [
      "invitation-only, places free",
      { invitation_required: true, beta_joining_available: false, waitlist_available: true },
    ],
    [
      "invitation not required, places full",
      { invitation_required: false, beta_joining_available: false, waitlist_available: true },
    ],
  ])("%s: the form is usable and sends the invitation", async (_label, availability) => {
    searchParams.value = `beta=1&beta_invitation=${token}`;
    publicSignupState.mockResolvedValue({
      signup_mode: "beta_only",
      registration_open: true,
      normal_signup_available: false,
      joinable_count: null,
      ...availability,
    });
    publicLegalDocuments.mockResolvedValue([termsDocument]);
    render(<Register />);
    const user = userEvent.setup();

    await user.type(await screen.findByLabelText("Your name"), "Ivy Invitee");
    await user.type(screen.getByLabelText("Email"), "invitee@example.com");
    await user.type(
      screen.getByLabelText("Password", { exact: false, selector: 'input[name="password"]' }),
      "correct horse battery staple",
    );
    await user.type(screen.getByLabelText("Confirm password"), "correct horse battery staple");
    await user.click(screen.getByLabelText("I agree to the MyKhaya Terms & Conditions (v1.0)."));

    expect(screen.queryByText(/invitation is required/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/using the waiting list/i)).not.toBeInTheDocument();
    const submit = screen.getByRole("button", { name: "Create account and continue" });
    expect(submit).toBeEnabled();
    await user.click(submit);

    await waitFor(() => expect(post).toHaveBeenCalled());
    expect(post.mock.calls[0]![1]).toMatchObject({ beta: true, beta_invitation_token: token });
  });
});

describe("registration legal acceptance", () => {
  it("links an assigned document by functional purpose, not its configurable key", async () => {
    publicLegalDocuments.mockResolvedValue([termsDocument]);
    render(<Register />);

    const link = await screen.findByRole("link", { name: "MyKhaya Terms & Conditions" });
    expect(link).toHaveAttribute("href", "/legal/terms");
    expect(screen.getByLabelText("I agree to the MyKhaya Terms & Conditions (v1.0)."))
      .toBeInTheDocument();
  });

  it("keeps the redesigned field order, legal hint and password toggle accessible", async () => {
    publicLegalDocuments.mockResolvedValue([termsDocument]);
    render(<Register />);

    const form = await screen.findByRole("button", { name: "Create account" });
    expect(form).toBeDisabled();
    expect(screen.getByPlaceholderText("e.g. Thandi Mokoena")).toBeInTheDocument();
    expect(screen.getByPlaceholderText("you@example.com")).toBeInTheDocument();
    expect(screen.getByText("Accept the Terms & Conditions to continue.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Show passwords" })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Show passwords" }));
    expect(screen.getByRole("button", { name: "Hide passwords" })).toBeInTheDocument();
    expect(screen.getByLabelText("Password", { selector: 'input[name="password"]' })).toHaveAttribute("type", "text");
    expect(screen.getByLabelText("Confirm password")).toHaveAttribute("type", "text");
  });

  it("shows the Beta alternate-join footer link", async () => {
    searchParams.value = "beta=1";
    render(<Register />);

    expect(await screen.findByRole("link", { name: "See other ways to join" })).toHaveAttribute("href", "/signup-choice");
  });

  it("Beta registration creates the account only: no Home name and no Founding Beta Terms", async () => {
    searchParams.value = "beta=1";
    publicLegalDocuments.mockResolvedValue([termsDocument, betaTermsDocument, ...informationalDocuments]);
    render(<Register />);

    const submit = await screen.findByRole("button", { name: "Create account and continue" });
    expect(submit).toBeDisabled();
    expect(screen.getByLabelText("I agree to the MyKhaya Terms & Conditions (v1.0).")).toBeInTheDocument();
    // Beta Terms and Home details belong to the verified Beta continuation.
    expect(screen.getByText(/Founding Beta Terms/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Home name")).not.toBeInTheDocument();
    expect(screen.getAllByRole("checkbox")).toHaveLength(1);
    expect(screen.getByRole("link", { name: "Privacy Notice" })).toHaveAttribute("href", "/legal/privacy");
    // No plan, price or payment on this page.
    expect(screen.queryByText(/Choose your MyKhaya plan|Monthly|Annual/i)).not.toBeInTheDocument();
  });

  it("requires the global Terms on the Beta path", async () => {
    searchParams.value = "beta=1";
    publicSignupState.mockResolvedValue({
      signup_mode: "beta_only",
      registration_open: true,
      invitation_required: false,
      normal_signup_available: false,
      beta_joining_available: true,
      waitlist_available: false,
      joinable_count: 4,
      beta_terms_version: "1.1",
    });
    publicLegalDocuments.mockResolvedValue([termsDocument, betaTermsDocument]);
    render(<Register />);
    const user = userEvent.setup();
    const submit = await screen.findByRole("button", { name: "Create account and continue" });
    expect(submit).toBeDisabled();
    await user.click(screen.getByLabelText("I agree to the MyKhaya Terms & Conditions (v1.0)."));
    expect(submit).toBeEnabled();
  });

  it("sends only the Beta intent (and the global Terms) when a Beta account is created", async () => {
    searchParams.value = "beta=1&beta_invitation=" + "i".repeat(40);
    publicSignupState.mockResolvedValue({
      signup_mode: "beta_only",
      registration_open: true,
      invitation_required: false,
      normal_signup_available: false,
      beta_joining_available: true,
      waitlist_available: false,
      joinable_count: 4,
      beta_terms_version: "1.1",
    });
    publicLegalDocuments.mockResolvedValue([termsDocument, betaTermsDocument]);
    render(<Register />);
    const user = userEvent.setup();

    await user.type(await screen.findByLabelText("Your name"), "New User");
    await user.type(screen.getByLabelText("Email"), "new-beta@example.com");
    await user.type(
      screen.getByLabelText("Password", { exact: false, selector: 'input[name="password"]' }),
      "correct horse battery staple",
    );
    await user.type(screen.getByLabelText("Confirm password"), "correct horse battery staple");
    await user.click(screen.getByLabelText("I agree to the MyKhaya Terms & Conditions (v1.0)."));
    await user.click(screen.getByRole("button", { name: "Create account and continue" }));

    await waitFor(() => expect(post).toHaveBeenCalled());
    const body = post.mock.calls[0]![1] as Record<string, unknown>;
    expect(body).toMatchObject({ beta: true, beta_invitation_token: "i".repeat(40) });
    expect(body).not.toHaveProperty("beta_home_name");
    expect(body).not.toHaveProperty("beta_terms_version");
    expect(body.legal_acceptances).toEqual([
      { document_key: termsDocument.key, document_version_id: termsDocument.current_version_id },
    ]);
    expect(push).toHaveBeenCalledWith(`/verify-email?beta=1&beta_invitation=${"i".repeat(40)}`);
  });

  it("requires only global Terms for ordinary signup and keeps notices informational", async () => {
    publicLegalDocuments.mockResolvedValue([termsDocument, betaTermsDocument, ...informationalDocuments]);
    render(<Register />);
    const submit = await screen.findByRole("button", { name: "Create account" });
    expect(screen.getByLabelText("I agree to the MyKhaya Terms & Conditions (v1.0).")).toBeInTheDocument();
    expect(screen.queryByLabelText("I agree to the Founding Beta Terms (v1.1).")).not.toBeInTheDocument();
    expect(screen.getAllByRole("checkbox")).toHaveLength(1);
    expect(submit).toBeDisabled();
    await userEvent.click(screen.getByLabelText("I agree to the MyKhaya Terms & Conditions (v1.0)."));
    expect(submit).toBeEnabled();
  });
});

describe("optional Country or region (§21.15)", () => {
  beforeEach(() => {
    publicSignupState.mockResolvedValue({
      signup_mode: "normal",
      registration_open: true,
      invitation_required: false,
      normal_signup_available: true,
      beta_joining_available: false,
      waitlist_available: false,
      joinable_count: null,
      country_preference_supported: true,
    });
  });

  it("is not offered, and never sent, when the API does not advertise support (older API)", async () => {
    publicSignupState.mockResolvedValue({
      signup_mode: "normal",
      registration_open: true,
      invitation_required: false,
      normal_signup_available: true,
      beta_joining_available: false,
      waitlist_available: false,
      joinable_count: null,
    });
    await submitRegistration();
    await waitFor(() => expect(post).toHaveBeenCalledWith("/auth/register", expect.anything()));
    expect(screen.queryByRole("combobox", { name: "Country or region (optional)" })).not.toBeInTheDocument();
    expect(post.mock.calls[0]![1]).not.toHaveProperty("country_code");
  });

  it("offers the field with nothing preselected and sends no country when none is chosen", async () => {
    await submitRegistration();
    await waitFor(() => expect(post).toHaveBeenCalledWith("/auth/register", expect.anything()));
    const body = post.mock.calls[0]![1] as Record<string, unknown>;
    expect(body).not.toHaveProperty("country_code");
  });

  it("sends the chosen country with a browser registration", async () => {
    const user = userEvent.setup();
    render(<Register />);
    const picker = await screen.findByRole("combobox", { name: "Country or region (optional)" });
    expect(picker).toHaveValue("");
    await user.type(picker, "irel");
    await user.click(screen.getByRole("option", { name: "Ireland" }));
    await user.type(screen.getByLabelText("Your name"), "New User");
    await user.type(screen.getByLabelText("Email"), "new@example.com");
    await user.type(
      screen.getByLabelText("Password", { exact: false, selector: 'input[name="password"]' }),
      "correct horse battery staple",
    );
    await user.type(screen.getByLabelText("Confirm password"), "correct horse battery staple");
    await user.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/auth/register", expect.objectContaining({ country_code: "IE" })),
    );
  });

  it("sends the chosen country through the native registration path too", async () => {
    nativeShellState.value = true;
    const user = userEvent.setup();
    render(<Register />);
    await user.type(await screen.findByRole("combobox", { name: "Country or region (optional)" }), "usa");
    await user.keyboard("{ArrowDown}{Enter}");
    await user.type(screen.getByLabelText("Your name"), "New User");
    await user.type(screen.getByLabelText("Email"), "new@example.com");
    await user.type(
      screen.getByLabelText("Password", { exact: false, selector: 'input[name="password"]' }),
      "correct horse battery staple",
    );
    await user.type(screen.getByLabelText("Confirm password"), "correct horse battery staple");
    await user.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => expect(nativeRegister).toHaveBeenCalledWith(expect.objectContaining({ country_code: "US" })));
  });
});

describe("mandatory Country or region (§21.17)", () => {
  beforeEach(() => {
    publicSignupState.mockResolvedValue({
      signup_mode: "normal",
      registration_open: true,
      invitation_required: false,
      normal_signup_available: true,
      beta_joining_available: false,
      waitlist_available: false,
      joinable_count: null,
      country_preference_supported: true,
      country_preference_required: true,
    });
  });

  it("requires a country, with no preselection and no 'Not now'", async () => {
    const user = userEvent.setup();
    render(<Register />);
    const picker = await screen.findByRole("combobox", { name: "Country or region" });
    expect(picker).toHaveValue("");
    expect(picker).toHaveAccessibleDescription(expect.stringContaining("personalise local information"));
    await user.click(picker);
    expect(screen.queryByRole("option", { name: "Not now" })).not.toBeInTheDocument();
    await user.keyboard("{Escape}");
    await user.type(screen.getByLabelText("Your name"), "New User");
    await user.type(screen.getByLabelText("Email"), "new@example.com");
    await user.type(
      screen.getByLabelText("Password", { exact: false, selector: 'input[name="password"]' }),
      "correct horse battery staple",
    );
    await user.type(screen.getByLabelText("Confirm password"), "correct horse battery staple");
    await user.click(screen.getByRole("button", { name: "Create account" }));
    expect(post).not.toHaveBeenCalled();
    expect(await screen.findByText("Choose your country or region.")).toBeInTheDocument();
    await user.type(picker, "irel");
    await user.click(screen.getByRole("option", { name: "Ireland" }));
    await user.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/auth/register", expect.objectContaining({ country_code: "IE" })),
    );
  });
});
