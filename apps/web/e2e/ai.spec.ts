import { expect, test, type Page } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

// AI features (M7). They appear only while a worker with the AI key runs: without one this test
// checks that they are hidden; with one it asks a question and generates a brief.
// SCREENSHOTS=1 writes docs/screenshots/m7 (run the stack with MASK_PROVIDER_NAMES=true).
const email = process.env.DEMO_USER_EMAIL ?? "";
const password = process.env.DEMO_USER_PASSWORD ?? "";
const shots = process.env.SCREENSHOTS === "1";
const dir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../../docs/screenshots/m7");

async function shot(page: Page, name: string) {
  if (!shots) return;
  await page.waitForLoadState("networkidle");
  await page.waitForTimeout(300);
  await page.screenshot({ path: path.join(dir, `${name}.png`), fullPage: true, animations: "disabled" });
}

async function signIn(page: Page) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Risk list" })).toBeVisible();
  await expect(page.locator("tbody tr").first()).toContainText("High"); // the list has loaded
}

async function aiFeatures(page: Page): Promise<string[]> {
  const token = await page.evaluate(() => sessionStorage.getItem("mpr.token"));
  const res = await page.request.get("/api/meta", { headers: { Authorization: `Bearer ${token}` } });
  return (await res.json()).ai_features as string[];
}

test("AI features: hidden without an AI worker, working with one", async ({ page }) => {
  test.setTimeout(180_000);
  await signIn(page);
  const features = await aiFeatures(page);

  if (!features.includes("ask")) {
    await expect(page.getByRole("link", { name: "Ask the data" })).toHaveCount(0);
    await page.locator("tbody tr").first().click();
    await expect(page.getByText("Why the model ranks this provider here")).toBeVisible();
    await expect(page.getByRole("button", { name: "Generate brief" })).toHaveCount(0);
    return;
  }

  // Ask the data: answer, table, the SQL that ran
  await page.getByRole("link", { name: "Ask the data" }).click();
  await expect(page.getByRole("heading", { name: "Ask the data" })).toBeVisible();
  await page.getByLabel("Question").fill("Which 5 states have the most high-tier providers?");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  // the new question's job (not an earlier answer from the history) is running, then done
  await expect(page.getByText(/Waiting for the worker|Writing and running the query/)).toBeVisible();
  await expect(page.getByText("SQL that ran", { exact: true })).toBeVisible({ timeout: 90_000 });
  await expect(page.getByText("AI-generated").first()).toBeVisible();
  await expect(page.locator("pre code")).toContainText(/AGENT\.PROVIDERS/i);
  await expect(page.locator("tbody tr")).toHaveCount(5);
  await shot(page, "01-ask-the-data");

  if (!features.includes("brief")) return;
  // Brief on the top provider's profile
  await page.getByRole("link", { name: "Risk list" }).click();
  await expect(page.locator("tbody tr").first()).toContainText("High");
  await page.locator("tbody tr").first().click();
  await page.getByRole("button", { name: /Generate brief|Regenerate/ }).click();
  await expect(page.getByText(/Waiting for the worker|Retrieving guidance/)).toBeVisible();
  await expect(page.getByText("AI-generated, verified against data")).toBeVisible({ timeout: 120_000 });
  await expect(page.getByRole("region", { name: "Summary" })).toBeVisible();
  await expect(page.getByText("not a fraud verdict").first()).toBeVisible();
  await shot(page, "02-provider-brief");

  await page.getByRole("link", { name: "Data health" }).click();
  await expect(page.getByText(/AI features, last 30 days/)).toBeVisible();
  await shot(page, "03-data-health-ai");
});
