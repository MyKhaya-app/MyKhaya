import { expect, test, type Route } from "@playwright/test";

const operator = {
  id: "operator-1",
  email: "operator@example.test",
  display_name: "Test Operator",
  role: "platform_owner",
  mfa_enrolled: true,
  session_status: "full",
};

const documents = [
  { id: "doc-terms", display_name: "Terms & Conditions", key: "arbitrary-terms-key", current_version: "1.4", status: "active", eligible: true },
  { id: "doc-privacy", display_name: "Privacy Notice", key: "arbitrary-privacy-key", current_version: "2.1", status: "active", eligible: true },
  { id: "doc-cookies", display_name: "Cookie Policy", key: "arbitrary-cookie-key", current_version: "1.0", status: "active", eligible: true },
  { id: "doc-child", display_name: "Children's Privacy Notice", key: "arbitrary-child-key", current_version: "1.2", status: "active", eligible: true },
  { id: "doc-beta", display_name: "Founding Beta Terms", key: "arbitrary-beta-key", current_version: "1.0", status: "scheduled", eligible: true },
];

const purposes = [
  ["terms", "Adult Terms & Conditions", "Required"],
  ["privacy", "Adult Privacy Notice", "Required"],
  ["cookies", "Cookie Policy", "Conditional"],
  ["children_privacy", "Children's Privacy Notice", "Conditional"],
  ["founding_beta_terms", "Founding Beta Terms", "Conditional"],
] as const;

const json = (route: Route, body: unknown, status = 200) =>
  route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });

test("renders the approved five-card legal assignment interface", async ({ page, baseURL }) => {
  const origin = new URL(baseURL ?? "http://127.0.0.1:8089");
  origin.hostname = "admin.localhost";
  await page.context().addCookies([{ name: "mk_admin_session", value: "test-session", url: origin.origin }]);
  const assignments = purposes.map(([purpose, label, required_classification], index) => ({
    purpose,
    label,
    description: `Configured ${label}`,
    required_classification,
    public_path: `/legal/${purpose}`,
    updated_at: "2026-12-04T00:00:00Z",
    document: documents[index],
    options: documents,
  }));

  await page.route("**/api/v1/platform/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/auth/me")) return json(route, operator);
    if (path.endsWith("/legal/assignments")) return json(route, assignments);
    return json(route, {});
  });

  await page.goto(`${origin.origin}/legal/assignments`);
  await expect(page.locator(".cc-legal-assignment-card")).toHaveCount(5);
  await expect(page.getByRole("heading", { name: "Legal Document Assignments" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Discard changes" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Review changes" })).toBeVisible();
  await expect(page.locator("dd", { hasText: "arbitrary-terms-key" })).toBeVisible();
  await page.screenshot({ path: "test-results/legal-assignments-five-cards.png", fullPage: true });
});
