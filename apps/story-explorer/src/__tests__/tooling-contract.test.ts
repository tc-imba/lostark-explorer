import fs from "node:fs";
import path from "node:path";
import packageJson from "../../package.json";
import { describe, expect, it } from "vitest";

describe("E2E command boundaries", () => {
  it("keeps real-artifact E2E separate from explicit fixture builds", () => {
    expect(packageJson.scripts["test:e2e"]).not.toMatch(/build|fixture/i);
    expect(packageJson.scripts["test:e2e"]).toMatch(
      /assert-real-artifacts/,
    );
    expect(packageJson.scripts["test:e2e:fixtures:root"]).toMatch(
      /build:e2e:fixtures:root/,
    );
    expect(packageJson.scripts["test:e2e:fixtures:pages"]).toMatch(
      /build:e2e:fixtures:pages/,
    );
  });

  it("validates the complete schema-v2 main and side corpus in Pages CI", () => {
    const workflow = fs.readFileSync(
      path.resolve(
        process.cwd(),
        "../../.github/workflows/story-explorer-pages.yml",
      ),
      "utf8",
    );

    expect(workflow).toContain("Validate the complete schema-v2 corpus");
    expect(workflow).toContain("schemaVersion");
    expect(workflow).toContain("4006");
    expect(workflow).toContain("631");
    expect(workflow).toContain("3375");
    expect(workflow).toContain("narrativeSideSummaries");
    expect(workflow).toContain("allSideScreenplaysJsonPath");
    expect(workflow).toContain("defaultRecommendation");
    expect(workflow).toContain("evidenceSignals");
    expect(workflow).not.toMatch(/schemaVersion["']?\]\s*!=\s*1/);
    expect(workflow).not.toContain('"schemaVersion": 1');
  });

  it("keeps release attestation after real build and E2E gates", () => {
    const workflow = fs.readFileSync(
      path.resolve(
        process.cwd(),
        "../../.github/workflows/story-explorer-pages.yml",
      ),
      "utf8",
    );
    const removeAttestation = workflow.indexOf(
      "candidate release attestation was not removed",
    );
    const candidateValidation = workflow.indexOf(
      "Validate the complete schema-v2 corpus",
    );
    const productionBuild = workflow.indexOf(
      "Build the production site once",
    );
    const productionE2e = workflow.indexOf(
      "Run project-base candidate E2E against the production dist",
    );
    const createAttestation = workflow.indexOf(
      "create final release attestation",
    );

    expect(removeAttestation).toBeGreaterThanOrEqual(0);
    expect(candidateValidation).toBeGreaterThan(removeAttestation);
    expect(productionBuild).toBeGreaterThan(candidateValidation);
    expect(productionE2e).toBeGreaterThan(productionBuild);
    expect(createAttestation).toBeGreaterThan(productionE2e);
  });

  it("builds and tests GitHub Pages with the repository project base", () => {
    const workflow = fs.readFileSync(
      path.resolve(
        process.cwd(),
        "../../.github/workflows/story-explorer-pages.yml",
      ),
      "utf8",
    );

    expect(workflow).toContain(
      'STORY_EXPLORER_BASE=/${{ github.event.repository.name }}/',
    );
    expect(workflow).toContain(
      'project_url="http://127.0.0.1:4173${STORY_EXPLORER_BASE}"',
    );
    expect(workflow).toContain(
      'PLAYWRIGHT_TEST_BASE_URL="$project_url"',
    );
  });

  it("reuses an existing local preview without weakening isolated CI E2E", () => {
    const config = fs.readFileSync(
      path.resolve(process.cwd(), "playwright.config.ts"),
      "utf8",
    );
    const workflow = fs.readFileSync(
      path.resolve(
        process.cwd(),
        "../../.github/workflows/story-explorer-pages.yml",
      ),
      "utf8",
    );

    expect(config).toContain(
      'reuseExistingServer: process.env.CI !== "true"',
    );
    expect(workflow).toContain("reuseExistingServer: false");
  });

  it("keeps generated story artifacts byte-stable across Windows checkouts", () => {
    const attributes = fs.readFileSync(
      path.resolve(process.cwd(), "../../.gitattributes"),
      "utf8",
    );

    expect(attributes).toContain(
      "apps/story-explorer/public/story-data/** text eol=lf",
    );
  });
});
