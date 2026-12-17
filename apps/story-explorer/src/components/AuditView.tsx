import * as Collapsible from "@radix-ui/react-collapsible";
import { CheckCircle2, ChevronDown, CircleAlert, ShieldCheck } from "lucide-react";
import type {
  AdaptationKind,
  AuditReport,
  CharacterIdentityStatus,
  FullAuditReport,
  Manifest,
  ReleaseAttestation,
  StorylineDocument,
} from "../types";

interface LegacyAuditViewProps {
  manifest: Manifest;
  audit: AuditReport;
  attestation: ReleaseAttestation | null;
  storylines: StorylineDocument[];
}

const errorLabels: Array<[string, string]> = [
  ["invalidReferences", "无效引用"],
  ["uncitedBlocks", "无引用剧本块"],
  ["unmarkedAdaptations", "未标记改编"],
  ["omittedEvidence", "遗漏证据"],
  ["invalidCharacterInferences", "无效角色推断"],
];
const requiredAttestationChecks: Array<
  keyof ReleaseAttestation["checks"]
> = [
  "candidateContentGate",
  "unitTests",
  "componentTests",
  "endToEndTests",
  "productionBuild",
  "secretScan",
];

export function isMatchingAttestation(
  manifest: Manifest,
  audit: AuditReport,
  attestation: ReleaseAttestation | null,
) {
  const candidateDigest = audit.candidateArtifactDigest?.trim();
  const auditDigest = manifest.artifacts.auditReportDigest?.trim();
  const buildDigest = manifest.artifacts.productionBuildDigest?.trim();
  const attestedCandidateDigest =
    attestation?.candidateArtifactDigest?.trim();
  const attestedAuditDigest = attestation?.auditReportDigest?.trim();
  const attestedBuildDigest =
    attestation?.productionBuildDigest?.trim();

  return Boolean(
    attestation?.publishable &&
      audit.candidateContentPassed &&
      manifest.sourceDigest.trim() &&
      audit.sourceDigest.trim() &&
      manifest.sourceDigest === audit.sourceDigest &&
      candidateDigest &&
      auditDigest &&
      buildDigest &&
      attestedCandidateDigest === candidateDigest &&
      attestedAuditDigest === auditDigest &&
      attestedBuildDigest === buildDigest &&
      requiredAttestationChecks.every(
        (check) => attestation.checks[check] === true,
      ),
  );
}

function LegacyAuditView({
  manifest,
  audit,
  attestation,
  storylines,
}: LegacyAuditViewProps) {
  const publishable = isMatchingAttestation(manifest, audit, attestation);
  const number = new Intl.NumberFormat("zh-CN");
  const characterAttributions = storylines.reduce<
    Record<CharacterIdentityStatus, number>
  >(
    (totals, storyline) => {
      for (const status of ["known", "inferred", "unknown"] as const) {
        totals[status] += storyline.metrics.characterCounts[status] ?? 0;
      }
      return totals;
    },
    { known: 0, inferred: 0, unknown: 0 },
  );
  const adaptations = storylines.reduce<
    Partial<Record<AdaptationKind, number>>
  >((totals, storyline) => {
    for (const [kind, count] of Object.entries(
      storyline.metrics.adaptationCounts,
    )) {
      const adaptationKind = kind as AdaptationKind;
      totals[adaptationKind] = (totals[adaptationKind] ?? 0) + (count ?? 0);
    }
    return totals;
  }, {});

  return (
    <main className="audit-view" aria-label="覆盖与发布审计">
      <p className="eyebrow">AUDIT &amp; RELEASE ATTESTATION</p>
      <h1>覆盖与发布审计</h1>
      <div className={`audit-status ${publishable ? "success" : "candidate"}`}>
        {publishable ? (
          <ShieldCheck aria-hidden="true" />
        ) : audit.candidateContentPassed ? (
          <CheckCircle2 aria-hidden="true" />
        ) : (
          <CircleAlert aria-hidden="true" />
        )}
        <div>
          <strong>
            {publishable
              ? "已通过最终发布认证"
              : audit.candidateContentPassed
                ? "内容候选已通过，尚未发布认证"
                : "内容候选未通过"}
          </strong>
          <span>
            {publishable
              ? "候选资料与构建摘要一致"
              : "候选审计不会单独授权发布。"}
          </span>
        </div>
      </div>

      <section className="audit-metrics" aria-label="覆盖指标">
        <article>
          <span>主线任务覆盖</span>
          <strong>
            {audit.coverage.coveredMainQuests} /{" "}
            {audit.coverage.totalMainQuests}
          </strong>
        </article>
        <article>
          <span>故事线覆盖</span>
          <strong>
            {audit.coverage.validStorylines} /{" "}
            {audit.coverage.totalStorylines}
          </strong>
        </article>
        <article>
          <span>证据去向覆盖</span>
          <strong>
            {number.format(audit.coverage.disposedEvidenceItems)} /{" "}
            {number.format(audit.coverage.totalEvidenceItems)}
          </strong>
        </article>
        <article>
          <span>试点 4+19</span>
          <strong>
            {audit.pilot.actualQuestCount} /{" "}
            {audit.pilot.expectedQuestCount}
          </strong>
        </article>
      </section>

      <div className="audit-columns">
        <section className="audit-card">
          <h2>角色归属</h2>
          <div className="tag-grid">
            <span>已知 {characterAttributions.known}</span>
            <span>推断 {characterAttributions.inferred}</span>
            <span>未知 {characterAttributions.unknown}</span>
          </div>
        </section>
        <section className="audit-card">
          <h2>改编标记</h2>
          <div className="tag-grid">
            {Object.entries(adaptations).map(([kind, count]) => (
              <span key={kind}>
                {kind} {count}
              </span>
            ))}
          </div>
        </section>
      </div>

      <section className="audit-card">
        <h2>错误计数</h2>
        <dl className="error-counts">
          {errorLabels.map(([name, label]) => (
            <div key={name}>
              <dt>{label}</dt>
              <dd>{audit.errorCounts[name] ?? 0}</dd>
            </div>
          ))}
        </dl>
      </section>

      <section className="audit-card">
        <h2>故事线明细</h2>
        <div className="audit-storylines">
          {storylines.map((storyline) => {
            const errors = audit.issues.filter(
              (issue) =>
                issue.severity === "error" &&
                issue.storylineId === storyline.storyline.storylineId,
            ).length;
            return (
            <Collapsible.Root key={storyline.storyline.storylineId}>
              <Collapsible.Trigger
                className="audit-storyline-trigger"
                aria-label={`故事线 ${storyline.storyline.storylineId}`}
              >
                <span>Storyline {storyline.storyline.storylineId}</span>
                <ChevronDown aria-hidden="true" size={16} />
              </Collapsible.Trigger>
              <Collapsible.Content className="audit-storyline-detail">
                <span>
                  任务 {storyline.metrics.sceneCoveredQuestCount}/
                  {storyline.metrics.questCount}
                </span>
                <span>
                  证据 {storyline.metrics.disposedEvidenceItems}/
                  {storyline.metrics.totalEvidenceItems}
                </span>
                <span>错误 {errors}</span>
              </Collapsible.Content>
            </Collapsible.Root>
          )})}
        </div>
      </section>

      <footer className="audit-digests">
        <span>Schema v{audit.schemaVersion}</span>
        <span>Source {audit.sourceDigest}</span>
        <span>Model {audit.model}</span>
      </footer>
    </main>
  );
}

interface FullAuditViewProps {
  audit: FullAuditReport;
}

function FullAuditView({ audit }: FullAuditViewProps) {
  return (
    <main className="audit-view" aria-label="完整剧情语料审计">
      <p className="eyebrow">FULL CORPUS AUDIT</p>
      <h1>完整剧情语料审计</h1>
      <div
        className={`audit-status ${
          audit.candidateContentPassed ? "success" : "candidate"
        }`}
      >
        {audit.candidateContentPassed ? (
          <CheckCircle2 aria-hidden="true" />
        ) : (
          <CircleAlert aria-hidden="true" />
        )}
        <div>
          <strong>
            {audit.candidateContentPassed
              ? "完整候选内容已通过"
              : "完整候选内容未通过"}
          </strong>
          <span>主线、支线、来源与匹配采用独立覆盖门禁。</span>
        </div>
      </div>
      <section className="audit-metrics" aria-label="完整覆盖指标">
        <article>
          <span>全部任务</span>
          <strong>{audit.coverage.quests}</strong>
        </article>
        <article>
          <span>主线任务</span>
          <strong>{audit.coverage.mainQuests}</strong>
        </article>
        <article>
          <span>主线故事线</span>
          <strong>{audit.coverage.mainStorylines}</strong>
        </article>
        <article>
          <span>非主线分类</span>
          <strong>{audit.coverage.classifiedNonMainQuests}</strong>
        </article>
        <article>
          <span>叙事支线摘要</span>
          <strong>{audit.coverage.narrativeSideSummaries}</strong>
        </article>
        <article>
          <span>支线电影剧本</span>
          <strong>{audit.coverage.sideScreenplays}</strong>
        </article>
      </section>
      <div className="audit-columns">
        <section className="audit-card">
          <h2>支线类别</h2>
          <div className="tag-grid">
            {Object.entries(audit.categoryCounts ?? {}).map(
              ([category, count]) => (
                <span key={category}>
                  {category} {count}
                </span>
              ),
            )}
          </div>
        </section>
        <section className="audit-card">
          <h2>匹配等级</h2>
          <div className="tag-grid">
            {Object.entries(audit.matchLevelCounts).map(
              ([level, count]) => (
                <span key={level}>
                  {level} {count}
                </span>
              ),
            )}
          </div>
        </section>
      </div>
      <section className="audit-card">
        <h2>问题</h2>
        {audit.issues.length === 0 ? (
          <p>无阻断问题。</p>
        ) : (
          <ul>
            {audit.issues.map((issue, index) => (
              <li key={`${issue.code}-${index}`}>
                {issue.code} · {issue.messageZh}
              </li>
            ))}
          </ul>
        )}
      </section>
      <footer className="audit-digests">
        <span>Schema v{audit.schemaVersion}</span>
        <span>Source {audit.sourceDigest}</span>
      </footer>
    </main>
  );
}

type AuditViewProps = LegacyAuditViewProps | FullAuditViewProps;

export function AuditView(props: AuditViewProps) {
  if ("manifest" in props) {
    return <LegacyAuditView {...props} />;
  }
  return <FullAuditView {...props} />;
}
