import { describe, expect, it } from "vitest";
import { MAX_ENTITIES, readToolIds } from "./tool-query";

describe("comparison links", () => {
  it("keeps absent and explicitly empty selections distinct", () => {
    expect(readToolIds(new URLSearchParams("class=LMGT3"), "ids", MAX_ENTITIES)).toBeNull();
    expect(readToolIds(new URLSearchParams("ids="), "ids", MAX_ENTITIES)).toEqual([]);
    expect(readToolIds(new URLSearchParams("ids=foo"), "ids", MAX_ENTITIES)).toEqual([]);
  });

  it("deduplicates in order and limits well-formed IDs", () => {
    const input = new URLSearchParams("ids=5,5,6,7.1,1e2,2147483648&ids=4,2,3,9");
    expect(readToolIds(input, "ids", MAX_ENTITIES)).toEqual([5, 6, 4, 2, 3]);
  });
});
