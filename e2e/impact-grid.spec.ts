import { expect, test, type Page } from "@playwright/test";

function attachErrorListeners(page: Page) {
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  page.on("console", (msg) => {
    if (msg.type() === "error") {
      consoleErrors.push(msg.text());
    }
  });
  page.on("pageerror", (err) => {
    pageErrors.push(String(err));
  });
  return { consoleErrors, pageErrors };
}

async function loginAs(page: Page, email: string, password: string) {
  await page.goto("/login");
  await page.locator("#login-email").fill(email);
  await page.locator('input[type="password"]').fill(password);
  await page.getByRole("button", { name: /sign in/i }).click();
  await expect(page).not.toHaveURL(/\/login/, { timeout: 15_000 });
}

test.describe("Impact Grid v6.0 End-to-End Verification", () => {
  test("PM full workflow: login, projects, graph/outcomes, new analysis, scenarios, reports, theme & refresh", async ({
    page,
  }) => {
    const { consoleErrors, pageErrors } = attachErrorListeners(page);

    await page.goto("/");
    await expect(page.getByText(/Impact Grid/i).first()).toBeVisible();

    await loginAs(page, "pm@impactgrid.com", "password123");
    await expect(page.getByText(/E-Commerce Platform Redesign/i).first()).toBeVisible({ timeout: 15_000 });

    // Open project detail and inspect Engineering Intelligence tabs
    await page.getByText(/E-Commerce Platform Redesign/i).first().click();
    await expect(page).toHaveURL(/\/projects\/\d+/);
    await expect(page.getByText(/Engineering Intelligence & Outcomes/i)).toBeVisible();
    await expect(page.getByText(/Graph Nodes/i)).toBeVisible();
    await expect(page.getByRole("img", { name: /Interactive dependency propagation graph/i })).toBeVisible();

    await page.getByRole("button", { name: /Repo Intelligence/i }).click({ force: true });
    await expect(page.getByText(/Files Scanned|No repository snapshot/i)).toBeVisible();
    await expect(page.getByText(/GitHub Repository & Pull Request Intelligence/i)).toBeVisible();

    await page.getByRole("button", { name: /Digital Twin/i }).click({ force: true });
    await expect(page.getByText(/Project Digital Twin|Snapshot/i).first()).toBeVisible();

    await page.getByRole("button", { name: /Evidence Assistant/i }).click({ force: true });
    await expect(page.getByRole("button", { name: /Ask/i }).first()).toBeVisible();

    await page.getByRole("button", { name: /Actual Outcomes/i }).click({ force: true });
    await expect(page.getByText(/Verified Samples/i)).toBeVisible();

    // Deep-link reload persists authenticated session
    await page.reload();
    await expect(page.getByText(/Engineering Intelligence & Outcomes/i)).toBeVisible();

    // Navigate to ML Research Governance page
    await page.goto("/ml-research");
    await expect(page.getByText(/ML Research & Model Governance/i)).toBeVisible();
    await expect(page.getByText(/effort_cocomo_nasa_v1/i)).toBeVisible();

    // Navigate to Scenarios and Reports
    await page.goto("/scenarios");
    await expect(page.getByText(/Monte Carlo/i).first()).toBeVisible();

    await page.goto("/reports");
    await expect(page.getByText(/Reports/i).first()).toBeVisible();

    expect(pageErrors, `Uncaught page errors: ${pageErrors.join("; ")}`).toEqual([]);
    expect(consoleErrors, `Console errors: ${consoleErrors.join("; ")}`).toEqual([]);
  });

  test("Client role access and RBAC boundary", async ({ page }) => {
    const { pageErrors } = attachErrorListeners(page);
    await loginAs(page, "client@impactgrid.com", "password123");
    await page.goto("/projects");
    await expect(page.getByText(/E-Commerce Platform Redesign/i).first()).toBeVisible({ timeout: 15_000 });

    // Client visiting admin route is redirected away from /admin/users
    await page.goto("/admin/users");
    await expect(page).not.toHaveURL(/\/admin\/users/);
    expect(pageErrors).toEqual([]);
  });

  test("Admin console routes load cleanly", async ({ page }) => {
    const { consoleErrors, pageErrors } = attachErrorListeners(page);
    await loginAs(page, "admin1@impactstudio.com", "password");

    for (const route of ["/admin/users", "/admin/companies", "/admin/audit-logs", "/admin/settings", "/admin/security"]) {
      await page.goto(route);
      await expect(page).toHaveURL(new RegExp(route.replace("/", "\\/")));
      await page.waitForLoadState("networkidle");
    }

    expect(pageErrors).toEqual([]);
    expect(consoleErrors).toEqual([]);
  });
});
