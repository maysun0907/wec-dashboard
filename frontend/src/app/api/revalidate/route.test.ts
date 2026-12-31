import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { revalidateTag } from "next/cache";
import { POST } from "./route";

vi.mock("next/cache", () => ({ revalidateTag: vi.fn() }));

const secret = "test-key-not-a-production-credential";
const notify = (body: string, key = secret) => POST(new Request(
  "https://www.wecdash.com/api/revalidate",
  { method: "POST", body, headers: { authorization: `Bearer ${key}` } },
));

beforeEach(() => vi.stubEnv("CACHE_REVALIDATION_SECRET", secret));
afterEach(() => {
  vi.unstubAllEnvs();
  vi.clearAllMocks();
});

describe("public cache notification", () => {
  it("expires only discovery for a URL-set notification", async () => {
    expect((await notify('{"scopes":["sitemap","sitemap"]}')).status).toBe(204);
    expect(vi.mocked(revalidateTag).mock.calls).toEqual([["wec:sitemap", { expire: 0 }]]);
  });
  it("expires affected event and season data without touching the current season", async () => {
    const response = await notify(JSON.stringify({
      scopes: ["event:12", "season:2024", "event:12"], latestYear: 2026,
    }));
    expect(response.status).toBe(204);
    expect(response.headers.get("cache-control")).toBe("no-store");
    expect(vi.mocked(revalidateTag).mock.calls).toEqual([
      ["wec:event:12", { expire: 0 }],
      ["wec:career", { expire: 0 }],
      ["wec:season:2024", { expire: 0 }],
    ]);
  });

  it("expires the latest aliases when their catalog changes", async () => {
    expect((await notify('{"scopes":["catalog:2026","seasons"],"latestYear":2026}')).status).toBe(204);
    expect(vi.mocked(revalidateTag).mock.calls.map(([tag]) => tag).sort()).toEqual([
      "wec:career", "wec:catalog:2026", "wec:catalog:latest", "wec:profile-cards", "wec:profile-roster",
      "wec:season:2026", "wec:season:latest", "wec:seasons",
    ]);
  });

  it("rejects the wrong key or missing server configuration", async () => {
    expect((await notify("{}", secret.replace("test", "nope"))).status).toBe(401);
    vi.stubEnv("CACHE_REVALIDATION_SECRET", "");
    expect((await notify("{}")).status).toBe(503);
    expect(revalidateTag).not.toHaveBeenCalled();
  });

  it.each([
    "{", "[]", "null", '{"scopes":[]}', '{"scopes":["season:2026","event:2147483648"]}',
    '{"scopes":["/ko/2026"]}', '{"scopes":["season:1999"]}', '{"scopes":["seasons"],"latestYear":"2026"}',
    JSON.stringify({ scopes: Array(33).fill("seasons") }),
    JSON.stringify({ scopes: ["seasons"], ignored: "a".repeat(4096) }),
  ])("rejects invalid requests before expiring anything", async (body) => {
    expect((await notify(body)).status).toBe(400);
    expect(revalidateTag).not.toHaveBeenCalled();
  });
});
