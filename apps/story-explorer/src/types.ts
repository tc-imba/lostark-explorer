export type EvidenceKind =
  | "title"
  | "summary"
  | "storyNode"
  | "dialogue"
  | "choice"
  | "visual"
  | "result"
  | "failure"
  | "other";

export interface EvidenceItem {
  evidenceId: string;
  questId: number;
  localizationKey: string;
  kind: EvidenceKind;
  rawChinese: string;
  normalizedChinese: string;
  soundEvent?: string;
  explicitlyReferenced: boolean;
  sourceOrder: number;
  duplicateOf?: string;
}

export interface SourceQuest {
  questId: number;
  title: string;
  inferredMainStory: true;
  fullArcCombination: number[];
  referencedQuestIds: number[];
  evidence: EvidenceItem[];
}

export interface StorylineDefinition {
  storylineId: string;
  groupIds: number[];
  slug: string;
  displayTitle: string;
  questIds: number[];
  orderBasis: "dependency" | "mixed" | "numeric";
  orderNotes: string[];
}

export type ProvenanceMode = "verbatim" | "normalized" | "adapted";

export type AdaptationKind =
  | "bridge"
  | "compression"
  | "reorder"
  | "merged-dialogue"
  | "rewritten-dialogue"
  | "inferred-action"
  | "inferred-setting"
  | "inferred-character"
  | "connective-prose"
  | "discontinuity-marker"
  | "screenplay-action"
  | "screenplay-prose"
  | "other";

export interface Provenance {
  mode: ProvenanceMode;
  evidenceIds: string[];
  questIds: number[];
  adaptation?: {
    kinds: AdaptationKind[];
    noteZh: string;
  };
}

export type CharacterIdentityStatus = "known" | "inferred" | "unknown";

export interface CharacterAttribution {
  characterId: string;
  displayName: string;
  status: CharacterIdentityStatus;
  confidence: number;
  evidenceIds: string[];
  rationaleZh: string;
}

export type ScreenplayBlockType =
  | "action"
  | "dialogue"
  | "discontinuity"
  | "fact"
  | "choice"
  | "visual"
  | "result";

export interface ScreenplayBlock {
  blockId: string;
  type: ScreenplayBlockType;
  textZh: string;
  character?: CharacterAttribution;
  provenance: Provenance;
}

export interface Scene {
  sceneId: string;
  storylineId: string;
  sequence: number;
  headingZh: string;
  questIds: number[];
  blocks: ScreenplayBlock[];
}

export type AppendixReason =
  | "duplicate"
  | "ui-only"
  | "non-narrative"
  | "conflicting"
  | "chronology-uncertain"
  | "speaker-uncertain"
  | "retained-verbatim"
  | "other";

export interface EvidenceDisposition {
  evidenceId: string;
  questId: number;
  destination: "screenplay" | "appendix";
  blockIds: string[];
  appendixEntryId?: string;
  appendixReason?: AppendixReason;
  noteZh?: string;
}

export interface AppendixEntry {
  appendixEntryId: string;
  evidenceIds: string[];
  questIds: number[];
  reason: AppendixReason;
  sourceTextZh: string[];
  noteZh: string;
}

export interface StorylineMetrics {
  questCount: number;
  sceneCoveredQuestCount: number;
  totalEvidenceItems: number;
  disposedEvidenceItems: number;
  adaptationCounts: Partial<Record<AdaptationKind, number>>;
  characterCounts: Record<CharacterIdentityStatus, number>;
}

export interface StorylineDocument {
  schemaVersion: number;
  storyline: StorylineDefinition;
  synopsisZh: string;
  questIds: number[];
  scenes: Scene[];
  appendix: AppendixEntry[];
  dispositions: EvidenceDisposition[];
  metrics: StorylineMetrics;
}

export interface StorylineManifestEntry {
  storylineId: string;
  groupIds: number[];
  slug: string;
  displayTitle: string;
  questCount: number;
  questIds: number[];
  storyPath: string;
  markdownPath: string;
  jsonPath: string;
}

export interface Manifest {
  schemaVersion: number;
  generatedAtUtc: string;
  sourceDigest: string;
  model: string;
  totals: {
    coveredMainQuests: number;
    totalMainQuests: number;
    validStorylines: number;
    totalStorylines: number;
  };
  artifacts: {
    searchIndexPath: string;
    auditReportPath: string;
    releaseAttestationPath?: string;
    auditReportDigest?: string;
    productionBuildDigest?: string;
    allMarkdownPath: string;
    allJsonPath: string;
  };
  storylines: StorylineManifestEntry[];
}

export interface SearchIndexEntry {
  id: string;
  storylineId: string;
  kind: "screenplay" | "evidence" | "appendix";
  titleZh: string;
  textZh: string;
  questId?: number;
  evidenceId?: string;
  blockId?: string;
}

export interface SearchIndex {
  schemaVersion: number;
  results: SearchIndexEntry[];
}

export interface AuditIssue {
  code: string;
  severity: "error" | "warning";
  storylineId?: string;
  questId?: number;
  blockId?: string;
  evidenceId?: string;
  messageZh: string;
}

export interface AuditReport {
  schemaVersion: number;
  generatedAtUtc: string;
  sourceDigest: string;
  candidateArtifactDigest: string;
  model: string;
  pilot: {
    storylineId: string;
    expectedQuestCount: number;
    actualQuestCount: number;
    passed: boolean;
  };
  coverage: {
    totalMainQuests: number;
    coveredMainQuests: number;
    totalStorylines: number;
    validStorylines: number;
    totalEvidenceItems: number;
    disposedEvidenceItems: number;
    screenplayEvidenceItems: number;
    appendixEvidenceItems: number;
  };
  errorCounts: Record<string, number>;
  warningCounts: Record<string, number>;
  issues: AuditIssue[];
  candidateContentPassed: boolean;
  publishable: false;
  characterAttributions?: Record<CharacterIdentityStatus, number>;
  adaptations?: Partial<Record<AdaptationKind, number>>;
  storylines?: Array<{
    storylineId: string;
    questCoverage: string;
    evidenceCoverage: string;
    errors: number;
  }>;
}

export interface ReleaseAttestation {
  schemaVersion: number;
  attestedAtUtc: string;
  candidateArtifactDigest: string;
  auditReportDigest: string;
  productionBuildDigest: string;
  checks: {
    candidateContentGate: true;
    unitTests: true;
    componentTests: true;
    endToEndTests: true;
    productionBuild: true;
    secretScan: true;
  };
  publishable: true;
}

export type StoryKind = "main" | "side";
export type ReferenceType = "quest" | "cutscene" | "supplement";
export type CharacterAssessment = "identified" | "unknown" | "none-visible";

export interface CinematicBlockProvenance {
  mode: "verbatim" | "normalized" | "adapted";
  evidenceIds: string[];
  adaptation?: {
    kinds: AdaptationKind[];
    noteZh: string;
  };
}

export interface CinematicBlock {
  blockId: string;
  type: ScreenplayBlockType;
  textZh: string;
  speakerZh?: string;
  provenance: CinematicBlockProvenance;
}

export interface ScreenplayShot {
  shotId: string;
  sequence: number;
  characterAssessment: CharacterAssessment;
  characters: CharacterAttribution[];
  blocks: CinematicBlock[];
  provenance: {
    questEvidenceIds: string[];
    cutsceneEvidenceIds: string[];
  };
}

export interface CinematicScene {
  sceneId: string;
  sequence: number;
  headingZh: string;
  questIds: number[];
  cutsceneIds: string[];
  transition?: {
    status: "continuous" | "inferred" | "discontinuous";
    textZh: string;
    evidenceIds: string[];
    reasons: string[];
  };
  shots: ScreenplayShot[];
}

export interface CinematicSynopsisFact {
  textZh: string;
  evidenceIds: string[];
}

export interface CinematicDisposition {
  evidenceId: string;
  destination:
    | "screenplay"
    | "reference-only"
    | "gameplay-only"
    | "duplicate";
  shotIds: string[];
  reasonZh: string;
}

export interface CinematicMetrics {
  questCount: number;
  supportingQuestCount?: number;
  cutsceneCount: number;
  sceneCount: number;
  shotCount: number;
  narrativeEvidenceCount: number;
  disposedEvidenceCount: number;
}

export interface MainStorylineDefinition {
  storylineId: string;
  chapterType: "prologue" | "main";
  groupIds: number[];
  slug: string;
  displayTitle: string;
}

export interface MainStoryDocument {
  schemaVersion: 2;
  storyline: MainStorylineDefinition;
  titleZh: string;
  synopsisZh: string;
  synopsisProvenance: CinematicSynopsisFact[];
  questIds: number[];
  cutsceneIds: string[];
  scenes: CinematicScene[];
  dispositions: CinematicDisposition[];
  metrics: CinematicMetrics;
}

export interface SideStoryBranch {
  kind: string;
  fromQuestIds: number[];
  toQuestIds: number[];
  relationshipType: string;
}

export interface SideStoryVariant {
  classKey: string;
  questIds: number[];
  alternateGroupId: number;
}

export interface SideStoryDefinitionV2 {
  sideStoryId: string;
  rootQuestIds: number[];
  orderedQuestIds: number[];
  branches: SideStoryBranch[];
  classVariants: SideStoryVariant[];
  orderingBasis: string;
  warnings: string[];
}

export interface SideAvailability {
  classKeys: string[];
  repeatable: boolean;
  historicalEvent: boolean;
  warnings: string[];
}

export interface SideStoryDocument {
  schemaVersion: 2;
  sideStory: SideStoryDefinitionV2;
  availability: SideAvailability;
  titleZh: string;
  shortSummaryZh: string;
  fullSummaryZh: string;
  fullSummaryProvenance: CinematicSynopsisFact[];
  questIds: number[];
  cutsceneIds: string[];
  scenes: CinematicScene[];
  dispositions: CinematicDisposition[];
  metrics: CinematicMetrics;
}

export interface CutsceneSourceEntry {
  evidenceId: string;
  sequence?: number;
  localizationKey?: string;
  textZh?: string;
  characterId?: string;
  duplicateOf?: string;
}

export interface CutsceneSource {
  cutsceneId: string;
  status: "confirmed" | "unconfirmed" | "conflicting";
  questIds: number[];
  characterIds: string[];
  entries: CutsceneSourceEntry[];
  sceneReplayId?: number;
  zoneIds?: number[];
  triggerUnitIds?: number[];
  warnings?: string[];
}

export type MatchLevel = "confirmed" | "high" | "thematic" | "rejected";
export type SupplementPlacement = "before" | "during" | "after";
export type SupplementType =
  | "character-background"
  | "worldbuilding"
  | "foreshadowing"
  | "concurrent-event"
  | "aftermath"
  | "resolution"
  | "alternate-perspective";

export interface SideMainMatch {
  sideStoryId: string;
  level: MatchLevel;
  target: {
    storylineId: string;
    sceneId: string | null;
    shotId: string | null;
  };
  placement: SupplementPlacement;
  supplementType: SupplementType;
  explanationZh: string;
  evidenceSignals: Array<Record<string, unknown> & { kind: string }>;
  availabilityWarnings: string[];
  defaultRecommendation: boolean;
}

export interface MatchShard {
  schemaVersion: 2;
  sideStoryId?: string;
  storylineId?: string;
  matches: SideMainMatch[];
}

export interface MainManifestEntry {
  storylineId: string;
  chapterType: "prologue" | "main";
  groupIds: number[];
  slug: string;
  displayTitle: string;
  questCount: number;
  questIds: number[];
  cutsceneCount: number;
  storyPath: string;
  jsonPath: string;
  markdownPath: string;
}

export interface MainManifest {
  schemaVersion: 2;
  sourceDigest: string;
  totals: {
    prologueChapters: string;
    mainQuests: string;
    mainStorylines: string;
  };
  artifacts: Record<string, string>;
  storylines: MainManifestEntry[];
}

export interface SideManifestEntry {
  sideStoryId: string;
  titleZh: string;
  shortSummaryZh: string;
  questCount: number;
  questIds: number[];
  cutsceneCount: number;
  availability: SideAvailability;
  categories?: string[];
  regions?: string[];
  matchedMainStorylineIds?: string[];
  storyPath: string;
  jsonPath: string;
  markdownPath: string;
}

export interface SideManifest {
  schemaVersion: 2;
  sourceDigest: string;
  totals: {
    classifiedNonMainQuests: number;
    narrativeQuestSummaries: number;
    sideStories: number;
    matches: number;
  };
  artifacts: Record<string, string>;
  mainDocumentDigests: Record<string, string>;
  stories: SideManifestEntry[];
}

export interface ManifestV2 {
  schemaVersion: 2;
  sourceDigest: string;
  main: {
    manifestPath: string;
    prologueCount?: number;
    chapterCount?: number;
    storylineCount: number;
  };
  side: {
    manifestPath: string;
    storyCount: number;
  };
  video?: {
    manifestPath: string;
    available: boolean;
  };
  artifacts: {
    searchIndexPath: string;
    auditReportPath: string;
    releaseAttestationPath?: string;
    allMainJsonPath?: string;
    allMainMarkdownPath?: string;
    allSideSummariesJsonPath?: string;
    allSideSummariesMarkdownPath?: string;
    allSideScreenplaysJsonPath?: string;
  };
}

export interface VideoManifest {
  schemaVersion: 1;
  catalogPath: string;
  byShotPathTemplate: string;
}

export interface VideoCatalogEntry {
  videoId: string;
  relativePath: string;
  displayName?: string;
  title?: string;
  durationMs?: number;
}

export interface VideoCatalog {
  schemaVersion: 1;
  videos: VideoCatalogEntry[];
}

export type VideoReferenceStatus =
  | "high-confidence"
  | "candidate"
  | "unresolved";
export type VideoReferenceUsage =
  | "usable"
  | "commentary"
  | "gameplay-heavy"
  | "unresolved";
export type VideoReviewStatus = "reviewed" | "unreviewed";

export interface ShotVideoReference {
  videoId: string;
  segmentId: string;
  startMs: number;
  endMs: number;
  confidence: number;
  status: VideoReferenceStatus;
  usage: VideoReferenceUsage;
  reviewStatus: VideoReviewStatus;
  referenceFramePaths: string[];
}

export interface ShotVideoReferences {
  schemaVersion: 1;
  shotId: string;
  videoStatus: "available" | "missing";
  reviewStatus: VideoReviewStatus;
  videoReferences: ShotVideoReference[];
}

export interface ShotVideoReferenceData {
  catalog: VideoCatalog;
  references: ShotVideoReferences;
}

export interface SourceReference {
  type: ReferenceType;
  refId: string;
  itemId: string;
}

export type CinematicSearchKind =
  | "main-screenplay"
  | "side-screenplay"
  | "quest-evidence"
  | "cutscene-evidence"
  | "supplement";

export interface CinematicSearchIndexEntry {
  id: string;
  kind: CinematicSearchKind;
  titleZh: string;
  textZh: string;
  storyKind: StoryKind;
  storyId: string;
  shotId?: string;
  reference?: SourceReference;
}

export interface CinematicSearchIndex {
  schemaVersion: 2;
  results: CinematicSearchIndexEntry[];
}

export interface FullAuditReport {
  schemaVersion: 2;
  sourceDigest: string;
  coverage: {
    quests: string;
    prologueChapters: string;
    mainQuests: string;
    mainStorylines: string;
    classifiedNonMainQuests: string;
    narrativeSideSummaries: string;
    sideScreenplays: string;
  };
  categoryCounts?: Record<string, number>;
  matchLevelCounts: Record<string, number>;
  issues: AuditIssue[];
  candidateContentPassed: boolean;
  publishable?: boolean;
}
