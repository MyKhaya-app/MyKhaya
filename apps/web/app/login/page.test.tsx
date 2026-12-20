import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Login from "./page";

// Biometric sign-in login-screen coverage — the regression this guards
// against is the old "bolted on" passkey button living permanently below
// the password form. Now: no hint on this device -> plain form only; a
// hint from a prior enrolment -> biometric-first screen, with "Sign in
// another way" as the only route back to the plain form.

const push = vi.fn();
const replace = vi.fn();
let searchParams = new URLSearchParams();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace }),
  useSearchParams: () => searchParams,
}));

vi.mock("@mykhaya/api-client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@mykhaya/api-client")>();
  return {
    ...actual,
    api: {
      ...actual.api,
      previewInvitation: vi.fn(),
      previewCalendarShare: vi.fn(),
      post: vi.fn(),
      homes: vi.fn(),
      passkeyLoginOptions: vi.fn(),
      passkeyLoginVerify: vi.fn(),
      betaContinuation: vi.fn(),
      joinBeta: vi.fn(),
      publicSignupState: vi.fn(),
      authProviders: vi.fn(),
      appleRecoveryOptions: vi.fn(),
      publicLegalDocuments: vi.fn(),
      appleRecoveryLink: vi.fn(),
      appleRecoveryRegister: vi.fn(),
      googleRecoveryOptions: vi.fn(),
      googleRecoveryLink: vi.fn(),
      googleRecoveryRegister: vi.fn(),
    },
  };
});

let nativeShell = false;
vi.mock("@/components/native-runtime", () => ({
  isNativeShell: () => nativeShell,
}));

const nativeLogin = vi.fn<(email: string, password: string) => Promise<unknown>>();
vi.mock("@/components/native-auth", () => ({
  nativeLogin: (email: string, password: string) => nativeLogin(email, password),
}));

vi.mock("@/components/passkey-client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/components/passkey-client")>();
  return {
    ...actual,
    biometricSignInAvailable: vi.fn(async () => true),
    biometricLabel: () => "Face ID",
    authenticateWithPasskey: vi.fn(async () => ({ id: "assertion" })),
  };
});

const { api, ApiError } = await import("@mykhaya/api-client");
const passkeyClient = await import("@/components/passkey-client");

const user = { id: "user-1", display_name: "Anthony", avatar_version: null } as const;

function signupState(betaJoining: boolean) {
  return {
    signup_mode: betaJoining ? "mixed" : "normal",
    registration_open: true,
    invitation_required: false,
    normal_signup_available: true,
    beta_joining_available: betaJoining,
    waitlist_available: false,
    joinable_count: betaJoining ? 12 : null,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  searchParams = new URLSearchParams();
  window.localStorage.clear();
  nativeShell = false;
  (api.homes as ReturnType<typeof vi.fn>).mockResolvedValue([{ id: "home-1" }]);
  (api.betaContinuation as ReturnType<typeof vi.fn>).mockResolvedValue({
    pending: false,
    enrolled: false,
    enrolled_home_id: null,
    terms: null,
    eligible: true,
    home_id: null,
    home_name: null,
    reason: null,
  });
  (api.publicSignupState as ReturnType<typeof vi.fn>).mockResolvedValue(signupState(false));
  (api.authProviders as ReturnType<typeof vi.fn>).mockResolvedValue({ providers: [] });
  // Re-asserted every test (clearAllMocks clears call history but not a
  // previous test's mockResolvedValue/mockRejectedValue implementation) —
  // these are the "everything is fine" defaults each test starts from.
  (passkeyClient.biometricSignInAvailable as ReturnType<typeof vi.fn>).mockResolvedValue(true);
  (passkeyClient.authenticateWithPasskey as ReturnType<typeof vi.fn>).mockResolvedValue({
    id: "assertion",
  });
});

describe("Login — Apple recovery choice", () => {
  it("offers explicit existing-account linking without creating an account", async () => {
    searchParams = new URLSearchParams("apple=choose&transaction=tx-1");
    (api.authProviders as ReturnType<typeof vi.fn>).mockResolvedValue({
      providers: [{ provider: "apple", enabled: true }],
    });
    (api.appleRecoveryOptions as ReturnType<typeof vi.fn>).mockResolvedValue({
      can_register: true,
      provider_email: "relay@privaterelay.appleid.com",
      display_name: "Apple User",
    });
    (api.publicLegalDocuments as ReturnType<typeof vi.fn>).mockResolvedValue([]);
    (api.post as ReturnType<typeof vi.fn>).mockResolvedValue(user);
    (api.appleRecoveryLink as ReturnType<typeof vi.fn>).mockResolvedValue({ message: "linked" });
    const typist = userEvent.setup();
    render(<Login />);

    await screen.findByRole("heading", { name: "Welcome to MyKhaya" });
    expect(screen.queryByRole("heading", { name: "Welcome back" })).not.toBeInTheDocument();
    expect(screen.queryByText(/nearly there/i)).not.toBeInTheDocument();
    // The identity card replaces the old "authentication successful" line.
    expect(screen.getByText("Apple User")).toBeInTheDocument();
    expect(screen.getByText("Signed in with Apple")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /I’m new to MyKhaya/ })).toBeChecked();
    // Linking is never started until the person asks for it.
    expect(screen.queryByLabelText("Email")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /forgot password/i })).not.toBeInTheDocument();

    await typist.click(screen.getByRole("radio", { name: /I already have an account/ }));
    expect(screen.getByText(/Apple will be linked only after that authentication succeeds/)).toBeInTheDocument();
    await typist.click(screen.getByRole("button", { name: "Continue to sign in" }));
    await typist.type(screen.getByLabelText("Email"), "existing@example.com");
    await typist.type(screen.getByLabelText("Password"), "correct-password");
    await typist.click(screen.getByRole("button", { name: /^sign in$/i }));

    expect(api.appleRecoveryLink).toHaveBeenCalledWith("tx-1");
    expect(api.appleRecoveryRegister).not.toHaveBeenCalled();
  });

  it("requires legal acceptance before explicit new Apple registration", async () => {
    searchParams = new URLSearchParams("apple=choose&transaction=tx-2");
    (api.appleRecoveryOptions as ReturnType<typeof vi.fn>).mockResolvedValue({
      can_register: true,
      provider_email: "relay@privaterelay.appleid.com",
      display_name: "Apple User",
    });
    (api.publicLegalDocuments as ReturnType<typeof vi.fn>).mockResolvedValue([
      {
        key: "terms",
        display_name: "Terms of Service",
        audience: "adult",
        scope: "global",
        action_verb: "accept",
        acceptance_required: true,
        current_version: "1.0",
        current_version_id: "terms-v1",
        effective_date: null,
      },
    ]);
    (api.appleRecoveryRegister as ReturnType<typeof vi.fn>).mockResolvedValue(user);
    const typist = userEvent.setup();
    render(<Login />);

    const create = await screen.findByRole("button", { name: "Create account" });
    expect(screen.getByLabelText("Your name")).toHaveValue("Apple User");
    const terms = screen.getByRole("checkbox", { name: "I agree to the Terms of Service (v1.0)." });
    expect(terms).not.toBeChecked();
    expect(create).toBeDisabled();
    await typist.click(create);
    expect(api.appleRecoveryRegister).not.toHaveBeenCalled();
    await typist.click(terms);
    expect(create).toBeEnabled();
    await typist.click(create);

    expect(api.appleRecoveryRegister).toHaveBeenCalledWith("tx-2", {
      display_name: "Apple User",
      legal_acceptances: [{ document_key: "terms", document_version_id: "terms-v1" }],
      platform: "web",
    });
  });

  it("does not promise new registration when Apple eligibility is denied", async () => {
    searchParams = new URLSearchParams("apple=choose&transaction=tx-3&beta=1");
    (api.appleRecoveryOptions as ReturnType<typeof vi.fn>).mockResolvedValue({
      can_register: false,
      provider_email: "relay@privaterelay.appleid.com",
      display_name: "Apple User",
    });
    (api.publicLegalDocuments as ReturnType<typeof vi.fn>).mockResolvedValue([]);
    render(<Login />);

    await screen.findByRole("heading", { name: "Continue with Apple" });
    expect(screen.getByText(/new account creation is currently unavailable/i)).toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: /I’m new to MyKhaya/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Create account" })).not.toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /I already have an account/ })).toBeChecked();
    expect(screen.getByRole("button", { name: "Continue to sign in" })).toBeInTheDocument();
  });
});

describe("Login — Google recovery choice", () => {
  it("requires an explicit existing-account choice before linking Google", async () => {
    searchParams = new URLSearchParams("google=choose&transaction=google-tx-1&beta=1");
    (api.googleRecoveryOptions as ReturnType<typeof vi.fn>).mockResolvedValue({
      can_register: true,
      provider_email: "person@gmail.com",
      display_name: "Google User",
    });
    (api.publicLegalDocuments as ReturnType<typeof vi.fn>).mockResolvedValue([]);
    (api.post as ReturnType<typeof vi.fn>).mockResolvedValue(user);
    (api.googleRecoveryLink as ReturnType<typeof vi.fn>).mockResolvedValue({ message: "linked" });
    const typist = userEvent.setup();
    render(<Login />);

    await screen.findByRole("heading", { name: "Welcome to MyKhaya" });
    expect(screen.queryByRole("heading", { name: "Welcome back" })).not.toBeInTheDocument();
    expect(screen.getByText("Signed in with Google")).toBeInTheDocument();
    // Beta: the "new" option carries the Founding Beta badge and line.
    expect(
      screen.getByRole("radio", { name: /I’m new to MyKhaya\s*Founding Beta\s*Create an account with complimentary Ultimate access/ }),
    ).toBeChecked();
    await typist.click(screen.getByRole("radio", { name: /I already have an account/ }));
    await typist.click(screen.getByRole("button", { name: "Continue to sign in" }));
    await typist.type(screen.getByLabelText("Email"), "existing@example.com");
    await typist.type(screen.getByLabelText("Password"), "correct-password");
    await typist.click(screen.getByRole("button", { name: /^sign in$/i }));

    expect(api.googleRecoveryLink).toHaveBeenCalledWith("google-tx-1");
    expect(api.googleRecoveryRegister).not.toHaveBeenCalled();
  });

  it("creates a Beta account with the Beta intent when the new option is used", async () => {
    searchParams = new URLSearchParams("google=choose&transaction=google-tx-3&beta=1");
    (api.googleRecoveryOptions as ReturnType<typeof vi.fn>).mockResolvedValue({
      can_register: true,
      provider_email: "person@gmail.com",
      display_name: "Google User",
    });
    (api.publicLegalDocuments as ReturnType<typeof vi.fn>).mockResolvedValue([]);
    (api.googleRecoveryRegister as ReturnType<typeof vi.fn>).mockResolvedValue(user);
    const typist = userEvent.setup();
    render(<Login />);

    await typist.click(await screen.findByRole("button", { name: "Create account" }));

    expect(api.googleRecoveryRegister).toHaveBeenCalledWith("google-tx-3", {
      display_name: "Google User",
      legal_acceptances: [],
      platform: "web",
      beta: true,
      beta_invitation_token: null,
    });
  });

  it("does not promise new registration when Google eligibility is denied", async () => {
    searchParams = new URLSearchParams("google=choose&transaction=google-tx-2&beta=1");
    (api.googleRecoveryOptions as ReturnType<typeof vi.fn>).mockResolvedValue({
      can_register: false,
      provider_email: "person@gmail.com",
      display_name: "Google User",
    });
    (api.publicLegalDocuments as ReturnType<typeof vi.fn>).mockResolvedValue([]);
    render(<Login />);

    await screen.findByRole("heading", { name: "Continue with Google" });
    expect(screen.getByText(/new account creation is currently unavailable/i)).toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: /I’m new to MyKhaya/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Continue to sign in" })).toBeInTheDocument();
  });
});

describe("Login — no prior biometric enrolment on this device", () => {
  it("shows the plain email/password form, with no biometric button anywhere", async () => {
    render(<Login />);

    expect(screen.getByLabelText("Email")).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^sign in$/i })).toBeInTheDocument();
    expect(screen.queryByText(/use face id/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/sign in with passkey/i)).not.toBeInTheDocument();
    expect(screen.getByText(/forgot password/i)).toBeInTheDocument();
    expect(screen.getByText(/create an account/i)).toBeInTheDocument();
    expect(screen.getByText(/child sign in/i)).toBeInTheDocument();
  });

  it("marks the password visibility button as its field's adornment and renames it as it toggles", async () => {
    render(<Login />);
    const password = screen.getByLabelText("Password");
    const toggle = screen.getByRole("button", { name: "Show password" });
    // The responsive audit's layout inspector allows this button to overlap
    // only the field it names here (scripts/layout-inspector.mjs).
    expect(toggle).toHaveAttribute("data-input-adornment", "password-visibility");
    expect(toggle).toHaveAttribute("aria-controls", password.id);
    expect(toggle).toHaveAttribute("type", "button");

    fireEvent.click(toggle);
    expect(password).toHaveAttribute("type", "text");
    expect(screen.getByRole("button", { name: "Hide password" })).toBe(toggle);
    fireEvent.click(toggle);
    expect(password).toHaveAttribute("type", "password");
    expect(screen.getByRole("button", { name: "Show password" })).toBe(toggle);
  });

  it("password sign-in succeeds and remembers this device for next time", async () => {
    (api.post as ReturnType<typeof vi.fn>).mockResolvedValue(user);
    const typist = userEvent.setup();
    render(<Login />);

    await typist.type(screen.getByLabelText("Email"), "anthony@example.com");
    await typist.type(screen.getByLabelText("Password"), "correct horse");
    await typist.click(screen.getByRole("button", { name: /^sign in$/i }));

    await waitFor(() => expect(push).toHaveBeenCalledWith("/home"));
    expect(passkeyClient.getBiometricHint()).toEqual({
      userId: "user-1",
      displayName: "Anthony",
      avatarVersion: null,
    });
  });

  it("routes an MFA-required browser login to the transaction URL", async () => {
    (api.post as ReturnType<typeof vi.fn>).mockResolvedValue({
      authentication_state: "additional_auth_required",
      transaction_id: "opaque-transaction",
    });
    const typist = userEvent.setup();
    render(<Login />);

    await typist.type(screen.getByLabelText("Email"), "anthony@example.com");
    await typist.type(screen.getByLabelText("Password"), "correct horse");
    await typist.click(screen.getByRole("button", { name: /^sign in$/i }));

    await waitFor(() => expect(push).toHaveBeenCalledWith("/mfa?transaction=opaque-transaction"));
  });

  it("shows a safe message when returning from an expired MFA handoff", async () => {
    searchParams = new URLSearchParams("mfa_error=expired");
    render(<Login />);

    expect(await screen.findByText("Your verification session has expired. Please sign in again.")).toBeInTheDocument();
  });
});

describe("Login — biometric sign-in previously enrolled on this device", () => {
  beforeEach(() => {
    passkeyClient.setBiometricHint({
      userId: "user-1",
      displayName: "Anthony",
      avatarVersion: null,
    });
  });

  it("shows the biometric-first screen instead of the password form", async () => {
    render(<Login />);

    await screen.findByText("Anthony");
    expect(screen.getByRole("button", { name: /use face id/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /sign in another way/i })).toBeInTheDocument();
    expect(screen.queryByLabelText("Email")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Password")).not.toBeInTheDocument();
  });

  it("prioritises social MFA continuation over the remembered biometric screen", async () => {
    searchParams = new URLSearchParams("auth=additional&transaction=social-mfa");
    render(<Login />);

    expect(screen.queryByText("Anthony")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Email")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Password")).not.toBeInTheDocument();
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/mfa?transaction=social-mfa"));
  });

  it("does not send a native shell into browser MFA continuation", async () => {
    nativeShell = true;
    searchParams = new URLSearchParams("auth=additional&transaction=social-mfa");
    render(<Login />);

    await waitFor(() => expect(replace).toHaveBeenCalledWith("/login?mfa_error=expired"));
  });

  it('"Sign in another way" reveals the normal email/password form', async () => {
    const typist = userEvent.setup();
    render(<Login />);

    await typist.click(await screen.findByRole("button", { name: /sign in another way/i }));

    expect(screen.getByLabelText("Email")).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toBeInTheDocument();
  });

  it("successful biometric sign-in creates a normal session and redirects Home", async () => {
    (api.passkeyLoginOptions as ReturnType<typeof vi.fn>).mockResolvedValue({
      options_json: "{}",
    });
    (api.passkeyLoginVerify as ReturnType<typeof vi.fn>).mockResolvedValue(user);
    const typist = userEvent.setup();
    render(<Login />);

    await typist.click(await screen.findByRole("button", { name: /use face id/i }));

    await waitFor(() => expect(push).toHaveBeenCalledWith("/home"));
    expect(api.passkeyLoginVerify).toHaveBeenCalledWith(JSON.stringify({ id: "assertion" }));
  });

  it("a cancelled biometric prompt falls back to the password form, not an error banner", async () => {
    (api.passkeyLoginOptions as ReturnType<typeof vi.fn>).mockResolvedValue({
      options_json: "{}",
    });
    (passkeyClient.authenticateWithPasskey as ReturnType<typeof vi.fn>).mockRejectedValue(
      new DOMException("cancelled", "NotAllowedError"),
    );
    const typist = userEvent.setup();
    render(<Login />);

    await typist.click(await screen.findByRole("button", { name: /use face id/i }));

    await waitFor(() => expect(screen.getByLabelText("Email")).toBeInTheDocument());
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("a failed biometric assertion shows an error and keeps the biometric screen, not a silent redirect", async () => {
    const { ApiError } = await import("@mykhaya/api-client");
    (api.passkeyLoginOptions as ReturnType<typeof vi.fn>).mockResolvedValue({
      options_json: "{}",
    });
    (api.passkeyLoginVerify as ReturnType<typeof vi.fn>).mockRejectedValue(
      new ApiError(401, "We couldn't verify this passkey."),
    );
    const typist = userEvent.setup();
    render(<Login />);

    await typist.click(await screen.findByRole("button", { name: /use face id/i }));

    await screen.findByText(/we couldn't verify this passkey/i);
    expect(push).not.toHaveBeenCalled();
  });

  it("falls back to the plain form when this browser no longer supports a platform authenticator", async () => {
    (passkeyClient.biometricSignInAvailable as ReturnType<typeof vi.fn>).mockResolvedValue(false);
    render(<Login />);

    await waitFor(() => expect(screen.getByLabelText("Email")).toBeInTheDocument());
    expect(passkeyClient.getBiometricHint()).toBeNull();
  });
});

// Regression coverage for the audit's calendar-share-token-loss bug: an
// expired session bounced a user mid-invitation to a bare /login with no
// way back to their intended destination. AppShell now attaches ?next=
// when it does that; the login page must restore it after a successful
// sign-in, but only when it is a genuine internal path — never an
// externally supplied redirect target.
describe("Login — post-login destination preservation (?next=)", () => {
  it("returns to the preserved internal destination after signing in", async () => {
    searchParams = new URLSearchParams({
      next: "/calendar-shares/accept?token=abc123",
    });
    (api.post as ReturnType<typeof vi.fn>).mockResolvedValue(user);
    const typist = userEvent.setup();
    render(<Login />);

    await typist.type(screen.getByLabelText("Email"), "anthony@example.com");
    await typist.type(screen.getByLabelText("Password"), "correct horse");
    await typist.click(screen.getByRole("button", { name: /^sign in$/i }));

    await waitFor(() =>
      expect(push).toHaveBeenCalledWith("/calendar-shares/accept?token=abc123"),
    );
    // Must not also have taken the default /home destination.
    expect(push).not.toHaveBeenCalledWith("/home");
  });

  it("falls back to the normal /home destination when next is a protocol-relative URL", async () => {
    searchParams = new URLSearchParams({ next: "//evil.example/phish" });
    (api.post as ReturnType<typeof vi.fn>).mockResolvedValue(user);
    const typist = userEvent.setup();
    render(<Login />);

    await typist.type(screen.getByLabelText("Email"), "anthony@example.com");
    await typist.type(screen.getByLabelText("Password"), "correct horse");
    await typist.click(screen.getByRole("button", { name: /^sign in$/i }));

    await waitFor(() => expect(push).toHaveBeenCalledWith("/home"));
    expect(push).not.toHaveBeenCalledWith("//evil.example/phish");
  });

  it("falls back to the normal /home destination when next is a fully external URL", async () => {
    searchParams = new URLSearchParams({ next: "https://evil.example/phish" });
    (api.post as ReturnType<typeof vi.fn>).mockResolvedValue(user);
    const typist = userEvent.setup();
    render(<Login />);

    await typist.type(screen.getByLabelText("Email"), "anthony@example.com");
    await typist.type(screen.getByLabelText("Password"), "correct horse");
    await typist.click(screen.getByRole("button", { name: /^sign in$/i }));

    await waitFor(() => expect(push).toHaveBeenCalledWith("/home"));
    expect(push).not.toHaveBeenCalledWith("https://evil.example/phish");
  });

  it("prefers an explicit calendar_share destination over next when both are somehow present", async () => {
    searchParams = new URLSearchParams({
      next: "/home",
      calendar_share: "share-token",
    });
    (api.previewCalendarShare as ReturnType<typeof vi.fn>).mockResolvedValue({
      calendar_name: "School",
      source_group_name: "The Smiths",
    });
    (api.post as ReturnType<typeof vi.fn>).mockResolvedValue(user);
    const typist = userEvent.setup();
    render(<Login />);

    await typist.type(screen.getByLabelText("Email"), "anthony@example.com");
    await typist.type(screen.getByLabelText("Password"), "correct horse");
    await typist.click(screen.getByRole("button", { name: /^sign in$/i }));

    await waitFor(() =>
      expect(push).toHaveBeenCalledWith("/calendar-shares/accept?token=share-token"),
    );
  });
});

// Persistent-login fix: inside the native shell, sign-in must go through
// the Keychain-backed bearer transport (components/native-auth.ts), never
// the browser cookie /auth/login — see components/app-shell.tsx's matching
// native bootstrap path for the other half of this lifecycle.
describe("Login — native shell uses the native bearer transport, never the browser cookie flow", () => {
  it("submits via nativeLogin, not api.post('/auth/login'), and never shows the WebAuthn biometric screen even with a prior enrolment hint", async () => {
    nativeShell = true;
    nativeLogin.mockResolvedValue(user);
    passkeyClient.setBiometricHint({
      userId: "user-1",
      displayName: "Anthony",
      avatarVersion: null,
    });
    const typist = userEvent.setup();
    render(<Login />);

    expect(screen.getByLabelText("Email")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /use face id/i })).not.toBeInTheDocument();
    await typist.type(screen.getByLabelText("Email"), "anthony@example.com");
    await typist.type(screen.getByLabelText("Password"), "correct horse");
    await typist.click(screen.getByRole("button", { name: /^sign in$/i }));

    await waitFor(() => expect(push).toHaveBeenCalledWith("/home"));
    expect(nativeLogin).toHaveBeenCalledWith("anthony@example.com", "correct horse");
    expect(api.post).not.toHaveBeenCalledWith("/auth/login", expect.anything());
  });

  it("resumes a pending Beta account into Beta onboarding before Home", async () => {
    nativeShell = true;
    nativeLogin.mockResolvedValue(user);
    (api.betaContinuation as ReturnType<typeof vi.fn>).mockResolvedValue({
      pending: true,
      enrolled: false,
      enrolled_home_id: null,
      terms: null,
      eligible: true,
      home_id: null,
      home_name: null,
      reason: null,
    });
    const typist = userEvent.setup();
    render(<Login />);

    await typist.type(screen.getByLabelText("Email"), "anthony@example.com");
    await typist.type(screen.getByLabelText("Password"), "correct horse");
    await typist.click(screen.getByRole("button", { name: /^sign in$/i }));

    await waitFor(() => expect(push).toHaveBeenCalledWith("/onboarding?beta=1"));
    expect(push).not.toHaveBeenCalledWith("/home");
  });

  it("never fetches api.homes() (cookie-only) to decide the post-login destination — always /home", async () => {
    nativeShell = true;
    nativeLogin.mockResolvedValue(user);
    const typist = userEvent.setup();
    render(<Login />);

    await typist.type(screen.getByLabelText("Email"), "anthony@example.com");
    await typist.type(screen.getByLabelText("Password"), "correct horse");
    await typist.click(screen.getByRole("button", { name: /^sign in$/i }));

    await waitFor(() => expect(push).toHaveBeenCalledWith("/home"));
    expect(api.homes).not.toHaveBeenCalled();
  });

  it("a native login storage/network failure shows an error banner and never redirects", async () => {
    nativeShell = true;
    nativeLogin.mockRejectedValue(new Error("Could not persist the session."));
    const typist = userEvent.setup();
    render(<Login />);

    await typist.type(screen.getByLabelText("Email"), "anthony@example.com");
    await typist.type(screen.getByLabelText("Password"), "correct horse");
    await typist.click(screen.getByRole("button", { name: /^sign in$/i }));

    await screen.findByText(/we couldn.t sign you in/i);
    expect(push).not.toHaveBeenCalled();
  });
});

describe("Login — browser/PWA still uses the cookie transport when not native", () => {
  it("submits via api.post('/auth/login'), never nativeLogin", async () => {
    nativeShell = false;
    (api.post as ReturnType<typeof vi.fn>).mockResolvedValue(user);
    const typist = userEvent.setup();
    render(<Login />);

    await typist.type(screen.getByLabelText("Email"), "anthony@example.com");
    await typist.type(screen.getByLabelText("Password"), "correct horse");
    await typist.click(screen.getByRole("button", { name: /^sign in$/i }));

    await waitFor(() => expect(push).toHaveBeenCalledWith("/home"));
    expect(api.post).toHaveBeenCalledWith("/auth/login", {
      email: "anthony@example.com",
      password: "correct horse",
    });
    expect(nativeLogin).not.toHaveBeenCalled();
  });
});

describe("Login — one sign-in action is exactly one login request", () => {
  async function fill(typist: ReturnType<typeof userEvent.setup>) {
    await typist.type(screen.getByLabelText("Email"), "anthony@example.com");
    await typist.type(screen.getByLabelText("Password"), "correct horse");
  }

  it("one click on Sign in sends one native login and navigates once", async () => {
    nativeShell = true;
    nativeLogin.mockResolvedValue(user);
    const typist = userEvent.setup();
    render(<Login />);
    await fill(typist);
    await typist.click(screen.getByRole("button", { name: /^sign in$/i }));

    await waitFor(() => expect(push).toHaveBeenCalledTimes(1));
    expect(nativeLogin).toHaveBeenCalledTimes(1);
  });

  it("pressing Enter in the password field sends one login", async () => {
    nativeShell = true;
    nativeLogin.mockResolvedValue(user);
    const typist = userEvent.setup();
    render(<Login />);
    await fill(typist);
    await typist.type(screen.getByLabelText("Password"), "{Enter}");

    await waitFor(() => expect(push).toHaveBeenCalledTimes(1));
    expect(nativeLogin).toHaveBeenCalledTimes(1);
  });

  it("repeated submits while a login is pending are ignored (guard is not just the disabled button)", async () => {
    nativeShell = true;
    let finish!: (value: unknown) => void;
    nativeLogin.mockReturnValue(new Promise((resolve) => { finish = resolve; }));
    const typist = userEvent.setup();
    render(<Login />);
    await fill(typist);

    const form = screen.getByRole("button", { name: /^sign in$/i }).closest("form") as HTMLFormElement;
    // Two submit events in the same tick: React state (`busy`) has not rendered yet.
    fireEvent.submit(form);
    fireEvent.submit(form);
    fireEvent.submit(form);
    expect(nativeLogin).toHaveBeenCalledTimes(1);

    finish(user);
    await waitFor(() => expect(push).toHaveBeenCalledTimes(1));
    expect(nativeLogin).toHaveBeenCalledTimes(1);
  });

  it("a 401 is shown once, is not retried automatically, and leaves the form usable", async () => {
    nativeShell = true;
    nativeLogin.mockRejectedValueOnce(new ApiError(401, "The email or password is not correct."));
    const typist = userEvent.setup();
    render(<Login />);
    await fill(typist);
    await typist.click(screen.getByRole("button", { name: /^sign in$/i }));

    await screen.findByText("The email or password is not correct.");
    expect(nativeLogin).toHaveBeenCalledTimes(1);
    expect(push).not.toHaveBeenCalled();
    const button = screen.getByRole("button", { name: /^sign in$/i });
    expect(button).toBeEnabled();

    // The user can try again; that is a second, deliberate attempt.
    nativeLogin.mockResolvedValueOnce(user);
    await typist.click(button);
    await waitFor(() => expect(push).toHaveBeenCalledTimes(1));
    expect(nativeLogin).toHaveBeenCalledTimes(2);
  });
});

describe("Login — Founding Beta continuation", () => {
  async function signIn() {
    (api.post as ReturnType<typeof vi.fn>).mockResolvedValue(user);
    (api.homes as ReturnType<typeof vi.fn>).mockResolvedValue([]);
    const typist = userEvent.setup();
    render(<Login />);
    await typist.type(screen.getByLabelText("Email"), "new-beta@example.com");
    await typist.type(screen.getByLabelText("Password"), "correct horse");
    await typist.click(screen.getByRole("button", { name: /^sign in$/i }));
  }

  it("resumes the Beta continuation on first sign-in from the server-side Beta intent, without ?beta=1", async () => {
    // The emailed verification link carries no Beta marker: the server's
    // record of the Beta registration is what routes the user.
    (api.betaContinuation as ReturnType<typeof vi.fn>).mockResolvedValue({
      pending: true,
      enrolled: false,
      enrolled_home_id: null,
      terms: null,
      eligible: true,
      home_id: null,
      home_name: null,
      reason: null,
    });
    await signIn();
    await waitFor(() => expect(push).toHaveBeenCalledWith("/onboarding?beta=1"));
    expect(push).not.toHaveBeenCalledWith("/onboarding");
    // Enrolment is never done silently at login.
    expect(api.joinBeta).not.toHaveBeenCalled();
  });

  it("keeps a Beta invitation through to the continuation", async () => {
    searchParams = new URLSearchParams({ beta: "1", beta_invitation: "i".repeat(40) });
    await signIn();
    await waitFor(() => expect(push).toHaveBeenCalledWith(`/onboarding?beta=1&invitation=${"i".repeat(40)}`));
  });

  it("a normal (non-Beta) account keeps the normal onboarding destination", async () => {
    await signIn();
    await waitFor(() => expect(push).toHaveBeenCalledWith("/onboarding"));
    expect(push).not.toHaveBeenCalledWith(expect.stringContaining("beta=1"));
  });
});

// The card under the form follows the existing Founding Beta flag
// (publicSignupState().beta_joining_available). Exactly one card renders;
// anything other than a resolved "on" shows the normal card.
describe("Login — Founding Beta / New to MyKhaya card", () => {
  function expectNormalCard() {
    expect(screen.getByRole("region", { name: "Create your Home and get started." })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /create an account/i })).toHaveAttribute("href", "/register");
    expect(screen.queryByText(/founding beta/i)).not.toBeInTheDocument();
    expect(screen.queryByTestId("signin-card-beta")).not.toBeInTheDocument();
  }

  it("flag ON: shows only the Founding Beta card, linking to the existing Beta sign-up", async () => {
    (api.publicSignupState as ReturnType<typeof vi.fn>).mockResolvedValue(signupState(true));
    render(<Login />);

    const card = await screen.findByRole("region", { name: "Help shape a calmer home." });
    expect(card).toHaveTextContent("Founding Beta");
    expect(screen.getByRole("link", { name: /join the founding beta/i })).toHaveAttribute("href", "/founding-beta");
    expect(screen.queryByTestId("signin-card-new")).not.toBeInTheDocument();
    expect(screen.queryByText(/new to mykhaya/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /create an account/i })).not.toBeInTheDocument();
  });

  it("native shell, signed out, flag ON: the sign-in screen shows the Founding Beta card", async () => {
    nativeShell = true;
    (api.publicSignupState as ReturnType<typeof vi.fn>).mockResolvedValue(signupState(true));
    render(<Login />);

    expect(screen.getByLabelText("Email")).toBeInTheDocument();
    await screen.findByRole("region", { name: "Help shape a calmer home." });
    expect(screen.getByRole("link", { name: /join the founding beta/i })).toHaveAttribute("href", "/founding-beta");
    expect(screen.queryByTestId("signin-card-new")).not.toBeInTheDocument();
    expect(push).not.toHaveBeenCalled();
  });

  it("flag OFF: shows only the New to MyKhaya card", async () => {
    render(<Login />);

    await waitFor(() => expect(api.publicSignupState).toHaveBeenCalled());
    expectNormalCard();
  });

  it("flag missing from the response: shows only the New to MyKhaya card", async () => {
    const withoutFlag: Partial<ReturnType<typeof signupState>> = signupState(true);
    delete withoutFlag.beta_joining_available;
    (api.publicSignupState as ReturnType<typeof vi.fn>).mockResolvedValue(withoutFlag);
    render(<Login />);

    await waitFor(() => expect(api.publicSignupState).toHaveBeenCalled());
    expectNormalCard();
  });

  it("flag failed to load: shows only the New to MyKhaya card", async () => {
    (api.publicSignupState as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("offline"));
    render(<Login />);

    await waitFor(() => expect(api.publicSignupState).toHaveBeenCalled());
    expectNormalCard();
  });

  it("flag not resolved yet: renders the normal card straight away, not a placeholder", () => {
    (api.publicSignupState as ReturnType<typeof vi.fn>).mockReturnValue(new Promise(() => {}));
    render(<Login />);

    expectNormalCard();
  });

  it("flag ON with a household invitation: keeps the invitation-carrying Create an account link", async () => {
    searchParams = new URLSearchParams({ invitation: "invite-token" });
    (api.previewInvitation as ReturnType<typeof vi.fn>).mockResolvedValue({
      group_name: "The Smiths",
      invited_by_display_name: "Sam",
      email: "anthony@example.com",
    });
    (api.publicSignupState as ReturnType<typeof vi.fn>).mockResolvedValue(signupState(true));
    render(<Login />);

    await screen.findByText(/continue signing in to join the smiths/i);
    await waitFor(() => expect(api.publicSignupState).toHaveBeenCalled());
    expect(screen.getByRole("link", { name: /create an account/i })).toHaveAttribute(
      "href",
      "/register?invitation=invite-token",
    );
    expect(screen.queryByTestId("signin-card-beta")).not.toBeInTheDocument();
  });

  it("the password toggle shows and hides the password without submitting", async () => {
    const typist = userEvent.setup();
    render(<Login />);
    const password = screen.getByLabelText("Password");

    expect(password).toHaveAttribute("type", "password");
    await typist.click(screen.getByRole("button", { name: "Show password" }));
    expect(password).toHaveAttribute("type", "text");
    await typist.click(screen.getByRole("button", { name: "Hide password" }));
    expect(password).toHaveAttribute("type", "password");
    expect(api.post).not.toHaveBeenCalled();
  });
});

// One case per signup mode, using the field combinations the API actually
// produces (resolve_signup_state in apps/api/mykhaya/routers/founding_beta.py).
describe("Login — card by signup mode", () => {
  const base = {
    registration_open: true,
    invitation_required: false,
    normal_signup_available: false,
    beta_joining_available: false,
    waitlist_available: false,
    joinable_count: null,
  };
  const modes = {
    betaOpen: { ...base, signup_mode: "beta_only", beta_joining_available: true },
    waitlist: { ...base, signup_mode: "beta_only", waitlist_available: true },
    betaFullNoWaitlist: { ...base, signup_mode: "beta_only" },
    normal: { ...base, signup_mode: "normal", normal_signup_available: true },
    mixedBetaOpen: { ...base, signup_mode: "mixed", normal_signup_available: true, beta_joining_available: true },
    mixedBetaFull: { ...base, signup_mode: "mixed", normal_signup_available: true, waitlist_available: true },
    closed: { ...base, signup_mode: "closed", registration_open: false },
    closedWithWaitlist: { ...base, signup_mode: "closed", registration_open: false, waitlist_available: true },
    paused: { ...base, signup_mode: "normal", registration_open: false },
    production: { ...base, signup_mode: "beta_only", invitation_required: true, beta_joining_available: true },
    inviteOnlyWithWaitlist: { ...base, signup_mode: "beta_only", invitation_required: true, waitlist_available: true },
    inviteOnlyNormal: { ...base, signup_mode: "normal", invitation_required: true, normal_signup_available: true },
  };
  type Mode = keyof typeof modes;

  async function renderIn(mode: Mode) {
    (api.publicSignupState as ReturnType<typeof vi.fn>).mockResolvedValue(modes[mode]);
    render(<Login />);
    await waitFor(() => expect(api.publicSignupState).toHaveBeenCalled());
  }

  function expectNoCard() {
    expect(screen.queryByTestId("signin-card-new")).not.toBeInTheDocument();
    expect(screen.queryByTestId("signin-card-beta")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /create an account|join the founding beta/i })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^sign in$/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Forgot password?" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Child sign in" })).toHaveAttribute("href", "/login/child");
  }

  const betaCardModes: Mode[] = ["betaOpen", "waitlist", "mixedBetaOpen", "closedWithWaitlist", "inviteOnlyWithWaitlist"];
  it.each(betaCardModes)("%s: Founding Beta card linking to /founding-beta", async (mode) => {
    await renderIn(mode);
    const link = await screen.findByRole("link", { name: /join the founding beta/i });
    expect(link).toHaveAttribute("href", "/founding-beta");
    expect(screen.queryByTestId("signin-card-new")).not.toBeInTheDocument();
  });

  const newCardModes: Mode[] = ["normal", "mixedBetaFull", "betaFullNoWaitlist"];
  it.each(newCardModes)("%s: New to MyKhaya card linking to /register", async (mode) => {
    await renderIn(mode);
    await waitFor(() =>
      expect(screen.getByRole("link", { name: /create an account/i })).toHaveAttribute("href", "/register"),
    );
    expect(screen.queryByTestId("signin-card-beta")).not.toBeInTheDocument();
  });

  const noCardModes: Mode[] = ["closed", "paused", "production", "inviteOnlyNormal"];
  it.each(noCardModes)("%s: no card, only sign in and child sign-in", async (mode) => {
    await renderIn(mode);
    await waitFor(() => expect(screen.queryByTestId("signin-card-new")).not.toBeInTheDocument());
    expectNoCard();
  });

  it("invitation-only with a valid household invitation: New card carrying the invitation", async () => {
    searchParams = new URLSearchParams({ invitation: "invite-token" });
    (api.previewInvitation as ReturnType<typeof vi.fn>).mockResolvedValue({
      group_name: "The Smiths",
      invited_by_display_name: "Sam",
      email: "anthony@example.com",
    });
    await renderIn("inviteOnlyNormal");

    await screen.findByText(/continue signing in to join the smiths/i);
    expect(screen.getByRole("link", { name: /create an account/i })).toHaveAttribute(
      "href",
      "/register?invitation=invite-token",
    );
  });

  it("invitation-only with an invalid household invitation: no card", async () => {
    searchParams = new URLSearchParams({ invitation: "bad-token" });
    (api.previewInvitation as ReturnType<typeof vi.fn>).mockRejectedValue(
      new ApiError(400, "This invitation is invalid or has expired."),
    );
    await renderIn("inviteOnlyNormal");

    await screen.findByText(/this invitation is invalid or has expired/i);
    expectNoCard();
  });

  it("invitation-only with only a calendar share (not a registration invitation): no card", async () => {
    searchParams = new URLSearchParams({ calendar_share: "share-token" });
    (api.previewCalendarShare as ReturnType<typeof vi.fn>).mockResolvedValue({
      calendar_name: "School",
      source_group_name: "The Smiths",
    });
    await renderIn("production");

    await screen.findByText(/continue signing in to view/i);
    expectNoCard();
  });
});

describe("Login — optional Country or region for a new provider account (§21.15)", () => {
  it("is not offered, and not sent, when the API does not advertise support (older API)", async () => {
    searchParams = new URLSearchParams("google=choose&transaction=google-tx-old&beta=1");
    (api.googleRecoveryOptions as ReturnType<typeof vi.fn>).mockResolvedValue({
      can_register: true,
      provider_email: "person@gmail.com",
      display_name: "Google User",
    });
    (api.publicLegalDocuments as ReturnType<typeof vi.fn>).mockResolvedValue([]);
    (api.googleRecoveryRegister as ReturnType<typeof vi.fn>).mockResolvedValue(user);
    const typist = userEvent.setup();
    render(<Login />);
    await typist.click(await screen.findByRole("button", { name: "Create account" }));
    expect(screen.queryByRole("combobox", { name: "Country or region (optional)" })).not.toBeInTheDocument();
    const [, body] = (api.googleRecoveryRegister as ReturnType<typeof vi.fn>).mock.calls[0] as [string, Record<string, unknown>];
    expect(body).not.toHaveProperty("country_code");
  });

  it("sends the chosen country with a Google registration and keeps the Beta intent", async () => {
    (api.publicSignupState as ReturnType<typeof vi.fn>).mockResolvedValue({
      ...signupState(false),
      country_preference_supported: true,
    });
    searchParams = new URLSearchParams("google=choose&transaction=google-tx-country&beta=1");
    (api.googleRecoveryOptions as ReturnType<typeof vi.fn>).mockResolvedValue({
      can_register: true,
      provider_email: "person@gmail.com",
      display_name: "Google User",
    });
    (api.publicLegalDocuments as ReturnType<typeof vi.fn>).mockResolvedValue([]);
    (api.googleRecoveryRegister as ReturnType<typeof vi.fn>).mockResolvedValue(user);
    const typist = userEvent.setup();
    render(<Login />);
    const picker = await screen.findByRole("combobox", { name: "Country or region (optional)" });
    expect(picker).toHaveValue("");
    await typist.type(picker, "canad");
    await typist.click(screen.getByRole("option", { name: "Canada" }));
    await typist.click(screen.getByRole("button", { name: "Create account" }));
    expect(api.googleRecoveryRegister).toHaveBeenCalledWith("google-tx-country", {
      display_name: "Google User",
      legal_acceptances: [],
      platform: "web",
      beta: true,
      beta_invitation_token: null,
      country_code: "CA",
    });
  });
});

describe("Login — mandatory country for a new provider account (§21.17)", () => {
  it("does not create the account until a country is chosen", async () => {
    (api.publicSignupState as ReturnType<typeof vi.fn>).mockResolvedValue({
      ...signupState(false),
      country_preference_supported: true,
      country_preference_required: true,
    });
    searchParams = new URLSearchParams("google=choose&transaction=google-tx-required");
    (api.googleRecoveryOptions as ReturnType<typeof vi.fn>).mockResolvedValue({
      can_register: true,
      provider_email: "person@gmail.com",
      display_name: "Google User",
    });
    (api.publicLegalDocuments as ReturnType<typeof vi.fn>).mockResolvedValue([]);
    (api.googleRecoveryRegister as ReturnType<typeof vi.fn>).mockResolvedValue(user);
    const typist = userEvent.setup();
    render(<Login />);
    const picker = await screen.findByRole("combobox", { name: "Country or region" });
    await typist.click(screen.getByRole("button", { name: "Create account" }));
    expect(api.googleRecoveryRegister).not.toHaveBeenCalled();
    expect((await screen.findAllByText("Choose your country or region.")).length).toBeGreaterThan(0);
    await typist.type(picker, "kenya");
    await typist.click(screen.getByRole("option", { name: "Kenya" }));
    await typist.click(screen.getByRole("button", { name: "Create account" }));
    expect(api.googleRecoveryRegister).toHaveBeenCalledWith(
      "google-tx-required",
      expect.objectContaining({ country_code: "KE" }),
    );
  });
});
