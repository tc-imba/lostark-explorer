import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import manifestFixture from "../../tests/fixtures/story-data/manifest.json";
import auditFixture from "../../tests/fixtures/story-data/audit-report.json";
import attestationFixture from "../../tests/fixtures/story-data/release-attestation.json";
import pilotStoryline from "../../tests/fixtures/story-data/storylines/4-19.json";
import rohendelStoryline from "../../tests/fixtures/story-data/storylines/10.json";
import { AuditView, isMatchingAttestation } from "../components/AuditView";
import type {
  AuditReport,
  Manifest,
  ReleaseAttestation,
  StorylineDocument,
} from "../types";

describe("audit release and derived metrics", () => {
  const manifest = manifestFixture as Manifest;
  const audit = auditFixture as AuditReport;
  const attestation = attestationFixture as ReleaseAttestation;

  it("requires complete non-empty matching candidate, audit, and build digests", () => {
    expect(isMatchingAttestation(manifest, audit, attestation)).toBe(true);

    const missing = structuredClone(manifest);
    delete missing.artifacts.auditReportDigest;
    expect(isMatchingAttestation(missing, audit, attestation)).toBe(false);

    const emptyAudit = structuredClone(audit);
    emptyAudit.candidateArtifactDigest = "";
    expect(isMatchingAttestation(manifest, emptyAudit, attestation)).toBe(
      false,
    );

    const incompleteChecks = structuredClone(attestation) as ReleaseAttestation;
    delete (
      incompleteChecks.checks as Partial<ReleaseAttestation["checks"]>
    ).productionBuild;
    expect(
      isMatchingAttestation(manifest, audit, incompleteChecks),
    ).toBe(false);
  });

  it("derives character, adaptation, per-storyline, and zero-error metrics from real documents", () => {
    render(
      <AuditView
        manifest={manifest}
        audit={audit}
        attestation={null}
        storylines={[
          pilotStoryline as StorylineDocument,
          rohendelStoryline as StorylineDocument,
        ]}
      />,
    );

    expect(screen.getByText("已知 1")).toBeInTheDocument();
    expect(screen.getByText("推断 1")).toBeInTheDocument();
    expect(screen.getByText("未知 1")).toBeInTheDocument();
    expect(screen.getByText("bridge 1")).toBeInTheDocument();
    expect(screen.getByText("compression 1")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "故事线 4+19" }),
    ).toBeInTheDocument();
    for (const label of [
      "无效引用",
      "无引用剧本块",
      "未标记改编",
      "遗漏证据",
      "无效角色推断",
    ]) {
      expect(screen.getByText(label)).toBeInTheDocument();
    }
  });
});
