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
| 1.5 (B.1 proposal) | 14 Dec 2026 | **Proposed, not approved.** Release B.1 (location search relevance and usability) CP0 findings and CP1 design in §21: automatic Photon autocomplete (amends LOC-002), previously used locations, country-aware search, result expansion, Photon dataset freshness in PCC and a weekly Photon refresh procedure. Requirements listed in §21.3 are amended in place only after Owner approval of the decisions in §21.12. Revised the same day at the Owner's direction: the holiday-subscription country inference is withdrawn and replaced by a personal, user-level Country or region preference (§21.15, D-24 to D-28). |
| 1.4 (D-13) | 11 Dec 2026 | Owner decision D-13: the private Photon destination (scheme, private IP address, port) moves from deployment configuration into PCC Settings → Location Services, Owner-only, bounded by a shared deployment-controlled private service network allowlist (`MYKHAYA_PRIVATE_SERVICE_ALLOWED_NETWORKS`) that also bounds the central syslog/Graylog destination. `MYKHAYA_LOCATION_PHOTON_URL` is removed. Amends §5.2, adds §5.3, and amends §11, §11.1, §12, §13, AC-48, AC-50, §15 and §20. |
| 1.5 (B.1.1) | 15 Dec 2026 | Owner direction: the location suggestions become a floating panel attached to the input, replacing the inline list. Amends §21.7; adds §21.18 and AC-87 to AC-96, including the approved landscape exception (D-30). Frontend only |
| 1.5 (B.1.1 correction) | 15 Dec 2026 | Release B.1.1 **failed Owner physical-device acceptance** on a standard iPhone and the iPhone Duo. Adds §21.19 and AC-97 to AC-102; amends the placement rule in §21.18. Frontend only |
| 1.5 (B.1.1 second correction) | 15 Dec 2026 | Release B.1.1 **failed Owner physical-device acceptance a second time**, on both devices. Adds §21.20 and AC-103 to AC-106: on mobile layouts the suggestions open upwards by default, without depending on keyboard detection. Frontend only |
| 1.5 (B.1.1 compact rows) | 15 Dec 2026 | Owner direction: compact suggestion rows. Adds §21.21 and AC-108 to AC-112; amends the group headings in §21.7. Frontend only |
| 1.5 (DEV readings) | 15 Dec 2026 | Owner direction: the DEV keyboard readings also show text sizes and scaling. Adds §21.22 and AC-113 to AC-116. Development builds only |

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

### 21. Release B.1: location search relevance and usability (CP0 and CP1, proposed)

**Status: proposal for Owner approval (14 December 2026).** Nothing in this section is implemented. No code, configuration, infrastructure or other document has changed. Sections 1–20 remain authoritative until the Owner approves the decisions in §21.12. The requirements listed in §21.3 are then amended in place and this section is reduced to a record.

Objective (Owner testing of Release B): Photon often does not return the wanted place; the explicit "Search for a place" step is an extra interaction; and locations used before should be offered again, including manual addresses Photon does not know. Geoapify stays locked (Release C, D-9). No new provider, no network, NetBird, Docker, firewall, allowlist or Graylog change, no entitlement change, no native change, no deployment.

#### 21.1 CP0 baseline (14 December 2026)

| Item | Value |
|---|---|
| Branch | `dev`, working tree clean before this edit |
| HEAD | `7fa55a85a7f284b6f672051cc26f510761911d5d`, equal to `origin/dev` after fetch |
| CI on HEAD | `quality` success, `security` success (GitHub Actions) |
| Latest migration | `0142_location_services` |
| Release B on dev | `43b2f973` and `a26d7c9f`. **Doc drift:** §20's header still says "not committed" and the document status line predates Release B. Corrected when §21 is applied |
| Local tests | Not run (design checkpoint). CI on HEAD is the baseline |

Read in full this session: AGENTS.md, CLAUDE.md, Engineering Charter v1.2, this specification, definition-of-done.md, multi-tenancy.md and ui-platform-standards.md. Targeted reads: forms.md (responsive rules, FormSheet keyboard behaviour, layout verification); `location/{config,photon,service,snapshot}.py`; `routers/locations.py` and `routers/platform_location.py`; `routers/calendar.py` (`event_suggestions`, `list_events` visibility filters, `_personal_calendar_visibility_filter`, occurrence and exception paths); `models.py` (CalendarEvent, CalendarEventException, MonitorComponent and MonitorObservation, the per-user Calendar preferences on the notification preferences row, PlatformHolidaySource and HomeHolidaySubscription); `monitoring/checks.py` (Photon and lookup checks) and `monitoring/results.py`; `driveway_mot.record_provider_health`; `apps/web/app/calendar/location-field.tsx` and its wiring in `page.tsx`; the PCC Location Services page; Caddy and middleware `Permissions-Policy`; native shell plugin lists. External: the Photon README, `docs/api-v1.md`, `docs/usage.md`, the releases (1.0.0–1.3.0) and the GraphHopper dump index (read 14 Dec 2026).

**Completed before implementation (14 Dec 2026):** every remaining authoritative engineering, design, architecture, operations and security document was read in full; the list is in §21.15.

#### 21.2 CP0 findings

**Verified in code:**

| # | Finding | Consequence for B.1 |
|---|---|---|
| F-1 | `photon.search` sends only `q` and `limit` (= `max_results`, at most 5). No `lang`, no `countrycode`, no `lat`/`lon` bias | Every search competes worldwide for its 5 places. Common UK names (schools, "High Street", churches) lose to places elsewhere. This is the most likely MyKhaya-side cause of missing results |
| F-2 | `httpx` sends no `Accept-Language`, so Photon returns its default (local-language names) | Names can appear in local script abroad. The prebuilt dumps carry English, German, French and local names |
| F-3 | `normalise_feature` discards a feature with no `name`, street, city or county | Features identified only by a postcode or locality may be dropped. **Hypothesis to measure** with postcode fixtures (§21.6) |
| F-4 | `LocationField` searches only after "Search for a place" (LOC-002). Prefilled values never search | Automatic search must keep "no search on open, copy or reuse" by tracking deliberate edits, not just the value |
| F-5 | `event_suggestions` filters by Home, not deleted, Personal Calendar privacy, and `calendar_view_all` or creator/attendee; it matches **title only**, does not look at occurrence exceptions, and issues a selection reference for every suggestion with a place | Reusable for previous locations: same filters, extended to location text and exception rows. References should be issued on selection, not per suggestion |
| F-6 | No Home or user country preference exists. Existing country data: Founding Beta waitlist `country` (free-text 2 letters, waitlist only), Driveway's curated list of about 85 countries (`apps/web/app/driveway/countries.ts`, Driveway only), vehicle and holiday-source country codes. There is no canonical full ISO 3166-1 list and no searchable select component | **Revised (Owner direction, 14 Dec 2026):** a new personal Country or region preference on the user (§21.15). Holiday subscriptions, time zones and addresses are **not** used to infer country |
| F-7 | Browser geolocation is denied by `Permissions-Policy: geolocation=()` in every Caddyfile and in `middleware.ts`. No native geolocation plugin, iOS usage description or Android location permission exists. LOC-013 forbids obtaining device location | Device "nearby" search is a **specification conflict**: it needs a security-header change, native changes, a LOC-013 amendment and a DPIA update (§21.6) |
| F-8 | The Photon check sends one fixed public search every 120 s and persists only state, latency, category and detail. `MonitorComponent` and `MonitorObservation` have no structured metadata column | Dataset freshness needs a small record of its own (§21.8) |
| F-9 | `LocationServicesSettings` uses `extra="forbid"`; a malformed stored row parses as `photon_enabled=False` | Adding fields is safe forward. Rolling back to an older API after a B.1 save would disable Photon (fail closed). **Resolved in build (§21.17):** the B.1 fields are stored in a separate row, so older APIs read an unchanged `location_services` row |
| F-10 | The PCC Location Services page has changed only in `43b2f973` (repository history and working tree) | The "recently improved layout" the brief mentions is not visible here. **Owner to confirm** whether it exists elsewhere (uncommitted, another machine) before PCC work |
| F-11 | `CalendarEventException.calendar_id` exists, but visibility filters test only the series' `calendar_id` | Whether one occurrence can move to another calendar is **unverified**. Previous-location queries apply the Personal Calendar rule to both the series and the exception calendar |

**Photon 1.3 capabilities (upstream documentation; the installed version is Owner-reported):**

- `countrycode` on `/api` since 1.1.0, repeatable (ISO 3166-1 alpha-2).
- `lat`/`lon` with `zoom` and `location_bias_scale` give a geographic bias.
- `lang` chooses the result language; without it, `Accept-Language`, then the server default.
- `limit` is capped by the server's `-max-results` (default 50).
- Default deduplication merges equal name, postcode and OSM value.
- `/status` returns "the status and the last update date of the data" (the data date, not the import date). Field names and format are **not documented**: confirm on the installed instance before relying on them.
- Dumps: `photon-db-planet-1.0-latest.tar.bz2` (about 64 GB compressed) with an `.md5` sibling, updated weekly, tied to the Photon major version. Updating means unpacking alongside, switching, restarting and verifying. Never unpack over the working database.

#### 21.3 Requirements amended (applied in place after approval)

| Requirement | Proposed amendment |
|---|---|
| LOC-002 | Location is one field. When location search is enabled for the Home and the destination, typing at least the minimum length (PCC, default 3) **after a deliberate edit** searches the private Photon instance automatically (PCC debounce, one request in flight, superseded requests cancelled, late responses discarded). Opening, copying or reusing an event and showing its saved location never searches. "Type without suggestions" stops provider searches for that field until the sheet closes (D-15). Manual text is always saveable without choosing a result. Automatic searching applies **only to the private Photon provider**; external providers never receive partial or automatic queries (§4.1 unchanged) |
| LOC-004 | Up to `max_results` places (default 5), plus one explicit "Show more places" request (D-17). Never auto-select |
| LOC-006 | Provider errors, timeouts and outages keep the text, the previous suggestions and any chosen place. Manual save is unaffected |
| LOC-009 / §3.1 Reuse | Adds previously used locations (§21.5), derived at query time from events the person can view now. No stored catalogue |
| LOC-012 | Previously used location matching reads permitted structured name and address text, with the performance and tenant tests in §21.10 |
| LOC-013 | Unchanged (D-19 recommends deferring device-location nearby search) |
| LOC-014 | Country-aware search (§21.6): the default is the person's own Country or region preference (§21.15), or Worldwide when none is set. A visible control changes the search country or switches to Worldwide for that sheet without changing the saved preference. Never silent exclusion |
| §3.1 Create/Edit journeys, §3.2 UI states | Replaced by §21.7 |
| §10 Results | 5 per request, plus one expanded request of at most `max_results_expanded` (default 15, deployment ceiling) after explicit action |
| §11.1 table | Adds `max_results_expanded` and `previous_locations_enabled` (§21.9) |
| §12 "Sensitive query disclosure" | "Explicit search mode" becomes: visible notice that typing searches MyKhaya's private place search, a per-field opt-out, Photon only, no identity or calendar context, no query logging |
| AC-01, AC-05, AC-26 | AC-01 keeps zero outbound calls with providers disabled and adds AC-53 for opt-out. AC-05 extends to auto mode. AC-26 is unchanged for external providers |

#### 21.4 Automatic autocomplete: privacy boundary

- **What is sent:** the trimmed text, `limit`, `lang` and optional `countrycode` values, to the private Photon only. Never identity, Home, event, attendee or device data. The query is never logged, stored or counted (unchanged).
- **What changes:** before, manual typing sent nothing until search mode was chosen. With B.1, any location typed in an eligible field may be sent, including labels such as "Grandma's house" or a private address. That is the material privacy change, and it is why D-14 and D-15 are Owner decisions.
- **Notice (proposed copy, under the field the first time suggestions appear in a session):** "Suggestions appear as you type. What you type here is searched in MyKhaya's private place search — never your event or family details. Choose *Type without suggestions* to stop."
- **Unchanged:** rate limits per person, per Home and global; circuit breaker; feature flag and PCC switch; the 3-second bounded request; Geoapify locked with explicit submit only.
- **Children (D-14):** Release B already lets any member with `calendar.edit_own` search explicitly. The proposed default treats children the same, because the provider is private and receives no identity. The alternative is manual-first for child accounts, with suggestions as an explicit choice.
- Privacy notice, DPIA and data inventory wording is updated through the established legal workflow (§12). The repository change only records that it is needed.

#### 21.5 Previously used locations

**Source:** derived at request time from `calendar_events` (series label and snapshot) and non-deleted `calendar_event_exceptions` with mode `replace`. No new table, catalogue or stored history. Unsaved input, abandoned searches and keystrokes are never stored.

**Endpoints (Home-scoped, same router):**

- `POST /homes/{home_id}/calendar/locations/previous`. The body is `query` (0–200 characters; empty means "recent"). The text travels in the body, never the URL, and is never logged. Response `no-store`: up to 5 items when empty, 3 when typing. Each item has `kind` (`place` or `manual`), `label`, and for a place `name` and `address`; plus `source_event_id` and optional `source_exception_id`. No coordinates and no selection reference.
- `POST /homes/{home_id}/calendar/locations/previous/select` with `source_event_id` and optional `source_exception_id`. It re-reads the row **inside this Home**, rechecks current visibility, then returns a selection reference through the existing `reuse_selection` (bound to person and Home, 10 minutes). Saving uses `location_intent="select"` exactly as today. A manual item needs no call: the client fills the text and saves with `location_intent="manual"`. A manual address is never given coordinates, a provider or "verified" status.

**Permissions and isolation:**

- Requires current membership with `calendar.edit_own`, the Calendar feature and `location_search` for the Home. It does **not** depend on Photon being enabled, configured or healthy.
- `group_id = home_id` always. Never another Home, a calendar shared from another Home, or external share access.
- Not deleted. Personal Calendar privacy applies to the series calendar **and** an exception's calendar. Without `calendar_view_all`: creator or attendee only. The declined-events preference is honoured. These are the same rules as `event_suggestions`, factored into one shared helper that both endpoints call. `list_events` is not touched.
- Offered only when the destination calendar belongs to the active Home (where `searchEnabled` is true today). Shared-calendar editors stay manual-only (LOC-017).
- Selecting rechecks visibility. A deleted or no-longer-visible source returns 404, and no reference is issued.

**Ranking and deduplication:**

- Rows that match the label, place name or place address: exact label > label starts with the text > a word starts with it > contains it. Recency breaks ties (latest `updated_at` of the event or exception).
- Deduplication key for a place: `(provider, ref)`, or else name, address and coordinates rounded to 5 decimal places. For a manual item: the whitespace-collapsed, case-folded label. A recurring series is one row, so occurrences do not repeat. Exceptions carrying the same location collapse into one item.
- A place item keeps the most recent label (for example "Swimming" for a leisure centre).
- Photon results with the same `ref` as a previous place are shown once, under "Previously used".

**Query bounds:** candidates come from the existing `ix_calendar_event_group_active` (group_id, deleted_at), `location_text IS NOT NULL`, `ORDER BY updated_at DESC LIMIT 500`. Exceptions are joined by `event_id` (indexed). Matching uses `ILIKE` on `location_text` and on `location_snapshot->>'name'` and `->>'address'`. Ranking and deduplication run in Python over at most 500 + 500 rows. Own rate limit: 60 per minute per person, fail closed. No new index unless the measurements in §21.10 miss the target. A partial index `(group_id, updated_at DESC) WHERE location_text IS NOT NULL AND deleted_at IS NULL` is the prepared fallback (additive migration, Owner-visible).

#### 21.6 Search relevance

**Investigation first (Batch 0).** A read-only comparison tool in the repository (`infrastructure/photon/photon-quality-check.py`, no customer data) runs a fixed public fixture set against Photon directly with several parameter variants:

- `limit` 5 and 15;
- with and without `countrycode=GB`;
- with and without `lang=en`.

It feeds the raw responses through MyKhaya's own `normalise_feature` to show what MyKhaya drops. The Owner runs it from the Photon host or a DEV container, because agents do not access the private endpoint. The output (fixtures, ranks and causes) is recorded here before any setting changes.

Fixture classes are public places only: full and partial UK postcodes of public buildings; non-personal residential street names without house numbers, plus well-known public numbered addresses; schools; hospitals; restaurants and shops; leisure venues; towns and villages; duplicate names (for example Newport in Wales, on the Isle of Wight and in Shropshire); and international cities and landmarks.

Each miss is attributed to one cause: OSM coverage (place absent), dataset freshness (`/status` date), ranking (present beyond the top 5 or outranked abroad), language, geographic context, result limit, or MyKhaya parsing (F-3).

**Expected measures (subject to Batch 0):**

1. **Country scope (revised, D-16).**
   - **Default:** the signed-in person's Country or region preference (`users.country_code`, §21.15), read server-side, sent to Photon as one `countrycode`. Without a preference the default is **Worldwide**, so existing accounts behave exactly as in Release B.
   - **Per-search choice:** the field shows "Searching in United Kingdom · Change" (or "Searching worldwide · Choose a country"). Change opens the same `CountryPicker` (§21.15) with "Worldwide" as the first option. The request carries `scope` (`preferred`, `country` or `worldwide`) and, for `country`, one `country_code` that the server validates against the canonical list.
   - **The choice never writes the profile.** It lasts while the sheet is open. A short hint links to Profile for changing the saved preference.
   - When a country returns no results, "Search worldwide" is offered.
   - Nothing is inferred from IP address, device location, nationality, private addresses, holiday subscriptions or Home membership. No country is hard-coded.
2. **Language.** Send `lang=en`, matching the app UI (`<html lang="en">`), so names abroad read in English where translated. This is a fixed code constant; it is a PCC setting only if the Owner asks (D-18).
3. **Parsing (if F-3 is confirmed).** Fall back to postcode and locality for the display name. Keep the strict geometry and coordinate checks.
4. **Nearby search (D-19, recommended: defer).** Photon supports `lat`/`lon` bias, but every source of a user position conflicts with the current boundary (F-7, LOC-013). If the Owner wants it, it becomes a separate proposal with its own security assessment, native change and DPIA. A non-device alternative is to bias toward a place the person has just chosen (a "near this place" action). It is not proposed for B.1 because the value is unproven.

**Result limits (D-17):** request `max_results + 1` (default 6) and display `max_results` (5). The sixth item only signals that more exist. "Show more places" sends **one** explicit request with `limit = max_results_expanded` (default 15, bounded 5–20 in PCC and by a new deployment ceiling `MYKHAYA_LOCATION_MAX_EXPANDED_RESULTS`, default 15). It counts against the same rate limits and is never automatic or repeated. This raises the approved maximum result count (§10, §11.1 bound 1–5), so it needs explicit approval. Response size stays capped at 128 KiB (15 normalised features are well under it).

#### 21.7 Location field UX

**Classification:** a shared component with no presentation-specific layout. It changes `LocationField` only, inside the existing event sheet. There are no new breakpoints, no Calendar editor redesign and no other field changes.

**Journey:**

1. Open the editor. A saved location shows as today, with no request.
2. Focus an **empty** field: up to 5 recent previous locations (database only, no provider call).
3. **[Amended, §21.21: the groups are marked on each row, with no headings]** Type: matching previous locations ("Previously used", up to 3) appear first, then Photon places ("Places", up to 5, with the OpenStreetMap credit), then the search-country line ("Searching in … · Change") and "Show more places" when more exist.
4. Choose a previous place, a Photon place or a manual previous label, or keep the typed text. Text that matches nothing is saved as typed.

Focusing a prefilled field shows nothing until the text is edited.

**[Amended 15 December 2026, §21.18]** The suggestions are a floating panel attached to the input, opening below or above it by the room available. (As first built, the listbox was inline below the input.)

**States, each with plain-language text:**

- Previously used only.
- Places loading.
- Places found.
- No matches in the chosen country, with "Search worldwide" offered.
- No matches worldwide: "No matches in our search coverage. Your text will be saved as you typed it."
- Search unavailable: "Place search isn't available right now. Previously used locations still work, and your text is kept."
- Too many searches.
- Suggestions turned off for this field.
- Place chosen: the existing card with Change and Remove place.
- Use the series location: unchanged.

**Accessibility:** one combobox and a listbox with labelled groups, and `aria-activedescendant` across the groups. Arrow keys move, Enter chooses the active option and otherwise never submits, Escape closes the list and keeps the text, and a polite live region announces counts. Touch targets are at least 44 px and text is 16 px (existing anti-zoom rule).

Verification: layout harness fixtures for each new state across all profiles; Classic and seasonal themes through existing tokens; Playwright on a mobile and a desktop profile; physical iPhone and Android with the on-screen keyboard (DoD).

#### 21.8 Photon dataset freshness (PCC)

- **Source:** Photon `/status` (data date). Field name and format must be confirmed on the installed 1.3.0 instance. The Owner runs `curl` against `/status` and shares the JSON shape (no address needed). Until confirmed, and whenever the value is missing or unparseable, the state is **Unknown**. Never inferred.
- **Collection:** the existing `location.photon` scheduled check (scheduler, existing cadence) also fetches `/status`, **at most every 6 hours**: same adapter rules, a bounded response of 4 KiB, no redirects, no retry. The result never changes the check's outcome, state, alerts or public status.
- **Storage (D-20):** following the `record_provider_health` precedent, the check writes a separate `PlatformSetting` key `location_photon_dataset`, so the audited configuration row is untouched. It holds `data_date`, `last_attempt_at`, `last_success_at` and `last_failure_category`, and nothing else. PCC Run check in the API process takes the same path. There is no monitoring-table migration.
- **Display:** a compact "Dataset" block on the existing PCC Location Services page, reading only stored values (zero provider calls on page open). It shows the data date, age in days, last successful check, and status: **Current** up to 14 days, **Aging** 15–30, **Stale** over 30, **Unknown** with no reliable date. When the last successful check is more than 24 hours old, the block adds "not confirmed since …". Existing settings, controls and usage panels are unchanged (subject to F-10).
- **Not public:** dataset age never affects `location.lookup` or the public status row. §5's "alert if older than 14 days" becomes this PCC diagnostic. An Alert Centre warning at Stale through the existing `raise_alert` is optional (D-20, recommended off for B.1).

#### 21.9 PCC settings added to `location_services`

| Setting | Default | Bound | Enforced by | Effect |
|---|---|---|---|---|
| `previous_locations_enabled` | on | bool | Previous endpoints return 404 when off; field shows no previous items | effective |
| `max_results_expanded` | 15 | 5–20, ≤ deployment ceiling | Expanded request `limit` and server truncation | effective |

Owner or Administrator, with recent authentication, a reason, confirmation and audit (existing). As built (§21.17), these fields are stored in a separate `location_services_extensions` row, so an older API keeps reading `location_services` unchanged (resolves F-9).

#### 21.10 API, database, performance and request volume

- **API:**
  - `availability` gains `preferred_country` (code, or null), `previous_locations` (bool) and `max_results_expanded`.
  - `search` gains `scope` (`preferred` | `country` | `worldwide`, default `preferred`), an optional `country_code` (only with `country`) and `expanded` (bool). It returns `more_available` and the `country_code` actually applied (null for worldwide).
  - Two new previous-location endpoints (§21.5).
  - Profile and registration changes are in §21.15.
  - Shared types and the API client are extended additively. With the feature off, the legacy payload is unchanged.
- **Database:** one additive migration, `0143_user_country_code` (§21.15). New `PlatformSetting` keys. Conditional: the partial index in §21.5 if measurements require it. If D-15 chooses a persistent opt-out: one additive boolean on the existing per-user Calendar preferences row.
- **Performance evidence (CP3):**
  - Synthetic Homes with 1,000, 10,000 and 50,000 events (including recurring series with exceptions) in the isolated test stack.
  - `EXPLAIN ANALYZE` plus p95 of the previous-locations endpoint. Target: p95 under 50 ms in the stack at 50,000 events.
  - Assertions that the query is Home-bounded and uses the Home index.
  - Calendar list and save latency unchanged.
- **Request volume:**
  - Model: a 25-character address typed at normal speed with a 450 ms debounce gives about 3–6 Photon requests, plus the same number of local previous-location queries.
  - Per-person 20 per minute and per-Home 60 per minute stay as they are; CP3 measures realistic typing against them.
  - "Show more" is one extra request per explicit action.
  - Tests prove zero requests on open, copy, reuse and focus, and after opt-out.

#### 21.11 Weekly Photon refresh procedure (Owner-run; MyKhaya gains no access)

Deliverables (CP2 Batch 5):

- `infrastructure/photon/photon-refresh.sh`: bash with `set -euo pipefail`, shellcheck-clean, generic. No private paths, addresses or hosts; everything comes from `/etc/photon-refresh.conf`, which is not committed.
- `photon-refresh.service` and `photon-refresh.timer` (systemd).
- `docs/operations/photon-dataset-refresh.md`.

The Owner reviews, installs and runs them. Agents never touch the Photon host.

**Steps:**

1. **Lock:** `flock -n` on a lock file. If another run holds it, exit with "already running".
2. **Check for newer data:** HEAD the configured dump URL (default `photon-db-planet-1.0-latest.tar.bz2`) and its `.md5`. Compare `Last-Modified`, `ETag` and the md5 with the last applied entry in the history file. Same means exit "up to date".
3. **Compatibility:** the configured dump major (`1.0` naming = Photon 1.x) must match the installed Photon major, read from the Photon jar version. Otherwise refuse.
4. **Storage:** require free space of at least the remote `Content-Length` (archive) plus the configured extracted-size estimate (default the current database size × 1.2) plus a margin. The previous dataset is kept, so roughly the current database × 2 plus the archive. Refuse if short.
5. **Download** to `staging/` with resume, `--fail`, bounded retries and HTTPS. Verify `md5sum -c` against the published `.md5`. List the archive and require the expected `photon_data/` layout with no absolute or `..` paths.
6. **Extract** into `releases/<date>/` (a separate directory; parallel bzip2 if installed). Delete the archive after a successful extraction.
7. **Switch (D-22):**
   - *Swap mode, recommended* because RAM is below the upstream recommendation for one worldwide instance: stop Photon, repoint the `current` symlink to the new release, start Photon.
   - *Parallel mode*, optional when memory allows: start a second Photon on a loopback staging port, validate it, then swap.
8. **Validate:**
   - `/status` answers and its data date is newer than the previous one.
   - Fixed public fixtures return expected places within coordinate tolerance (for example London, a public-building postcode, a landmark abroad), with a bounded wait for start-up.
   - On failure: repoint to the previous release, restart, revalidate, record `rolled_back`.
9. **Retain** the previous release for rollback and delete older ones (configurable, at least 1). Never delete `current` or the release being rolled back to.
10. **History:** `history.jsonl` records start and end times, dump date, md5, sizes, outcome and step. Never queries or client data. Logs go to the journal.

**Scheduling:** a systemd timer, weekly (for example Monday 03:30 with `RandomizedDelaySec=30m`, `Persistent=true`), with resource limits (`Nice`, `IOSchedulingClass=idle`).

**Monitoring during the swap:** a restart longer than three check intervals (about 6 minutes) opens an automated incident. No recurring maintenance override is required (D-22 as amended; R-7 in §21.17): normal monitoring applies, with the existing one-off PCC overrides available. The runbook gives the options (D-22).

**Tests:** shellcheck in CI, plus script tests with a fake Photon and fake downloads (lock, up-to-date exit, md5 mismatch, low disk, bad archive paths, validation failure → rollback) in the existing infrastructure test suite.

#### 21.12 Decision register (D-14 to D-28)

**Owner approval, 14 December 2026:** D-14 to D-23 were approved as recommended ("the previously reviewed Release B.1 design decisions remain approved"). D-16 was approved in its revised form, and the personal Country or region preference (§21.15) with D-24 to D-28, subject to the conditions below. Implementation proceeds by batch (§21.14), with a stop after local validation of Batch 1A.

| ID | Decision | Status and approved outcome |
|---|---|---|
| D-14 | Automatic Photon autocomplete (§21.4) | **Approved; implemented (§21.17).** Photon only, after a deliberate edit; privacy note shown before any automatic query; "Type without suggestions"; child accounts are treated like adults |
| D-15 | Manual-only control | **Approved.** Per field (sheet session) only for B.1; no persistent setting |
| D-16 | Default search country | **Approved (revised).** The person's Country or region preference (§21.15), else Worldwide; a per-sheet country or Worldwide never alters the profile; no holiday-subscription inference |
| D-17 | Result limits | **Approved; implemented (§21.17).** Initial display `max_results` (default 5) with one extra result requested only to detect more; one explicit "Show more places" request up to `max_results_expanded` (default 15, PCC 5–20, deployment ceiling `MYKHAYA_LOCATION_MAX_EXPANDED_RESULTS`, default 15) |
| D-18 | Result language | **Approved.** `lang=en` as a fixed constant |
| D-19 | Device-location nearby search | **Approved: deferred.** Not in B.1; a separate proposal if wanted |
| D-20 | Photon dataset freshness | **Approved.** Separate `PlatformSetting` record written by the Photon check at most every 6 h; Stale is a PCC diagnostic only |
| D-21 | Previously used locations | **Approved.** Gated by `location_search` plus a PCC switch (default on); 5 recent, 3 while typing; references issued on selection only |
| D-22 | Photon refresh switch | **Approved; amended 14 December 2026 (R-7).** Swap with rollback. No recurring maintenance override is required: normal monitoring stays in place, and the existing one-off PCC overrides are used when the Owner chooses |
| D-23 | Script location | **Approved.** `infrastructure/photon/`, generic, no private values |
| D-24 | Country at registration | **Amended by the Owner (14 Dec 2026, §21.17): mandatory** for every new self-registering account (email/password, Home invitation, Founding Beta, Apple and Google on web and native), enforced server-side; nothing preselected or inferred. Managed children are exempt |
| D-25 | Canonical ISO dataset | **Approved with condition C-5.** One authoritative dataset with automated consistency checks (see O-2 for where it lives) |
| D-26 | Managed child accounts | **Approved with condition C-7.** No preference for managed child sessions; enforced server-side |
| D-27 | Migration `0143` downgrade | **Amended by condition C-2.** Ordinary rollback is code-only and keeps the column and its values. The downgrade **refuses** while any user has a preference, unless run with the explicit authorisation argument `alembic -x allow_country_preference_loss=true downgrade …`, which needs the Owner's documented approval |
| D-28 | Existing users without a country | **Amended by the Owner (14 Dec 2026, §21.17):** a one-time, dismissible Home reminder; never blocks sign-in or any feature; not shown again after dismissal; Worldwide search until a country is chosen |
| D-29 | PCC visibility of the preference | **Owner decision (14 Dec 2026, §21.17):** limited, read-only visibility on the PCC user detail under the existing role checks; amends §21.15's self-only visibility. Never editable by administrators; never shown to household members or on public endpoints |
| D-30 | Landscape exception for the location suggestions | **Owner decision (15 Dec 2026, §21.18):** the event sheet's header and Save/Cancel footer may be hidden while location suggestions are open on a landscape screen without room for them. Calendar location suggestions only; no global sheet change. Other forms' landscape layout is recorded for future consideration |

**Conditions attached to D-24 to D-28 (Owner, 14 Dec 2026) and how each is met:**

| # | Condition | How it is met |
|---|---|---|
| C-1 | Users can set, change and clear the preference | `PUT /users/me/country` accepts a code or `null`; Profile offers Save and "Clear" (AC-69) |
| C-2 | Saved preferences survive ordinary rollback; a destructive downgrade needs explicit authorisation | Additive nullable column; older code ignores it. The `0143` downgrade guard refuses over populated rows unless `-x allow_country_preference_loss=true` is given (AC-67) |
| C-3 | Confirm the migration number against the current Alembic head | Verified 14 Dec 2026: the single head is `0142_location_services` (`down_revision` chain checked; no other revision descends from it), so the new revision is `0143_user_country_code` |
| C-4 | Frontend/API compatibility during deployment and rollback, including older clients | The field is optional on every request; web sends it only when chosen; `UserResponse` gains an additive field; tests cover old-client payloads and an older-API rejection path (§21.15 mixed-version note, AC-68) |
| C-5 | One authoritative ISO dataset with automated consistency checks across API and frontend | See O-2 |
| C-6 | Include the preference in existing applicable data-subject access, export, anonymisation and Home Migration workflows | Access: returned by `GET /users/me` and shown on Profile. Export: no export workflow exists yet (`data-subject-rights.md`); the future-export requirement is recorded there. Anonymisation: cleared by user anonymisation (and its audit `fields_anonymised` list) and by managed-child anonymisation. Home Migration: added to the safe user profile allowlist (AC-73) |
| C-7 | Managed child-account restrictions enforced server-side | `PUT /users/me/country` refuses a managed-child session (403); child creation never sets it; anonymisation clears it (AC-69) |
| C-8 | The preference stays personal and independent of Home membership | One column on `users`; no Home key; no Home member or PCC view reads it (AC-71) |

**Outstanding items not previously covered (identified 14 Dec 2026):**

| # | Item | Proposed handling | Needs Owner decision? |
|---|---|---|---|
| O-1 | §21.15 proposed adding `country_code` to `audit_redaction`. That list is global by key name, and Driveway vehicles also use `country_code`, so adding it could change other modules' audit payloads | Not added. The preference is never written to any audit event (no profile-change audit, and registration audits do not include it), so there is nothing to redact | No (keeps other modules unchanged); noted for review |
| O-2 | Where the single authoritative dataset lives | `packages/shared-types/src/iso-3166-1.json` is the authority. The web imports it directly. The API runtime image cannot read `packages/`, so `mykhaya/countries.py` carries a Python copy, and `tests/test_country_dataset_consistency.py` fails on any difference. The API **test** image needs one added `COPY` of that file, following the `packages/design-tokens` colour-palette precedent; the runtime image is unchanged | Acknowledge the test-stage Dockerfile line |
| O-3 | PCC visibility | PCC user views do not show the preference (operational metadata only) | No |
| O-4 | A stored code that later leaves the ISO list | Treated as unset for search, shown as "Not set", replaceable; the database keeps it until changed | No |

**Evidence still needed from the Owner:**

- The `/status` JSON from the installed instance (the Batch 0 collector records it).
- Confirmation of the installed Photon version (country filtering needs 1.1.0 or later).
- Where the "recently improved PCC Location Services layout" lives (F-10).
- Running the Batch 0 collector and sharing its output file.

#### 21.13 Acceptance criteria (added)

| ID | Scenario |
|---|---|
| AC-53 | Typing at least the minimum length after a deliberate edit searches Photon once per debounce window. Opening, copying, reusing or focusing a prefilled field sends nothing. After "Type without suggestions" nothing is sent. With the feature or Photon off, zero provider calls and the legacy payload |
| AC-54 | Superseded requests are aborted; out-of-order responses never display; switching Home or closing the sheet discards results (extends AC-05) |
| AC-55 | Manual text saves without a selection in every state, including provider down, timeout, circuit open, rate-limited and opted out. Text is never lost |
| AC-56 | Previously used locations: Home-scoped; Personal Calendar, `view_all`, creator or attendee, child and declined rules; deleted events excluded; cross-Home IDs refused; an external share or a calendar shared from another Home gets nothing |
| AC-57 | Selecting a previous place rechecks visibility and issues a person- and Home-bound reference. A source deleted or hidden after listing is refused. A manual previous location saves as manual with no snapshot, coordinates or provider |
| AC-58 | Deduplication across repeated events, recurring series and exceptions; ranking order; the place label comes from the latest use; a Photon duplicate of a previous place is shown once |
| AC-59 | Previous locations work while Photon is disabled, unconfigured or unavailable. No external call ever carries historical locations |
| AC-60 | Country scope (revised): the person's preference is sent as `countrycode`; no preference means Worldwide and says so; a per-search country or Worldwide applies to that sheet only and leaves `users.country_code` unchanged; codes outside the canonical list are refused (422); holiday subscriptions, time zones and Home data are never read for this |
| AC-61 | "Show more" sends exactly one bounded request at or below the ceiling; never automatic; counted by the rate limits; PCC refuses values above the ceiling |
| AC-62 | Dataset freshness: Current, Aging, Stale and Unknown boundaries; a missing or garbled `/status` means Unknown; at most one `/status` request per 6 h; PCC reads cause zero provider calls; public status unaffected by age |
| AC-63 | Previous-location performance at 1k, 10k and 50k events: p95 within target, Home-bounded plan; Calendar list and save latency unchanged |
| AC-64 | Refresh script: lock, up-to-date exit, md5 mismatch, low disk, unsafe archive paths, version mismatch and validation failure with rollback are all exercised. The working dataset is never overwritten. History holds no query data |
| AC-65 | Recurrence location inherit, replace, clear and reset, copy, previous-event reuse and the D-8 rules are unchanged (AC-13 and AC-29 rerun) |
| AC-66 | Layout harness, both presentation families, Classic and seasonal themes, keyboard and screen reader, on-screen keyboard on a physical iPhone and Android |
| AC-67 | Migration `0143`: upgrade adds a nullable column with no default and no backfill (every existing user stays NULL; none becomes GB); the format check rejects non-`^[A-Z]{2}$`; the downgrade refuses while any preference exists, succeeds with `-x allow_country_preference_loss=true` or when none exist; downgrade and upgrade smoke pass on a used database |
| AC-68 | Registration stores a chosen country, or NULL when skipped, on every path: email/password, email/password with a Home invitation, Founding Beta (`beta=1` and Beta invitation), Apple and Google on the web, and native Apple and Google redemption. Requests from older clients without the field still succeed |
| AC-69 | Profile: `GET /users/me` returns `country_code`; `PUT /users/me/country` sets, changes and clears it; invalid, lowercase-only-normalised and unknown codes behave as specified; another user's value can never be changed; managed child sessions are refused (D-26) |
| AC-70 | `CountryPicker`: searchable by name and by code, Worldwide/Not now options where used, keyboard and screen-reader operation, 16 px text and 44 px targets, inline list inside sheets and forms; layout harness across all profiles |
| AC-71 | Independence: the preference is identical across every Home the person belongs to and survives joining, leaving or switching Homes; no Home member or PCC view shows another person's country |
| AC-72 | Isolation from other modules: Driveway, Budget, Meal Plans, billing and subscription eligibility, pricing and legal-document selection produce identical results with and without a country set (regression tests around their existing entry points) |
| AC-73 | Data lifecycle: user and managed-child anonymisation clear `country_code`; Home Migration carries it for newly created users and leaves matched existing users' values unchanged; no audit event contains it; backups include it with no change to backup handling |
| AC-74 | No device location, IP geolocation or `Accept-Language` country guess anywhere in the registration, profile or search code paths (code review plus negative tests that the default stays Worldwide without a preference) |

#### 21.14 Implementation batches (after approval; each independently testable, `dev` only, no commit without authorisation)

| Batch | Content | Depends on |
|---|---|---|
| 0 | Photon quality-check tool and fixtures; the Owner runs it; results recorded in §21.6 | — |
| 1 | Search backend: `lang`, `countrycode` scope, `more_available` and expanded request, parsing fix if F-3 is confirmed, availability fields, PCC setting fields and ceiling | 0, 1A |
| 2 | Previously used locations: shared visibility helper, two endpoints, ranking and deduplication, rate limit, performance fixtures | — |
| 3 | `LocationField` automatic autocomplete, previous locations, country line and picker, show more, opt-out, copy; web tests, layout fixtures, Playwright | 1, 1A, 2 |
| 4 | Dataset freshness record, PCC Dataset block, tests | `/status` shape |
| 5 | Refresh script, systemd units, operations doc, script tests | — |
| 1A | Country or region preference: canonical list and parity test, migration `0143`, `UserResponse` field, `PUT /users/me/country`, registration schema fields, anonymisation, Home Migration allowlist, audit redaction, `CountryPicker`, Profile and registration UI | — |
| 6 | In-place specification amendments (§21.3), data-model, authentication, monitoring and runbook docs, data-protection, data-retention and data-subject-rights notes, privacy and DPIA change notes | 1–5, 1A |

CP3 then runs the full local gates (§14 list, plus AC-53 to AC-74). CP4 presents changed files, before-and-after screenshots, tests, the Batch 0 comparison and the performance evidence, and lists what still needs live DEV acceptance. No deployment, merge or promotion without Owner authorisation.

#### 21.15 Personal Country or region preference (proposed; Owner direction 14 December 2026)

A reusable, user-level platform preference. Location Services is its **only** consumer in Release B.1. Driveway, Budget, Meal Plans, billing and subscription eligibility, regional pricing, legal-document assignment and every other module are unchanged and must not read it without a separate approved change.

**Basis (verified 14 Dec 2026):**

- `users` has profile fields (`display_name`, `timezone`, `birth_month`/`birth_day`/`birth_year`, avatar) but no country.
- The closest precedent is the birthday: a nullable column, `PUT /users/me/birthday`, returned in `UserResponse` and edited on Settings → Profile (`apps/web/app/settings/profile/page.tsx`).
- New accounts are created in four server paths:
  - `POST /auth/register`: email and password, including `invitation_token` and the Founding Beta `beta` and `beta_invitation_token` fields.
  - `POST /auth/apple/recovery/register` and `POST /auth/google/recovery/register`: web provider registration after the account-choice screen in `apps/web/app/login/page.tsx`.
  - `POST /auth/mobile/external/recovery/register`: native Apple and Google, through the same login page in the shell.
- Managed child users are created by `routers/children.py` and are out of scope (D-26).

**Data model:**

- `users.country_code`: `String(2)`, nullable, no server default, with `CHECK (country_code IS NULL OR country_code ~ '^[A-Z]{2}$')`.
- Membership in the canonical list is enforced by the API, not the database, so a future ISO change never breaks stored rows. A stored code that later leaves the list is treated as unset for search and shown as "Not set" until changed.
- Independent of Home membership: one value per person, the same in every Home.
- Migration `0143_user_country_code`: additive and nullable, **no backfill**, so no existing account is assigned a country (in particular not GB). Older API code ignores the extra column, so saved preferences survive any rollback; as for every schema-changing release, returning to older images also needs the database at their revision (§21.17, Application rollback). The downgrade refuses while any preference exists unless run with `-x allow_country_preference_loss=true`, which needs the Owner's documented approval (D-27 as amended by C-2).

**Canonical list (D-25):**

- All 249 officially assigned ISO 3166-1 alpha-2 codes, with English short names suited to a family audience (for example "United Kingdom", "Taiwan", "Palestine").
- One authoritative file, `packages/shared-types/src/iso-3166-1.json`, imported directly by the web. The API runtime image cannot read `packages/`, so `apps/api/mykhaya/countries.py` carries a Python copy, and `tests/test_country_dataset_consistency.py` fails on any difference (O-2).
- No new dependency.
- Labelled "Country or region" in the UI.
- Driveway's curated list is left as it is (scope). Any later convergence is a separate change.

**API (all additive):**

- `UserResponse.country_code: str | None`.
- `PUT /users/me/country` with `{country_code: str | null}`, adult sessions only (a managed child is refused with 403, D-26). The value is uppercased, validated against the canonical list (otherwise 422) and returns `UserResponse`. `null` clears it. It follows the birthday endpoint (no audit row, consistent with other self-service profile fields) and adds the existing per-user rate limit.
- The four registration request schemas gain an optional `country_code: str | None = None` with the same validation. An omitted or null value stores NULL. `StrictModel` already rejects unknown fields, so older clients that omit the field are unaffected.
- **Version compatibility (resolved before commit, 14 Dec 2026):**
  - `GET /public/signup-state` advertises `country_preference_supported: true`. Registration and the provider account-choice screens offer the field, and send `country_code`, only when that flag is present. An older API never sends the flag, so it never receives the field.
  - Profile shows the Country row, and calls `PUT /users/me/country`, only when `GET /users/me` includes `country_code`, which an older API omits.
  - Older clients that omit the field keep working against the new API.
  - Tests cover each direction. The public signup-state key-set guard (`test_beta_app_links.py`) lists the new flag explicitly.

**UI:**

- **`CountryPicker`** (new, `apps/web/components/country-picker.tsx`): the first shared searchable select.
  - A text input filters the list by name or code. The listbox is inline, not a popover, so it works inside FormSheets and with the on-screen keyboard.
  - It follows the accessible combobox pattern used by `LocationField`, with 16 px text and 44 px targets.
  - Optional leading options: "Not now" for registration and Profile, "Worldwide" for search.
  - It uses `FormField` for its label, hint and error. It is reused in registration, Profile and the Location field.
- **Registration (D-24):** one optional "Country or region" field below the name.
  - On `/register`, it covers email and password, Home invitations and both Founding Beta entry paths.
  - On the provider account-choice screen in `login/page.tsx`, it covers Apple and Google on the web and native redemption.
  - No value is preselected. The hint reads "Used to show nearby places first when you search for a location. You can change it in your profile."
  - Older native builds load the deployed web, so no native release is needed.
- **Profile:** an "Account details" row "Country or region: United Kingdom / Not set", with an inline edit using `CountryPicker` and Save, following the birthday row. Hidden for managed child sessions.
- **Location field:** "Searching in {country} · Change" or "Searching worldwide · Choose a country" (§21.6). This choice never calls `PUT /users/me/country`.

**Privacy and data lifecycle:**

- **Purpose and lawful use:** an optional preference to rank place search, stated where it is collected. It is never inferred from IP address, GPS or device location, nationality, private addresses, holiday subscriptions or Home data. No device location permission is introduced (`Permissions-Policy` unchanged).
- **Visibility:** the person, and (D-29, amended 14 Dec 2026) authorised PCC operators read-only on the user detail. Not shown to other Home members, in member lists, or on any public endpoint. It is sent to the private Photon only as the `countrycode` filter of a search the person makes.
- **Anonymisation:** user anonymisation (`_apply_user_anonymise`, and its audit `fields_anonymised` list) and managed-child anonymisation set it to NULL. `docs/security/data-retention.md` lists it.
- **Home Migration:** add `country_code` to `_safe_user`'s allowlist. Imported new users keep it. Matched existing users are untouched (existing behaviour). `docs/operations/home-migration.md` notes the field.
- **Account export (not yet implemented):** `docs/security/data-subject-rights.md` records that a future export must include it. Correction is self-service on Profile.
- **Audit redaction:** not changed (O-1). The preference is never written to an audit event, and the redaction list is global by key name, shared with Driveway's vehicle `country_code`.
- **Backups:** included automatically in the encrypted database backup; no change to backup handling.
- **Data protection inventory:** `docs/security/data-protection.md` lists it under account profile data. The DPIA and privacy notice are updated through the legal workflow.

**Docs updated with implementation (Batch 6):** `docs/architecture/data-model.md` (identity, already noted as proposed), `docs/architecture/authentication.md` (registration journeys collect an optional country), and the security and operations documents named above.

**Mandatory reading completed 14 Dec 2026, before implementation:** engineering-, backend-, database-, testing-, frontend-, mobile- and iOS engineering standards; design-system, visual-identity, components, accessibility, layout-and-navigation and forms; ADR 0012–0014; platform-control-centre, authentication, service-monitoring and public-status architecture; the service-monitoring, Home Migration and backup-and-restore runbooks; api-security, data-protection, data-retention, data-subject-rights, DPIA, threat model, security baseline and secure development lifecycle. No conflict with the design was found. Two adjustments came out of it: O-1 and O-2 in §21.12, and the managed-child anonymisation path (C-6).

#### 21.16 Batch 0 and Batch 1A implementation status (14 December 2026)

Implemented locally on `dev` (base `7fa55a85`). **Not committed, pushed or deployed.** Stopped after Batch 1A local validation, as directed.

**Batch 0: Photon quality comparison tools.** No provider configuration changed.

- `infrastructure/photon/photon_quality_check.py`: Owner-run, standard library only. It sends 43 public fixtures in five variants (limit 5/15, `countrycode`, `lang=en`), sequentially, with a timeout and no retries or redirects. It records `/status` and keeps only public geographic fields.
- `infrastructure/photon/quality-fixtures.json`: covers every §21.6 category.
- `infrastructure/photon/README.md`: how to run the tools.
- `mykhaya.tools.photon_quality_report`: run in the API environment. It feeds every recorded feature through MyKhaya's own `normalise_feature` and attributes each miss to `result_limit`, `geographic_context`, `language`, `mykhaya_parsing`, `not_returned` or `request_failed`.
- Tests: `infrastructure/tests/test_photon_quality_check.py` (fake local Photon) and `apps/api/tests/test_photon_quality_report.py`.
- **Baseline evidence is not yet available.** Agents cannot reach the private Photon, so the Owner runs the collector and shares the output. §21.6 is then completed from the report, before any setting changes.

**Batch 1A: personal Country or region preference (§21.15).**

- **Data:**
  - Migration `0143_user_country_code`: nullable `users.country_code` with a format check, no default and no backfill. The downgrade refuses over populated rows unless run with `-x allow_country_preference_loss=true`.
  - The authoritative dataset is `packages/shared-types/src/iso-3166-1.json` (249 codes, names, search aliases), exported as `@mykhaya/shared-types/countries`. The API copy is `mykhaya.countries`, checked by `test_country_dataset_consistency.py`. The API test image copies the JSON in (one `COPY` line in the Dockerfile's test stage).
- **API:**
  - `UserResponse.country_code` (null for managed-child sessions).
  - `PUT /users/me/country`: set, change or clear; adult sessions only; per-person rate limit; 422 for an unknown code or an extra field.
  - An optional `country_code` on `/auth/register` (covering invitations and the Founding Beta), Apple and Google web registration, and native provider redemption. It is set only on account creation.
  - User and managed-child anonymisation clear it, and the anonymisation audit lists the field.
  - Home Migration's safe profile carries it.
- **Web:**
  - `components/country-picker.tsx`: an accessible searchable combobox with an inline list and search by name, code or alias.
  - An optional "Country or region" field, with nothing preselected, on `/register` and on the shared provider account-choice screen (Apple and Google, web and native). It is sent only when chosen.
  - A Country or region row on Settings → Profile (edit, save, clear), hidden for managed children.
- **No other consumer:** `test_only_approved_modules_read_or_write_the_user_preference` restricts which modules may read or write the preference. Location search does not read it yet (Batch 1).

**Local validation on the final code (14 December 2026), before the local commit:**

| Check | Result |
|---|---|
| API gate in the isolated test stack (ruff, ruff format, mypy, full pytest) | Pass: 3,556 passed, 1 skipped, 0 failed |
| CI migration smoke on the used test database (`alembic downgrade base && alembic upgrade head`, migrator role) | Pass; head `0143_user_country_code` |
| Web: full vitest, typecheck (web, shared-types, api-client), ESLint, production build | Pass: 3,148 passed, 14 skipped, 0 failed; others clean |
| Layout harness (Chromium, 16 profiles) | Pass: 208 states, 0 failing |
| Infrastructure tests | Pass (60 skipped on Windows, as before) |
| Existing `social-registration-candidate.spec.ts` (Chromium) plus the harness's `verify_google.py` | 6 of 6 passed: Google, Apple and email registration; Founding Beta with Google, Apple and email; Google database verification passed |
| Country acceptance (temporary spec, removed): Chromium, desktop WebKit, iPhone 13 WebKit | 3 of 3 passed |

The country acceptance run:

- registers with a country (the request carries `GB`), verifies the email and signs in;
- reads `GB` from `GET /users/me`;
- checks the Country row appears above Birthday;
- changes the country to New Zealand by keyboard, then clears it, each confirmed by the API;
- checks the iPhone input renders at 16px or more, with no horizontal overflow.

Home invitation registration is covered by `test_signup_commercial_intent.py`, and Home Migration's identity reconciliation by `test_home_migration.py`. In the reconciliation test, a new account receives the migrated country, while matched existing accounts keep their own value or stay unset.

Fixes made during validation:

- Two new API tests were corrected (the guard pattern matched Driveway's vehicle field; a DDL-as-app-role test now records the operations).
- The Profile Country row was moved above Birthday, so the birthday's "Shared with your household" note no longer appears under it.
- The frontend/API country capability flag was added, and the public signup-state key-set guard updated for it.

Disposable-stack notes: the e2e seed lacks legal purpose assignments (a known harness gap), so they were added to the throwaway database only, without changing the seed's own settings. `run-e2e.ps1` needs PowerShell 7, so its steps were run as an equivalent shell script.

**Not yet done for Batch 1A:** physical iPhone and Android review (DoD; browser emulation is not device evidence), CI on a pushed SHA, and live DEV acceptance. All need Owner authorisation (commit, push, deploy).

#### 21.17 Release B.1 remaining application and operational improvements (14 December 2026)

**Owner direction, 14 December 2026.** Implemented locally on `dev` on base `3fb4522f` (Batch 1A was deployed to DEV by the Owner, with Profile confirmed on a physical iPhone). **Not committed, pushed or deployed.**

**CP0 rebaseline.**

- `dev` = `origin/dev` = `3fb4522f`, with a clean tree.
- The authoritative documents were read in full earlier in this session and are unchanged since, apart from this release's own edits.

**Conflicts introduced by the revised requirements, and their resolution:**

| # | Conflict | Resolution |
|---|---|---|
| R-1 | D-24 (optional) and C-1 (clear) contradicted the new mandatory, non-clearable preference | D-24 and D-28 amended in the register. `PUT /users/me/country` now refuses `null`. Anonymisation and Home Migration still clear or carry it. The column stays nullable for legacy, child, anonymised and migrated accounts |
| R-2 | Server-side enforcement against "no registration failures on supported older clients" | MyKhaya has no independently released clients. The native shells load the live web (ADR 0012/0014), so web and API ship together. The only "older client" is a registration page opened before a deployment: it receives a clear 422 ("…If you can't see that option, refresh this page"), recoverable by refreshing. The matrix below covers every pairing |
| R-3 | §21.15 self-only visibility against the PCC requirement | D-29 records the Owner's amendment |
| R-4 | "Existing application language preference" | None exists (no per-person language; the UI is English). `lang=en` is a fixed code constant (D-18) |
| R-5 | §11.2 checks are "read-only" against storing the dataset date | The check never changes provider state. It writes one MyKhaya diagnostic row (`PlatformSetting` `location_photon_dataset`), following the `record_provider_health` precedent (D-20) |
| R-6 | Recheck access when a selection reference is resolved | Places reused from a stored event (previously used locations, and previous-event reuse) now carry their source in the server-held reference; saving refuses it if the source event is no longer visible |
| R-7 | D-22 assumed a recurring PCC maintenance window. PCC overrides are one-off (5 minutes to 7 days) and have no recurrence | **Resolved (Owner, 14 December 2026).** D-22 amended: no recurring maintenance override is required. Normal monitoring is retained, and the existing one-off overrides remain available. Nothing is built |

**What was built:**

- **Mandatory country (Batch 1):**
  - All four account-creation handlers call `require_registration_country` first, for every path alike. It cannot become an account-discovery signal.
  - `GET /public/signup-state` adds `country_preference_required: true`.
  - The web shows the field as required (no "Not now"), with the Owner's wording, and checks it before sending, on `/register` and the provider account-choice screen.
  - Profile: change only; no Clear and no "Not set" option.
- **Existing-user reminder (Batch 1):**
  - Migration `0144_user_country_reminder` adds nullable `users.country_reminder_dismissed_at`.
  - `UserResponse.country_reminder_due` is true for an adult with no country and no dismissal. `POST /users/me/country-reminder/dismiss` is idempotent and adult-only.
  - The Home card (`CountryReminder`) offers "Choose country" (to Profile) and "Not now".
  - Anonymisation clears the dismissal too.
- **PCC visibility (Batch 2):** the user detail (Support roles and above) returns `country_code`, and Account Details shows "Country or region" by name, or "Not set". There is no write route.
- **Country-aware search (Batch 3):**
  - `search` takes `scope` (`preferred` | `country` | `worldwide`) and `country_code`. `preferred` uses the adult's own valid country, otherwise Worldwide.
  - The Photon adapter sends `countrycode` and `lang=en`. Searching never writes the profile.
  - `availability` reports `preferred_country`.
  - The field shows "Searching in {country} · Change" or "Searching worldwide · Choose a country". The search country can be changed (or set to Worldwide) for this event only. "Search worldwide" is offered when a country returns nothing.
- **Automatic autocomplete (Batch 4):**
  - "Search for a place" is gone. Suggestions follow a deliberate edit only, never a prefilled, copied or reused value.
  - It keeps the PCC minimum length and debounce, cancels superseded requests and ignores late answers.
  - The privacy note is shown on focus, before any automatic query.
  - "Type without suggestions" turns them off. Typed text is kept through any failure.
  - A chosen place stays until replaced. Change and Escape cancel the change.
- **Previously used locations (Batch 5):**
  - `POST …/locations/previous` and `…/previous/select` (§21.5) live in `mykhaya.location.previous`.
  - They use the Calendar visibility helper (`visible_event_filters`) shared with previous-event reuse, plus the exception-calendar privacy rule (F-11).
  - Results are bounded (500 + 500 candidates), deduplicated (place `ref`, or the folded manual label) and ranked, with LIKE wildcards escaped and declined events honoured.
  - Manual locations are text only. Places are reused by reference, with no provider call.
  - The PCC switch `previous_locations_enabled` defaults to on.
- **Expanded results (Batch 6):** `max_results + 1` is requested to detect more, and `expanded` makes one request at `max_results_expanded`. Both count against the same rate limits.
- **Relevance:** the postcode/locality display-name fallback (F-3) keeps results that were silently dropped. Relevance improvements are **not** declared accepted until the Owner's live Batch 0 evidence is available.
- **Dataset freshness (CP2):** `mykhaya.location.dataset`.
  - The `location.photon` scheduled check reads `/status` at most every 6 hours (bounded 4 KiB, no redirects, never raises).
  - PCC shows a Dataset card: Current up to 14 days, Aging 15–30, Stale over 30, Unknown without a reliable date, plus "not confirmed in the last day".
  - Opening PCC sends no request. The public status page is unaffected.
- **Photon refresh (CP2):** `infrastructure/photon/photon-refresh.sh` with its systemd units and example config; runbook in [photon-dataset-refresh.md](../operations/photon-dataset-refresh.md).

**Deployment, rollback and version compatibility:**

| Pairing | Behaviour |
|---|---|
| New web + new API | Country required on registration; all B.1 features |
| New web + Batch 1A API (rollback of the API only) | signup-state has `supported` but not `required`: the field is optional, as in Batch 1A. Profile works. The B.1 search fields are not sent (the web sends `scope` and `country_code` only when `availability` reports `preferred_country`; `expanded` only after "Show more places", which needs `more_available`). Previously used locations are not offered (`previous_locations` absent) |
| New web + Release B API | No country field (`supported` absent) and no Profile row (`country_code` absent). Search sends `{query}` only. No reminder (`country_reminder_due` absent) |
| Older web (open tab) + new API | Registration without a country gets the clear 422 above; refreshing loads the new page. Everything else is unchanged |
| Database | Migrations `0143` and `0144` are additive. As with every schema-changing release, a code-only rollback is not possible after `0144` (the previous image cannot locate the revision and readiness requires the exact head; [Release process](../operations/release-process.md)). See "Application rollback" below |
| Configuration | New optional `MYKHAYA_LOCATION_MAX_EXPANDED_RESULTS` (API only, default 15; in the service contract). The B.1 settings fields are stored in a separate `location_services_extensions` row; `location_services` keeps exactly the Release B shape, so a Batch 1A or Release B API keeps Photon configured with no re-save (resolves F-9) |

**Application rollback (final check 1):**

- Recovery follows the established policy: roll forward, or recover the verified pre-upgrade backup into a fresh database. A downgrade against live data is an emergency contingency that needs separate Owner approval, the confirmed revision, a verified backup and quiesced writers.
- If that approval is given, the path is non-destructive for everything except reminder dismissals:
  1. Turn on maintenance mode, stop the worker and scheduler, and take and verify a backup.
  2. Using the **B.1** image's `migrate` service (the previous image does not know `0144`), run `alembic downgrade 0143_user_country_code`. This drops only `users.country_reminder_dismissed_at`. Do not go below `0143`: its guard protects country preferences.
  3. Deploy the previous (`3fb4522f`) images. Their head is `0143`, so `migrate` is a no-op and readiness passes.
- Settings are preserved: `location_services` holds only Release B fields, so the previous API reads it unchanged. `location_services_extensions` and `location_photon_dataset` are ignored by older code and become active again after re-upgrading.
- Rehearsed on a disposable database (14 December 2026):
  - B.1 settings saved at `0144`.
  - Downgrade to `0143` with the B.1 code.
  - The `3fb4522f` `LocationServicesSettings` (taken from Git) parsed the stored row: Photon on, the same synthetic host and debounce.
  - A user's country survived. The dismissal column was gone.
  - Re-upgrading to `0144` restored the extension settings.
- Tests: `test_saved_settings_stay_loadable_by_the_previous_release` validates the stored row against a frozen copy of the Release B model (`extra="forbid"`). `test_a_save_without_the_new_fields_keeps_them` covers a save that omits the extension fields.

**Acceptance criteria added (AC-75 to AC-86):**

| ID | Scenario |
|---|---|
| AC-75 | Every self-registration path refuses a missing, null or blank country (422, nothing created, identical for new and existing emails) and stores a valid one; managed children are never asked |
| AC-76 | Registration screens require the field only when the API says so; against an older API they fall back to optional or hidden, and never send unknown fields |
| AC-77 | Profile changes but never clears a chosen country; the API refuses `null` |
| AC-78 | The reminder shows once to adults without a country, never to new registrations, children or older APIs; dismissal persists across devices; nothing is blocked |
| AC-79 | PCC shows the country read-only to authorised roles (Support and above); a read-only operator and consumer sessions are refused; no PCC write route exists; household and public responses never contain it |
| AC-80 | Search defaults to the person's country (Worldwide when unset); a per-search country or Worldwide never changes the profile; invalid codes are refused |
| AC-81 | Suggestions start only after a deliberate edit, after the privacy note; prefilled, copied or reused values never search; manual-only stops them; typed text survives failures |
| AC-82 | Previously used locations: recent and matching; manual and place; occurrence replacements; dedupe and ranking; Home-scoped; Personal Calendar and exception-calendar privacy; deleted events excluded; place reuse by reference with no provider call; a source deleted before save is refused |
| AC-83 | Five shown with "more" detected by one extra result; one explicit expanded request at or below both the PCC value and the deployment ceiling |
| AC-84 | Dataset freshness boundaries, Unknown on missing or garbled `/status`, at most one `/status` request per 6 h, never raising, and no provider request from PCC |
| AC-85 | Refresh script: lock, up-to-date, MD5 mismatch, unsafe or foreign archive entries, low disk, version mismatch, HTTP upstream, interrupted download (resumed next run), corrupt archive, disk full while extracting, a release that will not start, validation failure with rollback, rollback that stays unhealthy, and recovery on the next run; history has no search text |
| AC-86 | Recurrence location inheritance, replacement and clearing, copy and previous-event reuse are unchanged (existing location suites) |

**CP3 local validation (14 December 2026, before the final checks below):**

| Check | Result |
|---|---|
| API gate in the isolated test stack (ruff, format, mypy, full pytest) and the CI migration smoke (base ⇄ head `0144`) | Pass: 3,583 passed, 1 skipped, 0 failed; ruff, format and mypy clean; migration smoke down to base and back up to `0144`. An earlier run needed one Batch 0 report test updated, because F-3 now keeps postcode-only results |
| Web: full vitest, typecheck, ESLint, production build | 3,170 passed, 14 skipped, 0 failed; clean |
| Layout harness (16 profiles) | 224 states, 0 failing, including a new open-suggestions state with the longest names |
| Infrastructure tests | 414, OK (60 skipped on Windows), including 11 refresh-script tests run under bash with stand-in commands |
| Signed-in acceptance (disposable stack, synthetic Photon on the internal network inside a synthetic allowlist; scratch override, removed): Chromium and iPhone 13 WebKit | 2 of 2 passed. Covers: required country on registration; Profile change with no Clear; automatic suggestions scoped to GB in English; five shown, then one expanded request; Worldwide for one event; place saved by reference with no coordinates; previously used place reused with no provider request; the synthetic Photon received only `q`, `limit`, `lang` and `countrycode`, with no cookie or authorisation headers |
| Existing `social-registration-candidate.spec.ts` (updated to choose a country at each step), Chromium | 6 of 6 passed: Google, Apple and email registration; Founding Beta with Google, Apple and email |

Fixes found by validation:

- **iOS WebKit:** tapping a panel button did not focus it, so the list closed before the tap landed. Panel actions now keep focus in the field.
- **Refresh script:** an unexpected failure is recorded in the history (ERR trap), and kept releases are compared by file identity.
- The repository e2e specs `social-registration-candidate.spec.ts` and `onboarding.spec.ts` now choose a country, as the mandatory field requires.

**Final checks before commit (14 December 2026, Owner's conditions 1–7):**

| Check | Result |
|---|---|
| 1. Application rollback | Settings split into `location_services` (Release B shape) and `location_services_extensions`, so older APIs keep Photon configured with no re-save (F-9 resolved). Procedure and rehearsal under "Application rollback" above; [Release process](../operations/release-process.md) updated. The earlier "code-only rollback" wording was wrong for `0144` and is corrected |
| 2. Refresh script on Linux | Debian 13 container (bash 5.2, GNU tar 1.35, bzip2), no network, read-only root and repository: 18 of 18 tests, as root and as an unprivileged user. Plus a real disk-full extraction on a 2 MB filesystem: fails at `extract`, removes the partial release, never touches Photon. shellcheck 0.10.0 (`-S style`): clean. Fixed: an interrupted download now resumes on the next run and stale staging files are removed (previously each run left a partial dump behind) |
| 3. Maintenance scope | Tested (`test_the_weekly_photon_switch_only_ever_affects_the_location_row`): only the Location Services row changes, core services stay Operational, and the overall banner is at most "Partial service disruption" (never Major Outage). A Maintenance override shows the generic "Scheduled maintenance in progress" banner; Suppress shows nothing. No recurring window is needed (R-7 resolved; D-22 amended) |
| 4. PCC layout | Rendered from a production build with synthetic data at 1440, 1280 and 834 px: no horizontal overflow, no page errors; uses `CcPage`, `CcPageHeader`, `CcSection`, `CcCard`, `CcBadge`, `CcField` and `CcTable`. Fixed: the two switches used an unstyled `cc-checkbox` class (inherited from Release B) and rendered as oversized boxes; they now use the existing `CcToggle` (given an optional controlled `checked`) |
| 5. Diff review | Every changed file accounted for; no generated files staged; removed test assertions are either replaced by the new behaviour (mandatory, non-clearable country; automatic search) or restored (minimum-length status, combobox ARIA, the Profile field error) |
| 6. Registration journeys | Missing country refused (422, nothing created) on email registration, Apple and Google recovery registration and native external registration; legacy users without a country still sign in; managed children are never asked and are refused the endpoints |
| 7. Boundaries | No new network exposure, no Photon host access from MyKhaya, no Geoapify, no device location; DEV/PROD configuration unchanged apart from the optional `MYKHAYA_LOCATION_MAX_EXPANDED_RESULTS` |
| Final gates | API (isolated stack): 3,590 passed, 1 skipped, 0 failed; ruff, format and mypy clean; CI migration smoke down to base and back to `0144`. Web: 3,170 passed, 14 skipped; ESLint, typecheck and build clean. Layout harness: 224 states, 0 failing. Infrastructure: 421 OK (60 skipped on Windows) |

Pre-existing PCC layout findings, not changed: the Usage table wraps its date and "Failed" headings at 1280 px, and the "Private Photon server" fieldset has the browser's default border (as on the Incidents pages).

**Still open:** adding shellcheck to CI (run locally only); the Owner's live Batch 0 comparison (relevance acceptance); confirmation of the installed Photon `/status` field (the reader accepts `import_date`, `data_date` or `date`, and is otherwise Unknown); physical iPhone and Android checks; DEV acceptance; the one-time Photon layout step and timer installation on the Photon host.

#### 21.18 Release B.1.1: suggestion panel position (Owner direction, 15 December 2026)

**Status:** implemented and validated locally on base `51e99b65`. The Owner approved committing it and pushing it to `dev` on 15 December 2026 (`25191c43`, `d31f9375`), and deployed it to DEV the same day. **It failed physical-device acceptance; see §21.19.** Not deployed to PROD. No native application version change.

**Root cause.** The note, status, results and actions were ordinary rows of the form, under the input, inside the sheet's scrolling body. Nothing compared their height (about 750 to 1,100 px with long names) with the room left above the footer and the keyboard. Measured in the event editor before the change, with a simulated keyboard on phones and Duo, no suggestion was fully visible at 10 of 11 sizes, in Chromium and WebKit, including tablet and desktop.

**Classification:** a shared component (`LocationField`), used only in the Calendar event editor. No breakpoints, API, request, setting, dependency or shared sheet change.

**Behaviour:**

- The panel is an absolutely positioned child of the input's wrapper, inside the sheet. It is always as wide as the input, scrolls with it, and stays in the dialog's focus order. There is no portal.
- `location-panel-position.ts` measures the visible part of the sheet's body (between header and footer, within the visual viewport) and sets the direction and maximum height:
  - below when there are at least 240 px there, otherwise whichever side has more. **[Amended, §21.19 and §21.20]** On a mobile layout, above whenever a suggestion fits there, whether or not a keyboard is detected;
  - at most 360 px tall, and never past the visible body, so the sheet cannot clip it.
- It measures again when the sheet scrolls, the keyboard opens or closes, or the screen rotates. It writes to the DOM and holds no React state, so moving the panel cannot send a request.
- On opening, and when the keyboard or screen size changes, the sheet's own body scrolls just far enough to give the input a usable side. It never does so while the person is scrolling.
- The panel scrolls on its own, with soft edges where there is more. New text shows its results from the top, and the arrow keys keep the current option in view.
- **Privacy note:** the approved wording is unchanged. It leads the panel until something has been searched, then follows the results.
- The result count is announced to screen readers, not shown beside the results.
- **Putting suggestions away without choosing.** The typed text, any place already chosen and the event draft are always kept:
  - "Hide", a 44 px button inside the input's right edge, always in view while suggestions are open;
  - Escape, from the field or any control in the panel;
  - moving focus elsewhere. Android's Back does this while the field has focus (`useNativeBackButton` blurs an editable field before it closes a sheet);
  - pressing the dimmed area outside the sheet. That press only puts the suggestions away; the next one closes the sheet, as everywhere else.
- **Compliance:** the panel uses existing tokens only, and the border and raised shadow of the app's existing anchored menu (`.account-menu`). No Capacitor or user-agent checks, native code, plugin, safe-area or native-layout-class change (ADRs 0012 to 0014; iOS Engineering Standards §1 and §4).

**Landscape exception (D-30, Owner approved 15 December 2026).** On a phone in landscape with the keyboard open, the shared sheet leaves its body about 35 px, less than the input. The event sheet's header and Save/Cancel footer are then hidden while suggestions are open.

- **Scope.** All of these must hold:
  - the Calendar location suggestions are open;
  - the screen is wider than it is tall;
  - less than 140 px would be left beside the header and footer.

  A pinch-zoom is not counted as a keyboard. It is one CSS rule behind an attribute that only `location-panel-position.ts` sets. `BottomSheet` is unchanged, and `styles-location-panel-scope.test.ts` pins this.
- **Return.** The header and footer come back when a location is selected, the suggestions are put away in any of the ways above, the keyboard closes, focus leaves the field, or the device rotates to a layout with room.

**Existing defects fixed, because they affected the panel:**

- Escape in the suggestions closed the whole event sheet and lost the draft. React and the sheet both listen on `document` in Next, so stopping React's propagation was not enough. The same fix is in `CountryPicker`.
- After choosing a search country, focus was lost, which closes a phone's keyboard. It now returns to the location field.

**Recorded for future consideration, not changed (Owner, 15 December 2026).** With the keyboard open on a phone in landscape, every other form in the shared `BottomSheet`, and the event editor's other fields, has the same lack of room: the header and footer leave about 35 px. Measured with the layout harness on Copy Event, the country picker and the shared form primitives. It needs its own decision on the shared sheet, and is outside Location Services.

| ID | Scenario |
|---|---|
| AC-87 | With the keyboard open, at least one suggestion and the whole input are visible on every supported size; nothing is behind the keyboard or the footer |
| AC-88 | The panel opens below with enough room, otherwise on the larger side, and is placed again on keyboard, scroll, rotation and resize |
| AC-89 | Moving, scrolling or resizing the panel sends no request, chooses nothing and does not scroll the sheet |
| AC-90 | The privacy note is visible before the first automatic search |
| AC-91 | Escape closes the country list, then the suggestions, and never the sheet |
| AC-92 | The header and footer are hidden only under all three D-30 conditions. Never in portrait, in landscape with room, under pinch-zoom, for another field of the event editor, or for another sheet |
| AC-93 | The header and footer return on selection, Hide, Escape, keyboard closing, focus leaving the field, rotation to a layout with room, and an outside press. The event draft is kept each time |
| AC-94 | Suggestions can always be put away by touch, by keyboard and with Android's Back, without choosing a location or losing the draft |
| AC-95 | Typed text saves as typed, with no place attached, when suggestions were shown, none were found or the provider is unavailable, including with one press of Save while suggestions are open |
| AC-96 | `CountryPicker` behaves as before in registration (email, Apple, Google and Founding Beta) and Profile. It keeps only the Escape that closes its own open list |

**Validation (local, 15 December 2026).** Simulated keyboards and safe areas; this is not device evidence.

| Check | Result |
|---|---|
| Unit tests, ESLint, typecheck, production build | 3,193 passed, 14 skipped, 0 failed (23 new); clean |
| Layout harness (19 profiles) | 314 states, 0 failing; 18 inspector self-tests, 0 failing (5 new) |
| `e2e/location-suggestions-panel.spec.ts`: the real Calendar page with mocked API, in Chromium, desktop WebKit and iPhone 13 WebKit | 102 of 102 passed. Nine sizes from 320 px to desktop, Classic and Christmas; add and edit; rotation; keyboard opening and closing; no results; unavailable; Show more places; country change; Escape; each D-30 return path; outside press; typed text saved in each state |
| `CountryPicker` consumers (email, Apple, Google and Founding Beta registration, Profile) | Unit suites: 229 passed. `social-registration-candidate.spec.ts` on a disposable stack, Chromium: 6 of 6 (email, Google and Apple, each also as Founding Beta). The stack's seed assigns no legal documents (known gap), so they were assigned for the run; no repository change |
| Signed-in responsive audit, full, 11 viewports, disposable stack with a synthetic account | 1,177 rows: 1,026 pass, 90 fail, 61 not tested. The unchanged baseline `51e99b65` on the same stack gave the same result for **every row**: no new failures. The audit does not open the suggestions; the harness and the spec above cover those |

**Audit failures and untested states that already existed, not changed:** recorded as separate technical debt in [Known test debt](../engineering/test-debt.md#signed-in-responsive-audit-existing-failures-and-untested-states-recorded-2026-12-15). None is in Location Services.

**Still open:** physical iPhone (small and large, portrait and landscape), iPhone Duo (outer and inner), Android phone, and both native shells, with the real keyboard, VoiceOver and TalkBack.

#### 21.19 Release B.1.1 physical-device acceptance failure and correction (15 December 2026)

**Status:** **Release B.1.1 is not accepted. Physical-device acceptance is outstanding.** The correction was pushed to `dev` as `162d64ca` and deployed to DEV on 15 December 2026. **It failed physical-device acceptance again; §21.20 replaces its placement rule.** Acceptance needs the Owner's successful tests on physical iPhones and the Duo.

**Observed by the Owner:**

| Device | Result |
|---|---|
| Standard iPhone | Suggestions below the field, covered by the Save/Cancel footer; no Hide button; looks like the previous implementation |
| iPhone Duo | New panel and Hide button present, but the panel opened downwards, behind the keyboard's accessory bar, with usable space above the field |

**Standard iPhone: an older frontend, not a layout fault.** Confirmed:

- DEV serves the web build of `d31f9375` (built 14:38 UTC). Its Calendar script and stylesheet contain the panel and the Hide button.
- The Hide button and the panel are always rendered together, so suggestions without Hide cannot come from that build.
- Add event and Edit event use the same `EventForm` and `LocationField`.
- It is not stale HTTP or service worker caching on the server's part: pages are sent `no-store`, scripts and styles have content-hashed names, and the native shells never register the service worker.

Not confirmed: how that phone came to run older code. Two explanations fit. The app may have been resumed with Calendar already loaded before the deployment, since nothing reloads an open page when a new build is deployed (Next reloads only when the person moves to another page). Or it may have been the PROD app, which has the earlier Release B field. Settings, About shows the web commit a device is running and its environment. No cache or version change was made.

**Duo: two faults in the placement rule.**

1. It chose a side only by measured space. If the WebView has not told the page about the keyboard, the space below looks large although the keyboard covers it.
2. Even with a correct measurement, it could scroll the sheet to open downwards while a keyboard was open.

The first reproduces what the Owner saw. With a longer form and an unreported keyboard, B.1.1 opened downwards behind the accessory bar with about 100 to 260 px free above the field. In a sweep of 162 combinations (screen, editor, keyboard height, scroll position, kind of report), the keyboard covered the panel only when it was unreported. **That the Duo's WKWebView really did not report it is inferred from this, not measured on the device.** There is no Capacitor keyboard plugin in either shell; `visualViewport` is the only source, for this panel and for `BottomSheet`.

**Why 102 browser tests and 314 layout states passed:**

- The simulated keyboard always reported its full height to the page, at once, with no accessory bar and no movement of the page.
- The checks then measured against that same reported value, so they could not disagree with the code.
- The browser tests used a short form that could not scroll far enough to open downwards. No check required an upward opening with a keyboard open.

**Correction:**

- A keyboard counts as open when the visual viewport reports one or, on a touch screen, whenever the panel is open, because the panel needs the field to have focus.
- With a keyboard open, the panel opens above whenever 96 px or more is there (one group heading and one suggestion), floating over the earlier fields. The sheet scrolls to make that room if needed. With a mouse and no keyboard nothing changes.
- A touch screen can have no on-screen keyboard: a tablet with a physical keyboard, or a keyboard put away while the field keeps focus. The panel then still opens above and is at most 240 px tall, with the header and footer in place. When the field loses focus, as with iOS's Done, the panel closes. Typed text and the draft are kept.
- If the keyboard is unreported, the input is never moved further down than one suggestion needs, and the panel is at most 240 px tall, so it stays on screen if iOS moves the page.
- Under the landscape exception (D-30) there is no footer between the panel and the keyboard, so up to 56 px is left for the accessory bar once the input and one suggestion have their room. On a small phone in landscape little or none is left.
- `BottomSheet`, other forms, the API, search, dependencies and native code are unchanged.

**Keyboard readings (development builds only). [Removed on 16 December 2026 at the Owner's direction, with AC-101: see §21.22.]** About had a "Keyboard readings" switch, off by default. When on, it draws over the location suggestions: the web commit, layout and visual viewport sizes, the positions of the sheet body, footer, input and panel, the last six viewport events, and a dashed line where the page believes the visible area ends. A gap between that line and the real keyboard on a screenshot shows a misreport. It contains no typed text, results or personal data, and stores and sends nothing. A stable build can neither show nor enable it: checked on a real stable build with the switch already stored as on. The PROD release script and workflow build the stable channel.

| ID | Scenario |
|---|---|
| AC-97 | On a touch screen with the keyboard open, the suggestions open above the input whenever one suggestion fits there, in both Add event and Edit event |
| AC-98 | AC-97 holds when the keyboard is reported fully, without its accessory bar, not at all, or with the page moved, and for short, long and already scrolled forms |
| AC-99 | The panel floats over the fields before it and never moves the rest of the form |
| AC-100 | With a mouse and no on-screen keyboard, the panel still opens below when there is room |
| AC-101 | Keyboard readings cannot appear in a stable build and never contain typed text or results |
| AC-102 | On a touch tablet with a physical keyboard, and after the on-screen keyboard is put away, the suggestions, Save and the draft stay usable |

**Validation (local, 15 December 2026). Simulated keyboards; not device evidence.**

| Check | Result |
|---|---|
| New device-condition tests, first version, on unchanged B.1.1 (Chromium and iPhone 13 WebKit) | 16 of 64 failed: every case with an unreported keyboard, and no other |
| `e2e/location-suggestions-panel.spec.ts` with the correction, in Chromium, desktop WebKit and iPhone 13 WebKit | 422 passed, 1 skipped (a mouse test on a touch profile), 0 failed. Includes 288 device-condition cases: four iPhone and Duo screens, Add and Edit, three form states, four kinds of keyboard report, measured against a separately drawn keyboard and bar. Also tablets with a physical keyboard in both orientations, and keyboard dismissal on phones, the Duo and a tablet |
| Layout harness, now requiring an upward opening with a keyboard | 314 states, 0 failing; 18 inspector self-tests, 0 failing |
| Unit tests, ESLint, typecheck, production build | 3,200 passed, 14 skipped, 0 failed; clean |

**Outstanding: physical-device acceptance** on a standard iPhone and both Duo screens, in Add event and Edit event, portrait and landscape, with a reading from the Duo to confirm or correct the inferred cause. If the Duo does not report its keyboard, the footer of every form in `BottomSheet` would also sit behind it there; that would need its own decision.

#### 21.20 Second physical-device acceptance failure: upwards first on mobile (15 December 2026)

**Status:** **Release B.1.1 is not accepted. Physical-device acceptance is outstanding.** The correction below was pushed to `dev` as `64c7b750` on 15 December 2026, with the Quality and Security workflows passing. The Owner reports that the suggestions now open upwards on physical devices, and asked for more compact suggestions (§21.21). Passing browser tests is not acceptance. The DEV keyboard readings stay until physical-device acceptance is complete. **[Amended: removed, §21.22.]**

**Observed by the Owner, after `162d64ca` was deployed to DEV:** on the standard iPhone and the Duo, the floating panel and the Hide button appeared, but the panel opened downwards with considerable visible space above the field.

**Why the previous correction did not work.** The real `162d64ca` code was run in 180 combinations of screen, editor, form length and keyboard report, and then against the new tests below. It had three ways to open downwards with room above:

1. **Opening upwards still depended on detection.** It needed the visual viewport to report a keyboard or `(pointer: coarse)` to match. With neither, it behaved exactly as before. All 27 downward openings in the sweep were this case.
2. **The device's own scroll was not corrected.** Room was made only when the panel opened or the viewport changed size. When the device scrolls the focused field near the top of the sheet's body after that, less than 96 px is left there and the panel turned downwards and stayed. This needs no failed detection at all. The sheet's header is above that point, so the screen still shows space above the field.
3. **A wrong page offset was believed.** A visual viewport offset that did not match the sheet's position removed the room above.

**Not established:** which of these happened on the two devices. Both screens could also have been running the previous build, `d31f9375`, which has the same panel and Hide button and opens downwards: DEV was confirmed to serve `162d64ca`, but nothing reloads an app that is already open. Only the web commit in About, or a keyboard reading, can tell. The correction does not depend on the answer, except that the device must be running it.

**CSS, stacking and sheet boundaries** were checked and are not a cause. `data-placement="above"` is the only selector that overrides the default position and nothing else overrides it, the panel is inside the sheet's scrolling body, and it is limited to that body's height.

**Correction (`location-panel-position.ts` only):**

- **Mobile layouts open upwards by default**, whenever 96 px (a group heading and one suggestion) is there. Keyboard detection has no part in the decision.
- A mobile layout is any one of: the native app (`isNativeShell()`), a page at most 800 px wide (the shared phone form width), or a touch screen. No single wrong answer turns it off.
- The sheet scrolls to give the panel as much room above as it can use, up to 360 px, with the input in view. It does so again when the person types, and when the device rather than the person scrolls the sheet. A person's own scroll is left alone until they type.
- The panel opens below only if a suggestion does not fit above and does fit below in space known to be usable. While no keyboard is reported, the lower half of the screen never counts as usable.
- If a suggestion fits on neither side, the larger side is used, upwards when equal, inside the sheet's body, and the panel scrolls. On a phone in landscape the D-30 exception still applies. No new sheet behaviour.
- A page offset that would leave no room above the input being typed in is ignored in favour of the sheet's own top.
- While no keyboard is reported, the panel and the input together fit in half the screen, so the panel stays on screen if the device moves the page. This replaces the 240 px limit.
- Desktop (a mouse, wider than 800 px, not the app) is unchanged. A desktop browser window at most 800 px wide shows the mobile layout and opens upwards.
- `LocationField`, styles, `BottomSheet`, global keyboard handling, other forms, the API, Photon, PCC, dependencies and native code are unchanged.

**Why the previous tests passed:** they varied what the keyboard reported, but always with a working touch screen, and always with the device scrolling the field down to just above the keyboard, never up to the top of the sheet.

| ID | Scenario |
|---|---|
| AC-103 | On a mobile layout the suggestions open above the input whenever one fits there, with no touch screen detected, the keyboard unreported or partly reported, or a wrong page offset |
| AC-104 | If the device scrolls the field to the top of the sheet, the suggestions still open above it, before and after typing |
| AC-105 | The results scroll on their own, without moving the sheet, the field's focus or its text |
| AC-106 | On desktop the direction still follows the room there is |
| AC-107 | Making room moves the form at most once when typing starts, then not again while typing or as results arrive. It never takes focus, and a person's own drag stays where they left it until they type |

AC-97 and AC-98 now hold without "with the keyboard open".

**Validation (local, 15 December 2026). Simulated devices; not device evidence.**

| Check | Result |
|---|---|
| 32 new tests (four iPhone and Duo screens, Add and Edit, four kinds of wrong detection or device scroll) on unchanged `162d64ca`, iPhone 13 WebKit | 31 of 32 failed |
| `e2e/location-suggestions-panel.spec.ts` with the correction, in Chromium, desktop WebKit and iPhone 13 WebKit | 518 passed, 1 skipped (a mouse test on a touch profile), 0 failed; includes the 32 new tests in each browser |
| AC-107, added afterwards: four screens, keyboard reported and unreported, in the same three browsers. The drag uses real touch events in Chromium and is simulated in WebKit | 24 passed, 0 failed |
| Layout harness | 314 states, 0 failing; 18 inspector self-tests, 0 failing |
| Unit tests, ESLint, typecheck, production build | 3,206 passed, 14 skipped, 0 failed; clean |

**Outstanding: physical-device acceptance** on a standard iPhone and both Duo screens, in Add event and Edit event, portrait and landscape, after confirming in About that the device is running the corrected web commit.

#### 21.21 Compact suggestion rows (Owner direction, 15 December 2026)

**Status:** implemented and validated locally on base `64c7b750`. The Owner approved committing it and pushing it to `dev` on 15 December 2026. Not deployed. Physical-device acceptance of Release B.1.1 is outstanding.

**Classification:** a shared component (`LocationField`), used only in the Calendar event editor. The same rows on mobile, tablet and desktop; no breakpoints.

**Why:** two group headings, row padding and wrapped addresses used up the panel. With the keyboard open the Duo's inner screen has about 194 px for it, and an iPad in landscape about 174 px.

**Behaviour:**

- Rows are at least 44 px tall, with less padding and a thin line between them. They grow with their text. Text sizes are unchanged (name `--font-body`, details `--font-small`) and follow the person's own text size.
- Addresses are always shown in full and wrap where needed. "Approximate area" is unchanged.
- There are no headings. Previously used locations have the history icon and "Previously used · …" in their second line, the wording the event title suggestions already use. New places have the map pin.
- Each group is a real labelled group for screen readers ("Previously used", "Suggested places"). The earlier headings were not linked to their options. Arrow keys still run through both groups in order.
- Unchanged: placement and keyboard behaviour (§21.20), search, limits, the privacy note, the OpenStreetMap credit, Show more places, the search country, Type without suggestions, global typography, shared form styles and the native web views.

**Complete suggestions visible with the keyboard open (simulated; one previous location and five places with long addresses):**

| Screen | Before | After |
|---|---|---|
| iPhone 320 × 568 | 1 | 1 |
| iPhone 375 × 667 | 2 | 3 |
| iPhone 393 × 852 | 4 | 5 |
| iPhone 430 × 932, Android 412 × 915 | 5 | 6 |
| Duo outer 512 × 740 | 3 | 4 |
| Duo inner 900 × 740 | 2 | 4 |
| iPad landscape 1180 × 820 | 2 | 3 |
| iPad portrait 820 × 1180, Android tablet 800 × 1280 | 6 | 6 |

**Known limit, accepted by the Owner for now:** on a 320 px phone with text at 150% and the keyboard open, the sheet's header and wrapped footer leave the panel no usable room. It was the same before. Hiding the header and footer there would extend D-30 to portrait, which needs its own approval.

| ID | Scenario |
|---|---|
| AC-108 | Every suggestion is at least 44 px tall and shows its whole name and address, at the normal text size and at 150% |
| AC-109 | Previously used locations and new places can be told apart by sight, by text and by screen-reader group |
| AC-110 | Text sizes are the shared ones and grow with the person's text size |
| AC-111 | With the keyboard open, at least the number of suggestions in the table above is visible |
| AC-112 | Show more places, changing the search country and Type without suggestions can be reached and tapped with the keyboard open, except in the known limit above |

**Validation (local, 15 December 2026). Simulated devices; not device evidence.**

| Check | Result |
|---|---|
| `e2e/location-suggestions-panel.spec.ts`, in Chromium, desktop WebKit and iPhone 13 WebKit, Classic and Christmas | 602 passed, 1 skipped (a mouse test on a touch profile), 0 failed; includes 60 new row tests |
| The AC-107 scroll test failed intermittently: its form could already be at the end, with nothing left to drag. A test fault, not a product one; the form now has room | 240 of 240 repeats passed after the fix |
| Layout harness | 314 states, 0 failing; 18 inspector self-tests, 0 failing |
| Unit tests, ESLint, typecheck, production build | 3,207 passed, 14 skipped, 0 failed; clean |

**Separate and open: text that looks too large on the Duo's inner screen and iPad.** In simulated browsers the event form has the same CSS sizes on every phone, Duo and tablet profile. That does not rule out native rendering, viewport scaling or text autosizing, which those browsers do not reproduce. No page sets `text-size-adjust`. It is not part of this change.

The DEV readings in §21.22 are for collecting that evidence.

#### 21.22 DEV readings: text size and scaling (Owner approved, 15 December 2026; removed, 16 December 2026)

**Removed.** The readings did their job: they showed that the web view enlarged text ([Responsive forms](../design/responsive-forms.md#text-size)). At the Owner's direction the About switch, overlays, measuring code and their tests were removed on 16 December 2026. AC-101 and AC-113 to AC-116 no longer apply. The correction they led to, the panel's placement and all its regression tests remain. The rest of this section is the record of what they were.

**Status:** implemented and validated locally. The Owner approved pushing it to `dev` on 15 December 2026, as its own commit. Not deployed. Device readings have since been taken on the Duo's inner screen and show that the web view enlarges text: see [Responsive forms](../design/responsive-forms.md#text-size).

**Purpose:** evidence for the separate text-size investigation (§21.21). This adds measurements only. It changes no typography and fixes nothing.

The "Keyboard readings" switch (§21.19) now also shows the lines below, in two parts so that a measurement is never mistaken for a conclusion.

| Part | Line | Meaning |
|---|---|---|
| MEASURED | `pixel ratio`, `root` | Device pixel ratio, and the page's root text size |
| MEASURED | `label`, `field`, `name`, `detail` | The field's label, the field, and a suggestion's name and second line. `css` is the computed text size and line height, `drawn` the height of the first line of text as drawn, `box` the element's height. A field's own text cannot be measured, so its `drawn` is `-` |
| INFERRED | `panel x…`, `page x…` | How much larger a hidden sample is drawn with the page's own setting than with `-webkit-text-size-adjust: none`, at the panel's width and at the page's |
| INFERRED | the last line | "web view seems to enlarge text" from x1.03, "no enlargement seen", or "cannot tell here" where the web view cannot refuse the adjustment |

**Reading it:** the inference is about a sample, not the app's own text. "No enlargement seen" is not proof: compare `drawn` for the same line between two screens as well. Neither shows physical size on the glass, or a device setting such as Display Zoom, except as a smaller `screen` size.

**Limits kept from §21.19:** development builds only, off by default, sizes only, no typed text or results, nothing stored but the switch, nothing sent. The samples are invisible, outside the app's own content and hidden from screen readers, and are removed when the suggestions close. Only the readings' own sample and text set `text-size-adjust`; the app and the person's text size settings are untouched. The readings are temporary and stay until physical-device acceptance is complete.

| ID | Scenario |
|---|---|
| AC-113 | Measured values and the inference are shown apart and labelled |
| AC-114 | Enlarged text is reported when the browser really enlarges it, and no conclusion is drawn where it cannot be tested |
| AC-115 | With the readings on, every text size, line height, position and size in the event sheet is the same as with them off |
| AC-116 | AC-101 holds for the new readings |

**Validation (local, 15 December 2026). Simulated devices; not device evidence.**

| Check | Result |
|---|---|
| `e2e/location-suggestions-panel.spec.ts`, in Chromium, desktop WebKit and iPhone 13 WebKit | 606 passed, 3 skipped (tests for another input type or engine), 0 failed. The readout was then moved clear of the status bar, and the readings tests run again: 7 passed, 2 skipped |
| Text enlargement forced to 125% in Chromium | Reported as x1.25; x1.00 without it. Desktop WebKit cannot refuse the adjustment and says "cannot tell here", so the iOS result can only come from a device |
| Stable (production channel) build with the switch already stored as on | No switch, readout or samples in any of the three browsers, and no commit in the bundle |
| Unit tests, ESLint, typecheck, production build | 3,211 passed, 14 skipped, 0 failed; clean. Layout harness: 314 states, 0 failing |

**Extended, 16 December 2026:** the same switch now also measures any open form sheet, without the suggestions or the keyboard. That belongs to a separate workstream: [Responsive forms](../design/responsive-forms.md). The location readings above gain one line, `text adjust`, and their sample now sits inside the sheet, as the suggestions do. That workstream then made the sheet refuse the enlargement (CP2), so the suggestions keep the sizes in §21.21, and its wide event form moves the Location field without changing how the suggestions behave.
