"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import { CalendarRange, Lock, Palette, Plus, ToggleLeft } from "lucide-react";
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
  activation_policy: "default" | "explicit_selection";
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

type ThemesOverview = {
  evaluated_at: string;
  reference_timezone: string;
  reference_date: string;
  max_propagation_minutes: number;
  can_manage: boolean;
  feature: { key: string; enabled: boolean; release_state: string };
  themes: PlatformThemeRow[];
};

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

  const submit = useCallback(
    (change: Pending, reason: string) =>
      guarded(async () => {
        setError("");
        setMessage("");
        const body = { reason, confirmed: true };
        const theme = encodeURIComponent(change.theme.key);
        try {
          if (change.action === "enable" || change.action === "disable") {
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
          if ((change.action === "create" || change.action === "update") && editor) {
            setEditorError(text);
          } else {
            setError(text);
          }
          await load();
        }
      })(),
    [editor, guarded, load],
  );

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

  return (
    <PlatformShell>
      <CcPage wide>
        <CcPageHeader
          eyebrow="Platform · Themes"
          title="Themes"
          description="Registered app themes. Classic MyKhaya is permanent. Seasonal themes are optional, chosen explicitly by each person, and included with Family and Ultimate."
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
            <CcCard
              title="Global switch"
              icon={ToggleLeft}
              description="App Themes as a whole is switched in Modules & Features. There is no second switch here."
              actions={
                <Link className="button secondary" href="/modules">
                  Open Modules & Features
                </Link>
              }
            >
              <CcMetadataGrid dense>
                <CcMetadataItem label="App Themes">
                  <CcBadge tone={overview.feature.enabled ? "success" : "neutral"}>
                    {overview.feature.enabled ? "Enabled" : "Disabled"}
                  </CcBadge>
                </CcMetadataItem>
                <CcMetadataItem label="Key">
                  <span className="cc-technical-value">{overview.feature.key}</span>
                </CcMetadataItem>
                <CcMetadataItem label="Lifecycle">{titleCase(overview.feature.release_state)}</CcMetadataItem>
                <CcMetadataItem label="Scope">Platform capability. No Home override.</CcMetadataItem>
                <CcMetadataItem label="While it is off" span>
                  A pause. Everyone sees Classic MyKhaya and saved choices are kept. If it is switched back
                  on within the same season, a choice applies again only while the person is still eligible.
                  To withdraw a theme and end choices for good, disable the theme below: that resets every
                  selection.
                </CcMetadataItem>
              </CcMetadataGrid>
            </CcCard>

            <CcSection title="Registered themes" description="Themes are implemented and approved in code. Nothing can be added here.">
              <CcTable
                columns={columns}
                rows={overview.themes}
                rowKey={(theme) => theme.key}
                caption="Registered themes"
                emptyMessage="No registered themes."
              />
            </CcSection>

            {overview.themes.map((theme) => (
              <ThemeDetail
                key={theme.key}
                theme={theme}
                overview={overview}
                canManage={canManage}
                onToggle={(action) => {
                  setMessage("");
                  setPending({ action, theme });
                }}
                onAdd={() => openEditor(theme, null)}
                onEdit={(window) => openEditor(theme, window)}
                onDelete={(window) => {
                  setMessage("");
                  setPending({ action: "delete", theme, window });
                }}
              />
            ))}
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
          confirmLabel={confirmLabel(pending)}
          onConfirm={(formData) => {
            const raw = formData.get("audit_reason");
            return submit(pending, typeof raw === "string" ? raw : "");
          }}
        />
      )}

      {modal}
    </PlatformShell>
  );
}

function confirmTitle(pending: Pending): string {
  switch (pending.action) {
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
          {pending.theme.name} becomes choosable during its scheduled windows. Nobody gets it automatically: each
          person must choose it, and choices reset by an earlier disable stay reset.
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


/**
 * The theme's approved in-app artwork as the consumer app draws it: the logo
 * tile and the header and More decorations on the header green. Uses the
 * consumer registry's own components (no copies) and PCC stylesheet classes
 * (the PCC CSP allows no inline styles). PCC's own branding is unchanged.
 */
function ThemeArtworkPreview({ themeKey, name }: { themeKey: PlatformThemeRow["key"]; name: string }) {
  const { logoSrc, HeaderDecoration, HeroDecoration } = presentationFor(themeKey);
  return (
    <span className="cc-theme-preview">
      <span className="cc-theme-preview-logo">
        <img src={logoSrc} alt={`${name} MyKhaya logo`} width={44} height={44} />
      </span>
      <span className="cc-theme-preview-scene cc-theme-preview-header" role="img" aria-label={`${name} header decoration`}>
        <HeaderDecoration />
      </span>
      <span className="cc-theme-preview-scene cc-theme-preview-hero" role="img" aria-label={`${name} More page decoration`}>
        <HeroDecoration />
      </span>
    </span>
  );
}

function ThemeDetail({
  theme,
  overview,
  canManage,
  onToggle,
  onAdd,
  onEdit,
  onDelete,
}: {
  theme: PlatformThemeRow;
  overview: ThemesOverview;
  canManage: boolean;
  onToggle: (action: "enable" | "disable") => void;
  onAdd: () => void;
  onEdit: (window: ThemeWindow) => void;
  onDelete: (window: ThemeWindow) => void;
}) {
  const timezone = overview.reference_timezone;
  const badge = availabilityBadge(theme, timezone);
  const drawable = isClientSupported(theme.key);
  const webBuild = drawable
    ? "This build can draw it. An app or tab opened on an earlier build shows Classic until it reloads."
    : "Awaiting implementation: this build draws Classic instead.";

  const windowColumns: CcTableColumn<ThemeWindow>[] = [
    { key: "kind", header: "Type", render: (window) => KIND_LABEL[window.kind] ?? titleCase(window.kind) },
    { key: "dates", header: "Dates", render: (window) => describeWindow(window) },
    {
      key: "status",
      header: "Status",
      render: (window) => {
        const status = windowStatus(window, overview.reference_date);
        return <CcBadge tone={status.tone}>{status.label}</CcBadge>;
      },
    },
    ...(canManage
      ? [
          {
            key: "actions",
            header: "",
            render: (window: ThemeWindow) => (
              <span className="cc-inline-control">
                <button type="button" className="secondary" onClick={() => onEdit(window)} aria-label={`Change window: ${describeWindow(window)}`}>
                  Change
                </button>
                <button type="button" className="secondary" onClick={() => onDelete(window)} aria-label={`Delete window: ${describeWindow(window)}`}>
                  Delete
                </button>
              </span>
            ),
          } satisfies CcTableColumn<ThemeWindow>,
        ]
      : []),
  ];

  return (
    <CcCard
      title={theme.name}
      icon={Palette}
      description={theme.description}
      actions={
        theme.protected ? (
          <CcBadge tone="success">Protected</CcBadge>
        ) : canManage ? (
          <button
            type="button"
            className={theme.enabled ? "danger" : undefined}
            onClick={() => onToggle(theme.enabled ? "disable" : "enable")}
          >
            {theme.enabled ? `Disable ${theme.name}` : `Enable ${theme.name}`}
          </button>
        ) : undefined
      }
    >
      {theme.protected && (
        <CcNotice tone="info" icon={Lock}>
          {theme.name} is permanent. It cannot be disabled, scheduled or overridden, and it is what everyone sees
          whenever anything is uncertain.
        </CcNotice>
      )}
      {!theme.protected && theme.enabled && theme.availability.reason === "outside_window" && (
        <CcNotice tone="warning">
          {theme.name} is enabled but has no current or future window, so nobody can choose it.
        </CcNotice>
      )}
      <CcMetadataGrid dense>
        <CcMetadataItem label="Theme ID">
          <span className="cc-technical-value">{theme.key}</span>
        </CcMetadataItem>
        <CcMetadataItem label="Version">{theme.version}</CcMetadataItem>
        <CcMetadataItem label="Category">{theme.category === "seasonal" ? "Seasonal" : "Standard"}</CcMetadataItem>
        <CcMetadataItem label="Platform state">
          {theme.protected ? "Permanent" : theme.enabled ? "Enabled" : "Disabled"}
        </CcMetadataItem>
        <CcMetadataItem label="Availability today">
          <CcBadge tone={badge.tone}>{badge.label}</CcBadge> {badge.detail}
        </CcMetadataItem>
        <CcMetadataItem label="Activation">
          {theme.activation_policy === "explicit_selection"
            ? "Explicit choice only. Never switched on for anyone, and never returns by itself next year."
            : "The default for everyone."}
        </CcMetadataItem>
        <CcMetadataItem label="Required plan">
          {entitlementLabel(theme)}
          {theme.entitlement && (
            <small className="cc-table-subtext">
              {theme.entitlement.plans
                .map((plan) => `${titleCase(plan.plan)}: ${plan.included ? "included" : "not included"}`)
                .join(" · ")}
              . Read-only: plans are defined in code ({theme.entitlement.key}).
            </small>
          )}
        </CcMetadataItem>
        <CcMetadataItem label="Clients">
          Web, PWA, iOS and Android apps share one web build. {webBuild}
        </CcMetadataItem>
        {!theme.protected && (
          <>
            <CcMetadataItem label="Artwork">
              {drawable
                ? "In-app logo, header and More decorations, and a Home decoration beside the family avatars. Owner-approved, built into the app (no uploads)."
                : "Awaiting implementation (Owner-approved assets only)."}
            </CcMetadataItem>
            <CcMetadataItem label="Preview">
              {drawable ? <ThemeArtworkPreview themeKey={theme.key} name={theme.name} /> : "Awaiting implementation."}
            </CcMetadataItem>
            <CcMetadataItem label="Native app icon">
              {(NATIVE_ICON_KEYS as readonly string[]).includes(theme.key)
                ? "iOS only, in app builds that include it: an optional Home Screen icon each person can apply on their own device from App Themes while the theme applies to them. Earlier iOS builds and Android: in-app theme only. PCC cannot change, apply or restore anyone's icon, and switching the theme off does not change icons already applied."
                : "Awaiting implementation. iOS only, always a separate user action. PCC cannot change or restore an icon someone has already applied. Android: in-app theme only."}
            </CcMetadataItem>
            <CcMetadataItem label="Selections last reset">
              {theme.selections_reset_at ? instant(theme.selections_reset_at, timezone) : "Never"}
            </CcMetadataItem>
          </>
        )}
      </CcMetadataGrid>

      {!theme.protected && (
        <CcSection
          title="Availability windows"
          description={`Allowed: ${permittedLabel(theme)} Start included, end not included, in each person's local date. Reference timezone for this page: ${timezone}.`}
          actions={
            canManage ? (
              <button
                type="button"
                className="secondary cc-action"
                onClick={onAdd}
                disabled={theme.max_windows !== undefined && theme.windows.length >= theme.max_windows}
              >
                <Plus aria-hidden size={16} strokeWidth={2} />
                <span>Add window</span>
              </button>
            ) : undefined
          }
        >
          <CcTable
            columns={windowColumns}
            rows={theme.windows}
            rowKey={(window) => window.id}
            caption={`${theme.name} availability windows`}
            emptyMessage={
              <span>
                <CalendarRange aria-hidden size={16} /> No windows. {theme.name} cannot be chosen until one is added.
              </span>
            }
          />
        </CcSection>
      )}
    </CcCard>
  );
}
