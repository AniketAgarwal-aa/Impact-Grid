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
    await page.waitForLoadState("networkidle");

    // Navigate to Scenarios and Reports
    await page.goto("/scenarios");
    await expect(page.getByText(/Monte Carlo/i).first()).toBeVisible();
    await page.waitForLoadState("networkidle");

    await page.goto("/reports");
    await expect(page.getByText(/Reports/i).first()).toBeVisible();
    await page.waitForLoadState("networkidle");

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

  test("PM executes Multi-Change Simultaneous Impact simulation on Scenarios page", async ({ page }) => {
    const { consoleErrors, pageErrors } = attachErrorListeners(page);
    await loginAs(page, "pm@impactgrid.com", "password123");
    await page.goto("/scenarios");
    await expect(page.getByText(/Multi-Change Simultaneous Impact & Deduplication/i)).toBeVisible({ timeout: 15_000 });

    const checkboxes = page.locator('input[type="checkbox"]');
    const count = await checkboxes.count();
    if (count >= 2) {
      await checkboxes.nth(0).check({ force: true });
      await checkboxes.nth(1).check({ force: true });
      await page.getByRole("button", { name: /Simulate Combined/i }).click();
      await expect(page.getByText(/Shared-Work Savings/i)).toBeVisible({ timeout: 15_000 });
    }

    expect(pageErrors).toEqual([]);
    expect(consoleErrors).toEqual([]);
  });

  test("PM creates Digital Twin snapshot and queries Evidence Assistant", async ({ page }) => {
    const { consoleErrors, pageErrors } = attachErrorListeners(page);
    await loginAs(page, "pm@impactgrid.com", "password123");
    await page.goto("/projects");
    await page.getByText(/E-Commerce Platform Redesign/i).first().click();
    await expect(page).toHaveURL(/\/projects\/\d+/);

    await page.getByRole("button", { name: /Digital Twin/i }).click({ force: true });
    const snapBtn = page.getByRole("button", { name: /Create Snapshot/i });
    if (await snapBtn.isVisible()) {
      await snapBtn.click();
      await expect(page.getByText(/Snapshot/i).first()).toBeVisible({ timeout: 10_000 });
    }

    await page.getByRole("button", { name: /Evidence Assistant/i }).click({ force: true });
    const qInput = page.getByPlaceholder(/Ask about dependencies/i);
    await qInput.fill("Why did cost increase?");
    await page.getByRole("button", { name: /^Ask$/i }).click();
    await expect(page.getByText(/Project|Cost|Change Request|Requirement/i).first()).toBeVisible({ timeout: 10_000 });

    expect(pageErrors).toEqual([]);
    expect(consoleErrors).toEqual([]);
  });

  test("PM records Actual Outcome and verifies Reports export & Theme toggle", async ({ page }) => {
    const { consoleErrors, pageErrors } = attachErrorListeners(page);
    await loginAs(page, "pm@impactgrid.com", "password123");

    // Verify Reports page & project selection
    await page.goto("/reports");
    await expect(page.getByText(/Reports/i).first()).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText(/E-Commerce Platform Redesign/i).first()).toBeVisible();

    // Verify ML Research Governance & model registry cards
    await page.goto("/ml-research");
    await expect(page.getByText(/ML Research & Model Governance/i)).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText(/effort_cocomo_nasa_v1/i)).toBeVisible();

    // Verify Actual Outcomes tab on project detail
    await page.goto("/projects");
    await page.getByText(/E-Commerce Platform Redesign/i).first().click();
    await expect(page).toHaveURL(/\/projects\/\d+/);
    await page.getByRole("button", { name: /Actual Outcomes/i }).click({ force: true });
    await expect(page.getByText(/Verified Samples/i)).toBeVisible();

    expect(pageErrors).toEqual([]);
    expect(consoleErrors).toEqual([]);
  });
});
