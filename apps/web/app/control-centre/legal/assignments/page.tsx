"use client";

import { useEffect, useMemo, useState } from "react";
import { ApiError, platformApi } from "@mykhaya/api-client";
import { CcBadge } from "@/components/control-centre/badge";
import { CcLegalSubnav } from "@/components/control-centre/legal-subnav";
import { CcNotice } from "@/components/control-centre/status-message";
import { CcPage } from "@/components/control-centre/page-shell";
import { CcPageHeader } from "@/components/control-centre/page-header";
import { PlatformShell } from "@/components/platform-shell";
import { type LegalAssignment, type LegalAssignmentOption, versionStatusLabel } from "@/components/legal-logic";

type PendingChange = { next: LegalAssignmentOption; previous: LegalAssignment };

export default function LegalAssignmentsPage() {
  const [assignments, setAssignments] = useState<LegalAssignment[] | null>(null);
  const [selections, setSelections] = useState<Record<string, string>>({});
  const [search, setSearch] = useState<Record<string, string>>({});
  const [pending, setPending] = useState<PendingChange[]>([]);
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    platformApi.get<LegalAssignment[]>("/legal/assignments").then((rows) => {
      setAssignments(rows);
      setSelections(Object.fromEntries(rows.map((row) => [row.purpose, row.document?.id ?? ""])));
    }).catch((cause: Error) => setError(cause instanceof ApiError ? cause.message : "Could not load legal assignments."));
  }, []);

  const changes = useMemo(() => {
    if (!assignments) return [];
    return assignments.flatMap((assignment) => {
      const selected = assignment.options.find((option) => option.id === selections[assignment.purpose]);
      if (!selected || selected.id === assignment.document?.id) return [];
      return [{ next: selected, previous: assignment }];
    });
  }, [assignments, selections]);

  function discard() {
    setSelections(Object.fromEntries((assignments ?? []).map((row) => [row.purpose, row.document?.id ?? ""])));
    setPending([]);
    setReason("");
  }

  async function save() {
    if (!reason.trim() || !pending.length) return;
    setSaving(true);
    setError("");
    try {
      await platformApi.put("/legal/assignments", {
        changes: pending.map((change) => ({
          purpose: change.previous.purpose,
          document_id: change.next.id,
          expected_updated_at: change.previous.updated_at,
          reason: reason.trim(),
        })),
      });
      const rows = await platformApi.get<LegalAssignment[]>("/legal/assignments");
      setAssignments(rows);
      setSelections(Object.fromEntries(rows.map((row) => [row.purpose, row.document?.id ?? ""])));
      setPending([]);
      setReason("");
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "Could not save legal assignments. Review the current state and try again.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <PlatformShell>
      <CcPage wide className="cc-legal-assignments">
        <CcPageHeader eyebrow="Legal & Compliance" title="Legal Document Assignments" description="Manage which published legal documents are used across the MyKhaya platform." />
        <CcLegalSubnav />
        {error && <CcNotice tone="error">{error}</CcNotice>}
        <div className="cc-legal-assignment-cards">
          {(assignments ?? []).map((assignment) => {
            const query = (search[assignment.purpose] ?? "").toLowerCase();
            const options = assignment.options.filter((option) => `${option.display_name} ${option.key}`.toLowerCase().includes(query));
            const current = assignment.document;
            return (
              <section className="cc-legal-assignment-card" key={assignment.purpose}>
                <div className="cc-legal-assignment-heading"><div><h2>{assignment.label}</h2><CcBadge tone={assignment.required_classification === "Required" ? "warning" : "info"}>{assignment.required_classification}</CcBadge></div><p>{assignment.description}</p></div>
                <label><span>Assigned document</span><input aria-label={`Search ${assignment.label}`} placeholder="Search document name or key" value={search[assignment.purpose] ?? ""} onChange={(event) => setSearch({ ...search, [assignment.purpose]: event.target.value })} /><select aria-label={`${assignment.label} document`} value={selections[assignment.purpose] ?? ""} onChange={(event) => setSelections({ ...selections, [assignment.purpose]: event.target.value })}><option value="">Select an eligible document</option>{options.map((option) => <option key={option.id} value={option.id} disabled={!option.eligible}>{option.display_name} | {option.key} | {option.current_version ? `v${option.current_version}` : "No effective version"} | {option.eligible ? versionStatusLabel(option.status ?? "draft") : option.ineligible_reason}</option>)}</select></label>
                <dl className="cc-legal-assignment-details"><div><dt>Public URL</dt><dd>{assignment.public_path}</dd></div><div><dt>Document key</dt><dd>{current?.key ?? "Unassigned"}</dd></div><div><dt>Current version</dt><dd>{current?.current_version ?? "No effective version"}</dd></div><div><dt>Status</dt><dd>{current?.status ? <CcBadge tone="success">{versionStatusLabel(current.status)}</CcBadge> : "Unassigned"}</dd></div></dl>
              </section>
            );
          })}
        </div>
        <div className="cc-legal-assignment-actions"><button className="cc-action" type="button" onClick={discard} disabled={!changes.length || saving}>Discard changes</button><button className="cc-action cc-action-primary" type="button" onClick={() => setPending(changes)} disabled={!changes.length || saving}>Review changes</button></div>
        {pending.length > 0 && <section className="cc-legal-assignment-review" role="dialog" aria-labelledby="legal-assignment-review-title"><h2 id="legal-assignment-review-title">Review assignment changes</h2>{pending.map((change) => <p key={change.previous.purpose}><strong>{change.previous.label}</strong>: {change.previous.document?.display_name ?? "Unassigned"} ({change.previous.document?.current_version ?? "none"}) → {change.next.display_name} ({change.next.current_version})</p>)}<p>Users subject to mandatory acceptance of a newly assigned document must accept it before continuing. Existing acceptance records are not transferred.</p><label><span>Reason</span><textarea minLength={10} value={reason} onChange={(event) => setReason(event.target.value)} placeholder="Explain this assignment change" /></label><div className="cc-legal-assignment-actions"><button className="cc-action" type="button" onClick={() => setPending([])} disabled={saving}>Cancel</button><button className="cc-action cc-action-primary" type="button" onClick={() => void save()} disabled={saving || reason.trim().length < 10}>Confirm and save</button></div></section>}
      </CcPage>
    </PlatformShell>
  );
}
