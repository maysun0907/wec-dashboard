import { describe, expect, it } from "vitest";
import { previousPublishedSeason } from "./season";

describe("season rollover", () => {
  const seasons = [
    { year: 2024, events: [1] }, { year: 2027, events: [] },
    { year: 2026, events: [4] }, { year: 2025, events: [3] },
  ];

  it("chooses the most recent season with rounds regardless of inventory order", () => {
    expect(previousPublishedSeason(2027, seasons, 2027)).toBe(2026);
    expect(previousPublishedSeason(2027, seasons.slice(0, 2), 2027)).toBe(2024);
  });

  it("never redirects an archive, loops or chooses an empty or future season", () => {
    expect(previousPublishedSeason(2025, seasons, 2027)).toBeNull();
    expect(previousPublishedSeason(2027, [], 2027)).toBeNull();
    expect(previousPublishedSeason(2027, [
      { year: 2028, events: [1] }, { year: 2027, events: [2] }, { year: 2026, events: [] },
    ], 2027)).toBeNull();
  });
});
