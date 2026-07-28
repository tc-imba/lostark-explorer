import { describe, expect, it } from "vitest";
import {
  buildMainHash,
  buildSideHash,
  buildStoryHash,
  parseHashRoute,
} from "../lib/routes";
import { compareStorylineIds } from "../lib/storyOrder";

describe("story hash evidence state", () => {
  it("sorts storyline identifiers by numeric tuple order", () => {
    expect(
      ["10", "4+19", "1", "2", "4"].sort(compareStorylineIds),
    ).toEqual(["1", "2", "4", "4+19", "10"]);
  });

  it("round-trips side quest references and stable shot ids", () => {
    const hash = buildSideHash("S105103", {
      reference: {
        type: "quest",
        refId: "Q105103",
        itemId: "Q105103:dialogue:0002",
      },
      shotId: "shot-S105103-003",
    });

    expect(parseHashRoute(hash)).toEqual({
      kind: "side",
      sideStoryId: "S105103",
      reference: {
        type: "quest",
        refId: "Q105103",
        itemId: "Q105103:dialogue:0002",
      },
      shotId: "shot-S105103-003",
    });
  });

  it("round-trips main cutscene and supplement references", () => {
    const cutscene = buildMainHash("1", {
      reference: {
        type: "cutscene",
        refId: "C1000104",
        itemId: "C1000104:dialogue:0001",
      },
      shotId: "shot-1-007",
    });
    const supplement = buildMainHash("1", {
      reference: {
        type: "supplement",
        refId: "S105103",
        itemId: "match-S105103-shot-1-007",
      },
      shotId: "shot-1-007",
    });

    expect(parseHashRoute(cutscene)).toMatchObject({
      kind: "main",
      storylineId: "1",
      reference: { type: "cutscene", refId: "C1000104" },
      shotId: "shot-1-007",
    });
    expect(parseHashRoute(supplement)).toMatchObject({
      kind: "main",
      storylineId: "1",
      reference: { type: "supplement", refId: "S105103" },
      shotId: "shot-1-007",
    });
  });

  it("rejects partial references instead of restoring ambiguous state", () => {
    expect(
      parseHashRoute(
        "#/side/S105103?refType=quest&refId=Q105103&shot=shot-S105103-003",
      ),
    ).toEqual({
      kind: "side",
      sideStoryId: "S105103",
      reference: undefined,
      shotId: "shot-S105103-003",
    });
  });

  it("round-trips every evidence id plus block and exact return anchor", () => {
    const hash = buildStoryHash("4+19", {
      questId: 817001,
      evidenceIds: [
        "Q817001:summary:01",
        "Q817001:summary:02",
      ],
      blockId: "block-action",
      returnAnchor: "citation-block-action-817001",
    });

    expect(hash).toContain("block=block-action");
    expect(hash).toContain("return=citation-block-action-817001");
    expect(hash.match(/evidence=/g)).toHaveLength(2);
    expect(parseHashRoute(hash)).toEqual({
      kind: "story",
      storylineId: "4+19",
      questId: 817001,
      evidenceIds: [
        "Q817001:summary:01",
        "Q817001:summary:02",
      ],
      blockId: "block-action",
      returnAnchor: "citation-block-action-817001",
      appendixEntryId: undefined,
    });
  });
});
