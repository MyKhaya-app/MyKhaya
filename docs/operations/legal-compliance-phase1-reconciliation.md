# Legal & Compliance Phase 1 Reconciliation and Remediation Design

Status: Owner review required. This document describes Phase 1 only. It does
not authorise a migration, data repair, deployment, or production change.

## 1. Read-only reconciliation

`infrastructure/scripts/reconcile_legal.py` is a standalone PostgreSQL reader.
It does not import the application, use an ORM write session, or issue any
mutation statement. Each execution connects to one database, starts a
`REPEATABLE READ`, `READ ONLY`, `DEFERRABLE` transaction, applies a bounded
statement timeout, collects the report, and closes the connection.

The report contains document and version metadata, SHA-256 content hashes,
acceptance counts grouped by immutable version ID, evidence references and
integrity states, duplicate/conflict findings, SQL-equivalent public
resolution results, and a comparison of `terms` with
`terms_and_conditions`. It deliberately does not select email addresses,
account names, IP addresses, user agents, session references, acceptance
content, or PDF contents.

PDF integrity is checked only when `--evidence-dir` is supplied. The check is
read-only and reports missing/invalid references, missing files, missing stored
hashes, matching hashes, or mismatches.

### Execution

Run separately from the API environment with a read-only database credential:

```powershell
$env:MYKHAYA_DATABASE_URL = "<DEV read-only PostgreSQL URL>"
python infrastructure/scripts/reconcile_legal.py `
  --environment dev `
  --evidence-dir "<DEV legal evidence directory>" `
  --output legal-reconciliation-dev.json
```

Then repeat separately for PROD using a separately provisioned read-only
credential and PROD evidence directory:

```powershell
$env:MYKHAYA_DATABASE_URL = "<PROD read-only PostgreSQL URL>"
python infrastructure/scripts/reconcile_legal.py `
  --environment prod `
  --evidence-dir "<PROD legal evidence directory>" `
  --output legal-reconciliation-prod.json
```

Do not place either URL in a report, shell history shared with others, source
control, or issue comments. Review the JSON as sensitive operational output;
the report contains opaque database identifiers and legal-document hashes.
The script must be run once per environment, never with a connection that
could write, and never against a production replica that is not known to be
transactionally current for the incident review.

## 2. Canonical identity reconciliation design

The intended canonical identity is `legal_documents.key = 'terms'`.
`terms_and_conditions` must not be silently selected as a substitute. The
report must first establish:

1. whether either identity exists;
2. whether both identities have versions with the same labels;
3. whether matching labels have identical content hashes and compatible
   audience, scope, action verb, effective dates, and test-channel state;
4. which immutable version IDs have acceptance counts or evidence; and
5. whether either identity contains materially different legal content.

Until that comparison is reviewed, public resolution must fail closed for an
ambiguous duplicate rather than choose one document based on recency, label,
display name, or row order.

If the rows are materially identical, the preferred remediation is an audited
canonicalisation that preserves every version ID, acceptance ID, evidence ID,
content hash, and audit event. No historical acceptance is deleted or
rewritten. The exact mechanism—identity alias table, canonical document
mapping, or another Owner-approved schema—is a Phase 2 decision because it
changes the database structure.

If content differs, no automatic merge is safe. An Owner and legal reviewer
must decide which document is authoritative, whether both represent separate
scopes, and how affected users are handled. The application must not silently
select between them.

## 3. Authoritative resolution service

Introduce one server-side legal resolution service used by:

- public document routes;
- Consumer Web and native clients;
- registration and social-provider registration completion;
- invitation and beta enrolment flows;
- login/re-authentication and mandatory legal gates;
- PCC summaries and compliance dashboards.

The service should accept a canonical document identity, audience, scope,
test-channel context, and an explicit `as_of` timestamp. It should return a
typed result with one of `active`, `scheduled`, `unpublished`, `superseded`,
`archived`, or `ambiguous`, plus the immutable version ID when resolution is
safe.

No caller should independently reconstruct “current” by querying status or
sorting human version labels. A required document that cannot resolve must
produce a safe configuration error and must not bypass mandatory acceptance.

## 4. Proposed lifecycle and transitions

| From | Action | To | Required safeguards |
|---|---|---|---|
| none | create | draft | canonical identity validation; no public visibility |
| draft | save | draft | content editable; version immutable after activation |
| draft | schedule | scheduled | future effective timestamp; one pending schedule per identity/channel |
| scheduled | activate | active | effective timestamp reached; transactional supersession |
| draft | publish now | active | recent auth, reason, audit, lock, unique active constraint |
| active | replacement scheduled | scheduled | old active remains effective until replacement activation |
| active | replacement activated | superseded | same transaction as new active version |
| active | explicit unpublish | unpublished | restricted Owner/admin action, reason, mandatory-document guard |
| active/unpublished | archive | archived | restricted action; historical versions and records retained |
| archived | restore | prior non-active state | explicit review; never auto-publishes content |
| any historical | read | immutable historical | acceptance/evidence authorization rules remain unchanged |

`effective_date` must be interpreted by the resolver, not merely displayed.
Scheduled activation must be idempotent and recoverable: a scheduler run
should select all due scheduled versions using row locks, activate each in a
transaction, and safely re-run after downtime without duplicate transitions.

## 5. Database strategy

After the read-only report and any required data reconciliation, use an
Alembic migration to add:

- a database-enforced partial unique index for one active production version
  per canonical document identity/audience/scope;
- a separate equivalent uniqueness rule for the test channel;
- indexes supporting due scheduled activation and resolver access paths;
- explicit lifecycle fields/status constraints as needed by the approved
  state machine;
- an identity alias or canonical mapping structure if reconciliation requires
  it.

The migration must preflight and refuse to proceed while duplicate active rows
remain. It must not delete or rewrite legal records. Migration rollback must
not remove historical versions or acceptance/evidence references.

Publication must lock the canonical identity row (or use an equivalent
transactional lock), validate effective-date and scope invariants, activate
the replacement, supersede the old version, and write the administrative audit
event in one transaction.

## 6. Acceptance and evidence preservation

`LegalAcceptance.document_version_id` remains the immutable legal reference.
`LegalAcceptanceEvidence.acceptance_id`, snapshot hash, PDF storage key and
PDF hash remain unchanged. Existing v1.4 acceptances are not reset.

Compatibility should be represented by canonical identity resolution, not by
creating duplicate acceptance records. If an alias is required, the service
must resolve historical legacy records without mutating them. A content-hash
match alone is not sufficient to merge records when audience, scope,
effective date, or legal meaning differs.

For a replacement version, the configured re-acceptance scope remains the
explicit authority:

- `none` / `new_users_only`: prior valid records remain satisfying;
- `all_existing_users`: the gate requires the exact new version;
- no current version: required documents fail closed with a configuration
  error rather than allowing signup or login to bypass the requirement.

## 7. PCC improvements

PCC should display document identity and lifecycle separately:

- canonical key and identity status;
- active version;
- scheduled version and effective time;
- draft version;
- superseded history;
- unpublished/archived state;
- production/test channel separately;
- duplicate/conflict warnings.

Counters should be server-computed from the same resolution service and should
distinguish active, scheduled, draft, unpublished, archived, superseded, and
ambiguous records. Acceptance compliance counts should be based on required
active versions and applicable users/children, not merely the existence of a
published row.

All lifecycle mutations require existing PCC authorization, recent
authentication where appropriate, a reason, and an immutable administrative
audit event. Required legal documents need an explicit withdrawal safeguard;
an unpublish/archive request must be refused or require an elevated,
independently reviewed action if it would leave mandatory acceptance without a
resolvable active version.

## 8. Cache and public resolution

Public legal responses should use safe revalidation semantics, but publication,
activation, withdrawal, archive, restore, and canonicalisation must invalidate
any document-resolution cache by canonical identity and public slug. Cache
keys must include environment, canonical identity, scope, and test channel.

No cache fallback may serve stale legal content after a withdrawal or serve a
different duplicate identity. If invalidation fails, the resolver must fail
closed for required legal enforcement and must not invent fallback content.

## 9. Mobile regression coverage

The unavailable-document state shown in the supplied screenshot is now an
explicit regression target. Phase 2 should add a Playwright fixture that makes
`GET /legal/documents/{key}` return 404 and verifies the public page at 320,
375, 390 and 430px, plus 768 and 1440px:

- the unavailable heading and explanatory copy are visible;
- the heading is not clipped or forced into an unintended narrow column;
- there is no document-level horizontal overflow;
- the support link remains reachable;
- safe-area and bottom-navigation rules do not overlap the state;
- the page remains readable in the native WebView presentation.

Existing passing tests cover published legal content and do not replace this
specific unavailable-state coverage.

## 10. Cutover and rollback strategy

Phase 1 cutover is report-only: collect DEV and PROD reports, compare them,
review conflicts, and archive the signed reports for the incident record.

For a later implementation phase:

1. freeze PCC legal lifecycle actions;
2. take and verify environment-appropriate backups;
3. run migration preflight and reconciliation checks;
4. apply the migration only to DEV first;
5. validate public routes, PCC, registration, login gate, native flows and
   evidence references;
6. obtain explicit production approval;
7. repeat the same controlled sequence in PROD;
8. monitor resolver errors, activation jobs, public 404s and legal gate
   failures.

Rollback must restore application/schema compatibility without deleting legal
   history. If a data reconciliation has already been committed, rollback is
   a forward corrective migration, not a destructive reversal.

## 11. Release acceptance criteria

Phase 2 must not be accepted until:

- DEV and PROD have one reviewed canonical Terms identity;
- no ambiguous active versions remain;
- public canonical URLs resolve the intended active versions;
- historical version, acceptance, evidence, and PDF references remain intact;
- v1.4 acceptance remains satisfied where intended;
- required legal documents fail closed when unresolved;
- PCC counters match server-side resolution and compliance fixtures;
- scheduled activation survives restart/downtime replay;
- withdrawal and archive safeguards are tested;
- unavailable-document mobile coverage passes at the required widths;
- security, migration, backend, frontend, native and regression checks pass;
- no production deployment occurs without explicit Owner approval.

## 12. Open decisions for Owner review

- Should a materially different legacy Terms document be retained as a
  separate historical legal identity, or must legal review select one
  canonical contract?
- Should “unpublished” be a version state, a document state, or both?
- What exact roles may withdraw a required document, and what two-person or
  recent-auth safeguard is required?
- Should activation use a date-only or UTC timestamp effective boundary?
- Which cache layer, if any, is authoritative for public legal content and
  where must invalidation be published?
- What operational evidence is required before PROD reconciliation is
  approved?
