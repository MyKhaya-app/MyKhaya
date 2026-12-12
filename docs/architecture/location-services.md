# MyKhaya Location Services
## Functional and architectural specification

| Document control | Value |
|---|---|
| Reference | MK-FS-LOCATION-001 |
| Version | 1.4 approved (v1.3 approved + v1.4 amendment + CP0 findings + Owner decisions D-1 to D-13) |
| Date | 10 December 2026 |
| Roadmap | Next major feature after Seasonal Themes |
| Product owner | Anthony Hales |
| Repository baseline (v1.3) | dev: 5b5308417f579c751dd4f44ab0145308c08d4a76 |
| Repository baseline (CP0) | origin/dev: b320024a9eb036e266c518af0910a5d4fa3e8a70 (quality + security CI green); local dev 29a2b7f9, tree-identical (see §18.1) |
| Delivery | Calendar enhancement; shared internal location capability |
| Primary provider | Private self-hosted Photon |
| Secondary provider | Geoapify, conditional on compliance approval |
| Final fallback | Existing manual location entry |
| Status | Approved specification. CP0 complete (10 Dec 2026). No implementation, infrastructure change, commit or release authorised |

#### Amendment record

| Version | Date | Change |
|---|---|---|
| 1.3 | 8 Dec 2026 | Approved specification (Library version 4) |
| 1.4 | 10 Dec 2026 | Incorporates the proposed v1.4 amendment (PCC settings, monitoring, public status, health policy, credential boundary, Owner Photon deployment evidence, NetBird, AC-31–38) and CP0 repository findings (§18, AC-39–46). Revised the same day with Owner decisions D-7 (reuse the existing private NetBird connectivity already used for Graylog/syslog; §5.2, AC-47–52) and D-12 (shared Photon instance approved). Every v1.3 requirement, limit, gate and recurrence rule is retained unless a change is explicitly marked **[v1.4]**. Changes marked **[v1.4 – Owner decision]** are proposals pending approval (§15). Owner decisions D-2, D-4, D-6, D-7, D-8 and D-12 recorded on 10 Dec 2026. Remaining decisions D-1, D-3, D-5, D-9, D-10 and D-11 approved the same day; CP0 closed; consolidated into `docs/architecture/location-services.md`. |
| 1.4 (D-13) | 11 Dec 2026 | Owner decision D-13: the private Photon destination (scheme, private IP address, port) moves from deployment configuration into PCC Settings → Location Services, Owner-only, bounded by a shared deployment-controlled private service network allowlist (`MYKHAYA_PRIVATE_SERVICE_ALLOWED_NETWORKS`) that also bounds the central syslog/Graylog destination. `MYKHAYA_LOCATION_PHOTON_URL` is removed. Amends §5.2, adds §5.3, and amends §11, §11.1, §12, §13, AC-48, AC-50, §15 and §20. |

This document is the single canonical specification (D-1). The v1.3 text is preserved; where it differs from the sections marked **[v1.4]**, the [v1.4] text applies, and superseded v1.3 passages are marked as such in place. All thirteen Owner decisions are approved (§15).

### 1. Executive summary

Enhance existing Calendar event creation and editing with searchable real-world places and addresses, a selected location snapshot, and safe links to external navigation services. A private Photon deployment on a dedicated homelab VM is the preferred primary search service. An ordered, explicitly enabled provider chain permits commercial search fallback without coupling Calendar to one vendor. The initial supported fallback is Geoapify; additional providers require separate assessment and approval. Manual location entry must work regardless of provider state.

This is not a new consumer module, a replacement Calendar, a map platform, a live-location service or a premium entitlement. Make the feature available to all existing Calendar-eligible plans as proposed, subject to Owner approval. No new Home screen widget, navigation destination, mobile app architecture or subscription model is required.

### 1.1 Founding Beta delivery priorities and requirement classification

**Release A (map links only):** LOC-010/011 for existing manual text, independently releasable after the rebaseline portion of CP0 (not the search eligibility or recurrence decisions) and its own DEV/security/native acceptance and Owner promotion. No provider, schema change, new data export or CP1 provider compliance dependency. Existing event visibility applies; external navigation occurs only after explicit tap with clear unverified-text indication. Use existing native external URL helper. No background requests. Release B adds regional Photon trial; Release C optionally adds approved external search. Worldwide expansion and advanced PCC telemetry follow measured demand, not beta prerequisites. Required operational enablement, kill switches, privacy, attribution, quota enforcement and security must exist before corresponding provider activation.

**Normative:** LOC requirements, privacy/security, compatibility, licensing, acceptance and release gates are mandatory for their applicable release. Numeric tunables, allocation, VM sizing, UI route names, storage shape and performance targets are proposed defaults unless expressly identified as contractual ceilings; validate and record approved settings at checkpoints rather than hardcoding defaults as product requirements.

### 2. Existing architecture and protected baseline

The inspected remote dev SHA is recorded above; the clone is clean. Unpushed local changes are not visible. Reinspect current dev, including concurrent calendar and seasonal work, immediately before implementation.

**[v1.4]** CP0 re-inspection was performed against a local checkout (not only remote reads) on 10 December 2026; results, the exact SHA and disagreements are recorded in §18. Reinspect again before CP2 if dev has moved.

Verified repository anchors:

| Existing component | Reuse or preserve |
|---|---|
| apps/api/mykhaya/models.py | CalendarEvent and CalendarEventException both contain nullable location_text (String(200)); retain that contract |
| apps/api/mykhaya/schemas.py | EventCreate, EventUpdate, SharedEventCreate/Update, EventOccurrence and EventReuseSuggestion already expose location_text |
| apps/api/mykhaya/routers/calendar.py | Create, edit, copy, search, reuse suggestions, occurrence/series edits, history and no-op detection |
| apps/api/mykhaya/routers/calendar_sharing.py | Shared event create/update and permission-specific behaviour |
| apps/api/mykhaya/calendar_occurrences.py | Effective occurrence projection and exception inheritance |
| apps/web/app/calendar/page.tsx | Existing location form control, reuse prefill, submit paths and event detail display |
| apps/web/app/calendar/copy-event-sheet.tsx | Existing copy workflow and form pattern |
| apps/web/components/form-layout.tsx | Shared field and responsive sheet primitives |
| apps/web/components/open-external-url.ts | Existing safe external navigation abstraction |
| apps/api/mykhaya/features.py | Central feature authority; never frontend-only gating |
| apps/api/mykhaya/rate_limit.py | Existing Redis rate limiting primitives; provider budget requires stronger atomic accounting |
| apps/api/mykhaya/secret_registry.py / process_roles.py | File-backed secret declarations and scoped process grants |
| apps/api/mykhaya/platform_settings.py / platform_health.py | Existing administrative settings and health patterns |
| apps/api/mykhaya/audit_redaction.py / syslog_forwarding.py | Redaction before persistence and forwarding |
| apps/api/mykhaya/tools/home_migration.py | Home migration manifest/classification and data preservation |
| **[v1.4]** apps/api/mykhaya/monitoring/{catalogue,checks,engine,state,incidents,alerts,results,watchdog}.py | Existing scheduler-run monitoring: ComponentDefinition catalogue, read-only checks, persisted state machine, stale sweep, egress relabelling, automated incidents, deduplicated alerts via notify(), worker watchdog |
| **[v1.4]** apps/api/mykhaya/routers/platform_monitoring.py | PCC Health endpoints: Configure, Run check (executes `run_cycle` in the API process), DEV fault injection, overrides, Alert Centre |
| **[v1.4]** apps/api/mykhaya/status_aggregation.py / platform_schemas.py / routers/status.py | `compute_status_snapshot`, EXTERNAL_SERVICES, PublicServiceKey, public `/status` and `/status/snapshot` |
| **[v1.4]** apps/web/app/service-status/page.tsx, components/platform-types.ts, app/control-centre/health/monitoring-panel.tsx | Public status rendering (dynamic external rows), PUBLIC_SERVICE_OPTIONS, PCC monitoring panel |
| **[v1.4]** apps/api/mykhaya/driveway_mot.py (`record_provider_health`) | Passive real-traffic provider outcome pattern (timestamps + category only) reused for location providers |
| **[v1.4]** apps/api/mykhaya/notifications/reminders.py | Already includes ` at {location_text}` in reminder text; preserve exactly, never add structured fields |

Do not change event attendance, permissions, recurrence, dates/timezones, labels, reminders, notifications, personal calendars, shared calendar visibility, copy behaviour, event-history semantics or seasonal theme architecture except where location-specific fields must be carried through. No refactor of unrelated code. No native session, push, widget, icon, entitlement or authentication changes.

### 3. Functional requirements

| ID | Requirement |
|---|---|
| LOC-001 | Keep Location optional and retain existing free-text entry, including blank values and arbitrary labels such as Grandma's house. |
| LOC-002 | Add an explicit Search locations action within the existing field; search-as-you-type only after entering search mode and seeing the privacy notice. Manual mode makes zero provider calls. |
| LOC-003 | Search addresses, postcodes, towns, businesses, landmarks and amenities where indexed. No guarantee of completeness or verification of exact house numbers. |
| LOC-004 | Display up to five suggestions with primary name, secondary address and country; differentiate approximate matches; never automatically select the first result. |
| LOC-005 | Select a result to populate the event location, and show address plus an explicit Remove/Change action. Do not save the event automatically. |
| LOC-006 | Retain typed values and existing selection on network failures, cancellation and failed event saves. Users can switch to manual entry immediately. |
| LOC-007 | Renaming a selected location label (location_text) retains its address, coordinates and provenance. Changing address requires replacement selection or explicit conversion to independent manual text; clearing location removes snapshot. Never present provider-derived data as independent manual text. |
| LOC-008 | Existing events remain readable/editable without lookup. Do not geocode historical events, prefetch results, or refresh saved places automatically. |
| LOC-009 | Existing event reuse and copy should carry the selected snapshot only when source visibility and destination write permission allow; no provider request for copying. |
| LOC-010 | Event detail displays selected name/address and navigation actions. Manual labels remain plain text by default; an explicit search-in-maps action may use user-entered text with a warning that it is not a verified location. |
| LOC-011 | Google Maps and Apple Maps links use fixed approved HTTPS destinations and encoded coordinates/address. No Google API key or navigation API charges required for URL links. No external traffic until the user taps. |
| LOC-012 | Preserve current event search by location_text and match permitted structured address text only if separately tested for performance and tenant scope. |
| LOC-013 | Do not infer or obtain the device's current location, request geolocation permissions, track travel or collect location history. |
| LOC-014 | Worldwide coverage is the long-term goal; a regional trial must clearly disclose coverage and never silently imply global coverage. Optional user-selected country bias/filter must not silently exclude foreign holidays or assume a UK location. |
| LOC-015 | Preserve standard mobile/native layout, touch behaviour, keyboard and save footer. Use existing design tokens, including Classic and enabled seasonal themes. |
| LOC-016 | Search/disclosure and map links respect existing child and shared-calendar permissions; external fallback initially adult-only until child privacy review approves otherwise. |
| LOC-017 | Existing external shared-calendar viewers may see locations only if entitled to the event's existing location visibility. No anonymous/public provider proxy. External shared editors retain manual entry; lookup for authenticated shared editors only after explicit permission-path review. |

#### 3.1 User journeys

Create event: open the existing form, enter title/date as usual, then either type a manual location or choose Search locations. Display a concise notice explaining private search and optional external fallback. Type a query, select an unambiguous match, review the chosen destination, and save using the existing event action.

Edit: display the saved location immediately, without calling any provider. Keep existing structured data if unrelated fields change. Change, clear, or replace location deliberately. A failed lookup never silently removes an existing selection. Cancel restores the pre-edit event.

View: display location within the existing details surface; selected address is available offline from already-loaded event data, without promising offline application functionality. Open in preferred map service on explicit tap only; use existing openExternalUrl in native shells, never navigate the authenticated WebView to a third-party host. No new native plugins unless separately approved.

Recurring events: series defaults and occurrence-specific location changes are distinct. A single occurrence can inherit, replace or explicitly clear location; distinguish inherit from clear using a separate exception mode column, never by interpreting a null snapshot. Preserve established recurrence semantics for existing rows; test every supported edit scope. No-op saves must not generate history or overrides. Copy effective occurrence where supported; do not accidentally copy a series default into an overridden occurrence.

Reuse: use existing event reuse suggestions rather than build a separate household place catalogue. Only records already visible to the requesting actor may be suggested. No cross-Home global recent locations.

#### 3.2 UI states

Manual | search ready | typing below minimum | loading | results | no results | approximate result | selected | external fallback offered | external submit-to-search | temporarily unavailable | quota reached | permission denied | cleared | save failed. Each state must have plain-language guidance; only existing permission failures can block event save. Search failures must not block manual save. Photon suggests as you type; when switching to external fallback, show an explicit Search button and explain “External search: enter the full location, then tap Search.” No request on typing. For users without external fallback, including children, outside-region or unknown-coverage no-match must say “No matches in our current search coverage. You can enter the location manually.” Never imply that an unindexed place does not exist.

Proposed defaults: three characters minimum, 450 ms debounce, five results, one active request per form; cancel superseded requests and discard late responses by sequence identifier, active Home, form and query. Client cancellation does not refund already dispatched requests. Accessible combobox/listbox with keyboard arrows, Enter, Escape, visible focus, screen-reader announcements; Enter must not accidentally submit event when selecting. Touch targets at least 44px and text size per existing form standards. Keep provider attribution visible near results and saved provider-derived information.

### 4. Architecture

Keep the existing FastAPI/Next.js modular monolith and PostgreSQL authority. No new public backend or change to Caddy, authentication, CSP/CORS or native navigation host allowlists to make search work. Photon is an isolated infrastructure dependency, not a second MyKhaya application.

```mermaid
flowchart TD
  U["Calendar form"] --> A["MyKhaya API"]
  A --> P["Permission and quota checks"]
  P --> R["Location service"]
  R --> H["Private Photon"]
  R --> G["Approved Geoapify fallback"]
  A --> DB["PostgreSQL event snapshot"]
  U --> M["External maps on tap"]
```

Small internal adapter contract: bounded search(request context, query, optional country, locale, limit, deadline) -> normalised results or typed outcome. Provider adapters own transport, parsing, attribution and credit accounting; Calendar owns event data and permissions. Use existing HTTP client and typed schemas; avoid speculative plugin framework or duplicate routing layers.

Initial providers registered in code: photon, geoapify. Owner may enable/order configured providers via PCC; no arbitrary provider URL, uploaded executable adapter, user-defined HTTP headers, free-form templates or keys. Additional providers require reviewed code, license assessment and explicit approval. No public Photon demo endpoint or public Nominatim autocomplete as a fallback.

#### 4.1 Provider routing and state machine

| Condition | Required behaviour |
|---|---|
| Feature disabled, unauthorised, invalid request | No provider attempt; respect denial |
| Photon available | Use Photon only |
| Photon returns no matches | Show no results; offer external search only if allowed; never treat empty results as outage |
| Photon timeout, unavailable, circuit open | Offer Geoapify fallback if configured, approved and allowed for user; otherwise manual |
| External fallback explicitly accepted and submitted | Dispatch one complete query per explicit submit, no autocomplete or prefix transmission; display attribution |
| Geoapify 429/quota exhausted, credential invalid, timeout or malformed response | Stop provider chain; manual entry; no hidden retry |
| Photon recovers | Resume primary routing for new searches after circuit recovery; no disruption to selected result |
| Provider disabled during in-flight request | Do not expose stale response under newly disabled policy; no new dispatched requests |
| Saved event from disabled provider | Preserve licensed snapshot and attribution; no provider lookup |

Initial fallback must be user-triggered, not silently external. Each new external query requires explicit submission; editing the query never dispatches automatically. A future automatic fallback requires specific notice, privacy/legal approval, explicit Owner configuration and regression tests; never implicitly broaden child restrictions. A fallback result is tagged with its actual provenance, not the preferred provider. No fan-out or parallel search to multiple suppliers by default.

### 5. Photon hosting design

Preferred deployment: dedicated Debian VM on Owner's Proxmox infrastructure, separate DEV and PROD process/configuration boundaries. Use separate instances or clearly isolated endpoints/resources so DEV load, upgrades, credentials and experimental data cannot impair PROD. Where sharing a single read-only public geographic index is considered, document its failure/resource coupling and obtain explicit approval; no shared customer query logs or application state.

**[v1.4] Superseded by D-12:** DEV and PROD are approved to share one Photon instance, subject to normal performance and connectivity testing. Application settings, rate limits, monitoring records and usage statistics stay independent per environment.

Official Photon requirements at review: Java 21+, embedded search server or external OpenSearch 3.x, approximately 95 GB worldwide index, recommended 64 GB RAM, SSD/NVMe. Start planning 8 vCPU and 250 GB fast storage per worldwide instance with measured staging/update headroom; benchmark a supported UK extract first on a provisional 4 vCPU, 8–16 GB RAM and 60–100 GB SSD VM (Europe requires separate sizing and benchmarking; do not assume the UK allocation is adequate), measuring actual disk, memory, lag and refresh headroom before any worldwide procurement or allocation. These are planning estimates, not measured capacity. Do not sacrifice existing homelab services. Worldwide coverage is the product goal; a UK-only trial must be labelled as such.

Network design: preferred WireGuard private link between PROD VPS and isolated service network, or authenticated equivalent assessed by Owner. Only the approved MyKhaya API service identity may access the search endpoint through narrowly restricted firewall/ACL rules. Proxy private Photon behind TLS and service authentication where needed, verify certificates, rotate credentials, limit peer routes, deny access to other homelab resources, no public Photon port or raw OpenSearch listener. Do not publish topology, endpoints or secrets in public Git. No inbound public port to MyKhaya or weakening existing Cloudflare/Caddy protections. Document trust boundary, firewall rules, revocation, incident response and approval before provisioning. No home address or private network identifiers in this spec.

**[v1.4] Superseded by D-7 (§5.2):** the Owner has decided that Photon uses the existing private NetBird connectivity, unchanged. The requirements in the paragraph above for API-only service identity, narrowly restricted firewall/ACL rules, a TLS proxy with service authentication, limited peer routes and denying other homelab resources no longer apply to Photon. Retained: no public Photon port, nothing weakened in Cloudflare/Caddy, no topology, endpoints or secrets in public Git, and no inbound port to MyKhaya.

Photon never connects to MyKhaya PostgreSQL, Redis, authentication or PCC. It receives a bounded search string and optional language/country only. Disable/redact query logging on reverse proxy, JVM/service logs, telemetry and error reporting. Keep public geographic data separate from private calendar records. Geographic dump refresh is independent of customer lookup traffic.

Operations: use upstream supported release, pinned artifact/digest and verified provenance/checksum where available, retain licence notices, run unprivileged, read-only app filesystem where practicable, bounded CPU/RAM, restricted service account, patch Java and search dependencies. Download matching weekly GraphHopper dumps through approved source; inspect manifest compatibility, source licences, size and integrity. Stage on spare storage; validate index and synthetic search quality; switch atomically or use a planned short maintenance window with previous index retained for rollback. Never write a new index over the only working copy. Record data build date, import version, last successful refresh and errors. Alert if older than 14 days (proposed) and review at 30 days; no automatic deletion or blind replacement. Public datasets can be rebuilt from verified dumps; back up configuration securely and test recovery, not customer query logs.

Reliability: independent internet/power failure, tunnel loss, resource contention, stale dataset, update failure and host restart must degrade search only. Do not tie API readiness or public platform availability to Photon. UPS, monitored connectivity and recovery are recommended, not claims of HA. No live DEV/PROD connectivity changes until approved.

#### 5.1 [v1.4] Existing Owner deployment and private connectivity

Owner-reported (not agent-verified) deployment: a dedicated Ubuntu Server VM running Photon 1.3.0 with embedded OpenSearch and a worldwide index, on Photon's default port (TCP 2322). Exact host sizing is private operational information and is recorded outside the repository; the RAM allocation is below the 64 GB recommended upstream for a worldwide index. The database archive and extracted index passed integrity verification; local searches for cities, international destinations, UK postcodes and points of interest returned valid results; repeated local London queries averaged approximately 70 ms. This is local feasibility evidence only: no remote agent live test, no MyKhaya connectivity and no capacity claim. Memory pressure under concurrent load is a CP1/CP7 measurement, not an assumption.

The v1.3 UK-first plan is amended: the existing worldwide deployment is the candidate for DEV. Before PROD, benchmark representative global and UK queries, concurrent load, memory pressure, real container-through-tunnel latency, maintenance, and index refresh and rollback. Do not claim capacity or HA. Do not present local homelab latency as end-to-end latency.

NetBird is the approved private connectivity (D-7, §5.2). Agents do not install, configure or modify NetBird, firewalls or live infrastructure without separate Owner authorisation. No private IP addresses, hostnames, peer names, ACL layouts or credentials are committed.

#### 5.2 [v1.4] Private connectivity (D-7, Owner decision 10 Dec 2026)

Photon uses **exactly the existing private connectivity** that MyKhaya DEV and PROD already use to reach the Graylog/syslog server: the established NetBird network and its routing peer to the homelab subnet. Specific addresses and subnets are private operational information and are not recorded in this repository (Charter principle 9).

- **No new network infrastructure:** no new NetBird peers, policies or routes; no dedicated Docker networks; no fixed container addresses; no container-specific firewall rules; no reverse proxy; no Photon authentication. The existing network and the Graylog/syslog integration are not modified, and Photon has no dependency on Graylog.
- **Container path (verified in compose.yml):** `api` and `scheduler` already egress over the non-internal `edge` network, the same path the syslog dispatcher uses today. No Compose change is needed.
- **Configuration [superseded by D-13, §5.3]:** ~~the private Photon base URL is supplied through the per-environment deployment configuration to `api` and `scheduler`, never stored in PCC.~~ The Photon destination is now an Owner-managed PCC setting, bounded by the deployment-controlled private service network allowlist (§5.3). It is still never stored in Git, client configuration, public status, logs or alerts. No presence flag is needed: the API and scheduler read the same stored setting.
- **Application-level safeguards (retained; code only, no infrastructure):** the destination is validated on save and on every use: http/https only; a private IP literal (never a host name, so DNS cannot re-point it); an explicit port; the fixed `/api` path added by the adapter, so no path, userinfo, query or fragment can be supplied. Redirects are never followed, and `trust_env=False` means no proxy variables apply. Strict typed parsing with a 128 KiB cap. A missing, invalid or out-of-allowlist value disables Photon (fail closed) with no fallback destination. Bounded timeouts, circuit breaker, no retries. Photon never receives identity or calendar context.
- **Validation:** the API and scheduler containers in each environment reach Photon over the existing route (AC-47). PCC Run check (API process) and scheduled checks (scheduler) exercise the same path.
- **Shared instance (D-12, approved):** DEV and PROD use the same Photon instance. Each environment has its own application settings, rate limits (DEV's Photon global rate set lower), monitoring records, alerts and usage statistics in its own database. Normal performance and connectivity testing is required before PROD activation (AC-51).
- **Retained privacy controls on the Photon host:** no public exposure (no internet port forward), and Photon/JVM request logging configured not to record query strings (v1.3 §5). Confirmed by the Owner at CP1; no network change involved.

**Owner-accepted residual risks (recorded, not mitigated by new infrastructure):**

1. Photon is reachable from anything that already has the existing NetBird route or is on the homelab subnet. That includes other containers on the MyKhaya hosts (for example `worker` and `caddy`, which share `edge`) and homelab devices, not only the API and scheduler. Photon holds only public geographic data and no credentials. MyKhaya's rate limits govern only MyKhaya traffic.
2. Search queries, which may be personal data, travel unauthenticated over HTTP between the routing peer and Photon on the homelab network (WireGuard protects only the NetBird segment). Mitigations: queries carry no identity or calendar context, and nothing logs queries.
3. DEV and PROD share Photon's CPU, IO, power, ISP and the existing routing peer. An outage of any of these degrades location search in both environments, never Calendar.

#### 5.3 [D-13] PCC-managed destination and the private service network allowlist (Owner decision 11 Dec 2026)

The Photon server's scheme, private IP address and port are managed in PCC Settings → Location Services, in the existing `location_services` platform setting (database-backed, environment-local, read per request by the API and per check by the scheduler, so a change applies with no restart). The deployment bounds where any PCC-managed private integration may point with one shared variable:

- **`MYKHAYA_PRIVATE_SERVICE_ALLOWED_NETWORKS`:** a JSON array of private CIDR networks (RFC 1918, carrier-grade NAT `100.64.0.0/10`, or IPv6 ULA `fc00::/7`) in each environment's `common.env`, read by `api`, `worker` and `scheduler` (`mykhaya.private_networks`). It is never editable in PCC; PCC shows it read-only. DEV and PROD each set their own. One public, loopback, link-local or malformed entry makes the whole list invalid.
- **Scope:** Photon and central syslog/Graylog only. Each keeps its own destination, protocol, port, TLS and authentication settings in PCC; the list only bounds where they may point. Backup, storage and other integrations are out of scope.
- **Photon:** destination changes are Owner-only (Administrators may still tune the operational settings); recent authentication, a reason and confirmation are required, and the change is audited as `location_services.destination_changed` with the before/after values. A missing or invalid list, or a destination outside it, refuses the save (422) and disables Photon at use (fail closed). The per-process circuit breaker resets when the destination changes.
- **Central syslog/Graylog (no regression):** with the list missing, forwarding behaves exactly as before (unrestricted), and PCC shows a warning. With the list set, saving a destination outside it is refused (422) and the dispatcher resolves the host once, requires every resolved address to be inside the list, and connects to the checked address (TLS still verifies the configured host name). An invalid list refuses forwarding (fail closed); switching forwarding off is always allowed.
- **Why:** a PCC session alone, including a compromised one, cannot point a private integration at MyKhaya's own containers, the cloud metadata address, the public internet or homelab hosts outside the agreed networks. The list contains no secret; the actual networks stay in environment configuration and out of Git.
- **Upgrade sequence (per environment):** (1) add `MYKHAYA_PRIVATE_SERVICE_ALLOWED_NETWORKS` to `common.env`, covering the Graylog destination already in use and the Photon server, and validate with `service_env_contract.py`; (2) deploy; (3) in PCC confirm the central logging note lists the networks and send a syslog test; (4) as Owner, set the Photon destination in Location Services and run the `location.photon` check. Deploying before step 1 is safe: Photon stays disabled and Graylog keeps working unrestricted.

### 6. Geoapify compliance and commercial controls

Review basis: published Terms v5 dated 2 February 2024, pricing FAQ, privacy policy and forward-geocoding docs, checked 8 December 2026. Public pricing permits free commercial production within applicable feature, rate and attribution limits, but terms refer to limitations and invite contact. Obtain written confirmation of this specific commercial use and retention scope before enabling production fallback; record response and approved terms date. No provider account created or agreement accepted by this specification.

| Requirement | Control / release evidence |
|---|---|
| Free plan: 3,000 credits/day; up to 5 requests/sec | Conservative application cap below both; verified provider reset/account scope; every dispatched attempt counted |
| Forward geocoding: one credit per request | No calls beyond the one approved forward-search request per explicit submission; no details, routing or maps calls |
| No quota manipulation by account/project splitting | Separate DEV/PROD credentials for security, never additive free allowances; confirmed allocation across all environments and other provider uses |
| Quota overage can trigger suspension or charges | No auto-upgrade or paid fallback; hard application budget and fail-closed accounting; Owner approval for changes |
| Free plan requires Geoapify attribution; OSM attribution always required | Visible linked “Powered by Geoapify” and “© OpenStreetMap contributors” near results and persisted derived information; include other source attribution when returned/required |
| No overloading or bypassing service restrictions | Bounded requests, rate limits, no bulk scraping, harvesting, public proxy, redistribution service or workarounds |
| No sublicensing service access | API key stays on server; calendar consumers get bounded event functionality, not generic provider access |
| Provider no availability guarantee on free plan | Manual save unaffected; optional degraded health state |
| Terms may change | Named Owner review before activation and recurring quarterly review or on notice; disable if obligations cannot be met |

Geoapify submitted search: documented /v1/geocode/search (forward geocoding; validate address and venue relevance at CP1; insufficient business/POI relevance is grounds to withhold activation and reassess the fallback approach, not waive acceptance) using server-side HTTPS, text, limit=5, format=json, optional lang and country filter/bias. Prefer EU endpoint if documented and contractually confirmed; do not infer endpoint support from privacy statements. API key in upstream query parameter must be redacted from every log, URL, exception, trace and proxy record.

Persistence: Geoapify publishes broad cache/store permissions for some datasets/services, but do not infer unrestricted indefinite storage of all forward-geocoding results from batch or marketing documentation. Confirm result-specific retention, saved address/name, coordinates, place IDs, attribution, external navigation link use, private household sharing, duplicate/recurrence/copy, exports, Home Migration, backups and post-termination use. Until written approval, do not enable Geoapify fallback in production or persist its derived fields. Keep only user-authored manual text where genuinely independent of provider output. No laundering restricted data by relabelling a provider result as manual. If terms later require expiry/deletion, disable fallback and propose a specific compliant remediation; no silent destructive purge.

Privacy: Geoapify states API requests may be logged with request body, headers, IP and timestamp; successful request information is generally held no longer than 24 hours, not an absolute retention guarantee. It identifies Cloudflare, Bunny CDN for EU-domain traffic and Hetzner among API infrastructure. Obtain DPA where required, controller/processor assessment, subprocessors/transfer and retention information, legal basis and updated privacy notices before real customer fallback. No claim that EU hosting alone satisfies UK GDPR. No event titles, Home/user IDs, schedule, attendees, contact details, session tokens, device location or forwarded client IP sent. The query itself may contain a private address or sensitive venue; treat as personal data. No private household search terms in provider live testing.

### 7. OpenStreetMap and Photon licensing

Photon software is Apache 2.0; review and preserve licence and NOTICE where applicable, including modifications/distribution requirements. Geographic data is separate, primarily OSM under ODbL 1.0; review actual dump provenance and additional source licences.

Maintain OSM attribution with a link to https://www.openstreetmap.org/copyright, visible in search and selected location display. Review OSMF geocoding guidance on database extraction, systematic accumulation, substantial derivatives, attribution and share-alike. Do not create an aggregated public place directory from customer searches, combine provider indexes or claim blanket exemption for all stored results. Keep private user event records separate from geographic indexes. Assess whether offering the hosted geocoder through the application triggers any obligations to offer a derivative database; if required, provide the geographical derivative or changes separately, never private family records. Obtain Owner/legal approval before production.

### 8. Data model and compatibility

Retain location_text (200 chars maximum) and old API contracts. Add nullable structured metadata only through Alembic, with final storage shape chosen at CP0 after inspecting recurrence/serialization paths. Preferred option: a single nullable typed JSONB location_snapshot per event/exception beside location_text, validated atomically by domain schema and appropriate database constraints; no raw provider payload. Alternative columns require a documented reason. Logical fields (not a mandate for separate columns):

| Field | Purpose |
|---|---|
| location_text | Existing user-facing short label; preserve limit and legacy meaning |
| location_address | Optional bounded formatted address (proposed 512 chars) |
| location_latitude / longitude | Paired finite numbers within geographic ranges; optional for manual results |
| location_provider | Closed enum or constrained value, null for legacy/manual; photon or geoapify |
| location_provider_ref | Bounded opaque provider identifier, nullable; not a global FK |
| location_attribution | Bounded structured source identifiers/approved credit text, not arbitrary HTML/URLs |
| location_match_precision | Optional coarse classification such as exact/approximate/unknown |
| location_selected_at | UTC snapshot timestamp where needed for retention compliance |
| CalendarEventException.location_mode | Separate constrained enum column (inherit, replace, clear), independent of nullable JSONB snapshot; mandatory for the new recurrence implementation |

**Exception migration and invariants:** At the inspected baseline, calendar_occurrences.py projects location_text via _coalesce(exception.location_text, event.location_text), and models.py documents NULL as inheritance. Migrate existing exception rows with NULL location_text to inherit, and every non-NULL location_text (including empty strings, if present) to replace, preserving the exact legacy label and NULL snapshot. Do not infer clear from historical NULL values or compare labels to the series to infer intent. Deleted exceptions remain deleted; migrate their mode consistently without making them visible.

| Mode | Exception label | Exception snapshot | Effective location |
|---|---|---|---|
| inherit | NULL | NULL | Current series label and snapshot |
| replace | Non-NULL label (preserve legacy empty strings) | NULL for manual; validated object for selected result | Exception label and snapshot only |
| clear | NULL | NULL | No label, address, coordinates or provenance |

**[v1.4] CP0 verification of the legacy contract:** `calendar_occurrences._coalesce` treats only NULL as inherit (an empty string would be a replacement). `EventUpdate` is a full-replacement body (`location_text` defaults to None). The occurrence-scope upsert writes `body.location_text` directly, and the web form sends `formText(...) || null`, so blank becomes NULL. Consequence (pre-existing behaviour, not introduced by this feature): a user who clears the location on "this occurrence only" today silently re-inherits the series location. The migration rule above still preserves current effective behaviour exactly. The new explicit `clear` mode is what fixes it. Record this in release notes as a behaviour correction, not a regression. No ICS/VCALENDAR generator exists (repository search on 10 Dec 2026), so AC-14's feed check reduces to documenting absence plus a negative test that no new export emits structured location. The v1.3 inheritance contract is approved (D-8).

New writes must validate modes and enforce atomic invariants; reset to series sets inherit and clears exception fields. Renaming an inherited selected location for a single occurrence must set replace, use the new label and copy the current effective series snapshot (including coordinates and provenance) without a provider call. No exception row also means inherit. Avoid ambiguous server defaults during mixed-version deployment: backfill mode from legacy values, coordinate old writers before enforcing NOT NULL/check constraints or use an explicitly documented compatibility transition with equivalent derivation. Preserve old-client omission and legacy semantics; do not silently map a legacy null into explicit clear. Do not expose or accept explicit clear until all API readers and writers are upgraded and verified, because an old reader would interpret the NULL label of a clear row as inheritance; prevent old-version readers from serving clear rows thereafter. Test pre/post migration projections, including NULL, empty, equal-to-series and different labels, deleted rows, subsequent series edits and rollback. Downgrades cannot represent explicit clear in the old schema; do not permit lossy rollback without Owner-approved remediation.

Do not retain raw search prefixes, provider JSON, photos, opening hours or unsolicited geometry. No location lookup table shared across tenants. Data remains owned by existing event group; new metadata has identical visibility, deletion and lifecycle. Do not persist full query history, coordinates in analytics, or derive a household's home address. Validate selected snapshots against short-lived server-signed or server-held result references bound to actor, Home, provider, search context and expiry; never blindly trust client-submitted “verified” coordinates. No external re-fetch on saving. Permit repeated safe save after network failure without double consumption or duplicate events. Enforce storage rules when token expires or provider policy changes; offer manual independent text entry without losing other fields.

Old clients omitting new fields preserve existing structured metadata if location_text unchanged; changed text clears metadata atomically because legacy requests cannot distinguish rename from manual replacement. New clients explicitly rename labels without losing coordinates; no ambiguous address edits. Explicit clear clears all. New client uses optional explicit intent to distinguish unchanged, select, manual and clear. No old client is forced to supply new fields. Do not silently truncate long formatted addresses; fit a bounded display label and validate overflow with meaningful messages.

Apply same domain helper to create/update/share/copy/reuse/recurrence/list/detail serializers. No-op detection compares effective location intent and snapshot without counting irrelevant ephemeral selection data as event changes. Event history remains structural (who/when/action), no new address or coordinate disclosure in audit. Check all reminders, notifications, calendar search, widgets, Home highlights and exports. Baseline tracked app search for ICS/VCALENDAR/text/calendar/icalendar found no obvious ICS generator; verify routes, dependencies, workers, subscriptions and external integration at CP0. Preserve existing export/feed LOCATION behavior exactly; do not add structured address or GEO, nor enrich existing LOCATION, without separate approval and provider retention/export rights. Add negative regression tests for exports/feeds if present; document absence otherwise; do not expand location exposure into lock screen or push payloads.

Migration: additive nullable columns (or equivalent approved structure), no external provider backfill, no modifying existing text or records, database constraints for coordinate pair/ranges and coherent provenance, no unnecessary indexes. Fresh and existing DB upgrade and downgrade smoke; ensure old version works with additive schema. Prefer feature-disable rollback to dropping columns containing customer data. Home migration schema classification, selected-event export/import, checksums, recurrences and rollback must preserve all permitted data; transient lookup tokens/logs/provider counters never migrate. If licensing disallows a requested transfer, resolve before enabling that provider rather than silently lose data.

### 9. Consumer API contract (proposed names)

POST /api/v1/calendar/locations/search: strict typed body containing query (3–200 chars), optional supported country/locale, validated calendar context where needed, explicit external fallback choice and submit intent. Home resolved from authenticated existing context and access checks. No query in URL on MyKhaya side. Response no-store: bounded list of normalised safe text, address, precision, coordinate pair if justified, attribution, provider, short-lived selection reference, state and optional retry-after. No arbitrary remote URLs or raw provider payload.

GET availability through existing consumer-safe feature/config response or narrow authenticated endpoint: only evaluated search availability and allowed provider modes; no quota internals, secret bits beyond what user needs, topology or operational data. Follow existing useHomeAccess resolution, no extra uncontrolled per-page config fetch loops.

Existing event endpoints extended additively. Authenticate cookies with existing CSRF controls or native bearer using existing API client. No new session issuance/refresh or MFA exemptions. Current membership and calendar write permissions must be verified on every search/select/save. Deny removed members, revoked share grant, disabled Home or user, read-only users where write permission required, missing/invalid session. Stable structured errors distinguish validation/denial/rate-limited/unavailable; no stack trace or provider detail. Anonymous reads never initiate searches.

### 10. Resource limits, budgets and reliability

Proposed initial defaults subject to load testing and provider account confirmation:

| Limit | Initial policy |
|---|---|
| Search debounce | 450 ms client |
| Query | 3–200 characters; trim; Unicode supported |
| Results | 5 |
| Per actor | 20 requests/minute provisional; simulate realistic full-address typing, slow typing, IME and repeated queries at proposed debounce; tune before release |
| Per Home | 60 requests/minute |
| Photon global | Set after benchmark; provisional 20 requests/sec per isolated instance |
| Geoapify combined allowance | Max 2,800 dispatched credits/day across approved allocations |
| Initial split | PROD 2,600/day; DEV 200/day, or alternative approved allocation summing <= 2,800 |
| Geoapify combined egress | 4 requests/sec maximum: provisional PROD 3/sec, DEV 1/sec |
| Provider request timeout | Photon 1.5 seconds; Geoapify 2 seconds; bounded end-to-end 3 seconds per search request |
| Retry | No automatic retry of interactive provider requests |
| Response size | 128 KiB proposed maximum upstream; five normalised results |
| Selection reference TTL | 10 minutes proposed |
| Warning | 80% and 95% of allocated daily budget |

Limits are ceilings, not entitlements. Verify reset timezone/window with provider; if unknown use conservative rolling 24h accounting across allocations, not local-midnight guessing. Separate fixed allocations with sum bounded across environments avoid introducing cross-environment database connectivity. Any other approved account traffic consumes reserved headroom or reduces allocations. Count tests, monitoring, retries and uncertain failures; reserve credits atomically before dispatch, never refund ambiguous network errors. Persist conservative daily accounting in PostgreSQL or an existing durable equivalent; Redis atomic sliding-window/token bucket for rate coordination, fail closed if unavailable. Restarts/eviction/multi-replica concurrency cannot reset budget. Increasing a limit above authorised plan impossible through PCC. Lower limits may take immediate effect without deleting data.

Circuit breaker initially per process, keyed per provider/environment; independent replica trips acceptable and explicitly visible in health reporting. Shared Redis remains mandatory for rate coordination, not circuit state. Consider shared breaker only if measured recovery amplification warrants it. Circuit defaults: provisional three qualifying failures in a rolling minute, then 60-second open period, one controlled synthetic or next eligible half-open request; bounded backoff and jitter on recovery checks. Treat invalid credential separately as configuration error requiring operator action. Never contact provider on health polling cadence blindly. No queue of interactive searches, no unbounded tasks, no automatic background retries, no provider dependence on Calendar read/write paths. Use short-lived memory deduplication within same authorized form/session (no cross-Home cache); persistent result caching disabled initially.

Capacity illustration: 2,600 PROD credits/day at one dispatched forward-geocoding call per submitted external search gives up to 2,600 submissions/day (versus ~520 at five calls per autocomplete session), fewer if additional charged calls occur; abandoning before submission costs zero external credits. Photon search capacity depends on measured throughput, not quota. Target p95 provider response under 800 ms on representative warmed index and normal tunnel; benchmark cold starts and update load. No material Calendar read/save latency regression compared to pre-feature baseline. Record load and failure evidence rather than promise SLA.

### 11. PCC functionality

Proposed desktop-first Location Services section within existing Settings/operations area, linked from existing health/integration controls as appropriate; inspect existing registry before naming routes. No new management plane or consumer module.

- Overall feature rollout via central feature evaluator, default disabled; independent provider operational kill switches; active provider order, Photon primary, Geoapify secondary disabled until approved.
- Show environment, provider configured/enabled/disabled/unavailable status, last successful observation and timestamp, stale/unknown distinction, latency/errors, circuit state, Photon geographic freshness, current credit usage/reserved/headroom, limits and warning thresholds, reset window.
- Display configuration source and credential presence only; allowlist safe operational fields. No API key display, free-form upstream URLs, user searches, calendar location data or query logs.
- Provider endpoint and secrets deployment-owned through existing API-only file-backed secret registry and process role grants. PCC controls operational enablement, order and limits within deployment ceilings. No runtime arbitrary destination editing; no secret in PCC audit or client config. **[D-13] Amended for Photon:** the Owner sets the private Photon destination in PCC, bounded by the deployment allowlist (§5.3); it is never arbitrary. Secrets stay deployment-owned.
- Owner/Administrator allowed read and approved operational mutations per existing capability policy; Owner alone enables new external provider, raises contractual ceiling or changes approved fallback policy. Support/security/read-only roles see least-privilege operational metadata according to existing role allowlists, never customer content. Require existing recent MFA/authentication, reason and confirmation for sensitive mutations; audit before/after safe configuration and actor, not secrets.
- Optional bounded Test connection using known public synthetic fixture; count towards same provider quota, audit invocation, display sanitised results only. No arbitrary test query input. **[v1.4] Superseded in part by D-11:** for Photon, the test connection is the existing PCC Health "Run check" (no quota). For Geoapify, no chargeable test exists in Releases B and C; Run check is zero-credit.
- Aggregate metrics only: lookup count, status, latency buckets, provider and environment; no address, query, coordinates, exact event, household identifiers or tokens in product analytics. Retention align with existing analytics/operational policies; propose 90 days aggregate operational data subject to review.
- Service health degraded does not imply core application incident. Existing status and notification pipelines only; if user-facing notifications required, use notify(), never a parallel sender. No new user notifications by default.

#### 11.1 [v1.4] Placement and configuration reuse

Reuse `platform_settings.py`, the central feature evaluator, the existing role/capability checks, recent authentication, confirmation and audit. A setting must be consumed by running code before it is marked `runtime_effect="effective"`; until then it is `not_enforced` and PCC copy must say so. Settings are environment-local (each environment's own database) and bounded by deployment ceilings.

Approved placement (D-5):

- **Configuration:** a desktop-first *Location Services* section under PCC Settings. It is stored as one structured `PlatformSetting` key (`location_services`) validated by a typed schema. Provider order and per-provider switches do not fit the existing scalar settings, and the existing generic integer validator only accepts 1–10,000 for every key, with no per-setting bounds. This follows the existing nested-value precedent (`driveway_dvsa_enabled` carries a `health` object).
- **Health and diagnostics:** the existing PCC Health → Automated monitoring panel (§11.2). No separate status card that probes live.
- **Usage and credits:** a read-only panel in the same Location Services settings section, reading the durable accounting table (§10). No customer content.
- **Feature rollout:** a new `FeatureKey` (proposed `location_search`) in the module registry, with Calendar as its dependency, `home_admin_manageable=False`, starting `internal`/disabled. It is evaluated with `is_feature_enabled(db, key, home_id)` on every search endpoint. Per-Home pilot cohorts need an Owner decision (D-4): today a Home override can only narrow a platform-enabled feature. Plan eligibility (D-4): all Calendar-eligible plans including Free, so no `mykhaya.entitlements` restriction is added.

Proposed settings and their runtime enforcement:

| Setting | Default | Bound | Enforced by (server unless stated) | Effect class |
|---|---|---|---|---|
| Location search feature (FeatureKey) | Off | — | `is_feature_enabled` at the search/availability endpoints; disabled ⇒ 404-equivalent, zero provider calls; manual entry unaffected | effective |
| Photon enabled (kill switch) | Off | Requires deployment config present | Provider router skips it; in-flight responses discarded under new policy (§4.1); monitoring check reports not_applicable | effective |
| Geoapify enabled (kill switch) | Off, **locked** | Requires deployment config present **and** the compliance-approval flag (D-9); the PCC refuses enablement otherwise | Provider router; eligibility (adult, explicit submit) still applies | effective |
| Provider order | photon, geoapify | Closed enum of registered adapters; no URLs | Provider router | effective |
| Minimum query length | 3 | 3–10 | Search endpoint rejects shorter queries (422); value also delivered to client | effective |
| Search debounce | 450 ms | 250–1500 ms | **Client only.** Delivered via the consumer-safe availability response. Not a security control: the per-actor/per-Home rate limits are the server control. PCC copy must say so | effective (client UX) |
| Maximum results | 5 | 1–5 | Adapter request `limit` and server-side truncation | effective |
| Photon timeout | 1.5 s | 0.5 s – deployment ceiling | httpx per-request timeout; end-to-end ceiling 3 s is deployment-owned | effective |
| Geoapify timeout | 2 s | 0.5 s – deployment ceiling | as above | effective |
| Per-actor rate | 20/min | 1 – deployment ceiling | Redis atomic limiter, fail closed | effective |
| Per-Home rate | 60/min | 1 – deployment ceiling | Redis atomic limiter, fail closed | effective |
| Photon global rate | set after benchmark | ≤ deployment ceiling | Redis limiter | effective |
| Geoapify daily allocation (this environment) | PROD 2,600 / DEV 200 | ≤ deployment ceiling; PCC can never raise above it | Durable PostgreSQL pre-dispatch reservation (§10) | effective |
| Geoapify egress rate | PROD 3/s / DEV 1/s | ≤ deployment ceiling | Redis limiter | effective |
| Warning thresholds | 80 % / 95 % | 50–99 % | The accounting writer (API) shows the warning in PCC and calls the existing `monitoring.alerts.raise_alert` (D-10); details below | effective |
| Circuit breaker failures / open period | 3 in 60 s / 60 s | bounded | Per-process breaker | effective |

**Credit-threshold warnings (D-10, approved):** reuse the existing alert and notification mechanisms; no new sender or deduplication store. When a reservation first crosses a threshold, the API calls `monitoring.alerts.raise_alert` with `component_key="location.geoapify"`, a new alert kind (proposed `credit_threshold`, added to the existing headline map), severity `warning` at 80 % and `critical` at 95 %, and `dedupe_key = "location.geoapify:credits:<allocation-window-id>:<threshold>"`. The unique `dedupe_key` guarantees at most one alert per threshold per allocation window, even with concurrent API replicas. The existing per-component, per-kind cooldown, alerting switch, warning-email setting and `awaiting_validation` commissioning suppression all apply unchanged. Emails go through the existing alert-email path (`notify()`, `platform.monitoring_alert`) to the configured PCC recipients, and the alert appears in the existing Alert Centre. The alert text contains only the environment, threshold and window: no queries, users or Homes.

Deployment-owned, never PCC-editable: provider base URLs other than Photon's (fixed paths, allowlisted at code level, no redirects), the private service network allowlist bounding the Photon destination (§5.3; the destination itself is Owner-managed in PCC under D-13), the Geoapify API key (new file-backed credential, proposed K-20, granted to `api` only; no Photon credential exists under D-7), contractual ceilings, and non-secret presence flags for the scheduler (`MYKHAYA_LOCATION_PHOTON_CONFIGURED`, `MYKHAYA_LOCATION_GEOAPIFY_CREDENTIALS_PRESENT`, following SEC-101). PCC displays configured/presence status only.

Mutations reuse the existing PCC rules. Owner/Administrator may change operational values within ceilings. Owner alone enables an external provider or changes fallback policy. Every mutation requires recent authentication, a reason and confirmation, and is audited with before/after safe values. Lowering a limit takes effect immediately and deletes nothing.

PCC-visible operational data: environment, provider configured/enabled/unavailable state, last successful observation, circuit state per process (reported by each API replica to Redis with a TTL; absent means unknown), Photon freshness (data build date only if Photon reports it reliably; otherwise "unknown", never inferred), Geoapify credits reserved/used/headroom and reset window, and aggregate counts by provider and outcome, latency buckets and fallback use. No queries, addresses, coordinates, Home or user identifiers.

#### 11.2 [v1.4] Monitoring catalogue entries

Reuse the existing scheduler, watchdog, PostgreSQL monitoring tables, observation/transition history, thresholds, freshness and confidence, Run check, Configure, DEV fault injection, Alert Centre, Notification Engine and incident reconciliation. No new scheduler, engine, database, incident lifecycle, alert pipeline or public status page. Health must not depend on anyone opening PCC. Reading PCC Health or the public status page causes zero provider calls.

| Key | Name (PCC) | Service keys | Check | Category / provider | Interval / thresholds | Severity | Live-validation |
|---|---|---|---|---|---|---|---|
| `location.photon` | Location search – primary provider | `()` (PCC diagnostics only) | Synthetic search of a fixed public fixture (e.g. a well-known public landmark). One request, bounded response (128 KiB), no retry. Validates shape and an expected result, not just HTTP 200. Sanitised latency. `not_applicable` when Photon is not configured, disabled or the feature is off | external / "Photon" (PCC only) | 120 s proposed (60–300 range), failure 3, recovery 2 | warning | yes |
| `location.geoapify` | Location search – fallback provider | `()` | **Zero-credit.** DNS/TLS to the fixed host (`_probe_hosts`), plus passive outcomes of real submitted searches recorded by the API (`record_provider_health` pattern: timestamps + category only). Never authenticated search. `not_applicable` until enabled **and** approved | external / "Geoapify" | 300 s, failure 3, recovery 2 | warning | yes |
| `location.lookup` | Location Services (effective) | `("location_services",)` | Policy-aware derivation (§11.3) from the two provider components' persisted state and the current policy settings. No network I/O | external / provider `None` | 60 s, failure 3, recovery 2 | **warning** (so Unavailable maps to Partial Outage, never Major) | yes (inherits gating; it is the only public-mapped component) |

Notes:

- Provider components have no public service keys, so their states never reach the public row or open incidents directly. Alerts still record in the Alert Centre according to existing severity and validation rules.
- `location.lookup` reads the *previous* persisted provider states. Checks in a cycle run concurrently, so it can lag by up to one cycle. That is accepted because the 3-failure confirmation dwarfs it. If a provider component is stale, Unknown or awaiting validation, the lookup check returns `inconclusive` and never success, so stale evidence is never reported as healthy.
- **Egress relabelling conflict (§18.3 C-5):** `_reclassify_egress` relabels network failures when three or more `category="external"` providers fail together. Photon travels over the private link, not the internet, so its failure is not evidence of MyKhaya egress failure (and vice versa). Proposed: add a catalogue-scoped flag (e.g. `egress_path="private"`, default `"internet"`) that excludes such components from egress grouping. `location.lookup` has no provider and is already excluded. Existing components stay unchanged.

#### 11.3 [v1.4] Effective health policy and state

| Effective condition | `location.lookup` result | Public row (after confirmation) |
|---|---|---|
| Feature off, or no provider enabled/configured | not_applicable | Hidden (existing external-row rule) |
| Preferred enabled provider healthy | success | Operational |
| Primary healthy, optional fallback failed/disabled | success (fallback failure stays a PCC diagnostic) | Operational |
| Primary failed; Geoapify enabled, approved, credits available, no recent passive failure, connectivity healthy | failure, severity `degraded` (confidence limited) | Degraded Performance |
| No usable provider (including disabled/exhausted fallback after confirmed Photon failure) | failure, severity `unavailable` | Partial Outage (severity warning; overall contribution capped at Partial) |
| Provider evidence stale/unknown/awaiting validation | inconclusive | Unknown once stale (existing freshness rule) |
| Planned maintenance / override | — | Existing incident, maintenance and override rules |

Distinguish failed, disabled, not configured, quota-limited, inconclusive and stale observations. A successful empty result is not an outage. One transient failure never opens an incident. A fallback that is merely reachable, or not approved, is not confirmed replacement service. Dataset age is a PCC diagnostic only. Unknown age stays unknown.

**Unavailable → Degraded (verified in `monitoring/state.py`):** `next_state` never de-escalates Unavailable to Degraded; it only recovers to Healthy after `recovery_threshold` successes. Default: preserve this. Approved (D-2):

1. **Release B (Owner decision D-2): no change.** Geoapify stays locked off until compliance approval, so the Degraded fallback state cannot occur. `location.lookup` can only be Healthy, Unavailable, Unknown or Not applicable. Zero state-machine change. Fallback recovery behaviour is reassessed before Geoapify activation.
2. **Option for that reassessment (not approved):** add an opt-in `ComponentDefinition.deescalate_after: int | None = None`. It is consulted only when set, so every existing component keeps today's behaviour. Unavailable moves to Degraded after N consecutive degraded-severity failures. That needs one counter column on `monitor_components` (additive migration, default 0) or an equivalent derived from persisted observations. The existing "partially recovering" incident-easing path in `incidents.reconcile_incidents` then applies unchanged. Tests: consecutive recovery, incident easing, alert dedupe, and unchanged defaults for every existing component.

**Disable lifecycle (verified in `monitoring/incidents.py`):** when a component turns not_applicable (feature switched off) or is disabled in PCC, `automated_service_impact` returns no impact and `reconcile_incidents` leaves any open automated incident untouched. The incident, and therefore the public row, stays until an administrator resolves it through the existing workflow. This matches existing behaviour for every provider and the rule that stale or absent evidence never resolves a confirmed incident. Approved (D-3): keep it, and add a runbook step ("disabling Location Services during an automated incident: resolve the incident manually with a reason"). No code change. Manual incidents are never hidden or resolved automatically.

#### 11.4 [v1.4] Read-only checks and credential boundary

The monitoring runbook forbids spending provider quota. Geoapify follows the DVSA/DVLA pattern: zero-credit connectivity plus sanitised passive outcomes and durable quota/config metadata. Without fresh real evidence it reports limited confidence and never claims authenticated search was verified. No scheduled chargeable geocodes, no extra credentials for scheduler or worker, no automatic retries, no provider call on PCC or public-status reads. An explicit chargeable Geoapify test is out of scope for Releases B and C (D-11, approved). If separately authorised later, it must be audited (Owner/Administrator, recent auth, reason, fixed public fixture) and reserved through the same durable accounting as consumer searches, honours every budget and the compliance lock, and never uses customer addresses.

**Verified credential boundary:** the scheduler is granted K-01, K-02, K-06, K-12 (Stripe), K-17, K-18 and K-19. DVSA and DVLA checks use presence flags (SEC-101), not credentials. The only new location credential (K-20 Geoapify) is granted to `api` only. Under D-7, Photon has no credential. Location checks must therefore be credential-free in both processes, because Run check executes in the API process and scheduled checks in the scheduler.

Photon synthetic transport (**D-7 decided, §5.2**): the scheduler and API both reach Photon over the existing NetBird route and read the non-secret Photon destination from the same PCC setting, bounded by the same `common.env` allowlist (D-13, §5.3). Neither holds a secret, so scheduled checks and PCC Run check exercise the same path and agree. There is no internal API probe route, because `/api/*` is publicly proxied, so such a route would be an abuse vector and a new boundary.

Apply the existing monitoring concurrency (≤ 8), lock, timeout and retention constraints. API readiness and consumer request handling stay unchanged.

#### 11.5 [v1.4] Public status and incident lifecycle

- One public service: key `location_services`, name **Location Services**, in `EXTERNAL_SERVICES`, as a non-core, provider-backed capability with no vendor named. Update `status_aggregation.EXTERNAL_SERVICES`, `platform_schemas.PublicServiceKey`, and the frontend `PublicServiceKey`/`PUBLIC_SERVICE_OPTIONS` together. The public page renders existing dynamic external rows, so no layout change is needed. Service keys are plain strings (`String(40)`/`String(60)`), so no migration is required for the key.
- Map **only** `location.lookup` to it. `compute_status_snapshot` and incident reconciliation take the worst mapped component. Mapping both provider diagnostics would publish false outages when one provider works.
- The row stays hidden while `location.lookup` is not_applicable, disabled or awaiting validation (`public_visible=false` excludes it from `mapped`), unless an active incident references the service. No healthy default is published before a conclusive observation. Stale gives Unknown, never Operational.
- Overall contribution is capped at Partial Outage (existing external rule). Severity `warning` also keeps the row itself at Partial Outage rather than Major.
- Automated incidents, overrides, maintenance, the Help & Support summary, `/status/snapshot` and alert emails all reuse the existing paths unchanged. One incident per confirmed service transition; deduped alerts; DEV fault injection is refused in production by both API and runner.
- **Commissioning:** all three components start PCC-only (`requires_live_validation=True`). Before public reporting: validate the real path from the deployed DEV API **and** scheduler containers, confirm representative searches, observe three consecutive healthy scheduled observations, prove failure detection and recovery with DEV fault injection, then enable public reporting on `location.lookup` with the existing audited switch. Provider components never get public service keys. No PROD activation without Owner approval. DEV and PROD monitoring, incidents and alerts stay fully independent (each environment's own database and recipients).
- Public payloads reveal no provider names, endpoints, NetBird or homelab details, latency, categories or credentials (existing public contract).

### 12. Security, privacy and threat model

| Risk | Required mitigation |
|---|---|
| Cross-Home result replay or access | Actor/Home/context-bound references, current membership and write permission on each endpoint, existing scoped repositories |
| Child account or shared access escalation | Preserve current capabilities; fail closed; adult-only external fallback initially, no anonymous proxy |
| SSRF / credential exfiltration | Code/deployment allowlisted targets; fixed paths; no arbitrary destinations or redirects; TLS validation; narrow egress; never trust provider URLs. **[D-13]** PCC-managed private destinations (Photon, syslog) are bounded by the deployment allowlist `MYKHAYA_PRIVATE_SERVICE_ALLOWED_NETWORKS`; Photon accepts private IP literals only; Owner-only, recently authenticated, audited changes |
| Abuse / financial denial of service | Actor/Home/global limits; durable precharge; strict input caps; no fan-out, retry loops or account splitting |
| Sensitive query disclosure | Explicit search mode and fallback disclosure; minimal query only; no client identity or calendar context upstream; redaction across all logging layers |
| Location tracking | No GPS permission, passive collection, routing history or background location processing |
| Injection / malicious upstream | Typed strict parsing, escape labels, reject nonfinite/out-of-range coordinates, untrusted HTML/URL ignored, bounded payload |
| Provider failure or compromise | Integration off switch, independent circuit breaker, safe manual mode, no trust in result as proof of address |
| Homelab lateral movement | Segmented private endpoint, service auth, narrow tunnel routes, no access to app DB or other Home services  **[v1.4] Superseded for Photon by D-7; see the accepted-risk rows below.** |
| Secrets in public repository | File-backed API-only secret, separate credentials, redacted CI fixtures, scrub URLs, rotate on disclosure; no sample live keys |
| Provider licence drift | Provenance, visible credits, documented retention rights, reviewed terms version, disable on breach risk |
| Unintended navigation sharing | Explicit user tap; explain destination supplied to external map provider, no hidden prefetch, fixed HTTPS links |
| Backup/export leakage | Same authorised event scope, encrypted backup and expiry, no lookup logs in exports, provider rights as release gate |
| **[v1.4]** Monitoring credential creep | Location checks credential-free in scheduler and API; K-20 granted to `api` only via `ROLE_GRANTS`; scheduler gets presence flags only (SEC-101); process-role tests prove the scheduler rejects K-20 |
| **[v1.4]** Monitoring spends quota or leaks queries | Fixed public fixture for Photon only; Geoapify zero-credit; PCC/public reads never dispatch; observations hold sanitised category/latency only |
| **[v1.4]** Public status discloses infrastructure | Only `location_services` row; existing public contract strips components, categories, latency, providers, hosts |
| **[v1.4]** Probe route becomes public abuse vector | No internal probe route on the publicly proxied API (option c rejected unless separately assessed) |
| **[v1.4]** Photon reachable beyond API and scheduler | Owner-accepted residual (D-7 risk 1). Photon holds public data only; no credentials; never publicly exposed |
| **[v1.4]** Plaintext queries on the homelab segment | Owner-accepted residual (D-7 risk 2). Queries carry no identity or calendar context; no query logging in Photon, MyKhaya logs or syslog forwarding |
| **[v1.4]** Private endpoint disclosure | **[D-13]** Endpoint shown to PCC operators (like the syslog destination) and never in Git, public status, client config, logs or alerts |
| **[v1.4]** Coupling with Graylog/syslog | Shares the existing network path and, under D-13, the deployment allowlist only; separate destinations, settings and code paths. Graylog unchanged while the allowlist is unset |
| **[v1.4]** False public outage / false health | Only the effective component is public-mapped; stale ⇒ Unknown; awaiting validation ⇒ hidden; empty results ≠ outage |

Update DPIA, data inventory, processor register, privacy notice, retention and subject-rights/migration documentation through established legal workflow. Assess sensitive venue inference, children and domestic abuse risks. Avoid implying a generic legal disclaimer or checkbox substitutes for lawful basis. No automatic propagation into external providers merely because event is read, copied or saved. No provider-derived private data in public Git.

### 13. Delivery checkpoints

CP0 – Rebaseline: inspect all engineering docs, latest dev and status, ongoing Seasonal Themes/calendar work, existing permissions, feature registry, API clients, logging, migration inventory, secret configuration and tests. Record baseline exact SHA, test results and disagreements. Owner confirms plan eligibility and explicit recurring location inheritance contract before serializers or schema work. Proposed contract: untouched/no location override inherits the series snapshot and label; explicit clear suppresses both; explicit replacement is atomic, and reset to series restores inheritance. Inspect existing exception representation and preserve legacy effective behavior. Record decision and test fixtures. Owner agrees scope and resolves conflicts. No worktree proliferation; normal work in existing dev branch.

CP0A – Map links only: requires only CP0 source/document/test rebaseline relevant to navigation and existing permissions; independent of search plan eligibility, recurring-location model decisions and CP1 provider approval. Independently implement LOC-010/011 for existing text with zero schema/provider dependency, test native navigation, URL encoding, permissions and unchanged exports; full applicable quality/security checks and Owner-approved DEV/release. No provider approval needed; no PROD promotion without explicit authorization.

CP1 – Compliance and feasibility: confirm Photon release/dump licences, benchmark supported UK regional index first on smaller VM; size Europe separately if needed, plus representative address and venue fixtures; assess international coverage gaps and only expand after measured demand; poor forward-geocoding business/venue relevance blocks fallback activation pending reassessment, confirm geographic update method and sizing. Obtain Geoapify commercial/storage/attribution/fallback/quotas confirmation and privacy/DPA review. Document secure homelab architecture for Owner approval. If fallback approval missing, keep Geoapify disabled; Photon-only plus manual is independently safe if Photon compliance passed.

CP2 – Core backend: feature disabled default; typed provider interface, Photon adapter, bounded request logic, permissions, selection references, budget and redaction. Add licensed Geoapify adapter behind separate locked-off gate. Mock tests and synthetic provider tests; no live customer data.

CP3 – Calendar data: additive migrations, serializers and CP0-approved explicit occurrence semantics, copy/reuse/share compatibility, backward compatibility, Home Migration/export/backup and history. Migration rehearsal and failed-transaction tests.

CP4 – Consumer UI: existing form control enhancement, selected detail, map actions, accessible states and theme compatibility; no native shell changes unless separate design approval. Playwright and physical acceptance preparation.

CP5 – PCC/operations: safe settings and provider order, metrics, quotas, circuit status and bounded connection test; permissions, audit, deployment config contracts and monitoring. Document credential rotation, emergency kill switch and provider outage runbook.

CP6 – Isolated full validation and security review: fresh test DB/Redis, API and frontend suites, type/lint/build, security checks, migration rollback, responsive audit, threat model and privacy evidence. Reconcile master security tracker where applicable. No unresolved mandatory security gate.

CP7 – Controlled DEV acceptance: Owner-approved private Photon connectivity and credentials; synthetic DEV live provider tests, outage and recovery, physical iPhone/Android, actual deployed web/API SHA. No PRODUCTION deployment. Report tested vs untested explicitly.

CP8 – Owner release: review DEV evidence and provider compliance, verify branch protection, application/security-gate checks on exact SHA; only Owner promotes to main, tags, deploys and activates PROD. Default all external search off until environment ready; first activate Photon, then optional Geoapify only when approved and configured. No native app update expected for shared web change; verify existing openExternalUrl behaves on installed builds.

**[v1.4] Checkpoint amendments**

- **CP0** (this document): rebaseline the exact SHA, the applicable engineering docs, the security tracker and the monitoring runbook; settle the open questions (D-1 to D-12) before any code. **Status: complete (10 Dec 2026).** Findings are in §18, and all twelve Owner decisions are approved (§15).
- **CP0A / Release A:** remains independent, with no lookup, provider, monitoring, schema or PCC dependency. CP0 finding, resolved by Owner decision D-6: `openExternalUrl` uses `@capacitor/browser` in native shells (an in-app SFSafariViewController or Custom Tab), so Apple and Google Maps HTTPS links open web maps in-app rather than handing off to the Maps apps. That satisfies "never navigate the authenticated WebView" and needs no native change. D-6: this is acceptable for Release A; handing off to native Maps apps would need a separately approved native change. Physical-device evidence must record which behaviour was observed.
- **CP1** adds: Owner confirms Photon is not publicly exposed and does not log query strings; the D-7 residual risks are recorded. No network change.
- **CP2** adds: `location_search` FeatureKey (default off); K-20 credential spec and api-only grant; ~~`MYKHAYA_LOCATION_PHOTON_URL` deployment-configuration entries (api and scheduler) and startup validation~~ **[D-13]** the PCC-managed Photon destination bounded by `MYKHAYA_PRIVATE_SERVICE_ALLOWED_NETWORKS` (§5.3); scheduler presence flags (Geoapify only); provider-outcome recorder; durable Geoapify accounting table (separate additive migration from the Calendar snapshot migration).
- **CP5:** register the three catalogue components and checks (§11.2), the `location_services` public key across backend and frontend, the egress-path flag (C-5), PCC Location Services settings and usage panel, audited controls, zero-quota Geoapify monitoring, runbook updates (commissioning, disable-during-incident, kill switch, credential rotation, provider outage). No duplicate operational infrastructure.
- **CP5** also adds runbook entries for configuring the Photon endpoint (generic, no private identifiers). **[D-13]** the allowlist in deployment configuration, then the destination in PCC (§5.3).
- **CP7:** after the Owner sets the DEV allowlist and the DEV Photon destination in PCC (§5.3), run AC-47–AC-52; test the real API **and** scheduler network paths, scheduled monitoring, the public-validation gate, DEV fault injection, alert and incident open/recover/dedupe, and DEV/PROD independence, including the shared-instance load isolation decision.
- **CP8:** unchanged. Owner-only release and activation.

### 14. Acceptance matrix (minimum)

| ID | Acceptance scenario |
|---|---|
| AC-01 | Create manual/blank event with all providers disabled; zero outbound calls |
| AC-02 | Search synthetic UK postcode, full address, school/business, international city; show appropriate results and country, no auto-selection |
| AC-03 | Select result, save, reload, navigate; zero provider calls after selection; correct attribution and destination |
| AC-04 | Editing unrelated fields preserves structured metadata; explicit label rename retains provenance and coordinates; address replacement/manual conversion or clear removes stale snapshot as appropriate |
| AC-05 | Rapid typing/IME composition, slow old response, Home switch, sheet dismissal and cancellation never select or display stale suggestions |
| AC-06 | No matches and approximate result distinct; manual save available |
| AC-07 | Photon down/tunnel unavailable; Calendar list/create/edit still available; external fallback offered only if policy permits |
| AC-08 | Geoapify disabled, out of credits, 401, 429, malformed response, timeout; bounded calls and manual fallback; no hidden retry |
| AC-09 | Recovered Photon primary used for new search; fallback selections remain readable and attributed |
| AC-10 | Concurrent requests across replicas and midnight/window boundaries cannot exceed allocation; restarts and Redis failures fail closed |
| AC-11 | Cross-Home IDs, stolen/expired selection ref, removed member, wrong calendar, revoked share, managed child, unauthenticated and read-only actors fail appropriately |
| AC-12 | Old client create/edit and existing 200-char field preserved; unchanged metadata survives older saves |
| AC-13 | Single occurrence inherits/replaces/clears correctly; series edits, copy effective occurrence, event reuse, shared edit and no-op history regression |
| AC-14 | Legacy migration rows unchanged; new fields constraints and upgrade/downgrade proven; Home Migration retains permitted snapshots; external ICS/feed LOCATION unchanged and GEO absent unless separately authorised |
| AC-15 | Secret and query redaction verified across HTTP client, proxy, telemetry, exceptions, logs, audit and metrics using synthetic canaries |
| AC-16 | PCC roles, host separation, MFA/recent auth, confirmation reason, audit and ceiling enforcement; no consumer access to privileged configuration |
| AC-17 | Provider attribution displayed on web, iOS, Android and persisted selected location; correct source after switching providers |
| AC-18 | Map links encode special chars, only approved HTTPS domains, no token or event metadata; native WebView never navigates off origin; external app/browser fallback tested |
| AC-19 | 320/375/390/430 phones, 768/1024 tablet, 1280/1440/1920 desktop; no clipping, zoom, horizontal overflow, inaccessible save footer or keyboard collision |
| AC-20 | Physical iPhone portrait/landscape, relevant Duo outer/inner and rotation/fold, iPad where applicable, Android back and keyboard; Classic and Christmas theme regression |
| AC-21 | Existing Calendar/search/notification/reminder/attendance/recurrence tests, seasonal and native identity tests pass |
| AC-22 | Provider load, index refresh, stale data and rollback rehearsed; core API readiness unaffected |
| AC-23 | DPA/licence/terms/attribution and archival/export rights evidenced; provider account allocation and reset confirmed before activation |
| AC-24 | Exact candidate SHA quality and security workflows pass, no unapproved security findings; live DEV acceptance recorded with build identities |
| AC-25 | Map-links-only release works without providers/schema changes or unresolved search decisions |
| AC-26 | One external call per explicit submit, zero on partial typing; clear submit-mode messaging and Search button |
| AC-27 | Realistic typing remains usable within tuned limits |
| AC-28 | Regional coverage clearly labelled; adults get external offer if permitted, children and other ineligible users get truthful coverage-limited no-match and manual entry, not a claim the place does not exist |
| AC-29 | Separate exception mode distinguishes inherit/clear/replace/reset; migration preserves legacy NULL/non-NULL (including empty and equal-to-series), deleted rows, and later series edits; no lossy rollback; occurrence-only rename copies effective series coordinates and provenance into replace with zero provider calls; explicit clear is refused by API and unavailable in UI while any old API server remains active, then works after verified upgrade |
| AC-30 | Replica-local breaker behavior and shared credit limits verified |
| AC-31 **[v1.4]** | Default-off, unconfigured or awaiting-validation is never falsely public or Operational; the same catalogue auto-creates the records and the existing Health UI shows sanitised diagnostics |
| AC-32 **[v1.4]** | Healthy primary with failed optional secondary stays publicly Operational; a confirmed fallback-only state is Degraded with eligibility and explicit submit unchanged; confirmed total failure affects only Location Services, with overall severity capped; manual saves and existing records unaffected |
| AC-33 **[v1.4]** | No separate monitor, sender, incident tracker or status endpoint; the existing public API, snapshot, Help & Support and PCC incidents stay consistent; the public payload reveals no provider-specific infrastructure, diagnostics or credentials |
| AC-34 **[v1.4]** | Failure thresholds, stale/unknown, runner and watchdog outage, overrides, maintenance and recovery tested; other components' state semantics unchanged; includes the outage-to-fallback recovery expectation agreed at D-2 |
| AC-35 **[v1.4]** | Repeated reads of PCC and public status cause zero provider dispatch; routine Geoapify checks spend zero credits; an approved manual charged test counts atomically and respects policy; no scheduler/worker privilege expansion; endpoint, redirect, TLS and redaction safety verified |
| AC-36 **[v1.4]** | Existing recent-auth and role checks and audited public validation; DEV-only fault injection; one incident per confirmed service transition; deduplicated emails and alerts; recovery and acknowledgement via the existing workflow; no PROD effects |
| AC-37 **[v1.4]** | Real provider network path validated from the DEV API container, then the approved PROD path before activation; live evidence and monitoring confidence documented; no shared customer query or telemetry state; quota and capacity isolation and the shared-instance failure-risk decision verified |
| AC-38 **[v1.4]** | Existing public status component keys, order, visual design and incident contracts preserved; tests in test_service_monitoring.py, service-status/page.test.tsx, control-centre/health/monitoring-panel.test.tsx and components/monitoring-logic.test.ts, plus targeted provider-policy tests |
| AC-39 **[v1.4 CP0]** | Only `location.lookup` carries a public service key; provider components have `service_keys=()`; a test asserts that mapping either provider directly cannot change the public row |
| AC-40 **[v1.4 CP0]** | `location.lookup` severity `warning`: confirmed Unavailable publishes Partial Outage, never Major Outage, on the row and in the overall banner |
| AC-41 **[v1.4 CP0]** | `location.lookup` returns inconclusive, never success, when either input component is stale, Unknown or awaiting validation; tested with a stale Photon and a healthy-but-unvalidated Photon |
| AC-42 **[v1.4 CP0]** | Process-role tests: the scheduler rejects K-20 if present; location checks pass identically when executed by the scheduler and by PCC Run check in the API process |
| AC-43 **[v1.4 CP0]** | Egress relabelling: a Photon (private-path) failure together with two internet-provider failures does not relabel them as egress, and existing egress tests are unchanged |
| AC-44 **[v1.4 CP0]** | Disabling the feature or component during an open automated incident leaves the incident open until resolved through the existing workflow (or follows the alternative approved at D-3); no automatic hide or resolve of manual incidents |
| AC-45 **[v1.4 CP0]** | Every PCC Location Services setting marked `effective` has a test proving running code consumes it, and is rejected outside its bound and above its deployment ceiling; debounce is labelled client-only |
| AC-46 **[v1.4 CP0]** | Release A on a physical iPhone and Android device: map links open via `@capacitor/browser` (or the approved D-6 alternative); the authenticated WebView never navigates off origin; the observed behaviour is recorded |
| AC-47 **[v1.4 D-7]** | From the deployed DEV `api` and `scheduler` containers, a fixed public-fixture Photon search over the existing NetBird route succeeds and validates content; scheduled check and PCC Run check agree. Repeat on PROD before activation |
| AC-48 **[v1.4 D-7, amended D-13]** | The Photon destination is set only by the Owner in PCC, inside `MYKHAYA_PRIVATE_SERVICE_ALLOWED_NETWORKS`; it is absent from Git, client config, public status, logs and alerts; validation rejects host names, non-private or out-of-allowlist addresses and redirects; a missing or invalid allowlist disables Photon fail-closed; Administrators cannot change the destination |
| AC-49 **[v1.4 D-7]** | Photon is not reachable from the public internet (checked from an external vantage point) |
| AC-50 **[v1.4 D-7, amended D-13]** | Graylog/syslog delivery, configuration and the existing NetBird setup are unchanged before and after while the allowlist is unset; with it set, the Graylog destination in use is inside it and delivery continues (syslog test); Photon and Graylog share only the allowlist |
| AC-51 **[v1.4 D-12]** | Normal performance testing: representative DEV and PROD load within their configured rates meets the p95 target. DEV at its ceiling does not materially degrade PROD. DEV and PROD settings, rate limits, monitoring records and usage statistics are independent |
| AC-52 **[v1.4 D-7]** | Losing the route or Photon: Calendar and manual entry unaffected; monitoring confirms Unavailable after thresholds; recovery confirmed after the route returns |

Run make release-check and make security-check using appropriate full-history clone for Gitleaks; isolated infrastructure/scripts/run-tests.sh; full API/frontend tests; ruff, mypy, tsc, ESLint and production builds; Playwright Chromium/WebKit/mobile; native shell typecheck/tests; migration smoke and container scans; responsive layout harness. Record separate physical evidence per device, OS, build, screen and deployed SHA. No mocks presented as live proof. Existing test debt is not permission to ignore a new failure or bypass mandatory gates.

### 15. Approval decisions and outstanding evidence

| Item | Status |
|---|---|
| Photon primary and multiple provider fallback architecture | Owner direction received |
| Geoapify as initial secondary | Owner direction received; activation conditional |
| Manual entry always available | Required |
| All Calendar-eligible plans | **Decided (D-4):** all Calendar-eligible plans, including Free |
| Recurrence inheritance | **Decided (D-8):** untouched/no override inherits, explicit clear suppresses, replacement is atomic, reset restores inheritance |
| Explicit external fallback per submitted query and adult-only initially | Conservative proposed policy; Owner/privacy review |
| Homelab private connectivity, instance isolation and capacity | Design only; security assessment and Owner approval required |
| Photon licence and dump-specific obligations | Documented for review; final review outstanding |
| Geoapify commercial/retention/attribution details and DPA | Written confirmation outstanding |
| Provider quota reset and environment allocation | Proposed, provider confirmation outstanding |
| Live benchmark, credentials, provider connectivity | Not run |
| Implementation and tests | Not started |
| DEV/PROD deployment | Not authorised or performed |
| **[v1.4]** Owner Photon deployment (worldwide index) | Owner-reported local feasibility only; not agent-verified |
| **[v1.4]** Private connectivity and shared DEV/PROD instance | D-7 and D-12 decided by the Owner (10 Dec 2026): existing NetBird connectivity reused unchanged; shared instance approved subject to AC-47–AC-52 |

**[v1.4] Owner decisions (all approved 10 Dec 2026):**

| ID | Decision | Approved outcome |
|---|---|---|
| D-1 | Canonical location of the specification | **Approved (Owner, 10 Dec 2026):** single canonical copy at `docs/architecture/location-services.md`, holding the consolidated v1.4 spec, CP0 findings and decision record, with no private infrastructure details. Monitoring, status and runbook docs are updated alongside implementation (CP5); no second specification |
| D-2 | Unavailable → Degraded easing | **Decided (Owner, 10 Dec 2026):** preserve the existing monitoring state machine for Release B. Reassess fallback recovery behaviour before Geoapify activation |
| D-3 | Disable-during-incident lifecycle | **Approved (Owner, 10 Dec 2026):** keep the existing behaviour (an open automated incident stays until an administrator resolves it) and add a runbook step; no code change |
| D-4 | Plan eligibility | **Decided (Owner, 10 Dec 2026):** available to all Calendar-eligible plans, including Free. No entitlement check; rollout is controlled only by the platform feature flag |
| D-5 | PCC placement and storage of settings | **Approved (Owner, 10 Dec 2026):** a Location Services section under PCC Settings, stored as one structured, typed `location_services` setting with bounds and deployment ceilings; health on the existing Health page; read-only usage and credits panel; no generic settings change |
| D-6 | Release A native map hand-off | **Decided (Owner, 10 Dec 2026):** reuse the existing mobile navigation handling (`openExternalUrl`). An in-app browser is acceptable for Release A if opening native Maps apps would need native shell changes |
| D-7 | Photon connectivity | **Decided (Owner, 10 Dec 2026):** use exactly the existing private NetBird connectivity already used for Graylog/syslog; endpoint via existing deployment configuration to api and scheduler (destination management superseded by D-13); no new peers, Docker networks, fixed IPs, container firewall rules, proxies or authentication; residual risks accepted (§5.2) |
| D-8 | Recurrence inheritance contract | **Decided (Owner, 10 Dec 2026):** approve the v1.3 inherit, replace, explicit-clear and reset-to-series semantics |
| D-9 | Geoapify compliance-approval flag | **Approved (Owner, 10 Dec 2026):** a deployment-owned, non-secret flag set only after Geoapify's written commercial, retention and privacy approval; PCC refuses Geoapify enablement without it, including for Owners |
| D-10 | Credit-warning notification | **Approved (Owner, 10 Dec 2026):** PCC warning plus the existing `raise_alert` path, using the existing deduplication (unique dedupe key per threshold per allocation window), cooldown and `notify()` email; no new sender (§11.1) |
| D-11 | Explicit chargeable Geoapify test | **Approved (Owner, 10 Dec 2026):** out of scope for Releases B and C; routine monitoring spends zero credits; any future test needs separate authorisation and uses the same durable accounting |
| D-12 | Shared DEV/PROD Photon instance | **Decided (Owner, 10 Dec 2026):** approved, subject to normal performance and connectivity testing (AC-51); independent settings, limits, monitoring and statistics |
| D-13 | Photon destination management and the private service network allowlist | **Decided (Owner, 11 Dec 2026):** the Photon scheme, private IP address and port are managed in PCC Settings → Location Services (Owner-only; recent authentication, reason, confirmation, audit), replacing `MYKHAYA_LOCATION_PHOTON_URL`. A shared deployment-controlled `MYKHAYA_PRIVATE_SERVICE_ALLOWED_NETWORKS` bounds Photon and central syslog/Graylog destinations; each integration keeps its own protocol, authentication, port and controls. Missing list: Photon disabled, Graylog unchanged (warning). Invalid list: both fail closed. No Docker, NetBird or firewall change (§5.3) |

### 16. Engineering documentation authority

Repository review basis: AGENTS.md, Engineering Charter v1.2, and the 18 files in docs/engineering at the recorded dev SHA:
backend-standards, ci-security-scanning, consumer-mfa-enforcement, database-standards, definition-of-done, engineering-charter, engineering-standards, frontend-standards, git-branching-strategy, ios-engineering-standards, legal-acceptance-evidence, mobile-standards, native-ui-acceptance, pcc-usage-analytics-acceptance, test-debt, testing-standards, ui-platform-standards, versioning-and-releases. Reviewed relevant source sections; the latest unpushed tree and live runtime remain unverified.

Associated authorities: docs/design/forms.md, layout-and-navigation.md, design-system.md, visual-identity.md; ADR 0012/0013/0014; architecture feature-flags, multi-tenancy, platform-control-centre, commercial-entitlements; security API-security, data-protection, data-retention, DPIA, threat-model, secure-development-lifecycle; operations service-configuration-contracts, sensitive-field-keys, home-migration, backup-and-restore, release-process and monitoring. Re-read applicable full documents during CP0 and resolve current code/doc drift before coding. The specification supplements, not overrides, these authorities. Update actual canonical docs alongside implementation; do not duplicate standards or commit private infrastructure identifiers.

**[v1.4]** CP0 reading actually performed on 10 Dec 2026 is listed in §18.2, which distinguishes full reads from targeted reads. Documents not yet re-read in full are listed there as outstanding before the checkpoint they govern.

### 17. External authoritative references

Reviewed 8 December 2026; recheck at CP1 and before production.

- Photon source, licensing, installation and resource requirements: https://github.com/komoot/photon
- Photon prebuilt databases: https://download1.graphhopper.com/public/
- OSM geocoding guidance: https://osmfoundation.org/wiki/Licence/Community_Guidelines/Geocoding_-_Guideline
- OSM attribution guidance: https://osmfoundation.org/wiki/Licence/Attribution_Guidelines
- OSM copyright/licence: https://www.openstreetmap.org/copyright
- Geoapify terms: https://www.geoapify.com/terms-and-conditions/
- Geoapify pricing and commercial-use FAQ: https://www.geoapify.com/pricing/
- Geoapify privacy and DPA enquiry: https://www.geoapify.com/privacy-policy/
- Geoapify forward geocoding and credit cost: https://apidocs.geoapify.com/docs/geocoding/forward-geocoding/
- Geoapify autocomplete documentation and credits (comparison only): https://apidocs.geoapify.com/docs/geocoding/address-autocomplete/
- Geoapify autocomplete product reference: https://www.geoapify.com/address-autocomplete/
- Google Maps URL integration: https://developers.google.com/maps/documentation/urls/get-started
- Public Nominatim usage restrictions: https://operations.osmfoundation.org/policies/nominatim/

**Definition of done:** Location Services enhances the existing Calendar without compromising private family information, reliability, existing functionality or licensing. Provider changes never require changing saved event records or rewriting Calendar; disabling all providers never disables Calendar. No release without Owner approval and documented acceptance evidence.

### 18. [v1.4] CP0 baseline record and findings (10 December 2026)

#### 18.1 Repository state

| Item | Value |
|---|---|
| Branch | `dev` |
| Local HEAD | `29a2b7f9d9875d32f72afd38a319de7b99914dd6` |
| origin/dev | `b320024a9eb036e266c518af0910a5d4fa3e8a70` (merge of main into dev; `git diff HEAD origin/dev` is empty, so the trees are identical) |
| CI on b320024a | `quality` success, `security` success (GitHub Actions, 10 Dec 2026). The runs on 29a2b7f9 were cancelled (superseded) |
| Working tree | One unrelated modification: `README.md` (trailing newline removed on the final line). Not touched by CP0 |
| Local test run | Not run at CP0 (documentation-only checkpoint). CI on the tree-identical SHA is the recorded baseline |
| Latest migration | `0140_seasonal_welcome_revisions` |
| Repository changes made by CP0 | One new file only: `docs/architecture/location-services.md` (uncommitted). No code, configuration or other documentation changed |

#### 18.2 Documentation and code reviewed

Read in full: AGENTS.md; CLAUDE.md; Engineering Charter v1.2; engineering-standards.md; architecture/service-monitoring.md; architecture/public-status-service.md; architecture/feature-flags.md; monitoring/catalogue.py; monitoring/state.py; status_aggregation.py; process_roles.py; secret_registry.py; features.py.

Targeted reads: operations/service-monitoring.md (alerts, adding a dependency, testing, validation runbook); monitoring/checks.py (context, TLS probe, DVSA/DVLA/JWKS checks); monitoring/engine.py (egress reclassification, function inventory); monitoring/incidents.py (`automated_service_impact`, `reconcile_incidents`); routers/platform_monitoring.py (Run check, fault injection); platform_settings.py (schema, validation); rate_limit.py; driveway_mot.py (`record_provider_health`); calendar_occurrences.py (`_coalesce`, `_effective`); models.py (CalendarEventException, MonitorComponent, incident/override service columns); schemas.py (EventCreate); routers/calendar.py (`location_text` paths, occurrence upsert); web calendar/page.tsx (location payload); open-external-url.ts; platform-types.ts and platform_schemas.py (PublicServiceKey); notifications/reminders.py, audit_redaction.py, syslog_forwarding.py (`location_text` use); tools/home_migration.py (table classification); repository search for ICS/VCALENDAR.

**Outstanding before the checkpoint they govern:** security-baseline, secure-development-lifecycle, api-security, data-protection, data-retention, DPIA, threat-model and multi-tenancy (before CP2); platform-control-centre.md, alerts.py, monitoring-panel.tsx and service-status/page.tsx in full (before CP5); definition-of-done, testing-standards and database-standards (before CP2/CP3); design and mobile/UI standards, forms.md and ADR 0012–0014 (before CP0A/CP4); home-migration and backup-and-restore operations (before CP3); MK-SEC-001 master security tracker (not available in the repository).

#### 18.3 Conflicts and disagreements between specification and implementation

| # | Finding | Resolution proposed |
|---|---|---|
| C-1 | `next_state` never de-escalates Unavailable → Degraded (spec §11.3 table expects Degraded when fallback works) | Resolved by D-2: state machine unchanged for Release B; reassessed before Geoapify activation |
| C-2 | Disabling a component or the feature leaves an open automated incident untouched | D-3: keep it, plus a runbook step |
| C-3 | Spec v1.3 §5 assumes only the API service identity reaches Photon; existing monitoring runs scheduled checks in the scheduler and on-demand checks in the API | Resolved by D-7: api and scheduler both use the existing route; credential-free checks |
| C-4 | Container-level restriction is impossible with NetBird alone (hosts, not containers) | Not pursued: the Owner accepted host-level reachability under D-7 (residual risk 1) |
| C-13 | v1.3 §5 requires API-only access, restricted ACLs, a TLS proxy with service authentication, and denying other homelab resources | Superseded by Owner decision D-7; residual risks recorded in §5.2 |
| C-5 | `_reclassify_egress` would treat a private-path Photon failure as internet egress evidence | Catalogue-scoped `egress_path` flag; existing components unchanged (AC-43) |
| C-6 | `ComponentDefinition` severity `critical` (the default) maps Unavailable to Major Outage on the row | `location.lookup` severity `warning` (AC-40) |
| C-7 | Generic integer settings accept 1–10,000 for every key, with no per-setting bounds or ceilings | Resolved by D-5: structured, typed `location_services` setting; generic settings unchanged |
| C-8 | Clearing the location on a single occurrence today re-inherits the series location (blank → NULL → inherit) | Pre-existing; fixed by the explicit `clear` mode (D-8, approved); release-note it |
| C-9 | Native `openExternalUrl` opens an in-app browser, not the Maps apps | Resolved by D-6: reuse existing handling; in-app browser acceptable for Release A |
| C-10 | Spec v1.3 CP1 assumes UK-first sizing; the Owner has deployed a worldwide index with RAM below the upstream 64 GB recommendation | §5.1: worldwide deployment is the DEV candidate; memory pressure measured at CP1/CP7 |
| C-11 | `rate_limit.enforce_rate_limit` is a fixed-window counter keyed by bucket; Redis errors propagate as 5xx rather than a typed fail-closed outcome | Reuse for per-actor/per-Home limits with a typed "unavailable" outcome; the durable Geoapify accounting is a new PostgreSQL table (v1.3 §10 already requires it) |
| C-12 | v1.3 spec is not in the repository; the amendment forbids a second canonical spec | Resolved by D-1: `docs/architecture/location-services.md` is the single canonical copy |

No conflict was found with the Engineering Charter, the notification rule (no new sender), the feature-flag authority order, the public status contract or the DEV/PROD separation model.

#### 18.4 Reuse inventory (no replacement systems)

Monitoring catalogue, checks, engine, state, incidents, alerts, watchdog and their PostgreSQL tables; `compute_status_snapshot`, the public `/status` and `/status/snapshot`, Help & Support summary; PCC Health (Configure, Run check, fault injection, overrides, Alert Centre); Notification Engine (`platform.monitoring_alert`); `record_provider_health` passive pattern; `_probe_hosts` DNS/TLS probe; `is_feature_enabled` and module registry; `platform_settings` schema, validation and audit; process-role grants and secret registry (SEC-093/101/102); Redis rate limiting; `audit_redaction` and `syslog_forwarding` redaction (already list `location_text`); `calendar_occurrences` projection; existing Calendar routers and schemas; `form-layout.tsx`; `openExternalUrl`; Home Migration classification.

New and justified: three catalogue entries and checks; one public service key; one FeatureKey; one structured platform setting; two credential identifiers (api-only) and two presence flags; a provider-outcome recorder; a durable Geoapify accounting table; the Calendar snapshot and `location_mode` migration (CP3); the search endpoint and provider adapters (CP2).

### 19. Release A implementation status (CP0A)

Implemented on `dev` in `bdb17152` on 11 December 2026 (CI `quality` and `security` passed on that commit).

**Owner DEV acceptance (11 December 2026):** the Owner deployed Release A to DEV and tested it. The Apple Maps and Google Maps links work as expected, opening web maps through the existing external navigation handling (`openExternalUrl`, D-6). Release A is accepted on DEV. No further device-, OS- or build-specific results are recorded here. PROD promotion remains an Owner decision (CP8).

- **Scope delivered:** LOC-010 and LOC-011 for existing, user-entered `location_text` only. The read-only event detail view (`EventDetails` in `apps/web/app/calendar/page.tsx`, rendering `EventMapLinks` from `apps/web/app/calendar/event-map-links.tsx`) keeps the existing Location label and text, and adds two explicit links, **Apple Maps** and **Google Maps**, with the hint "Opens your maps service with this text. It isn't a verified address, so check the result."
- **URLs:** `apps/web/app/calendar/map-links.ts` builds only `https://maps.apple.com/?q=<text>` and `https://www.google.com/maps/search/?api=1&query=<text>`. The text is whitespace-collapsed, stripped of control characters, capped at 200 characters and URL-encoded as the query value. No event title, people, identifiers or tokens are included, and no Google API key is used.
- **Opening:** the links are real anchors (`target="_blank"`, `rel="noopener noreferrer"`), but a tap is routed through the existing `openExternalUrl`. Browsers open a new tab; the native shells open `@capacitor/browser` (D-6), so the authenticated WebView never navigates off origin. Nothing is requested before a tap, and there is no prefetch.
- **Unchanged:** the location field and editor, event lists, Home, reminders, the API, schema, migrations, permissions (existing event visibility applies), native shells, app versions and `allowNavigation` lists. There is no provider, monitoring or PCC dependency.
- **Presentation:** a shared component with no presentation-specific layout. Base CSS only (`.event-view-map*` in `apps/web/app/styles.css`), using existing tokens, with wrapping pills of at least 44 px. No breakpoint was added, so no mobile/desktop bleed-over is possible from this change; Classic and seasonal themes apply through the existing tokens.
- **Tests:** `apps/web/app/calendar/map-links.test.ts` (fixed hosts, encoding, host/scheme steering, control characters, length cap) and the Release A cases in `apps/web/app/calendar/page.test.tsx` (no links without a location, labels and accessible description, a single `openExternalUrl` call only on tap, no page navigation, unchanged view and edit actions). The form-layout harness has an `event-map-links` fixture (a 200-character location in the real bottom sheet) that measures containment, overlap, reachability, 44 px targets, keyboard focus and fixed HTTPS hosts across all 16 phone, landscape, Duo, tablet, desktop and keyboard profiles. This is Chromium evidence only, not device evidence.
- **Signed-in browser validation (11 December 2026, disposable `compose.e2e.yml` stack, synthetic data, Chromium; not device evidence):**
  - **Release A acceptance journey:** 38 of 38 checks passed on the final run. In an earlier run one check failed because the script reopened an event before the save had landed; the script now waits for the server's save response and the refreshed list before reading results. Covered:
    - Event details with and without a location.
    - Apple Maps and Google Maps link targets and encoding.
    - External opening only on an explicit click or Enter, in a new tab, with the app page staying on the app origin and the sheet open. Map hosts were requested only after those actions (three across the run), and there were no other external requests.
    - Creating, editing and clearing a location.
    - Changing a recurring event's location for "This occurrence only" while other occurrences stay unchanged.
    - Shared calendars: view (links shown, Edit disabled) and manage (links shown, Edit enabled).
    - Classic and Christmas themes, measured with the layout inspector at 320–1920 px (18 states).
  - **Repository specs and wider audit:** `e2e/calendar-edit-bottom-sheet.spec.ts` passed. The signed-in responsive audit's calendar sections (copy event, event editor, calendar toolbar) passed. The wider failures seen (the `calendar-density` spec and audit failures on registration, family and meal/list pages) reproduced identically on the unchanged baseline (`29a2b7f9`) with the same synthetic data and configuration. They are pre-existing, outside Location Services, and recorded separately for future review; they are not addressed here.

### 20. Release B implementation status (CP1–CP6)

Implemented locally on `dev` on 11 December 2026; not committed, not deployed. Stopped at the Release B local validation checkpoint, before live DEV acceptance (CP7).

#### 20.1 What was built

- **Search (CP2):** `mykhaya.location` (snapshot rules, configuration, Photon adapter, search service) and `routers/locations.py`:
  - `GET /homes/{home_id}/calendar/locations/availability` and `POST /homes/{home_id}/calendar/locations/search`.
  - Both require current membership with `calendar.edit_own` plus the Calendar and `location_search` features for that Home. There is no plan entitlement (D-4).
  - The query travels in the request body, is never logged, and is sent only to the private Photon endpoint.
  - Rate limits apply per person, per Home and per environment, and fail closed.
  - A per-process circuit breaker (three failures per minute, 60 s open, one trial) protects the provider. No retries.
  - Results return short-lived, server-held selection references bound to the person and Home (Redis, 10 minutes). Saving resolves the reference server-side; client coordinates are never accepted.
- **Calendar data (CP3):** migrations `0141_location_search_feature_key` and `0142_location_services` (§8, data-model.md).
  - One rule set (`resolve_event_location` / `resolve_occurrence_location`) covers create, series update, the future split, single occurrences and shared-calendar edits, implementing the approved D-8 contract. Legacy clients keep their exact previous behaviour.
  - Copy carries the place without a search.
  - Previous-event reuse (LOC-009) carries the place too. When location search is enabled for the Home, the permission-filtered event-suggestions endpoint re-reads the source event's stored place and returns it with a server-held selection reference bound to the same person and Home (same lifetime as a search selection). The client saves it with `location_intent="select"`, so it goes through the normal selection path and coordinates never come from the client. With the feature off, or no place on the source, reuse carries the label only.
  - Explicit per-occurrence clear is refused until `location_search` is enabled for the Home, so it cannot be written while an older API could still be serving.
  - Downgrade refuses while snapshots or explicit clears exist.
  - Home Migration carries the new columns automatically (all classified columns are exported; missing columns take database defaults on import).
- **Consumer UI (CP4):**
  - `LocationField` adds an explicit "Search for a place" mode to the existing Location field: privacy note, debounce, minimum length, cancellation, accessible combobox, Enter never submits, and distinct states for no matches, unavailable and busy.
  - A chosen place shows as a card with Change and "Remove place", and the "Use the series location" reset appears for occurrences.
  - Event details open a chosen place at its coordinates, with its address and the OpenStreetMap credit.
  - With the feature off, the form sends exactly the legacy payload.
- **Destination management (D-13):** `mykhaya.private_networks` parses `MYKHAYA_PRIVATE_SERVICE_ALLOWED_NETWORKS` (fail closed on any bad entry) and checks destinations. The Photon scheme, private IP literal and port are stored in `location_services`; changes are Owner-only and audited as `location_services.destination_changed`; the circuit breaker resets when the destination changes. Central syslog validates its destination on save and enforces the list at send time, connecting to the checked address; with the list unset it is unchanged. `MYKHAYA_LOCATION_PHOTON_URL` is removed from settings and the service configuration contract.
- **PCC and operations (CP5):** PCC Settings → Location Services (D-5); monitoring components `location.photon` and `location.lookup` with the `egress_path` flag; the public `location_services` key (backend and frontend); service configuration contracts; runbook and architecture docs.

#### 20.2 Deviations from §11 and §13, and why

| Item | Specification | Release B | Reason |
|---|---|---|---|
| Geoapify adapter, K-20 credential, durable credit accounting, `location.geoapify` component | §11.1–11.4 | Not built; shown locked in PCC | §1.1 places external search in Release C; D-9 keeps it locked until approval |
| Scheduler presence flag for Photon | §5.2, §11.1 | Not needed: api and scheduler read the same PCC destination and `common.env` allowlist (D-13) | No credential exists under D-7 |
| Circuit breaker thresholds in PCC | §11.1 table | Fixed v1.3 defaults in code | Fewer settings without runtime value; still enforced |
| Provider order setting | §11.1 | Fixed (Photon only) | Only one provider exists in Release B |
| AC-41 "awaiting validation ⇒ inconclusive" | §14 | `location.lookup` derives from Photon's persisted state regardless of Photon's public flag; `location.lookup` itself carries the live-validation gate | Photon never maps publicly, so its flag only governs its alert emails |
| Shared-calendar editors searching | LOC-017 | Manual only (selection refused; place kept while the label is unchanged) | Approved conservative default |

#### 20.3 Pre-existing defects fixed in passing

- Re-editing the same occurrence returned the previous values in the save response: the upsert's RETURNING row was served from the session identity map. Fixed with `populate_existing`. The database was always correct. Dedicated regression test `test_re_editing_the_same_occurrence_returns_the_values_just_saved` (legacy path, three successive edits); confirmed to fail with the fix removed.
- C-8: clearing one occurrence's location silently re-inherited the series location. Fixed by the explicit `clear` mode when location search is enabled. With it off, the legacy behaviour is unchanged.

#### 20.4 Local validation (CP6, 11 December 2026)

- **Backend:** full CI gate in the isolated test stack. Ruff, format and mypy pass.
  - pytest: 3,449 passed with 1 failure. That failure was the monitoring test pinning which checks start PCC-only; it was intentionally extended with the two location components (§11.5). The monitoring and location suites then passed (133 tests). The complete suite was not rerun after that one-list change.
  - 72 new location tests cover the rules, adapter, API, Calendar, monitoring and PCC.
- **Migration rehearsal on a disposable database:**
  - Upgrade to head passes.
  - The snapshot constraint rejects out-of-range coordinates and JSON `null`.
  - The downgrade refuses while a snapshot exists (data intact).
  - After the snapshot is removed, downgrade to `0140` keeps the location label, and the upgrade returns to `0142`.
- **Web:** 3,124 tests, 0 failed. Typecheck, ESLint and the production build pass. The anti-zoom regression guard follows the input into `LocationField`.
- **Layout harness:** 176 states, 0 failing, including the location field (chosen place; search unavailable) and the chosen-place event view across all 16 profiles.
- **Infrastructure tests:** 396 run, 0 failures (60 skipped on Windows).
- **Security:** Semgrep 0 findings; Gitleaks found no leaks in the changed files. No dependency was added.
- **Re-validation after D-13 (11 December 2026):**
  - Backend full CI gate in the isolated test stack: ruff, format and mypy pass; pytest 3,511 passed, 1 skipped, 0 failed (final run after the reuse and TLS additions: 3,520 passed, 1 skipped, 0 failed). New tests cover allowlist parsing and fail-closed handling, the Owner-only destination, refusal of out-of-allowlist, public, loopback, link-local and host-name destinations, circuit reset on a destination change, and syslog with no allowlist (unchanged), a set allowlist (validated on save, enforced at send, checked address, TLS name kept) and an invalid allowlist (refused).
  - Web: 3,113 passed, 14 skipped, 0 failed (final run: 3,115 passed, 14 skipped); typecheck, ESLint and the production build pass. Layout harness: 176 states, 0 failing.
  - Infrastructure tests: 396 run, 0 failures (60 skipped on Windows). Semgrep (OWASP Top Ten, as CI): 0 findings. Gitleaks over the changed files: no leaks.
- **Completed before commit (11 December 2026):**
  - Previous-event reuse with its place (backend and frontend tests, including cross-Home refusal of the reference and the feature-off and no-place cases).
  - Graylog allowlist tests extended to TLS: certificate verification and host-name checking stay required (with and without an allowlist), `tls_verify=false` stays an explicit operator choice, plain TCP has no TLS context, and an unresolvable host under an allowlist is never contacted.
  - **Signed-in browser acceptance** on a disposable `compose.e2e.yml` stack with synthetic data and a synthetic Photon on the stack's internal network, at a private address inside a synthetic allowlist (scratch override, not committed; stack destroyed afterwards). Ten checks passed: password and emailed MFA sign-in; search, choose and save by reference with no coordinates in the request; event view with address, OpenStreetMap credit and coordinate map links; previous-event reuse keeping the place with no new provider search; manual entry; Photon stopped (unavailable message, manual save still works); mobile 390 px search and event view with no horizontal overflow and a 16 px input; no browser request left the app origin; and Photon received only `q` and `limit`, with no identity headers. The real `location.photon` check also succeeded from both the scheduler and API containers.
- **CI follow-up (commit `43b2f973`):** the security workflow passed. The quality workflow's migration rollback smoke test (`alembic downgrade base` on the database the test suite has just used) failed: migration 0142 correctly refused to downgrade over the synthetic snapshots the location tests leave behind. The guard and the CI gate are unchanged. A session-end test fixture now removes that synthetic location data, as an operator would before a rollback. Reproduced locally in the isolated stack: full suite 3,520 passed, then downgrade to base and upgrade to head succeeded on that database.
- **Not run locally:**
  - The signed-in browser journey against the real private Photon (CP7, Owner). It needs the private endpoint (CP7); provider calls are mocked in all tests.
  - Full-history Gitleaks, Trivy, Checkov and container image scans. CI runs them on commit.

#### 20.5 Still required before live DEV acceptance (CP7)

- The Owner adds `MYKHAYA_PRIVATE_SERVICE_ALLOWED_NETWORKS` to DEV `common.env` (covering the existing Graylog destination and the Photon server), deploys, confirms a syslog test still succeeds, then sets the DEV Photon destination in PCC (§5.3 upgrade sequence).
- CP1 confirmations remain with the Owner: Photon not publicly exposed, Photon not logging query strings, and Photon 1.3.0 licence and dataset notice review.
- On DEV:
  - Representative searches from the API and scheduler containers.
  - Three healthy scheduled observations, then fault injection and recovery, before enabling public reporting on `location.lookup`.
  - AC-47 to AC-52.
  - Physical-device checks.
