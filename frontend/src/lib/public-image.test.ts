import { describe, expect, it, vi } from "vitest";
import * as fs from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { publicImages } from "../../scripts/public-images";
import { localDriverImage } from "./driver-image";
import { localCarImage } from "./car-image";

vi.mock("node:fs", async (original) => {
  const actual = await original<typeof fs>();
  return { ...actual, readdirSync: vi.fn(actual.readdirSync), existsSync: vi.fn(actual.existsSync) };
});

describe("public image index", () => {
  it("uses each folder's extension priority and never includes directories or metadata", () => {
    const dir = fs.mkdtempSync(join(tmpdir(), "wec-images-"));
    try {
      for (const folder of ["drivers", "cars", "circuits"]) {
        fs.mkdirSync(join(dir, folder, "dir.png"), { recursive: true });
        for (const file of ["7.jpg", "7.webp", "7.png", "ita.svg", ".gitkeep"])
          fs.writeFileSync(join(dir, folder, file), "");
      }
      expect(publicImages(dir)).toEqual({
        "/drivers/7": "/drivers/7.webp", "/cars/7": "/cars/7.png", "/circuits/ita": "/circuits/ita.svg",
      });
    } finally {
      fs.rmSync(dir, { recursive: true });
    }
  });

  it("serves hundreds of hits or misses without touching the filesystem", () => {
    vi.clearAllMocks();
    for (let i = 1; i <= 579; i++) expect(localDriverImage(-i)).toBeNull();
    expect(localCarImage("ferrari-499p")).toBe("/cars/ferrari-499p.webp");
    expect(localCarImage("../drivers/7")).toBeNull();
    expect(fs.readdirSync).not.toHaveBeenCalled();
    expect(fs.existsSync).not.toHaveBeenCalled();
  });
});
