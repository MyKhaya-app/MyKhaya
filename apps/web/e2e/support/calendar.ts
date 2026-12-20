import type { Page, Route } from "@playwright/test";

// The real Calendar page with every API answer mocked, for the specs that open
// its Add and Edit event sheets. Nothing reaches a server.

const json = (route: Route, body: unknown, status = 200) =>
  route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });

const OSM = [{ text: "© OpenStreetMap contributors", url: "https://www.openstreetmap.org/copyright" }];
const GB = { code: "GB", name: "United Kingdom" };
const USER = {
  id: "u1", email: "megan@example.com", display_name: "Megan", email_verified: true, birth_month: null,
  birth_day: null, birth_year: null, avatar_version: null, principal_type: "adult",
};
const HOME = {
  id: "home-1", name: "Test Home", role: "owner", relationship: "home_admin", permission_profile: "full",
  capabilities: ["members.invite", "calendar.create", "calendar.edit_all", "calendar.delete", "household.manage_routines", "household.manage_reminders"],
  member_count: 1, child_login_code: "ABC123",
};
const usage = { count: 1, limit: null, over_limit: false };

function place(index: number) {
  return {
    reference: `ref-${index}`,
    name: `Riverside Community Leisure Centre ${index}`,
    address: `${index} Long Meadow Lane, Little Hadham, Hertfordshire SG11 2AB, United Kingdom`,
    country: "United Kingdom", precision: index === 5 ? "approximate" : "exact", latitude: 53.8, longitude: -1.55,
  };
}

export type Outcome = "results" | "none" | "unavailable";

export async function mock(page: Page, { theme = "classic", outcome = "results" as Outcome, members = [] as Record<string, unknown>[], event: changes = {} as Record<string, unknown>, features = ["calendar", "location_search", "app_themes"], answer = (() => undefined) as (path: string, method: string) => unknown } = {}) {
  const searches: URL[] = [];
  const bodies: Record<string, unknown>[] = [];
  const saved: Record<string, unknown>[] = [];
  const at = new Date();
  at.setUTCHours(12, 0, 0, 0);
  const event = {
    occurrence_id: "occ-1", event_id: "occ-1", calendar_id: "cal-1", title: "Swimming lesson",
    start_at: at.toISOString(), end_at: new Date(at.getTime() + 3_600_000).toISOString(), is_all_day: false,
    timezone: "UTC", description: null, location_text: null, label: null, calendar_color: "teal", member_ids: [],
    recurrence: "none", reminder_minutes: null, created_by: "u1", updated_at: at.toISOString(), ...changes,
  };
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname.replace(/^\/api\/v1/, "");
    const answered = answer(path, route.request().method());
    if (answered !== undefined) return json(route, answered);
    if (path === "/users/me") return json(route, USER);
    if (path === "/users/me/appearance") {
      return json(route, {
        seasonal_themes_enabled: true, seasonal_themes_entitled: true, selected_theme: theme, effective_theme: theme,
        themes: [], evaluated_at: new Date().toISOString(), valid_until: new Date(Date.now() + 600_000).toISOString(),
        timezone: "UTC", activation: theme === "classic" ? null : "selection", welcome: null,
      });
    }
    if (path === "/legal/status") return json(route, { action_required: false, documents: [], children: [], child_self: null });
    if (path === "/groups") return json(route, [HOME]);
    if (path === "/groups/home-1/billing") {
      return json(route, {
        stored_plan: "family", effective_plan: "family", family_access: true, can_manage_billing: true,
        calendar_usage: usage, category_usage: usage, member_usage: usage, nudges_enabled: true, meals_enabled: true,
        wishlists_enabled: true, lists_enabled: true, budget_enabled: false, driveway_enabled: false, shared_events_enabled: true,
      });
    }
    if (path === "/features/home-1") {
      return json(route, { features: features.map((feature) => ({ feature, enabled: true })) });
    }
    if (path === "/groups/home-1/members" && members.length) return json(route, members);
    if (path === "/notifications/unread-count") return json(route, { unread_count: 0 });
    if (path.endsWith("/locations/availability")) {
      return json(route, {
        available: true, min_query_length: 3, debounce_ms: 100, max_results: 5, max_results_expanded: 15,
        preferred_country: GB, previous_locations: true, coverage: "worldwide", attribution: OSM,
      });
    }
    if (path.endsWith("/locations/previous")) {
      return json(route, { items: [{ kind: "manual", label: "Grandma's house", name: null, address: null, source_event_id: "e1", source_exception_id: null }] });
    }
    if (path.endsWith("/locations/search")) {
      searches.push(url);
      const body = (route.request().postDataJSON() ?? {}) as Record<string, unknown>;
      bodies.push(body);
      if (outcome === "unavailable") return json(route, { detail: "unavailable" }, 503);
      const count = outcome === "none" ? 0 : body.expanded ? 15 : 5;
      return json(route, {
        state: count ? "ok" : "no_results", results: Array.from({ length: count }, (_, index) => place(index + 1)),
        attribution: OSM, retry_after: null, more_available: count === 5, country: GB,
      });
    }
    if (/\/events\/occ-1\/detail|\/events\/occ-1$/.test(path)) {
      return json(route, { event: null, activity: [], history: { status: "never_edited", created_by_display_name: "Megan", created_at: at.toISOString(), last_edited_by_display_name: null, last_edited_at: null } });
    }
    if (path.endsWith("/suggestions")) return json(route, { items: [] });
    if (path === "/homes/home-1/events" && route.request().method() === "POST") {
      saved.push(route.request().postDataJSON() as Record<string, unknown>);
      return json(route, event, 201);
    }
    if (path.endsWith("/events")) return json(route, { items: [event] });
    if (path.endsWith("/calendars")) return json(route, { items: [{ id: "cal-1", name: "Home", is_primary: true, timezone: "UTC" }], personal_calendar: null });
    if (path.endsWith("/members") || path.endsWith("/labels") || path.endsWith("/event-labels")) return json(route, []);
    return json(route, { items: [] });
  });
  return { searches, bodies, saved };
}

export async function keyboard(page: Page, height: number) {
  await page.evaluate((keys) => {
    const viewport = window.visualViewport!;
    Object.defineProperty(viewport, "height", { configurable: true, get: () => window.innerHeight - keys });
    viewport.dispatchEvent(new Event("resize"));
    document.getElementById("simulated-keyboard")?.remove();
    if (!keys) return;
    const drawn = document.createElement("div");
    drawn.id = "simulated-keyboard";
    drawn.textContent = "Simulated keyboard";
    drawn.style.cssText = `position:fixed;inset:auto 0 0;height:${keys}px;background:#c9ccd3;z-index:99999;display:grid;place-items:center;font:600 14px system-ui;color:#555`;
    document.body.append(drawn);
  }, height);
}

/** Opens Add event with the control a person would use: the floating Add
 *  where it is shown; from 1280px in the browser (where it is not), the
 *  toolbar's Add. */
export async function clickAddEvent(page: Page) {
  const shown = page
    .getByRole("button", { name: "Add calendar event" })
    .filter({ visible: true })
    .or(page.locator("button.calendar-add-desktop").filter({ visible: true }))
    .first();
  await shown.click();
}

export async function openAdd(page: Page) {
  await page.goto("/calendar");
  await clickAddEvent(page);
  return page.getByRole("dialog", { name: "Add event" });
}

/** The browser's side panel from 1280px (the desktop layer). */
export const deskSide = (page: Page) => page.getByRole("complementary", { name: "Calendar details and filters" });

/** Opens the event's details: its sheet, or from 1280px in the browser the
 *  side panel's card. A narrow calendar, and the desktop Month grid, open the
 *  day first; its list then opens the event. */
export async function openDetails(page: Page) {
  await page.goto("/calendar");
  await page.getByText("Swimming lesson").first().click();
  const details = page.getByRole("dialog", { name: "Swimming lesson" })
    .or(deskSide(page).getByRole("region", { name: "Swimming lesson" }));
  const inDay = page.getByRole("dialog").or(deskSide(page)).getByRole("button", { name: /Swimming lesson/ });
  await details.or(inDay).first().waitFor();
  if (!(await details.isVisible())) await inDay.first().click();
  await details.waitFor();
  return details;
}

/** Edit is the released sheet everywhere, the desktop layer included. */
export async function openEdit(page: Page) {
  await (await openDetails(page)).getByRole("button", { name: "Edit", exact: true }).click();
  return page.getByRole("dialog", { name: "Edit event" });
}
