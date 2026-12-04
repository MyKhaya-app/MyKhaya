import { expect, test, type Route } from "@playwright/test";

const json = (route: Route, body: unknown, status = 200) =>
  route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });

test("registration opens the assigned Terms version through the stable functional route", async ({ page }) => {
  const assignedTerms = {
    id: "doc-terms-nov26",
    key: "terms_nov26",
    purpose: "terms",
    display_name: "MyKhaya Terms & Conditions",
    scope: "global",
    audience: "adult",
    action_verb: "accept",
    acceptance_required: true,
    current_version: "1.5",
    current_version_id: "terms-v1.5",
    effective_date: "2026-11-26",
  };

  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname.replace(/^\/api\/v1/, "");
    if (path === "/legal/documents") return json(route, [assignedTerms]);
    if (path === "/auth/providers") return json(route, { providers: [] });
    if (path === "/public/signup-state") {
      return json(route, {
        signup_mode: "normal",
        registration_open: true,
        invitation_required: false,
        normal_signup_available: true,
        beta_joining_available: false,
        waitlist_available: false,
        joinable_count: null,
      });
    }
    if (path === "/legal/documents/terms") {
      return json(route, {
        key: "terms_nov26",
        display_name: assignedTerms.display_name,
        version: "1.5",
        effective_date: assignedTerms.effective_date,
        published_at: "2026-11-20T00:00:00Z",
        change_summary: "Updated terms",
        content_markdown: "# MyKhaya Terms & Conditions\n\nAssigned v1.5 content.",
      });
    }
    return json(route, { detail: "not mocked" }, 404);
  });

  await page.goto("/register");
  const link = page.getByRole("link", { name: assignedTerms.display_name });
  await expect(link).toHaveAttribute("href", "/legal/terms");
  await expect(page.getByText("v1.5")).toBeVisible();
  await link.click();

  await expect(page).toHaveURL(/\/legal\/terms$/);
  await expect(page.locator(".legal-document-page h1").last()).toHaveText(assignedTerms.display_name);
  await expect(page.getByText("Assigned v1.5 content.")).toBeVisible();
});
