"use client";

import { useCallback, useEffect, useState, type FormEvent, type KeyboardEvent } from "react";
import Link from "next/link";
import { CalendarRange, Check, Info, Lock, Palette, Plus, Sparkles } from "lucide-react";
import { ApiError, platformApi } from "@mykhaya/api-client";
import type { ThemeKey } from "@mykhaya/shared-types";
import { PlatformShell } from "@/components/platform-shell";
import { useReauthGuard } from "@/components/platform-reauth-modal";
import { titleCase } from "@/components/platform-format";
import { CcPage } from "@/components/control-centre/page-shell";
import { CcPageHeader } from "@/components/control-centre/page-header";
import { CcCard, CcSection } from "@/components/control-centre/section";
import { CcBadge, type CcBadgeTone } from "@/components/control-centre/badge";
import { CcNotice, CcLoadingState } from "@/components/control-centre/status-message";
import { CcMetadataGrid, CcMetadataItem } from "@/components/control-centre/metadata-grid";
import { CcTable, type CcTableColumn } from "@/components/control-centre/table";
import { CcDialog, CcDialogActions, CcConfirmDialog } from "@/components/control-centre/dialog";
import { CcField } from "@/components/control-centre/form-field";
import { isClientSupported, presentationFor } from "@/components/themes/registry";
import { NATIVE_ICON_KEYS } from "@/components/native-icon-keys";

/*
 * Platform → Themes. Mirrors GET/PUT/POST/DELETE /platform/themes
 * (apps/api/mykhaya/routers/platform_themes.py). The server is the only
 * authority: it protects Classic, validates every window, enforces roles,
 * recent authentication, the audit reason and confirmation, and resets
 * selections when a theme is disabled. This page only presents that state
 * and collects an operator's intent; it never offers CSS, HTML, scripts,
 * URLs or artwork.
 */

type WindowKind = "annual" | "single_day" | "one_off" | "permanent";

type ThemeWindow = {
  id: string;
  kind: WindowKind;
  start_month: number | null;
  start_day: number | null;
  end_month: number | null;
  end_day: number | null;
  start_date: string | null;
  end_date: string | null;
  valid: boolean;
  covers_today?: boolean;
  current: boolean;
  updated_at: string | null;
};

type PlatformThemeRow = {
  key: ThemeKey;
  name: string;
  description: string;
  version: number;
  category: "standard" | "seasonal";
  protected: boolean;
  window_kinds: WindowKind[];
  activation_policy: "default" | "explicit_selection" | "invitation" | "automatic";
  // How eligible people get the theme (ADR 0015 amendment). Absent on
  // Classic and on older servers.
  activation?: ThemeActivation;
  enabled: boolean;
  configured?: boolean;
  selections_reset_at: string | null;
  updated_at: string | null;
  permitted: { start_month: number; start_day: number; end_month: number; end_day: number } | null;
  windows: ThemeWindow[];
  max_windows?: number;
  // An AvailabilityState; typed as string so a newer server's value still renders.
  availability: { reason: string; available_until: string | null; available_from: string | null };
  entitlement: { key: string; plans: { plan: string; included: boolean }[] } | null;
};

type ActivationMode = "manual" | "invite" | "automatic";

type ThemeActivation = {
  // The stored decision, and the season (first day) it was authorised for.
  mode: ActivationMode;
  season_starts_on: string | null;
  // What is in force on the reference date: Manual once the authorised
  // season has ended (lapsed) or before it starts (pending).
  effective_mode: ActivationMode;
  lapsed: boolean;
  pending: boolean;
  next_season_starts_on: string | null;
  welcome_enabled: boolean;
  welcome_template: string | null;
  // Optional for older servers without welcome reissues.
  welcome?: ThemeWelcome;
};

// The seasonal welcome announcement for the current season (Owner approval
// 2026-12-08). `acknowledgements` counts acknowledgements of this revision
// only: not deliveries, impressions or the eligible population.
type ThemeWelcome = {
  season_starts_on: string | null;
  revision: number;
  acknowledgements: number;
  reissued_at: string | null;
  reissued_by: string | null;
  reissue_refusal: string | null;
  preview: { title: string; message: string } | null;
};

const MODE_LABEL: Record<ActivationMode, string> = {
  manual: "Manual",
  invite: "Invite",
  automatic: "Automatic",
};

type ThemesOverview = {
  evaluated_at: string;
  reference_timezone: string;
  reference_date: string;
  max_propagation_minutes: number;
  can_manage: boolean;
  feature: { key: string; enabled: boolean; release_state: string };
  themes: PlatformThemeRow[];
  // Absent on older servers.
  seasonal_enablement?: SeasonalEnablement;
};

/*
 * Seasonal themes enablement (ADR 0015 amendment, 2026-12-08): one global
 * policy for seasonal themes only, separate from the App Themes capability
 * and from each theme's own configuration. Mirrors
 * /platform/themes/seasonal-enablement.
 */
type EnablementMode = "user_controlled" | "enabled_by_default";

type SeasonalEnablement = {
  mode: EnablementMode;
  configured: boolean;
  // The current "Enable for all eligible users" action, if any.
  action: { applied_at: string | null; people: number | null } | null;
  action_available: boolean;
  entitlement: { key: string; plans: { plan: string; included: boolean }[] };
};

type EnablementImpact = {
  // Exact: people who switched seasonal themes off themselves.
  explicit_off: number;
  // False when there are too many to resolve; eligible/excluded are then null.
  resolved: boolean;
  eligible: number | null;
  excluded: number | null;
  currently_granted: number;
  limit: number;
};

type EnablementPending = { action: "policy"; mode: EnablementMode } | { action: "enable_all"; impact: EnablementImpact };

const ENABLEMENT_LABEL: Record<EnablementMode, string> = {
  user_controlled: "User controlled",
  enabled_by_default: "Enabled by default",
};

function includedPlans(plans: { plan: string; included: boolean }[]): string {
  const included = plans.filter((plan) => plan.included).map((plan) => titleCase(plan.plan));
  return included.length ? included.join(" and ") : "No plan";
}

function people(count: number | null | undefined): string {
  if (count === null || count === undefined) return "—";
  return `${count.toLocaleString("en-GB")} ${count === 1 ? "person" : "people"}`;
}

type WindowDraft = {
  kind: WindowKind;
  start_month: string;
  start_day: string;
  end_month: string;
  end_day: string;
  start_date: string;
  end_date: string;
};

type Pending =
  | { action: "enable" | "disable"; theme: PlatformThemeRow }
  | { action: "activation"; theme: PlatformThemeRow; mode: ActivationMode; welcome: boolean }
  | { action: "reissue"; theme: PlatformThemeRow; welcome: ThemeWelcome }
  | { action: "create" | "update"; theme: PlatformThemeRow; windowId: string | null; draft: WindowDraft }
  | { action: "delete"; theme: PlatformThemeRow; window: ThemeWindow };

const MONTHS = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
];

const KIND_LABEL: Record<WindowKind, string> = {
  annual: "Every year",
  single_day: "Single day",
  one_off: "One-off dates",
  permanent: "Permanent",
};

function safeError(cause: unknown, fallback: string): string {
  return cause instanceof ApiError ? cause.message : fallback;
}

/** A server local date (YYYY-MM-DD) as "24 December 2026", with no timezone shift. */
function localDate(value: string | null, withYear = true): string {
  if (!value) return "—";
  const parsed = Date.parse(`${value}T00:00:00Z`);
  if (!Number.isFinite(parsed)) return value;
  return new Intl.DateTimeFormat("en-GB", {
    day: "numeric",
    month: "long",
    ...(withYear ? { year: "numeric" } : {}),
    timeZone: "UTC",
  }).format(new Date(parsed));
}

function previousLocalDate(value: string): string {
  const parsed = Date.parse(`${value}T00:00:00Z`);
  return new Date(parsed - 86_400_000).toISOString().slice(0, 10);
}

function monthDay(month: number | null, day: number | null): string {
  return month && day ? `${day} ${MONTHS[month - 1]}` : "—";
}

/** The last day of an exclusive month/day end ("1 January" → "31 December"). */
function lastMonthDay(month: number | null, day: number | null): string {
  if (!month || !day) return "—";
  const previous = new Date(Date.UTC(2025, month - 1, day) - 86_400_000);
  return `${previous.getUTCDate()} ${MONTHS[previous.getUTCMonth()]}`;
}

function instant(value: string | null, timezone: string): string {
  if (!value) return "—";
  return new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "short", timeZone: timezone }).format(
    new Date(value),
  );
}

/** Lasts until the day before an exclusive instant, in the reference timezone. */
function lastDayBefore(value: string, timezone: string): string {
  return new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", timeZone: timezone }).format(
    new Date(Date.parse(value) - 1),
  );
}

function describeWindow(window: Pick<ThemeWindow, keyof Omit<ThemeWindow, "id" | "valid" | "current" | "updated_at">>): string {
  switch (window.kind) {
    case "annual":
      return `Every year, ${monthDay(window.start_month, window.start_day)} to ${lastMonthDay(window.end_month, window.end_day)} (ends before ${monthDay(window.end_month, window.end_day)})`;
    case "single_day":
      return localDate(window.start_date);
    case "one_off":
      return window.end_date
        ? `${localDate(window.start_date)} to ${localDate(previousLocalDate(window.end_date))} (ends before ${localDate(window.end_date)})`
        : localDate(window.start_date);
    default:
      return "Permanent";
  }
}

function availabilityBadge(theme: PlatformThemeRow, timezone: string): { tone: CcBadgeTone; label: string; detail: string | null } {
  const { reason, available_until, available_from } = theme.availability;
  switch (reason) {
    case "always":
      return { tone: "success", label: "Always available", detail: "Every person, every plan." };
    case "available":
      return {
        tone: "success",
        label: "Available today",
        detail: available_until ? `Until the end of ${lastDayBefore(available_until, timezone)}.` : null,
      };
    case "scheduled":
      return { tone: "info", label: "Scheduled", detail: available_from ? `From ${localDate(available_from)}.` : null };
    case "outside_window":
      return { tone: "warning", label: "Enabled, nothing scheduled", detail: "No current or future window." };
    case "theme_disabled":
      return { tone: "neutral", label: "Disabled", detail: "Not offered to anyone." };
    default:
      return { tone: "neutral", label: titleCase(String(reason)), detail: null };
  }
}

function windowStatus(window: ThemeWindow, referenceDate: string): { tone: CcBadgeTone; label: string } {
  if (!window.valid) return { tone: "danger", label: "Ignored (invalid)" };
  if (window.current) return { tone: "success", label: "Current" };
  if (window.covers_today) return { tone: "neutral", label: "Covers today (theme disabled)" };
  if (window.kind !== "annual") {
    const end = window.kind === "single_day" ? window.start_date : window.end_date && previousLocalDate(window.end_date);
    if (end && end < referenceDate) return { tone: "neutral", label: "Ended" };
  }
  return { tone: "info", label: "Upcoming" };
}

function emptyDraft(theme: PlatformThemeRow): WindowDraft {
  const kind = theme.window_kinds[0] ?? "annual";
  return { kind, start_month: "", start_day: "", end_month: "", end_day: "", start_date: "", end_date: "" };
}

function draftFrom(window: ThemeWindow): WindowDraft {
  const text = (value: number | string | null) => (value === null ? "" : String(value));
  return {
    kind: window.kind,
    start_month: text(window.start_month),
    start_day: text(window.start_day),
    end_month: text(window.end_month),
    end_day: text(window.end_day),
    start_date: text(window.start_date),
    end_date: text(window.end_date),
  };
}

/** The request body for a draft: only the fields its kind uses. */
function windowPayload(draft: WindowDraft): Record<string, unknown> {
  const number = (value: string) => (value.trim() === "" ? null : Number(value));
  if (draft.kind === "annual") {
    return {
      kind: "annual",
      start_month: number(draft.start_month),
      start_day: number(draft.start_day),
      end_month: number(draft.end_month),
      end_day: number(draft.end_day),
    };
  }
  if (draft.kind === "single_day") return { kind: "single_day", start_date: draft.start_date || null };
  if (draft.kind === "one_off") {
    return { kind: "one_off", start_date: draft.start_date || null, end_date: draft.end_date || null };
  }
  return { kind: draft.kind };
}

function draftSummary(draft: WindowDraft): string {
  const payload = windowPayload(draft);
  return describeWindow({
    kind: draft.kind,
    start_month: (payload.start_month as number | null) ?? null,
    start_day: (payload.start_day as number | null) ?? null,
    end_month: (payload.end_month as number | null) ?? null,
    end_day: (payload.end_day as number | null) ?? null,
    start_date: (payload.start_date as string | null) ?? null,
    end_date: (payload.end_date as string | null) ?? null,
  });
}

function permittedLabel(theme: PlatformThemeRow): string {
  const permitted = theme.permitted;
  if (!permitted) return "—";
  return `${monthDay(permitted.start_month, permitted.start_day)} to ${lastMonthDay(permitted.end_month, permitted.end_day)} each year (ends before ${monthDay(permitted.end_month, permitted.end_day)}). Never permanent.`;
}

function entitlementLabel(theme: PlatformThemeRow): string {
  if (!theme.entitlement) return "None. Included on every plan.";
  const included = theme.entitlement.plans.filter((plan) => plan.included).map((plan) => titleCase(plan.plan));
  return included.length ? `Included with ${included.join(" and ")}` : "Not included on any plan";
}

export default function PlatformThemesPage() {
  const [overview, setOverview] = useState<ThemesOverview | null>(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [editor, setEditor] = useState<{ theme: PlatformThemeRow; windowId: string | null; draft: WindowDraft } | null>(
    null,
  );
  const [editorError, setEditorError] = useState("");
  const [pending, setPending] = useState<Pending | null>(null);
  const [selectedThemeKey, setSelectedThemeKey] = useState<ThemeKey | null>(null);
  const [activeTab, setActiveTab] = useState<ThemeTab>("activation");
  const [enablementPending, setEnablementPending] = useState<EnablementPending | null>(null);
  const [reviewingImpact, setReviewingImpact] = useState(false);
  const { guarded, modal } = useReauthGuard();

  const load = useCallback(async () => {
    setError("");
    try {
      setOverview(await platformApi.get<ThemesOverview>("/themes"));
    } catch (cause) {
      setError(safeError(cause, "Could not load themes."));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!overview) return;
    setSelectedThemeKey((current) => {
      if (current && overview.themes.some((theme) => theme.key === current)) return current;
      return overview.themes.find((theme) => !theme.protected)?.key ?? overview.themes[0]?.key ?? null;
    });
  }, [overview]);

  const submit = useCallback(
    (change: Pending, reason: string) =>
      guarded(async () => {
        setError("");
        setMessage("");
        const body = { reason, confirmed: true };
        const theme = encodeURIComponent(change.theme.key);
        try {
          if (change.action === "activation") {
            await platformApi.put(`/themes/${theme}/activation`, {
              ...body,
              activation_mode: change.mode,
              welcome_enabled: change.mode === "automatic" && change.welcome,
            });
            setMessage(
              `${change.theme.name} activation is now ${MODE_LABEL[change.mode]} and the change was audited. Nobody's own choice, opt-out or icon was changed.`,
            );
          } else if (change.action === "reissue") {
            // The reviewed season and revision: refused (nothing changes) if
            // either has moved on since this review.
            await platformApi.post(`/themes/${theme}/welcome/reissue`, {
              ...body,
              expected_season_starts_on: change.welcome.season_starts_on,
              expected_revision: change.welcome.revision,
            });
            setMessage(
              `The ${change.theme.name} welcome was reissued and the action was audited. Eligible people see it the next time MyKhaya checks their theme.`,
            );
          } else if (change.action === "enable" || change.action === "disable") {
            await platformApi.put(`/themes/${theme}`, { ...body, enabled: change.action === "enable" });
            setMessage(
              change.action === "disable"
                ? `${change.theme.name} was disabled, every existing selection was reset, and the change was audited.`
                : `${change.theme.name} was enabled and the change was audited. Nobody's earlier choice was restored.`,
            );
          } else if (change.action === "create") {
            await platformApi.post(`/themes/${theme}/windows`, { ...body, ...windowPayload(change.draft) });
            setMessage("The availability window was added and the change was audited.");
          } else if (change.action === "update") {
            await platformApi.put(`/themes/${theme}/windows/${encodeURIComponent(change.windowId ?? "")}`, {
              ...body,
              ...windowPayload(change.draft),
            });
            setMessage("The availability window was changed and the change was audited.");
          } else if (change.action === "delete") {
            await platformApi.delete(`/themes/${theme}/windows/${encodeURIComponent(change.window.id)}`, body);
            setMessage("The availability window was deleted and the change was audited.");
          }
          setPending(null);
          setEditor(null);
          await load();
        } catch (cause) {
          // 403 is the recent-authentication challenge: the guard asks for
          // the password and retries this same change.
          if (cause instanceof ApiError && cause.status === 403) throw cause;
          const text = safeError(cause, "The change could not be saved.");
          setPending(null);
          // Reload first: load() clears the page error, so the refusal is
          // shown after it rather than wiped by it.
          await load();
          if ((change.action === "create" || change.action === "update") && editor) {
            setEditorError(text);
          } else {
            setError(text);
          }
        }
      })(),
    [editor, guarded, load],
  );

  const submitEnablement = useCallback(
    (change: EnablementPending, reason: string) =>
      guarded(async () => {
        setError("");
        setMessage("");
        const body = { reason, confirmed: true };
        try {
          if (change.action === "policy") {
            await platformApi.put("/themes/seasonal-enablement", { ...body, mode: change.mode });
            setMessage(
              `Seasonal themes are now ${ENABLEMENT_LABEL[change.mode]} and the change was audited. Nobody's stored setting, choice, opt-out or icon was changed.`,
            );
          } else {
            await platformApi.post("/themes/seasonal-enablement/enable-all", {
              ...body,
              expected_eligible: change.impact.eligible,
            });
            setMessage(
              `Seasonal themes were enabled for ${people(change.impact.eligible)} and the action was audited. They can switch them off again.`,
            );
          }
          setEnablementPending(null);
          await load();
        } catch (cause) {
          // 403 is the recent-authentication challenge: the guard asks for
          // the password and retries this same change.
          if (cause instanceof ApiError && cause.status === 403) throw cause;
          setEnablementPending(null);
          await load();
          setError(safeError(cause, "The change could not be saved."));
        }
      })(),
    [guarded, load],
  );

  async function reviewEnableAll() {
    setError("");
    setMessage("");
    setReviewingImpact(true);
    try {
      const impact = await platformApi.get<EnablementImpact>("/themes/seasonal-enablement/impact");
      if (!impact.resolved || impact.eligible === null) {
        setError(
          `${people(impact.explicit_off)} have switched seasonal themes off, more than the ${impact.limit.toLocaleString("en-GB")} that can be checked exactly in one action, so it cannot run. Nothing was changed.`,
        );
        return;
      }
      setEnablementPending({ action: "enable_all", impact });
    } catch (cause) {
      setError(safeError(cause, "Could not work out who would be affected."));
    } finally {
      setReviewingImpact(false);
    }
  }

  function openEditor(theme: PlatformThemeRow, window: ThemeWindow | null) {
    setEditorError("");
    setMessage("");
    setEditor({ theme, windowId: window?.id ?? null, draft: window ? draftFrom(window) : emptyDraft(theme) });
  }

  function reviewEditor(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!editor) return;
    setEditorError("");
    setPending({
      action: editor.windowId ? "update" : "create",
      theme: editor.theme,
      windowId: editor.windowId,
      draft: editor.draft,
    });
  }

  function setDraft(patch: Partial<WindowDraft>) {
    setEditor((current) => (current ? { ...current, draft: { ...current.draft, ...patch } } : current));
  }

  const timezone = overview?.reference_timezone ?? "UTC";
  const canManage = overview?.can_manage === true;
  const selectedTheme = overview?.themes.find((theme) => theme.key === selectedThemeKey) ?? null;

  /* Legacy table columns are intentionally no longer rendered: themes are
     presented as selectable cards, while the schedule still uses CcTable. */
  const columns: CcTableColumn<PlatformThemeRow>[] = [
    {
      key: "theme",
      header: "Theme",
      render: (theme) => (
        <>
          <strong>{theme.name}</strong>
          <p className="muted cc-table-subtext">{theme.description}</p>
        </>
      ),
    },
    {
      key: "category",
      header: "Category",
      render: (theme) => (theme.category === "seasonal" ? "Seasonal" : "Standard"),
    },
    {
      key: "state",
      header: "Platform state",
      render: (theme) =>
        theme.protected ? (
          <CcBadge tone="success">Permanent</CcBadge>
        ) : (
          <CcBadge tone={theme.enabled ? "success" : "neutral"}>{theme.enabled ? "Enabled" : "Disabled"}</CcBadge>
        ),
    },
    {
      key: "availability",
      header: "Availability today",
      render: (theme) => {
        const badge = availabilityBadge(theme, timezone);
        return (
          <>
            <CcBadge tone={badge.tone}>{badge.label}</CcBadge>
            {badge.detail && <p className="muted cc-table-subtext">{badge.detail}</p>}
          </>
        );
      },
    },
    {
      key: "windows",
      header: "Windows",
      align: "right",
      render: (theme) => (theme.protected ? "—" : theme.windows.length),
    },
    { key: "entitlement", header: "Plans", render: (theme) => entitlementLabel(theme) },
  ];
  void columns;

  return (
    <PlatformShell>
      <CcPage wide>
        <CcPageHeader
          eyebrow="Platform · Themes"
          title="Themes"
          description="Manage MyKhaya's appearance and seasonal experiences."
          meta={
            overview && (
              <span>
                Reference timezone: <strong>{overview.reference_timezone}</strong> · Today:{" "}
                {localDate(overview.reference_date)} · Changes reach open apps within{" "}
                {overview.max_propagation_minutes} minutes
              </span>
            )
          }
        />
        {error && <CcNotice tone="error">{error}</CcNotice>}
        {message && <CcNotice tone="success">{message}</CcNotice>}
        {overview && !canManage && (
          <CcNotice tone="info" icon={Lock}>
            You can view themes. Only Platform Owners and Administrators can change them.
          </CcNotice>
        )}

        {overview === null && !error ? (
          <CcLoadingState label="Loading themes…" />
        ) : overview ? (
          <>
            <div className="cc-theme-capability-bar" role="status">
              <div>
                <strong>App Themes</strong>
                <CcBadge tone={overview.feature.enabled ? "success" : "neutral"}>
                  {overview.feature.enabled ? "Enabled" : "Disabled"}
                </CcBadge>
                <span className="cc-theme-capability-help"><Info aria-hidden size={15} /> Global capability; no Home override. When disabled, Classic remains visible and saved choices are kept.</span>
              </div>
              <Link className="button secondary" href="/modules">Open Modules &amp; Features</Link>
            </div>

            {overview.seasonal_enablement && (
              <SeasonalEnablementControl
                enablement={overview.seasonal_enablement}
                timezone={timezone}
                canManage={canManage}
                reviewing={reviewingImpact}
                onPolicy={(mode) => {
                  setMessage("");
                  setEnablementPending({ action: "policy", mode });
                }}
                onEnableAll={() => void reviewEnableAll()}
              />
            )}

            <CcSection title="Themes" description="Select a registered theme to view its current configuration.">
              <div className="cc-theme-card-grid" role="list" aria-label="Registered themes">
                {overview.themes.map((theme) => (
                  <ThemeCard key={theme.key} theme={theme} timezone={timezone} selected={theme.key === selectedThemeKey} onSelect={() => { setSelectedThemeKey(theme.key); setActiveTab(theme.protected ? "details" : "activation"); }} />
                ))}
              </div>
            </CcSection>

            {selectedTheme && (
              <ThemeConfiguration
                theme={selectedTheme}
                overview={overview}
                activeTab={activeTab}
                onTabChange={setActiveTab}
                canManage={canManage}
                onToggle={(action) => { setMessage(""); setPending({ action, theme: selectedTheme }); }}
                onActivation={(mode, welcome) => { setMessage(""); setPending({ action: "activation", theme: selectedTheme, mode, welcome }); }}
                onReissue={(welcome) => { setMessage(""); setPending({ action: "reissue", theme: selectedTheme, welcome }); }}
                onAdd={() => openEditor(selectedTheme, null)}
                onEdit={(window) => openEditor(selectedTheme, window)}
                onDelete={(window) => { setMessage(""); setPending({ action: "delete", theme: selectedTheme, window }); }}
              />
            )}
          </>
        ) : null}
      </CcPage>

      {editor && (
        <CcDialog
          open={pending === null}
          onClose={() => setEditor(null)}
          title={editor.windowId ? `Change a ${editor.theme.name} window` : `Add a ${editor.theme.name} window`}
        >
          <form className="cc-dialog-form" onSubmit={reviewEditor}>
            <div className="cc-dialog-scroll">
              <p className="muted">
                Allowed: {permittedLabel(editor.theme)} Dates are each person&apos;s local dates. The start is
                included; the end is not.
              </p>
              {editorError && <CcNotice tone="error">{editorError}</CcNotice>}
              <CcField label="Type">
                <select value={editor.draft.kind} onChange={(event) => setDraft({ kind: event.target.value as WindowKind })}>
                  {editor.theme.window_kinds.map((kind) => (
                    <option key={kind} value={kind}>
                      {KIND_LABEL[kind]}
                    </option>
                  ))}
                </select>
              </CcField>
              {editor.draft.kind === "annual" ? (
                <div className="cc-form-grid">
                  <CcField label="Starts on: month (included)">
                    <select value={editor.draft.start_month} onChange={(event) => setDraft({ start_month: event.target.value })} required>
                      <option value="">Choose…</option>
                      {MONTHS.map((month, index) => (
                        <option key={month} value={index + 1}>
                          {month}
                        </option>
                      ))}
                    </select>
                  </CcField>
                  <CcField label="Starts on: day">
                    <input type="number" min={1} max={31} value={editor.draft.start_day} onChange={(event) => setDraft({ start_day: event.target.value })} required />
                  </CcField>
                  <CcField label="Ends before: month (not included)">
                    <select value={editor.draft.end_month} onChange={(event) => setDraft({ end_month: event.target.value })} required>
                      <option value="">Choose…</option>
                      {MONTHS.map((month, index) => (
                        <option key={month} value={index + 1}>
                          {month}
                        </option>
                      ))}
                    </select>
                  </CcField>
                  <CcField label="Ends before: day">
                    <input type="number" min={1} max={31} value={editor.draft.end_day} onChange={(event) => setDraft({ end_day: event.target.value })} required />
                  </CcField>
                </div>
              ) : (
                <div className="cc-form-grid">
                  <CcField label={editor.draft.kind === "single_day" ? "Date" : "Starts on (included)"}>
                    <input type="date" value={editor.draft.start_date} onChange={(event) => setDraft({ start_date: event.target.value })} required />
                  </CcField>
                  {editor.draft.kind === "one_off" && (
                    <CcField label="Ends before (not included)">
                      <input type="date" value={editor.draft.end_date} onChange={(event) => setDraft({ end_date: event.target.value })} required />
                    </CcField>
                  )}
                </div>
              )}
              <p className="muted">Overlapping or duplicate windows are refused. Change or delete the existing one instead.</p>
            </div>
            <CcDialogActions>
              <button type="button" className="secondary" onClick={() => setEditor(null)}>
                Cancel
              </button>
              <button type="submit">Review change</button>
            </CcDialogActions>
          </form>
        </CcDialog>
      )}

      {pending && (
        <CcConfirmDialog
          open
          onClose={() => setPending(null)}
          variant={pending.action === "disable" || pending.action === "delete" ? "destructive" : "default"}
          title={confirmTitle(pending)}
          description={confirmDescription(pending, overview?.max_propagation_minutes ?? 15)}
          extraFields={pending.action === "reissue" ? reissueDetails(pending, timezone) : undefined}
          confirmLabel={confirmLabel(pending)}
          onConfirm={(formData) => {
            const raw = formData.get("audit_reason");
            return submit(pending, typeof raw === "string" ? raw : "");
          }}
        />
      )}

      {enablementPending && overview?.seasonal_enablement && (
        <CcConfirmDialog
          open
          onClose={() => setEnablementPending(null)}
          title={enablementTitle(enablementPending)}
          description={enablementDescription(enablementPending, overview.seasonal_enablement, overview)}
          extraFields={enablementDetails(enablementPending, overview.seasonal_enablement, timezone)}
          confirmLabel={
            enablementPending.action === "enable_all"
              ? `Enable for ${people(enablementPending.impact.eligible)}`
              : `Set to ${ENABLEMENT_LABEL[enablementPending.mode]}`
          }
          onConfirm={(formData) => {
            const raw = formData.get("audit_reason");
            return submitEnablement(enablementPending, typeof raw === "string" ? raw : "");
          }}
        />
      )}

      {modal}
    </PlatformShell>
  );
}

function confirmTitle(pending: Pending): string {
  switch (pending.action) {
    case "activation":
      return `Set ${pending.theme.name} activation to ${MODE_LABEL[pending.mode]}`;
    case "reissue":
      return `Reissue the ${pending.theme.name} welcome to all eligible users`;
    case "enable":
      return `Enable ${pending.theme.name}`;
    case "disable":
      return `Disable ${pending.theme.name}`;
    case "create":
      return `Add a ${pending.theme.name} window`;
    case "update":
      return `Change a ${pending.theme.name} window`;
    default:
      return `Delete a ${pending.theme.name} window`;
  }
}

function confirmLabel(pending: Pending): string {
  switch (pending.action) {
    case "activation":
      return "Save activation";
    case "reissue":
      return "Reissue welcome";
    case "enable":
      return "Enable theme";
    case "disable":
      return "Disable and reset selections";
    case "delete":
      return "Delete window";
    default:
      return "Save window";
  }
}

function confirmDescription(pending: Pending, minutes: number) {
  switch (pending.action) {
    case "activation":
      return activationDescription(pending, minutes);
    case "reissue":
      return (
        <>
          Everyone eligible for the {pending.theme.name} welcome is offered it again on Home, within {minutes} minutes,
          including people who already acknowledged it. Who is eligible is decided when it is offered to them, not now,
          so no exact number of recipients can be given. Older app versions keep showing only the original welcome.
        </>
      );
    case "disable":
      return (
        <>
          {pending.theme.name} stops showing for everyone within {minutes} minutes. Every existing{" "}
          {pending.theme.name} selection is reset now: re-enabling later will not restore anyone&apos;s choice.
          Icons people have already applied on iOS are not changed.
        </>
      );
    case "enable":
      return (
        <>
          {pending.theme.name} becomes choosable during its scheduled windows.{" "}
          {pending.theme.activation?.effective_mode === "automatic"
            ? "Automatic activation is authorised for this season, so it is on again for everyone eligible who has not returned to Classic or switched seasonal themes off."
            : "Nobody gets it automatically: each person must choose it."}{" "}
          Choices reset by an earlier disable stay reset.
        </>
      );
    case "delete":
      return (
        <>
          Delete: {describeWindow(pending.window)}.
          <br />
          If this removes current or upcoming days, every existing selection is reset.
        </>
      );
    default:
      return (
        <>
          {pending.action === "update" ? "New window" : "Window"}: {draftSummary(pending.draft)}.
          <br />
          If this removes current or upcoming days, every existing selection is reset. Adding days never resets
          anything.
        </>
      );
  }
}

function enablementTitle(pending: EnablementPending): string {
  return pending.action === "enable_all"
    ? "Enable seasonal themes for all eligible users"
    : `Set seasonal themes to ${ENABLEMENT_LABEL[pending.mode]}`;
}

function enablementDescription(pending: EnablementPending, enablement: SeasonalEnablement, overview: ThemesOverview) {
  const plans = includedPlans(enablement.entitlement.plans);
  const minutes = overview.max_propagation_minutes;
  if (pending.action === "enable_all") {
    return (
      <>
        This switches seasonal themes on for people who switched them off themselves and are eligible now ({plans},
        including sponsored children). <strong>It overrides that earlier choice.</strong> It applies within {minutes}{" "}
        minutes and only once: anyone can switch seasonal themes off again, and that choice is then kept.
      </>
    );
  }
  if (pending.mode === "enabled_by_default") {
    return (
      <>
        Seasonal themes become on for eligible people ({plans}, including sponsored children) who have never set them,
        including new accounts and people who become eligible later, within {minutes} minutes. Anyone who switched them
        off keeps them off.
      </>
    );
  }
  return (
    <>
      Each person&apos;s own setting decides again; people who have never set it have seasonal themes off, within{" "}
      {minutes} minutes.
    </>
  );
}

function enablementDetails(pending: EnablementPending, enablement: SeasonalEnablement, timezone: string) {
  const unchanged =
    "Nothing selects a theme: each theme's activation still decides whether it shows. Stored settings, chosen themes, opt-outs this season, welcome acknowledgements and app icons are not changed.";
  if (pending.action === "enable_all") {
    const { impact } = pending;
    return (
      <>
        <dl className="cc-theme-impact" aria-label="People affected">
          <div>
            <dt>Switched off by the person</dt>
            <dd>{people(impact.explicit_off)}</dd>
          </div>
          <div>
            <dt>Eligible now: switched on</dt>
            <dd>
              <strong>{people(impact.eligible)}</strong>
            </dd>
          </div>
          <div>
            <dt>Not eligible now: unchanged</dt>
            <dd>{people(impact.excluded)}</dd>
          </div>
        </dl>
        <p className="muted">
          The eligible users are recalculated when you confirm. If the number of affected users has changed,
          nothing will be applied and you will need to review the action again. People who become eligible later are
          not included.
          {enablement.action?.applied_at &&
            ` This replaces the action of ${instant(enablement.action.applied_at, timezone)} (${people(enablement.action.people)}).`}
        </p>
        <p className="muted">{unchanged} To undo it, set the policy back to User controlled.</p>
        <label className="cc-theme-ack">
          <input type="checkbox" name="override_acknowledged" required />
          <span>I understand this overrides earlier choices to switch seasonal themes off.</span>
        </label>
      </>
    );
  }
  if (pending.mode === "user_controlled" && enablement.action) {
    return (
      <p className="muted">
        This also ends the &ldquo;Enable for all eligible users&rdquo; action of{" "}
        {instant(enablement.action.applied_at, timezone)}: the {people(enablement.action.people)} it included return to
        their own setting, unless they have changed it since. Choosing Enabled by default again later does not bring that
        action back. {unchanged}
      </p>
    );
  }
  return (
    <p className="muted">
      {pending.mode === "enabled_by_default"
        ? "“Enable for all eligible users” becomes available as a separate action. "
        : "Choosing Enabled by default again later starts without any earlier action. "}
      {unchanged}
    </p>
  );
}

/**
 * The global seasonal themes enablement policy: seasonal themes only, kept
 * apart from the App Themes capability and from each theme's configuration.
 * Concise by default; the detail is in the disclosure.
 */
function SeasonalEnablementControl({
  enablement,
  timezone,
  canManage,
  reviewing,
  onPolicy,
  onEnableAll,
}: {
  enablement: SeasonalEnablement;
  timezone: string;
  canManage: boolean;
  reviewing: boolean;
  onPolicy: (mode: EnablementMode) => void;
  onEnableAll: () => void;
}) {
  const byDefault = enablement.mode === "enabled_by_default";
  const plans = includedPlans(enablement.entitlement.plans);
  const other: EnablementMode = byDefault ? "user_controlled" : "enabled_by_default";
  return (
    <section className="cc-theme-enablement" aria-labelledby="seasonal-enablement-title">
      <div className="cc-theme-enablement-row">
        <div className="cc-theme-enablement-state">
          <Sparkles aria-hidden size={17} />
          <strong id="seasonal-enablement-title">Seasonal themes enablement</strong>
          <CcBadge tone={byDefault ? "success" : "neutral"}>{ENABLEMENT_LABEL[enablement.mode]}</CcBadge>
          <span className="cc-theme-capability-help">
            {byDefault
              ? "On for eligible people who never set it; switch-offs are kept."
              : "Each person's own setting decides."}{" "}
            Eligible: {plans}.
          </span>
        </div>
        {canManage && (
          <div className="cc-theme-enablement-actions">
            <button type="button" className="secondary" onClick={() => onPolicy(other)}>
              Set to {ENABLEMENT_LABEL[other]}
            </button>
            <button
              type="button"
              onClick={onEnableAll}
              disabled={!enablement.action_available || reviewing}
              aria-describedby="seasonal-enablement-action"
            >
              {reviewing ? "Checking who is affected…" : "Enable for all eligible users"}
            </button>
          </div>
        )}
      </div>
      <p className="cc-theme-enablement-action" id="seasonal-enablement-action">
        {enablement.action
          ? `Enabled for all eligible users on ${instant(enablement.action.applied_at, timezone)} (${people(enablement.action.people)}). Later choices are kept.`
          : byDefault
            ? "“Enable for all eligible users” has not been used. It may override earlier switch-offs."
            : "“Enable for all eligible users” is available only while Enabled by default."}
      </p>
      <details className="cc-theme-help">
        <summary>
          <Info aria-hidden size={15} /> How seasonal themes enablement works
        </summary>
        <ul>
          <li>
            Seasonal themes only. Classic is unaffected, and the App Themes capability above must also be enabled.
          </li>
          <li>
            <strong>User controlled:</strong> each person&apos;s setting decides. Never set means off, although Automatic
            activation can still show a theme to them.
          </li>
          <li>
            <strong>Enabled by default:</strong> on for eligible people who never set it, including new accounts and
            people who become eligible later. Anyone who switched it off keeps it off.
          </li>
          <li>
            <strong>Enable for all eligible users:</strong> a one-time action that also switches it on for people who
            switched it off before the action and are eligible at that moment. They can switch it off again, and that is
            kept. People who become eligible later are not included.
          </li>
          <li>
            Enabling never selects a theme: each theme&apos;s activation (Manual, Invite or Automatic) still decides.
            Opt-outs, welcome acknowledgements, chosen themes and app icons are never changed.
          </li>
          <li>
            Setting it back to User controlled ends the action: everyone it included returns to their own setting.
            Choosing Enabled by default again does not bring it back.
          </li>
        </ul>
      </details>
    </section>
  );
}

function welcomeRevisionLabel(revision: number): string {
  return revision === 0 ? "Original (revision 0)" : `Revision ${revision}`;
}

function reissueDetails(pending: Extract<Pending, { action: "reissue" }>, timezone: string) {
  const { welcome } = pending;
  return (
    <>
      <dl className="cc-theme-impact" aria-label="Welcome announcement">
        <div>
          <dt>Season</dt>
          <dd>{welcome.season_starts_on ? localDate(welcome.season_starts_on) : "—"}</dd>
        </div>
        <div>
          <dt>Current announcement</dt>
          <dd>{welcomeRevisionLabel(welcome.revision)}</dd>
        </div>
        <div>
          <dt>After reissue</dt>
          <dd>
            <strong>Revision {welcome.revision + 1}</strong>
          </dd>
        </div>
        <div>
          <dt>Acknowledgements of the current announcement</dt>
          <dd>{welcome.acknowledgements.toLocaleString("en-GB")}</dd>
        </div>
      </dl>
      {welcome.preview && (
        <figure className="cc-theme-welcome-preview" aria-label="Welcome wording">
          <strong>{welcome.preview.title}</strong>
          <p>{welcome.preview.message}</p>
        </figure>
      )}
      <p className="muted">
        Not offered to people who switched seasonal themes off themselves (unless an &ldquo;Enable for all eligible
        users&rdquo; action covers them), who returned to Classic this season, or who are not eligible in the Home they
        are using. Nothing else changes: no one&apos;s setting, chosen theme, opt-out, earlier acknowledgement, plan or app
        icon.
        {welcome.reissued_at && ` Last reissued ${instant(welcome.reissued_at, timezone)}.`}
      </p>
      <label className="cc-theme-ack">
        <input type="checkbox" name="reissue_acknowledged" required />
        <span>I understand everyone eligible will see the welcome again, including people who already dismissed it.</span>
      </label>
    </>
  );
}

/**
 * The seasonal welcome announcement for this season: compact, read-only
 * except for the reviewed reissue action. The wording is the existing
 * template (Notifications → Templates); editing it, or changing activation
 * or the welcome switch, never reissues anything.
 */
function WelcomeAnnouncement({
  theme,
  activation,
  welcome,
  timezone,
  canManage,
  onReissue,
}: {
  theme: PlatformThemeRow;
  activation: ThemeActivation;
  welcome: ThemeWelcome;
  timezone: string;
  canManage: boolean;
  onReissue: (welcome: ThemeWelcome) => void;
}) {
  const shown =
    activation.effective_mode === "invite"
      ? "Shown (Invite)"
      : activation.effective_mode === "automatic"
        ? activation.welcome_enabled
          ? "Shown (Automatic)"
          : "Off for Automatic"
        : "Not shown (Manual)";
  return (
    <CcSection
      title="Welcome announcement"
      description={`The ${theme.name} welcome for ${welcome.season_starts_on ? `the season starting ${localDate(welcome.season_starts_on)}` : "its season"}.`}
    >
      <CcMetadataGrid dense>
        <CcMetadataItem label="Welcome">{shown}</CcMetadataItem>
        <CcMetadataItem label="Announcement">{welcomeRevisionLabel(welcome.revision)}</CcMetadataItem>
        <CcMetadataItem label="Acknowledgements (this announcement)">
          {welcome.acknowledgements.toLocaleString("en-GB")}
        </CcMetadataItem>
        <CcMetadataItem label="Last reissued">
          {welcome.reissued_at
            ? `${instant(welcome.reissued_at, timezone)}${welcome.reissued_by ? ` by ${welcome.reissued_by}` : ""}`
            : "Not reissued this season"}
        </CcMetadataItem>
      </CcMetadataGrid>
      {welcome.preview && (
        <figure className="cc-theme-welcome-preview" aria-label="Welcome wording preview">
          <strong>{welcome.preview.title}</strong>
          <p>{welcome.preview.message}</p>
          <figcaption className="muted">
            Edit the wording in <Link href="/notifications/templates">Notifications → Templates</Link>. Editing it does
            not reissue the welcome.
          </figcaption>
        </figure>
      )}
      {canManage && (
        <div className="cc-theme-welcome-actions">
          <button
            type="button"
            className="secondary"
            onClick={() => onReissue(welcome)}
            disabled={welcome.reissue_refusal !== null}
            aria-describedby={welcome.reissue_refusal ? "welcome-reissue-refusal" : undefined}
          >
            Review reissue…
          </button>
          {welcome.reissue_refusal && (
            <span className="muted" id="welcome-reissue-refusal">
              {welcome.reissue_refusal}
            </span>
          )}
        </div>
      )}
    </CcSection>
  );
}

function seasonLabel(value: string | null): string {
  if (!value) return "its season";
  return `the season starting ${localDate(value)}`;
}

function activationDescription(pending: Extract<Pending, { action: "activation" }>, minutes: number) {
  const name = pending.theme.name;
  const season = seasonLabel(pending.theme.activation?.next_season_starts_on ?? null);
  switch (pending.mode) {
    case "automatic":
      return (
        <>
          {name} is switched on for every eligible person (Family and Ultimate, including sponsored children) for{" "}
          {season} only, within {minutes} minutes, while it is enabled and inside its windows. Nothing is saved as their
          choice, and anyone who switched seasonal themes off keeps Classic (unless an &ldquo;Enable for all eligible
          users&rdquo; action included them). Each person can return to Classic, which
          then lasts for the rest of the season.{" "}
          {pending.welcome ? "They see the welcome once on Home." : "No welcome is shown."} It does not recur next year
          without a new decision here, and no app icon is changed.
        </>
      );
    case "invite":
      return (
        <>
          Every eligible person who hasn&apos;t chosen {name} sees the welcome once on Home during {season}, inviting
          them to turn it on (or Maybe later). Nothing is switched on for them. It does not recur next year without a
          new decision here, and no app icon is changed.
        </>
      );
    default:
      return (
        <>
          Back to Manual: each person chooses {name} themselves. Choices people have made stay as they are; anyone it
          was switched on for automatically returns to Classic within {minutes} minutes unless they choose it.
        </>
      );
  }
}

/**
 * The theme's approved in-app artwork as the consumer app draws it: the logo
 * tile and the header and More decorations on the header green. Uses the
 * consumer registry's own components (no copies) and PCC stylesheet classes
 * (the PCC CSP allows no inline styles). PCC's own branding is unchanged.
 */
function ThemeArtworkPreview({ themeKey, name }: { themeKey: PlatformThemeRow["key"]; name: string }) {
  const { logoSrc, HeaderDecoration, HeroDecoration, greenFieldClass } = presentationFor(themeKey);
  // The theme's snow background (First Snow), drawn with PCC's own copy of
  // the rule (pcc.css), since PCC does not load the consumer stylesheet.
  const scene = `cc-theme-preview-scene${greenFieldClass ? " cc-theme-preview-snow" : ""}`;
  return (
    <span className="cc-theme-preview">
      <span className="cc-theme-preview-logo">
        <img src={logoSrc} alt={`${name} MyKhaya logo`} width={44} height={44} />
      </span>
      <span className={`${scene} cc-theme-preview-header`} role="img" aria-label={`${name} header decoration`}>
        <HeaderDecoration />
      </span>
      <span className={`${scene} cc-theme-preview-hero`} role="img" aria-label={`${name} More page decoration`}>
        <HeroDecoration />
      </span>
    </span>
  );
}

type ThemeTab = "activation" | "schedule" | "appearance" | "details";

const THEME_TABS: { id: ThemeTab; label: string }[] = [
  { id: "activation", label: "Activation" },
  { id: "schedule", label: "Schedule" },
  { id: "appearance", label: "Appearance" },
  { id: "details", label: "Details" },
];

function ThemeCard({
  theme,
  timezone,
  selected,
  onSelect,
}: {
  theme: PlatformThemeRow;
  timezone: string;
  selected: boolean;
  onSelect: () => void;
}) {
  const badge = availabilityBadge(theme, timezone);
  return (
    <div className="cc-theme-card-wrap" role="listitem">
    <button type="button" className={`cc-theme-card ${selected ? "is-selected" : ""}`} aria-pressed={selected} onClick={onSelect}>
      <span className="cc-theme-card-heading">
        <span><h3>{theme.name}</h3><small>{theme.category === "seasonal" ? "Seasonal" : "Standard"}</small></span>
        {selected && <Check aria-hidden size={17} />}
      </span>
      {!theme.protected && <ThemeArtworkPreview themeKey={theme.key} name={theme.name} />}
      <span className="cc-theme-card-status">
        <CcBadge tone={theme.protected ? "success" : theme.enabled ? "success" : "neutral"}>{theme.protected ? "Permanent · Protected" : theme.enabled ? "Platform enabled" : "Platform disabled"}</CcBadge>
        <CcBadge tone={badge.tone}>{badge.label}</CcBadge>
      </span>
      <span className="cc-theme-card-meta">{theme.protected ? "Permanent, protected and available on every plan" : entitlementLabel(theme)}</span>
    </button>
    </div>
  );
}

function ThemeConfiguration({
  theme,
  overview,
  activeTab,
  onTabChange,
  canManage,
  onToggle,
  onActivation,
  onReissue,
  onAdd,
  onEdit,
  onDelete,
}: {
  theme: PlatformThemeRow;
  overview: ThemesOverview;
  activeTab: ThemeTab;
  onTabChange: (tab: ThemeTab) => void;
  canManage: boolean;
  onToggle: (action: "enable" | "disable") => void;
  onActivation: (mode: ActivationMode, welcome: boolean) => void;
  onReissue: (welcome: ThemeWelcome) => void;
  onAdd: () => void;
  onEdit: (window: ThemeWindow) => void;
  onDelete: (window: ThemeWindow) => void;
}) {
  const tabs = theme.protected ? THEME_TABS.filter((tab) => tab.id !== "activation" && tab.id !== "schedule") : THEME_TABS;
  const badge = availabilityBadge(theme, overview.reference_timezone);
  const drawable = isClientSupported(theme.key);
  const webBuild = drawable
    ? "This build can draw it. Earlier builds show Classic until they reload."
    : "This build draws Classic instead.";
  const windowColumns: CcTableColumn<ThemeWindow>[] = [
    { key: "kind", header: "Type", render: (window) => KIND_LABEL[window.kind] ?? titleCase(window.kind) },
    { key: "dates", header: "Dates", render: (window) => describeWindow(window) },
    { key: "status", header: "Status", render: (window) => { const status = windowStatus(window, overview.reference_date); return <CcBadge tone={status.tone}>{status.label}</CcBadge>; } },
    ...(canManage ? [{ key: "actions", header: "", render: (window: ThemeWindow) => <span className="cc-inline-control"><button type="button" className="secondary" onClick={() => onEdit(window)} aria-label={`Change window: ${describeWindow(window)}`}>Change</button><button type="button" className="secondary" onClick={() => onDelete(window)} aria-label={`Delete window: ${describeWindow(window)}`}>Delete</button></span> } satisfies CcTableColumn<ThemeWindow>] : []),
  ];
  function moveTab(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    if (!["ArrowRight", "ArrowDown", "ArrowLeft", "ArrowUp", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const next = event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1 : (index + (event.key === "ArrowRight" || event.key === "ArrowDown" ? 1 : -1) + tabs.length) % tabs.length;
    const target = tabs[next];
    if (!target) return;
    onTabChange(target.id);
    document.getElementById(`theme-tab-${target.id}`)?.focus();
  }
  return (
    <CcCard className="cc-theme-configuration" title={`${theme.name} configuration`} icon={Palette} actions={theme.protected ? <CcBadge tone="success">Protected</CcBadge> : canManage ? <button type="button" className={theme.enabled ? "danger" : undefined} onClick={() => onToggle(theme.enabled ? "disable" : "enable")}>{theme.enabled ? `Disable ${theme.name}` : `Enable ${theme.name}`}</button> : undefined}>
      {theme.protected && <CcNotice tone="info" icon={Lock}>Classic MyKhaya is permanent, protected and available on every plan.</CcNotice>}
      {!theme.protected && theme.enabled && theme.availability.reason === "outside_window" && <CcNotice tone="warning">{theme.name} is enabled but has no current or future window, so nobody can choose it.</CcNotice>}
      <div className="cc-theme-tabs" role="tablist" aria-label={`${theme.name} configuration`}>
        {tabs.map((tab, index) => <button key={tab.id} id={`theme-tab-${tab.id}`} type="button" role="tab" aria-selected={activeTab === tab.id} aria-controls={`theme-panel-${tab.id}`} tabIndex={activeTab === tab.id ? 0 : -1} className={activeTab === tab.id ? "is-active" : ""} onClick={() => onTabChange(tab.id)} onKeyDown={(event) => moveTab(event, index)}>{tab.label}</button>)}
      </div>
      {/* Every panel stays mounted (inactive ones hidden), so switching tabs
          never discards an unsaved change, such as an Activation draft. */}
      {tabs.map((tab) => (
        <div key={tab.id} id={`theme-panel-${tab.id}`} role="tabpanel" aria-labelledby={`theme-tab-${tab.id}`} className="cc-theme-tabpanel" tabIndex={0} hidden={activeTab !== tab.id}>
          {tab.id === "activation" && !theme.protected && theme.activation && <ActivationControl theme={theme} activation={theme.activation} canManage={canManage} onChange={onActivation} />}
          {tab.id === "activation" && !theme.protected && theme.activation?.welcome && theme.activation.welcome_template && <WelcomeAnnouncement theme={theme} activation={theme.activation} welcome={theme.activation.welcome} timezone={overview.reference_timezone} canManage={canManage} onReissue={onReissue} />}
          {tab.id === "schedule" && !theme.protected && <CcSection title="Availability windows" description={`Allowed: ${permittedLabel(theme)} Start included, end not included, in each person's local date. Reference timezone: ${overview.reference_timezone}.`} actions={canManage ? <button type="button" className="secondary cc-action" onClick={onAdd} disabled={theme.max_windows !== undefined && theme.windows.length >= theme.max_windows}><Plus aria-hidden size={16} /> Add window</button> : undefined}><CcTable columns={windowColumns} rows={theme.windows} rowKey={(window) => window.id} caption={`${theme.name} availability windows`} emptyMessage={<span><CalendarRange aria-hidden size={16} /> No windows. {theme.name} cannot be chosen until one is added.</span>} /></CcSection>}
          {tab.id === "activation" && theme.protected && <p className="muted">Classic is the default presentation for everyone. It has no activation mode.</p>}
          {tab.id === "schedule" && theme.protected && <p className="muted">Classic is permanent and has no availability windows.</p>}
          {tab.id === "appearance" && <AppearancePanel theme={theme} drawable={drawable} />}
          {tab.id === "details" && <CcMetadataGrid dense><CcMetadataItem label="Theme ID"><span className="cc-technical-value">{theme.key}</span></CcMetadataItem><CcMetadataItem label="Version">{theme.version}</CcMetadataItem><CcMetadataItem label="Category">{theme.category === "seasonal" ? "Seasonal" : "Standard"}</CcMetadataItem><CcMetadataItem label="Platform state">{theme.protected ? "Permanent" : theme.enabled ? "Enabled" : "Disabled"}</CcMetadataItem><CcMetadataItem label="Availability today"><CcBadge tone={badge.tone}>{badge.label}</CcBadge> {badge.detail}</CcMetadataItem><CcMetadataItem label="Activation"><ActivationSummary theme={theme} /></CcMetadataItem><CcMetadataItem label="Required plan">{entitlementLabel(theme)}</CcMetadataItem><CcMetadataItem label="Supported clients">Web, PWA, iOS and Android share one web build. {webBuild}</CcMetadataItem><CcMetadataItem label="Selections last reset">{theme.selections_reset_at ? instant(theme.selections_reset_at, overview.reference_timezone) : "Never"}</CcMetadataItem></CcMetadataGrid>}
        </div>
      ))}
    </CcCard>
  );
}

function AppearancePanel({ theme, drawable }: { theme: PlatformThemeRow; drawable: boolean }) {
  const presentation = presentationFor(theme.key);
  const HomeHeroDecoration = presentation.HomeHeroDecoration;
  return <div className="cc-theme-appearance"><div className="cc-theme-art-gallery"><div><ThemeArtworkPreview themeKey={theme.key} name={theme.name} /><strong>Logo, header and More artwork</strong></div><div className="cc-theme-art-home"><span className="cc-theme-preview-scene">{HomeHeroDecoration ? <HomeHeroDecoration /> : <span className="muted">No separate Home artwork</span>}</span><strong>Home artwork</strong></div><div><CcBadge tone={drawable ? "success" : "neutral"}>{drawable ? "Registered artwork" : "Classic fallback"}</CcBadge><p className="muted">First Snow is part of Christmas, not a separate theme.</p></div></div><div className="cc-theme-icon-note"><strong>Native alternate app icon</strong><span>{(NATIVE_ICON_KEYS as readonly string[]).includes(theme.key) ? "iOS users control this optional icon on their own device. PCC cannot change, apply or restore it." : "No alternate icon is registered for this theme. Native icons remain user-controlled."}</span></div></div>;
}

function ActivationSummary({ theme }: { theme: PlatformThemeRow }) {
  const activation = theme.activation;
  if (theme.protected) return <>The default for everyone.</>;
  if (!activation) {
    // An older server without activation modes: explicit choice only.
    return <>Explicit choice only. Never switched on for anyone, and never returns by itself next year.</>;
  }
  const season = activation.season_starts_on ? localDate(activation.season_starts_on) : null;
  if (activation.mode === "manual") {
    return <>Manual: each person chooses it themselves. Never switched on for anyone.</>;
  }
  if (activation.lapsed) {
    return (
      <>
        <CcBadge tone="neutral">Lapsed</CcBadge> {MODE_LABEL[activation.mode]} was authorised for the season starting{" "}
        {season}, which has ended, so Manual applies. Authorise the next season below.
      </>
    );
  }
  if (activation.pending) {
    return (
      <>
        <CcBadge tone="info">Pending</CcBadge> {MODE_LABEL[activation.mode]} is authorised for the season starting{" "}
        {season}. Manual applies until then.
      </>
    );
  }
  return (
    <>
      <CcBadge tone="success">{MODE_LABEL[activation.effective_mode]}</CcBadge> Authorised for the season starting{" "}
      {season} only; Manual again when it ends.
      {activation.mode === "automatic" && (activation.welcome_enabled ? " Welcome shown once." : " No welcome.")}
    </>
  );
}

function ActivationControl({
  theme,
  activation,
  canManage,
  onChange,
}: {
  theme: PlatformThemeRow;
  activation: ThemeActivation;
  canManage: boolean;
  onChange: (mode: ActivationMode, welcome: boolean) => void;
}) {
  const [mode, setMode] = useState<ActivationMode>(activation.lapsed ? "manual" : activation.mode);
  const [welcome, setWelcome] = useState(activation.welcome_enabled);
  useEffect(() => {
    setMode(activation.lapsed ? "manual" : activation.mode);
    setWelcome(activation.welcome_enabled);
  }, [activation.lapsed, activation.mode, activation.welcome_enabled]);
  const unchanged =
    !activation.lapsed && mode === activation.mode && (mode !== "automatic" || welcome === activation.welcome_enabled);
  const next = activation.next_season_starts_on ? localDate(activation.next_season_starts_on) : "its next season";
  return (
    <CcSection
      title="Activation"
      description={`How eligible people (Family and Ultimate, including sponsored children) get ${theme.name}. Invite and Automatic apply to one season only: the current one, or else the next (${next}). The plan, this switch and the windows still decide who can have it.`}
    >
      <form
        className="cc-form-grid"
        onSubmit={(event) => {
          event.preventDefault();
          onChange(mode, welcome);
        }}
      >
        <CcField label="Activation mode">
          <select value={mode} onChange={(event) => setMode(event.target.value as ActivationMode)} disabled={!canManage}>
            <option value="manual">Manual: each person chooses it</option>
            <option value="invite">Invite: a one-off welcome invites people</option>
            <option value="automatic">Automatic: on for everyone eligible, who can return to Classic</option>
          </select>
        </CcField>
        <CcField label="Welcome">
          <label className="cc-inline-control">
            <input
              type="checkbox"
              checked={mode === "invite" || (mode === "automatic" && welcome)}
              disabled={!canManage || mode !== "automatic"}
              onChange={(event) => setWelcome(event.target.checked)}
            />
            <span>
              {mode === "invite"
                ? "Always shown: the welcome is the invitation."
                : mode === "automatic"
                  ? "Show the welcome once on Home."
                  : "Not shown in Manual."}
            </span>
          </label>
        </CcField>
        {activation.welcome_template && (
          <p className="muted">
            The welcome&apos;s title and message are edited in{" "}
            <Link href="/notifications/templates">Notifications → Templates</Link> ({activation.welcome_template}). It is
            shown in the app and never sent.
          </p>
        )}
        {canManage && (
          <div>
            <button type="submit" disabled={unchanged}>
              Review change
            </button>
          </div>
        )}
      </form>
    </CcSection>
  );
}
