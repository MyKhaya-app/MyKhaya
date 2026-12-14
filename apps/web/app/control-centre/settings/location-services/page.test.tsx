import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import LocationServicesPage from "./page";

vi.mock("next/navigation", () => ({
  usePathname: () => "/control-centre/settings/location-services",
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));

vi.mock("@mykhaya/api-client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@mykhaya/api-client")>();
  return {
    ...actual,
    platformApi: { get: vi.fn(), post: vi.fn(), put: vi.fn() },
  };
});

const { platformApi } = await import("@mykhaya/api-client");
const get = platformApi.get as unknown as ReturnType<typeof vi.fn>;
const put = platformApi.put as unknown as ReturnType<typeof vi.fn>;

const settings = {
  photon_enabled: false,
  photon_scheme: "http",
  photon_host: "10.255.0.9",
  photon_port: 2322,
  min_query_length: 3,
  debounce_ms: 450,
  max_results: 5,
  photon_timeout_ms: 1500,
  per_actor_per_minute: 20,
  per_home_per_minute: 60,
  photon_per_second: 20,
};

const overview = {
  environment: "development",
  feature_enabled: true,
  settings,
  effective: settings,
  ceilings: {
    photon_timeout_ms: 3000,
    per_actor_per_minute: 40,
    per_home_per_minute: 120,
    photon_per_second: 30,
  },
  endpoint_problem: null,
  allowed_networks: { status: "configured", networks: ["10.255.0.0/24"] },
  providers: [
    {
      key: "photon",
      name: "Photon (private)",
      role: "primary",
      configured: true,
      enabled: false,
      circuit: [{ process: "api-1", state: "closed" }],
    },
    {
      key: "geoapify",
      name: "Geoapify",
      role: "fallback",
      configured: false,
      enabled: false,
      locked: true,
      locked_reason: "Locked until the agreed approvals are recorded.",
    },
  ],
  monitoring: {
    "location.photon": {
      state: "healthy",
      confidence: "verified",
      public_visible: false,
      last_checked_at: "2026-12-11T09:00:00Z",
      last_success_at: "2026-12-11T09:00:00Z",
      last_latency_ms: 70,
      last_failure_category: null,
    },
    "location.lookup": {
      state: "healthy",
      confidence: "verified",
      public_visible: false,
      last_checked_at: "2026-12-11T09:00:00Z",
      last_success_at: "2026-12-11T09:00:00Z",
      last_latency_ms: null,
      last_failure_category: null,
    },
  },
  usage: [{ date: "2026-12-11", lookups: 12, succeeded: 10, no_results: 1, failed_timeout: 1 }],
  updated_at: null,
};

let role = "platform_owner";

beforeEach(() => {
  vi.clearAllMocks();
  role = "platform_owner";
  get.mockImplementation((path: string) => {
    if (path === "/auth/me") {
      return Promise.resolve({
        id: "operator",
        email: "operator@example.com",
        display_name: "Operator",
        role,
        mfa_enrolled: true,
        session_status: "full",
      });
    }
    if (path === "/location-services") return Promise.resolve(overview);
    throw new Error(`Unexpected GET ${path}`);
  });
  put.mockImplementation((_path: string, body: Record<string, unknown>) =>
    Promise.resolve({ ...overview, settings: { ...settings, photon_enabled: body.photon_enabled } }),
  );
});

describe("Location Services (PCC)", () => {
  it("shows safe operational state, a locked fallback and links to the existing controls", async () => {
    render(<LocationServicesPage />);
    expect(await screen.findByText("Configured for this environment")).toBeInTheDocument();
    expect(screen.getByText(/http:\/\/10\.255\.0\.9:2322 \(fixed \/api path\)/)).toBeInTheDocument();
    expect(screen.getByText(/Allowed private networks: 10\.255\.0\.0\/24\./)).toBeInTheDocument();
    expect(screen.getByText("Locked")).toBeInTheDocument();
    expect(screen.getByText(/awaiting live validation/)).toBeInTheDocument();
    const availability = screen.getByText(/Switch it on or off in/);
    expect(within(availability).getByRole("link", { name: "Modules & Features" })).toHaveAttribute(
      "href",
      "/modules",
    );
    const monitoring = screen.getByText(/are managed in/);
    expect(within(monitoring).getByRole("link", { name: "Health" })).toHaveAttribute("href", "/health");
    expect(screen.getByText("Deployment limit: 40.", { exact: false })).toBeInTheDocument();
    const usage = screen.getByRole("table");
    expect(within(usage).getByText("12")).toBeInTheDocument();
  });

  it("saves the full settings with an audit reason and confirmation", async () => {
    render(<LocationServicesPage />);
    const toggle = await screen.findByRole("checkbox", { name: /Use the private provider/ });
    fireEvent.click(toggle);
    fireEvent.click(screen.getByRole("button", { name: "Review and save" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText(/Reason for this administrative action/), {
      target: { value: "Enable the DEV pilot of location search" },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save settings" }));
    await waitFor(() => expect(put).toHaveBeenCalled());
    const [path, body] = put.mock.calls[0] as [string, Record<string, unknown>];
    expect(path).toBe("/location-services");
    expect(body).toMatchObject({
      ...settings,
      photon_enabled: true,
      reason: "Enable the DEV pilot of location search",
      confirmed: true,
    });
    expect(await screen.findByText(/saved and audited/)).toBeInTheDocument();
  });

  it("lets only the Owner change the private destination, and says so", async () => {
    role = "platform_administrator";
    const { unmount } = render(<LocationServicesPage />);
    const host = await screen.findByLabelText("Server IP address");
    await waitFor(() => expect(host).toBeDisabled());
    expect(screen.getByLabelText("Port")).toBeDisabled();
    expect(screen.getByLabelText("Protocol")).toBeDisabled();
    expect(screen.getByText(/Only the Platform Owner can change where customer searches are sent/)).toBeInTheDocument();
    unmount();

    role = "platform_owner";
    render(<LocationServicesPage />);
    const ownerHost = await screen.findByLabelText("Server IP address");
    await waitFor(() => expect(ownerHost).toBeEnabled());
    fireEvent.change(ownerHost, { target: { value: " 10.255.0.12 " } });
    fireEvent.change(screen.getByLabelText("Port"), { target: { value: "2400" } });
    fireEvent.click(screen.getByRole("button", { name: "Review and save" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/changes where customer searches are sent/)).toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText(/Reason for this administrative action/), {
      target: { value: "Move Photon to the new private server" },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save settings" }));
    await waitFor(() => expect(put).toHaveBeenCalled());
    const [, body] = put.mock.calls[0] as [string, Record<string, unknown>];
    expect(body).toMatchObject({ photon_host: "10.255.0.12", photon_port: 2400, photon_scheme: "http" });
  });

  it("explains an allowlist that is not set and the resulting problem", async () => {
    get.mockImplementation((path: string) => {
      if (path === "/auth/me") return Promise.resolve({ id: "operator", role: "platform_owner" });
      return Promise.resolve({
        ...overview,
        endpoint_problem: "MYKHAYA_PRIVATE_SERVICE_ALLOWED_NETWORKS is not set for this environment.",
        allowed_networks: { status: "missing", networks: [] },
        providers: [{ ...overview.providers[0], configured: false }, overview.providers[1]],
      });
    });
    render(<LocationServicesPage />);
    expect(await screen.findByText("Not configured")).toBeInTheDocument();
    expect(screen.getByText(/is not set for this environment\./)).toBeInTheDocument();
    expect(screen.getByText(/stays off until it is/)).toBeInTheDocument();
  });
});

describe("Location Services (PCC) — Release B.1", () => {
  it("shows dataset freshness from the stored record and the new settings", async () => {
    get.mockImplementation((path: string) => {
      if (path === "/location-services") {
        return Promise.resolve({
          ...overview,
          settings: { ...overview.settings, max_results_expanded: 15, previous_locations_enabled: true },
          ceilings: { ...overview.ceilings, max_results_expanded: 15 },
          dataset: {
            data_date: "2026-11-20",
            age_days: 24,
            status: "aging",
            last_success_at: "2026-12-14T06:00:00Z",
            last_attempt_at: "2026-12-14T06:00:00Z",
            last_failure_category: null,
            unconfirmed: false,
          },
        });
      }
      return Promise.resolve({
        administrator: { id: "a1", email: "o@example.com", display_name: "Owner", role, mfa_enabled: true },
        session_status: "full",
      });
    });
    render(<LocationServicesPage />);
    expect(await screen.findByText("Aging")).toBeInTheDocument();
    expect(screen.getByText(/Data from 2026-11-20 \(24 days old\)/)).toBeInTheDocument();
    expect(screen.getByText(/opening this page does not contact/)).toBeInTheDocument();
    expect(screen.getByLabelText(/Results after “Show more places”/)).toHaveValue(15);
    expect(screen.getByRole("checkbox", { name: /Offer previously used locations/ })).toBeChecked();
  });

  it("says Unknown when the API reports no dataset date", async () => {
    get.mockImplementation((path: string) =>
      path === "/location-services"
        ? Promise.resolve(overview)
        : Promise.resolve({
            administrator: { id: "a1", email: "o@example.com", display_name: "Owner", role, mfa_enabled: true },
            session_status: "full",
          }),
    );
    render(<LocationServicesPage />);
    expect(await screen.findByText(/does not report dataset freshness/)).toBeInTheDocument();
  });
});
