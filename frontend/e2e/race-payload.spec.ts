import { expect, test } from "@playwright/test";
import { isolateImages } from "./comparison-ready";
import type { Event, EventDetail, PitStop } from "../src/lib/api";
import { ogImagePath } from "../src/lib/og-image-path";

const api = "http://127.0.0.1:8000/api/v1";

test("a long race loads charts near the viewport and pit visits only on demand", async ({ page, request }) => {
  await isolateImages(page);
  const calendar: Event[] = await (await request.get(`${api}/events?year=2026`)).json();
  const event = calendar.find((row) => /24 hours of le mans/i.test(row.name))!;
  const detail: EventDetail = await (await request.get(`${api}/events/${event.id}`)).json();
  const race = detail.sessions.find((session) => session.type === "RACE")!;
  const url = `${api}/sessions/${race.id}/pit-stops`;
  const stops: PitStop[] = await (await request.get(url)).json();
  const lmp2 = stops.filter((stop) => stop.raceClass === "LMP2");
  expect(lmp2.length).toBeGreaterThan(50);
  const pitRequests: string[] = [];
  const chartRequests: string[] = [];
  const renders: string[] = [];
  page.on("request", (req) => {
    const u = new URL(req.url());
    if (u.pathname.endsWith("/pit-stops")) pitRequests.push(req.url());
    if (u.pathname.endsWith("/lap-chart")) chartRequests.push(req.url());
    if (req.isNavigationRequest() || req.headers().rsc === "1") renders.push(u.pathname);
  });
  await page.route("**/api/v1/sessions/*/pit-stops*", (route) => route.fulfill({
    status: 503, headers: { "access-control-allow-origin": "http://localhost:3000" }, body: "{}",
  }), { times: 1 });
  const path = `/en/races/${event.id}`;
  const html = await (await page.goto(path))!.text();
  expect(Buffer.byteLength(html)).toBeLessThan(750_000);
  expect(html).not.toContain("qualifyingStage2");
  // Use a real interaction above the fold to establish hydration. Network
  // idleness can depend on unrelated browser requests, especially in Firefox.
  const classes = page.getByRole("group", { name: "Class view" }).first();
  const prototype = classes.getByRole("button", { name: "HYPERCAR" });
  await expect(async () => {
    await prototype.click({ timeout: 2_000 });
    await expect(prototype).toHaveAttribute("aria-pressed", "true", { timeout: 1_000 });
  }).toPass({ timeout: 15_000 });
  await classes.getByRole("button", { name: "All", exact: true }).click();
  const toggle = page.getByRole("button", { name: "Pit stops", exact: true });
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  expect(pitRequests).toHaveLength(0);
  expect(chartRequests).toHaveLength(0);
  await toggle.scrollIntoViewIfNeeded();
  await expect.poll(() => chartRequests.length).toBe(1);
  expect(pitRequests).toHaveLength(0);
  await toggle.click();
  await page.getByRole("button", { name: "Try again" }).click();
  const panel = page.locator(`[id="${await toggle.getAttribute("aria-controls")}"]`);
  const rows = panel.locator("tbody tr");
  await expect(rows).toHaveCount(50);
  await panel.getByRole("button", { name: "Next page" }).click();
  await expect(rows.first().locator("td").first()).toHaveText(String(stops[50].lap));
  await panel.getByRole("button", { name: "LMP2" }).click();
  await expect(panel).toContainText(`1–50 / ${lmp2.length}`);
  await expect(panel.locator('tbody tr[data-race-class="LMP2"]')).toHaveCount(50);
  await expect(panel.getByRole("button", { name: "Previous page" })).toBeDisabled();
  await toggle.click();
  await expect(panel).toBeHidden();
  await toggle.click();
  await expect(rows).toHaveCount(50);
  expect(pitRequests).toHaveLength(2);
  expect(pitRequests.every((value) => value.startsWith(url))).toBe(true);
  expect(renders).toEqual([path]);
});

test("a historical classification without telemetry has no empty panels", async ({ page, request }) => {
  await isolateImages(page);
  const events: Event[] = await (await request.get(`${api}/events?year=2024`)).json();
  const race = events.find((row) => /bahrain/i.test(row.name))!;
  const detail: EventDetail = await (await request.get(`${api}/events/${race.id}`)).json();
  const session = detail.sessions.find((s) => s.type === "RACE")!;
  expect(session.hasLapChart).toBe(false);
  expect(session.hasPitStops).toBe(false);
  await page.goto(`/en/races/${race.id}/RACE`);
  await expect(page.locator("tbody tr").first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Pit stops", exact: true })).toHaveCount(0);
  await expect(page.getByText("Position chart", { exact: true })).toHaveCount(0);
});

test("a race shares one valid image across translations", async ({ request }) => {
  const [race]: Event[] = await (await request.get(`${api}/events?year=2026`)).json();
  const path = ogImagePath(`/races/${race.id}`);
  for (const locale of ["en", "ja"]) {
    const page = await request.get(`/${locale}/races/${race.id}`);
    expect(page.status()).toBe(200);
    const url = (await page.text()).match(/<meta property="og:image" content="([^"]+)"/)?.[1];
    expect(new URL(url!).pathname).toBe(path);
  }
  const image = await request.get(path);
  expect(image.status()).toBe(200);
  expect(image.headers()["content-type"]).toBe("image/png");
  const png = await image.body();
  expect(png.toString("hex", 0, 8)).toBe("89504e470d0a1a0a");
  expect([png.readUInt32BE(16), png.readUInt32BE(20)]).toEqual([1200, 630]);
});

test("missing race data does not generate a share image", async ({ request }) => {
  for (const id of ["invalid", "0", "999999999"]) {
    const response = await request.get(ogImagePath(`/races/${id}`));
    expect(response.status()).toBe(404);
    expect(response.headers()["content-type"]).not.toBe("image/png");
  }
});
