import { expect, test, type Page } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

const email = process.env.DEMO_USER_EMAIL ?? "";
const password = process.env.DEMO_USER_PASSWORD ?? "";
const shots = process.env.SCREENSHOTS === "1";
const dir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../../docs/screenshots/m6");

async function shot(page: Page, name: string, fullPage = true) {
  if (!shots) return;
  await page.waitForLoadState("networkidle");
  await page.waitForTimeout(300); // let charts finish their layout
  await page.screenshot({ path: path.join(dir, `${name}.png`), fullPage, animations: "disabled" });
}

test.beforeAll(() => {
  if (!email || !password) throw new Error("Set DEMO_USER_EMAIL and DEMO_USER_PASSWORD");
});

test("an investigator signs in, works the list, opens a profile and the other pages", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/login/);
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await shot(page, "01-login");

  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("not the password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toContainText("Wrong email or password");

  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();

  // Risk list: disclaimer, ranked rows, tiers
  await expect(page.getByRole("heading", { name: "Risk list" })).toBeVisible();
  await expect(page.getByRole("note").first()).toContainText("Prioritization for investigators, not a fraud verdict.");
  const firstRow = page.locator("tbody tr").first();
  await expect(firstRow).toContainText("1");
  await expect(firstRow).toContainText("High");
  await shot(page, "02-risk-list");

  // Filter to the high tier in one state
  await page.getByRole("combobox", { name: "Tier" }).click();
  await page.getByRole("option", { name: "High" }).click();
  await page.getByRole("combobox", { name: "State" }).click();
  await page.getByRole("option", { name: "TX", exact: true }).click();
  await expect(page).toHaveURL(/tier=high/);
  await expect(page).toHaveURL(/state=TX/);
  await expect(page.locator("tbody tr").first()).toContainText("TX");
  await shot(page, "03-risk-list-filtered");

  // Export the filtered list as a background job
  await page.getByRole("button", { name: "Export CSV" }).click();
  await expect(page.getByRole("dialog")).toContainText("Exports");
  // the newest export (first in the list) is built by the worker
  await expect(page.getByRole("dialog").locator("li").first()).toContainText("Ready", { timeout: 30_000 });
  await shot(page, "04-export-job", false); // a dialog: the viewport, not the full page
  await page.keyboard.press("Escape");

  // Profile of the top provider
  await page.locator("tbody tr").first().click();
  await expect(page).toHaveURL(/\/providers\/\d{10}/);
  await expect(page.getByRole("note").first()).toContainText("not a fraud verdict");
  await expect(page.getByText("Why the model ranks this provider here")).toBeVisible();
  await expect(page.getByText("Billing by year")).toBeVisible();
  await shot(page, "05-provider-profile");

  // Peer explorer, model, data health
  await page.getByRole("link", { name: "Peer explorer" }).click();
  await expect(page.getByRole("heading", { name: "Peer explorer" })).toBeVisible();
  await expect(page.getByText(/Highest payment per beneficiary/)).toBeVisible();
  await shot(page, "06-peer-explorer");

  await page.getByRole("link", { name: "Model" }).click();
  await expect(page.getByText("Test-year results against the baseline")).toBeVisible();
  await expect(page.getByText("LightGBM (the model in use)").first()).toBeVisible();
  await shot(page, "07-model");

  await page.getByRole("link", { name: "Data health" }).click();
  await expect(page.getByText("Live check").first()).toBeVisible();
  await expect(page.locator('[data-slot="card-title"]', { hasText: /^Sources$/ })).toBeVisible();
  await expect(page.getByText("Last pipeline run")).toBeVisible(); // the status summary
  await shot(page, "08-data-health");
});
