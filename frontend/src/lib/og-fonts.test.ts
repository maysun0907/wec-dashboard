import { afterEach, describe, expect, it, vi } from "vitest";
import { loadOgFonts } from "./og-fonts";

afterEach(() => { vi.unstubAllGlobals(); });

describe("share card fonts", () => {
  it("retries a failed load, shares in-flight work and reuses parsed font buffers", async () => {
    const fetchFont = vi.fn(async () => new Response("font bytes"));
    fetchFont.mockResolvedValueOnce(new Response(null, { status: 503 }));
    vi.stubGlobal("fetch", fetchFont);
    await expect(loadOgFonts()).rejects.toThrow("Font fetch failed");
    const [first, second] = await Promise.all([loadOgFonts(), loadOgFonts()]);
    expect(first).toHaveLength(3);
    expect(first).toBe(second);
    expect((await loadOgFonts())[0]?.data).toBe(first[0]?.data);
    expect(fetchFont).toHaveBeenCalledTimes(6);
  });
});
