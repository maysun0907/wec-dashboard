import { describe, expect, it } from "vitest";
import { decodePicks, pointsFor, prunePicks, rankRows, simulateDrivers, updateRoundPick } from "./simulator";

const encode = (value: unknown) => Buffer.from(JSON.stringify(value)).toString("base64url");

describe("simulator input integrity", () => {
  it("scores the race independently of the translated display name", () => {
    const driver = { id: 1, name: "Driver", raceClass: "HYPERCAR", carNumber: "7" } as const;
    const events = [
      { id: 1, round: 1, name: "24 Hours of Le Mans", label: "ル・マン24時間" },
      { id: 2, round: 2, name: "8 Hours of Bahrain", label: "8 Heures de Bahrain" },
    ];
    const picks = { 1: { p1: "7" }, 2: { p1: "7", pole: "7" } };
    expect(simulateDrivers([], picks, [driver], events, "HYPERCAR")[0]?.delta).toBe(50 + 38 + 1);
  });

  it("drops obsolete rounds and unknown entries from shared predictions", () => {
    const picks = decodePicks(encode({ h: { 1: ["51", "999", "", ""], 2: ["51", "", "", ""] } }))!;
    expect(prunePicks(picks, [{ id: 1 }], [{ raceClass: "HYPERCAR", carNumber: "51" }]).HYPERCAR)
      .toEqual({ 1: { p1: "51" } });
  });
  it("uses equal points for Korean and English race names", () => {
    expect(pointsFor("바레인 8시간")).toEqual(pointsFor("8 Hours of Bahrain"));
    expect(pointsFor("르망 24시간")).toEqual([50, 36, 30, 24, 20, 16, 12, 8, 4, 2]);
    expect(pointsFor("24 Hours of Le Mans")).toEqual(pointsFor("르망 24시간"));
    expect(pointsFor("Lone Star Le Mans")[0]).toBe(25);
    expect(pointsFor("이몰라 6시간")[0]).toBe(25);
  });
  it("moves a car between podium positions while allowing pole", () => {
    expect(updateRoundPick({ p1: "51", pole: "51" }, "p2", "51"))
      .toEqual({ p2: "51", pole: "51" });
  });
  it("sanitizes duplicate podiums from shared URLs", () => {
    expect(decodePicks(encode({ h: { 1: ["51", "51", "51", "51"] } }))?.HYPERCAR[1])
      .toEqual({ p1: "51", pole: "51" });
  });
  it("rejects malformed and oversized payloads", () => {
    for (const input of ["?", "a".repeat(16001), encode(null), encode([])]) {
      expect(decodePicks(input)).toBeNull();
    }
    expect(decodePicks(encode({ h: { NaN: ["51", "", "", ""], 2: ["한글", "", "", ""] }, constructor: {} }))?.HYPERCAR)
      .toEqual({});
  });
  it("retains published shared ranks when nothing is projected", () => {
    const rows = ["Z", "A"].map((name) => ({ key: name, name, current: 100, simulated: 100, delta: 0 }));
    expect(rankRows(rows, new Map([["Z", 1], ["A", 1]])).map((row) => [row.position, row.positionDelta]))
      .toEqual([[1, 0], [1, 0]]);
  });
});
