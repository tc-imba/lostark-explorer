import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { afterEach, describe, expect, it } from "vitest";

const scriptPath = path.resolve(
  process.cwd(),
  "tests/e2e/assert-real-artifacts.mjs",
);
const temporaryRoots: string[] = [];

function createBuild(options?: {
  sourceDigest?: string;
  fixtureMarker?: boolean;
}) {
  const root = fs.mkdtempSync(
    path.join(os.tmpdir(), "story-explorer-preflight-"),
  );
  temporaryRoots.push(root);
  const storyData = path.join(root, "dist", "story-data");
  fs.mkdirSync(storyData, { recursive: true });
  fs.writeFileSync(path.join(root, "dist", "index.html"), "<!doctype html>");
  fs.writeFileSync(
    path.join(storyData, "manifest.json"),
    JSON.stringify({
      schemaVersion: 1,
      sourceDigest: options?.sourceDigest ?? "real-source-digest",
      model: "gpt-5.6-sol",
      totals: {
        coveredMainQuests: 631,
        totalMainQuests: 631,
        validStorylines: 22,
        totalStorylines: 22,
      },
      storylines: Array.from({ length: 22 }, (_, index) => ({
        storylineId: String(index + 1),
      })),
    }),
  );
  if (options?.fixtureMarker) {
    fs.writeFileSync(
      path.join(storyData, "fixture-build.json"),
      JSON.stringify({ fixture: true }),
    );
  }
  return root;
}

function runPreflight(root: string) {
  return spawnSync(process.execPath, [scriptPath], {
    cwd: root,
    encoding: "utf8",
  });
}

afterEach(() => {
  for (const root of temporaryRoots.splice(0)) {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

describe("real-artifact E2E preflight", () => {
  it("accepts a real 22-storyline/631-quest manifest using the public model identifier", () => {
    const result = runPreflight(createBuild());

    expect(result.status).toBe(0);
    expect(result.stderr).toBe("");
  });

  it("rejects the explicit fixture marker and known fixture source digest", () => {
    const marked = runPreflight(createBuild({ fixtureMarker: true }));
    expect(marked.status).toBe(1);
    expect(marked.stderr).toContain("refuses a fixture build");

    const fixtureSource = runPreflight(
      createBuild({ sourceDigest: "source-fixture" }),
    );
    expect(fixtureSource.status).toBe(1);
    expect(fixtureSource.stderr).toContain("known app fixture manifest");
  });
});
