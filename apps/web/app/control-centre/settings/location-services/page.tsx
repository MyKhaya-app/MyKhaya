"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import { MapPin } from "lucide-react";
import { platformApi } from "@mykhaya/api-client";
import { PlatformShell } from "@/components/platform-shell";
import { useReauthGuard } from "@/components/platform-reauth-modal";
import { CcPage } from "@/components/control-centre/page-shell";
import { CcPageHeader } from "@/components/control-centre/page-header";
import { CcCard, CcSection } from "@/components/control-centre/section";
import { CcBadge, type CcBadgeTone } from "@/components/control-centre/badge";
import { CcNotice, CcLoadingState } from "@/components/control-centre/status-message";
import { CcTable, type CcTableColumn } from "@/components/control-centre/table";
import { CcConfirmDialog } from "@/components/control-centre/dialog";
import { CcField } from "@/components/control-centre/form-field";
import { CcToggle } from "@/components/control-centre/toggle";
import type { PlatformActor } from "@/components/platform-types";

/**
 * PCC Settings → Location Services (docs/architecture/location-services.md
 * §11, decisions D-5 and D-13). Operational configuration and aggregate
 * visibility only: no searches, addresses, coordinates, events, Homes or
 * people. The private Photon destination is managed here by the Owner only,
 * bounded by the deployment's private service network allowlist (shown
 * read-only). Changes need recent authentication, a reason and confirmation,
 * and are audited. The global on/off switch is the existing Modules &
 * Features control.
 */

type LocationSettings = {
  photon_enabled: boolean;
  photon_scheme: "http" | "https";
  photon_host: string | null;
  photon_port: number;
  min_query_length: number;
  debounce_ms: number;
  max_results: number;
  // Release B.1 (D-17, D-21). Optional so a response from an older API still types.
  max_results_expanded?: number;
  previous_locations_enabled?: boolean;
  photon_timeout_ms: number;
  per_actor_per_minute: number;
  per_home_per_minute: number;
  photon_per_second: number;
};

type Provider = {
  key: "photon" | "geoapify";
  name: string;
  role: "primary" | "fallback";
  configured: boolean;
  enabled: boolean;
  locked?: boolean;
  locked_reason?: string;
  circuit?: { process: string; state: "closed" | "open" | "half_open" }[];
};

type MonitorState = {
  state: string;
  confidence: string | null;
  public_visible: boolean;
  last_checked_at: string | null;
  last_success_at: string | null;
  last_latency_ms: number | null;
  last_failure_category: string | null;
} | null;

type UsageDay = { date: string } & Record<string, number | string>;

type Overview = {
  environment: string;
  feature_enabled: boolean;
  settings: LocationSettings;
  effective: LocationSettings;
  ceilings: Record<
    "photon_timeout_ms" | "per_actor_per_minute" | "per_home_per_minute" | "photon_per_second" | "max_results_expanded",
    number
  >;
  endpoint_problem: string | null;
  allowed_networks: { status: "missing" | "invalid" | "configured"; networks: string[] };
  providers: Provider[];
  monitoring: Record<"location.photon" | "location.lookup", MonitorState>;
  usage: UsageDay[];
  updated_at: string | null;
  // Photon dataset freshness (D-20), read from the stored record only.
  dataset?: DatasetFreshness;
};

type DatasetFreshness = {
  data_date: string | null;
  age_days: number | null;
  status: "current" | "aging" | "stale" | "unknown";
  last_success_at: string | null;
  last_attempt_at: string | null;
  last_failure_category: string | null;
  unconfirmed: boolean;
};

const FRESHNESS: Record<DatasetFreshness["status"], { label: string; tone: CcBadgeTone }> = {
  current: { label: "Current", tone: "success" },
  aging: { label: "Aging", tone: "warning" },
  stale: { label: "Stale", tone: "danger" },
  unknown: { label: "Unknown", tone: "neutral" },
};

const DESTINATION_FIELDS = ["photon_scheme", "photon_host", "photon_port"] as const;

function destinationChanged(saved: LocationSettings, draft: LocationSettings): boolean {
  return DESTINATION_FIELDS.some((key) => (saved[key] ?? null) !== (draft[key] ?? null));
}

function allowlistSummary(value: Overview["allowed_networks"]): string {
  if (value.status === "configured") return `Allowed private networks: ${value.networks.join(", ")}.`;
  if (value.status === "invalid") {
    return "MYKHAYA_PRIVATE_SERVICE_ALLOWED_NETWORKS is invalid in this environment, so no destination is allowed.";
  }
  return "MYKHAYA_PRIVATE_SERVICE_ALLOWED_NETWORKS is not set in this environment, so location search stays off until it is.";
}

const NUMERIC_FIELDS: {
  key: Exclude<
    keyof LocationSettings,
    "photon_enabled" | "previous_locations_enabled" | (typeof DESTINATION_FIELDS)[number]
  >;
  label: string;
  hint: string;
  min: number;
  max: number;
  ceiling?: keyof Overview["ceilings"];
}[] = [
  { key: "min_query_length", label: "Minimum characters before searching", hint: "3–10. Enforced by the API.", min: 3, max: 10 },
  { key: "debounce_ms", label: "Typing pause before searching (ms)", hint: "250–1500. Applied by the app, not a security control: the rate limits below are.", min: 250, max: 1500 },
  { key: "max_results", label: "Results shown", hint: "1–5.", min: 1, max: 5 },
  {
    key: "max_results_expanded",
    label: "Results after “Show more places”",
    hint: "5–20; one explicit request, never automatic.",
    min: 5,
    max: 20,
    ceiling: "max_results_expanded",
  },
  { key: "photon_timeout_ms", label: "Provider timeout (ms)", hint: "Per search; no retries.", min: 500, max: 5000, ceiling: "photon_timeout_ms" },
  { key: "per_actor_per_minute", label: "Searches per person per minute", hint: "", min: 1, max: 600, ceiling: "per_actor_per_minute" },
  { key: "per_home_per_minute", label: "Searches per Home per minute", hint: "", min: 1, max: 2000, ceiling: "per_home_per_minute" },
  { key: "photon_per_second", label: "Provider requests per second (this environment)", hint: "", min: 1, max: 200, ceiling: "photon_per_second" },
];

const STATE_TONE: Record<string, CcBadgeTone> = {
  healthy: "success",
  degraded: "warning",
  unavailable: "danger",
  unknown: "neutral",
  not_applicable: "neutral",
  disabled: "neutral",
};

function readable(value: string | null): string {
  if (!value) return "Never";
  return new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "short" }).format(new Date(value));
}

function failures(day: UsageDay): number {
  return Object.entries(day)
    .filter(([key]) => key.startsWith("failed_"))
    .reduce((total, [, value]) => total + Number(value), 0);
}

const USAGE_COLUMNS: CcTableColumn<UsageDay>[] = [
  { key: "date", header: "Day (UTC)", render: (day) => day.date },
  { key: "lookups", header: "Searches sent", render: (day) => Number(day.lookups ?? 0) },
  { key: "succeeded", header: "With results", render: (day) => Number(day.succeeded ?? 0) },
  { key: "no_results", header: "No results", render: (day) => Number(day.no_results ?? 0) },
  { key: "failed", header: "Failed", render: (day) => failures(day) },
  { key: "rate_limited", header: "Rate limited", render: (day) => Number(day.rate_limited ?? 0) },
  { key: "circuit_open", header: "Refused (circuit open)", render: (day) => Number(day.circuit_open ?? 0) },
  { key: "selections_saved", header: "Places saved", render: (day) => Number(day.selections_saved ?? 0) },
];

export default function LocationServicesPage() {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [draft, setDraft] = useState<LocationSettings | null>(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [isOwner, setIsOwner] = useState(false);
  const { guarded, modal } = useReauthGuard();

  const load = useCallback(async () => {
    setError("");
    try {
      const [loaded, actor] = await Promise.all([
        platformApi.get<Overview>("/location-services"),
        platformApi.get<PlatformActor>("/auth/me").catch(() => null),
      ]);
      setOverview(loaded);
      setDraft(loaded.settings);
      setIsOwner(actor?.role === "platform_owner");
    } catch (cause) {
      setError((cause as Error).message || "Could not load Location Services.");
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  const save = useCallback(
    (reason: string) =>
      guarded(async () => {
        if (!draft) return;
        setError("");
        setMessage("");
        try {
          const saved = await platformApi.put<Overview>("/location-services", {
            ...draft,
            photon_host: draft.photon_host?.trim() ? draft.photon_host.trim() : null,
            reason,
            confirmed: true,
          });
          setOverview(saved);
          setDraft(saved.settings);
          setMessage("Location Services settings were saved and audited. They apply to the next search.");
          setConfirming(false);
        } catch (cause) {
          setError((cause as Error).message || "Could not save Location Services settings.");
        }
      })(),
    [draft, guarded],
  );

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    setConfirming(true);
  }

  const photon = overview?.providers.find((item) => item.key === "photon");
  const geoapify = overview?.providers.find((item) => item.key === "geoapify");

  return (
    <PlatformShell>
      <CcPage>
        <CcPageHeader
          eyebrow="Platform settings"
          title={
            <>
              <MapPin size={20} aria-hidden="true" /> Location Services
            </>
          }
          description="Place search for the Calendar location field. Manual location entry always works, whatever is set here."
        />
        {error && <CcNotice tone="error">{error}</CcNotice>}
        {message && <CcNotice tone="success">{message}</CcNotice>}
        {!overview || !draft ? (
          !error && <CcLoadingState label="Loading Location Services" />
        ) : (
          <>
            <CcSection title="Availability">
              <CcCard>
                <p>
                  Location search is{" "}
                  <CcBadge tone={overview.feature_enabled ? "success" : "neutral"}>
                    {overview.feature_enabled ? "on" : "off"}
                  </CcBadge>{" "}
                  in {overview.environment}. Switch it on or off in{" "}
                  <Link href="/modules">Modules &amp; Features</Link> (Location search). It is
                  available on every plan that includes Calendar.
                </p>
              </CcCard>
            </CcSection>

            <CcSection title="Providers">
              <CcCard>
                <h3>{photon?.name ?? "Photon (private)"} · primary</h3>
                <p>
                  Server:{" "}
                  <CcBadge tone={photon?.configured ? "success" : "warning"}>
                    {photon?.configured ? "Configured for this environment" : "Not configured"}
                  </CcBadge>{" "}
                  {overview.settings.photon_host
                    ? `${overview.settings.photon_scheme}://${overview.settings.photon_host}:${overview.settings.photon_port} (fixed /api path)`
                    : "No private server set."}
                </p>
                {overview.endpoint_problem && <CcNotice tone="warning">{overview.endpoint_problem}</CcNotice>}
                <p>{allowlistSummary(overview.allowed_networks)} This list is set in deployment configuration, not here.</p>
                {photon?.circuit && photon.circuit.length > 0 ? (
                  <ul>
                    {photon.circuit.map((item) => (
                      <li key={item.process}>
                        Circuit on {item.process}:{" "}
                        <CcBadge tone={item.state === "closed" ? "success" : "warning"}>
                          {item.state.replace("_", " ")}
                        </CcBadge>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p>No API process has reported its circuit state recently (unknown).</p>
                )}
              </CcCard>
              <CcCard>
                <h3>{geoapify?.name ?? "Geoapify"} · fallback</h3>
                <p>
                  <CcBadge tone="neutral">Locked</CcBadge> {geoapify?.locked_reason}
                </p>
              </CcCard>
            </CcSection>

            <CcSection title="Monitoring">
              <CcCard>
                {(["location.lookup", "location.photon"] as const).map((key) => {
                  const state = overview.monitoring[key];
                  return (
                    <p key={key}>
                      <strong>{key === "location.lookup" ? "Location Services (effective)" : "Primary provider"}</strong>
                      {": "}
                      {state ? (
                        <>
                          <CcBadge tone={STATE_TONE[state.state] ?? "neutral"}>
                            {state.state.replace("_", " ")}
                          </CcBadge>{" "}
                          Last checked {readable(state.last_checked_at)}
                          {key === "location.lookup" &&
                            (state.public_visible
                              ? " · reported on the public status page"
                              : " · not yet on the public status page (awaiting live validation)")}
                        </>
                      ) : (
                        "Not yet monitored"
                      )}
                    </p>
                  );
                })}
                <p>
                  Checks, history, alerts and public reporting are managed in{" "}
                  <Link href="/health">Health</Link>.
                </p>
              </CcCard>
              <CcCard>
                <h3>Dataset</h3>
                {overview.dataset ? (
                  <>
                    <p>
                      <CcBadge tone={FRESHNESS[overview.dataset.status].tone}>
                        {FRESHNESS[overview.dataset.status].label}
                      </CcBadge>{" "}
                      {overview.dataset.data_date
                        ? `Data from ${overview.dataset.data_date} (${overview.dataset.age_days} day${
                            overview.dataset.age_days === 1 ? "" : "s"
                          } old)`
                        : "No reliable dataset date reported"}
                      {overview.dataset.unconfirmed && " · not confirmed in the last day"}
                    </p>
                    <p>
                      Last successful check {readable(overview.dataset.last_success_at)}
                      {overview.dataset.last_failure_category &&
                        ` · last attempt failed (${overview.dataset.last_failure_category.replace("_", " ")})`}
                    </p>
                  </>
                ) : (
                  <p>Unknown: this API does not report dataset freshness.</p>
                )}
                <p>
                  Checked by scheduled monitoring at most every 6 hours; opening this page does not contact
                  the provider. Current up to 14 days, Aging 15–30, Stale after 30. An internal diagnostic only:
                  it never changes the public status page.
                </p>
              </CcCard>
            </CcSection>

            <CcSection title="Settings">
              <CcCard>
                <form onSubmit={onSubmit} className="cc-form">
                  <CcToggle
                    label="Use the private provider"
                    name="photon_enabled"
                    checked={draft.photon_enabled}
                    onChange={(event) => setDraft({ ...draft, photon_enabled: event.target.checked })}
                  />
                  <p className="cc-field-help">Emergency switch: off stops every search immediately.</p>
                  <CcToggle
                    label="Offer previously used locations"
                    name="previous_locations_enabled"
                    checked={draft.previous_locations_enabled ?? true}
                    onChange={(event) => setDraft({ ...draft, previous_locations_enabled: event.target.checked })}
                  />
                  <p className="cc-field-help">
                    From Calendar events each person can see. Works without the provider.
                  </p>
                  <fieldset>
                    <legend>Private Photon server</legend>
                    <p>
                      {isOwner
                        ? "Where customer searches are sent. Use a private IP address inside the allowed networks; the provider path is fixed."
                        : "Only the Platform Owner can change where customer searches are sent."}
                    </p>
                    <CcField label="Protocol">
                      <select
                        value={draft.photon_scheme}
                        disabled={!isOwner}
                        onChange={(event) =>
                          setDraft({ ...draft, photon_scheme: event.target.value === "https" ? "https" : "http" })
                        }
                      >
                        <option value="http">http</option>
                        <option value="https">https</option>
                      </select>
                    </CcField>
                    <CcField label="Server IP address" help="A private IP address, not a host name.">
                      <input
                        type="text"
                        inputMode="decimal"
                        autoComplete="off"
                        spellCheck={false}
                        maxLength={45}
                        value={draft.photon_host ?? ""}
                        disabled={!isOwner}
                        onChange={(event) => setDraft({ ...draft, photon_host: event.target.value })}
                      />
                    </CcField>
                    <CcField label="Port" help="1–65535.">
                      <input
                        type="number"
                        min={1}
                        max={65535}
                        value={draft.photon_port}
                        disabled={!isOwner}
                        onChange={(event) => setDraft({ ...draft, photon_port: Number(event.target.value) })}
                      />
                    </CcField>
                  </fieldset>
                  {NUMERIC_FIELDS.map((field) => {
                    const ceiling = field.ceiling ? overview.ceilings[field.ceiling] : undefined;
                    const max = ceiling !== undefined ? Math.min(field.max, ceiling) : field.max;
                    return (
                      <CcField
                        key={field.key}
                        label={field.label}
                        help={[field.hint, ceiling !== undefined ? `Deployment limit: ${ceiling}.` : ""]
                          .filter(Boolean)
                          .join(" ")}
                      >
                        <input
                          type="number"
                          min={field.min}
                          max={max}
                          value={draft[field.key]}
                          onChange={(event) =>
                            setDraft({ ...draft, [field.key]: Number(event.target.value) })
                          }
                        />
                      </CcField>
                    );
                  })}
                  <button type="submit">Review and save</button>
                </form>
              </CcCard>
            </CcSection>

            <CcSection title="Usage (last 7 days)">
              <CcCard>
                <p>Aggregate counts only. No searches, places or people are recorded.</p>
                <CcTable columns={USAGE_COLUMNS} rows={overview.usage} rowKey={(day) => day.date} />
              </CcCard>
            </CcSection>
          </>
        )}
      </CcPage>
      {confirming && (
        <CcConfirmDialog
          open
          onClose={() => setConfirming(false)}
          title="Save Location Services settings?"
          description={
            overview && draft && destinationChanged(overview.settings, draft)
              ? "This changes where customer searches are sent in this environment, from the next search. This change is audited."
              : "The new settings apply to the next search in this environment. This change is audited."
          }
          confirmLabel="Save settings"
          onConfirm={(formData) => {
            const raw = formData.get("audit_reason");
            return save(typeof raw === "string" ? raw : "");
          }}
        />
      )}
      {modal}
    </PlatformShell>
  );
}
