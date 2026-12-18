"""Typed public contracts mirrored from the Story Explorer frontend."""

from __future__ import annotations

from typing import Literal, NotRequired, TypedDict


FULL_SCHEMA_VERSION = 2


EvidenceKind = Literal[
    "title",
    "summary",
    "storyNode",
    "dialogue",
    "choice",
    "visual",
    "result",
    "failure",
    "other",
]
ProvenanceMode = Literal["verbatim", "normalized", "adapted"]
AdaptationKind = Literal[
    "bridge",
    "compression",
    "reorder",
    "merged-dialogue",
    "rewritten-dialogue",
    "inferred-action",
    "inferred-setting",
    "inferred-character",
    "other",
]
BlockType = Literal["action", "dialogue", "fact", "choice", "visual", "result"]
CharacterStatus = Literal["known", "inferred", "unknown"]
Destination = Literal["screenplay", "appendix"]
AppendixReason = Literal[
    "duplicate",
    "ui-only",
    "non-narrative",
    "conflicting",
    "chronology-uncertain",
    "speaker-uncertain",
    "retained-verbatim",
    "other",
]
SearchKind = Literal["screenplay", "evidence", "appendix"]
StoryQuestClassification = Literal["main", "non-main"]
QuestRelationshipType = Literal[
    "precede",
    "choice-precede",
    "progress",
    "none-progress",
    "incomplete",
    "exclusive",
]
CutsceneStatus = Literal["confirmed", "unconfirmed", "conflicting"]


class QuestRelationship(TypedDict):
    type: QuestRelationshipType
    className: str
    questIds: list[int]
    offset: int
    confidence: Literal["typed"]


class StorySourceQuest(TypedDict):
    questId: int
    classification: StoryQuestClassification
    isMainStoryInferred: bool
    mainGroupIds: list[int]
    referencedQuestIds: list[int]
    relationships: list[QuestRelationship]
    cutsceneIds: list[str]
    characterIds: list[str]
    evidence: NotRequired[list[dict[str, object]]]
    sourcePath: NotRequired[str]
    explicitLocalizationKeys: NotRequired[list[str]]
    texts: NotRequired[list[dict[str, object]]]
    zones: NotRequired[list[int]]


class CutsceneSourceEntry(TypedDict):
    evidenceId: str
    localizationKey: NotRequired[str]
    textZh: NotRequired[str]
    characterId: NotRequired[str]
    duplicateOf: NotRequired[str]


class CutsceneSource(TypedDict):
    cutsceneId: str
    status: CutsceneStatus
    questIds: list[int]
    characterIds: list[str]
    entries: list[CutsceneSourceEntry]
    sceneReplayId: NotRequired[int]
    zoneIds: NotRequired[list[int]]
    triggerUnitIds: NotRequired[list[int]]
    warnings: NotRequired[list[str]]


class CharacterCatalogEntry(TypedDict):
    characterId: str
    displayName: str
    aliases: list[str]
    evidenceIds: list[str]
    npcIds: NotRequired[list[int]]
    localizationKeys: NotRequired[list[str]]


class StorySourceCounts(TypedDict):
    quests: int
    main: int
    nonMain: int
    cutscenes: int
    characters: int


class StorySourceDocument(TypedDict):
    schemaVersion: Literal[2]
    generatedAtUtc: str
    sourceDigest: str
    counts: StorySourceCounts
    quests: list[StorySourceQuest]
    cutscenes: list[CutsceneSource]
    characters: list[CharacterCatalogEntry]
    warnings: list[str | dict[str, object]]


MainCharacterAssessment = Literal["identified", "unknown", "none-visible"]
MainCharacterStatus = Literal["known", "inferred", "unknown"]
MainDispositionDestination = Literal[
    "screenplay",
    "reference-only",
    "gameplay-only",
    "duplicate",
]


class MainAdaptation(TypedDict):
    kinds: list[AdaptationKind]
    noteZh: str


class MainBlockProvenance(TypedDict):
    mode: Literal["verbatim", "normalized", "adapted"]
    evidenceIds: list[str]
    adaptation: NotRequired[MainAdaptation]


class MainBlock(TypedDict):
    blockId: str
    type: BlockType
    textZh: str
    provenance: MainBlockProvenance


class MainCharacter(TypedDict):
    characterId: str
    displayName: str
    status: MainCharacterStatus
    confidence: float
    evidenceIds: list[str]
    rationaleZh: str


class MainShotProvenance(TypedDict):
    questEvidenceIds: list[str]
    cutsceneEvidenceIds: list[str]


class MainShot(TypedDict):
    shotId: str
    sequence: int
    characterAssessment: MainCharacterAssessment
    characters: list[MainCharacter]
    blocks: list[MainBlock]
    provenance: MainShotProvenance


class MainScene(TypedDict):
    sceneId: str
    sequence: int
    headingZh: str
    questIds: list[int]
    cutsceneIds: list[str]
    shots: list[MainShot]


class MainSynopsisFact(TypedDict):
    textZh: str
    evidenceIds: list[str]


class MainDisposition(TypedDict):
    evidenceId: str
    destination: MainDispositionDestination
    shotIds: list[str]
    reasonZh: str


class MainMetrics(TypedDict):
    questCount: int
    cutsceneCount: int
    sceneCount: int
    shotCount: int
    narrativeEvidenceCount: int
    disposedEvidenceCount: int


class MainStoryline(TypedDict):
    storylineId: str
    groupIds: list[int]
    slug: str
    displayTitle: str


class MainStoryDocument(TypedDict):
    schemaVersion: Literal[2]
    storyline: MainStoryline
    titleZh: str
    synopsisZh: str
    synopsisProvenance: list[MainSynopsisFact]
    questIds: list[int]
    cutsceneIds: list[str]
    scenes: list[MainScene]
    dispositions: list[MainDisposition]
    metrics: MainMetrics


class SideStoryBranch(TypedDict):
    kind: str
    fromQuestIds: list[int]
    toQuestIds: list[int]
    relationshipType: str


class SideStoryVariant(TypedDict):
    classKey: str
    questIds: list[int]
    alternateGroupId: int


class SideStoryDefinition(TypedDict):
    sideStoryId: str
    rootQuestIds: list[int]
    orderedQuestIds: list[int]
    branches: list[SideStoryBranch]
    classVariants: list[SideStoryVariant]
    orderingBasis: str
    warnings: list[str]


class SideAvailability(TypedDict):
    classKeys: list[str]
    repeatable: bool
    historicalEvent: bool
    warnings: list[str]


class SideStoryDocument(TypedDict):
    schemaVersion: Literal[2]
    sideStory: SideStoryDefinition
    availability: SideAvailability
    titleZh: str
    shortSummaryZh: str
    fullSummaryZh: str
    fullSummaryProvenance: list[MainSynopsisFact]
    questIds: list[int]
    cutsceneIds: list[str]
    scenes: list[MainScene]
    dispositions: list[MainDisposition]
    metrics: MainMetrics


class EvidenceItem(TypedDict):
    evidenceId: str
    questId: int
    localizationKey: str
    kind: EvidenceKind
    rawChinese: str
    normalizedChinese: str
    explicitlyReferenced: bool
    sourceOrder: int
    soundEvent: NotRequired[str]
    duplicateOf: NotRequired[str]


class SourceQuest(TypedDict):
    questId: int
    title: str
    inferredMainStory: Literal[True]
    fullArcCombination: list[int]
    referencedQuestIds: list[int]
    evidence: list[EvidenceItem]


class StorylineDefinition(TypedDict):
    storylineId: str
    groupIds: list[int]
    slug: str
    displayTitle: str
    questIds: list[int]
    orderBasis: Literal["dependency", "mixed", "numeric"]
    orderNotes: list[str]
    corpusOrderNotes: NotRequired[list[str]]


class Adaptation(TypedDict):
    kinds: list[AdaptationKind]
    noteZh: str


class Provenance(TypedDict):
    mode: ProvenanceMode
    evidenceIds: list[str]
    questIds: list[int]
    adaptation: NotRequired[Adaptation]


class CharacterAttribution(TypedDict):
    characterId: str
    displayName: str
    status: CharacterStatus
    confidence: float
    evidenceIds: list[str]
    rationaleZh: str


class ScreenplayBlock(TypedDict):
    blockId: str
    type: BlockType
    textZh: str
    provenance: Provenance
    character: NotRequired[CharacterAttribution]


class Scene(TypedDict):
    sceneId: str
    storylineId: str
    sequence: int
    headingZh: str
    questIds: list[int]
    blocks: list[ScreenplayBlock]


class EvidenceDisposition(TypedDict):
    evidenceId: str
    questId: int
    destination: Destination
    blockIds: list[str]
    appendixEntryId: NotRequired[str]
    appendixReason: NotRequired[AppendixReason]
    noteZh: NotRequired[str]


class AppendixEntry(TypedDict):
    appendixEntryId: str
    evidenceIds: list[str]
    questIds: list[int]
    reason: AppendixReason
    sourceTextZh: list[str]
    noteZh: str


class SynopsisFact(TypedDict):
    textZh: str
    evidenceIds: list[str]
    questIds: list[int]


class AdaptationCounts(TypedDict, total=False):
    bridge: int
    compression: int
    reorder: int
    merged_dialogue: int
    rewritten_dialogue: int
    inferred_action: int
    inferred_setting: int
    inferred_character: int
    other: int


class CharacterCounts(TypedDict):
    known: int
    inferred: int
    unknown: int


class StorylineMetrics(TypedDict):
    questCount: int
    sceneCoveredQuestCount: int
    totalEvidenceItems: int
    disposedEvidenceItems: int
    adaptationCounts: dict[AdaptationKind, int]
    characterCounts: CharacterCounts


class StorylineDocument(TypedDict):
    schemaVersion: int
    storyline: StorylineDefinition
    synopsisZh: str
    synopsisProvenance: list[SynopsisFact]
    questIds: list[int]
    scenes: list[Scene]
    appendix: list[AppendixEntry]
    dispositions: list[EvidenceDisposition]
    metrics: StorylineMetrics


class StorylineManifestEntry(TypedDict):
    storylineId: str
    groupIds: list[int]
    slug: str
    displayTitle: str
    questCount: int
    questIds: list[int]
    storyPath: str
    markdownPath: str
    jsonPath: str


class ManifestTotals(TypedDict):
    coveredMainQuests: int
    totalMainQuests: int
    validStorylines: int
    totalStorylines: int


class ManifestArtifacts(TypedDict):
    searchIndexPath: str
    auditReportPath: str
    allMarkdownPath: str
    allJsonPath: str
    releaseAttestationPath: NotRequired[str]
    auditReportDigest: NotRequired[str]
    productionBuildDigest: NotRequired[str]


class Manifest(TypedDict):
    schemaVersion: int
    generatedAtUtc: str
    sourceDigest: str
    model: str
    totals: ManifestTotals
    artifacts: ManifestArtifacts
    storylines: list[StorylineManifestEntry]


class SearchIndexEntry(TypedDict):
    id: str
    storylineId: str
    kind: SearchKind
    titleZh: str
    textZh: str
    questId: NotRequired[int]
    evidenceId: NotRequired[str]
    blockId: NotRequired[str]


class SearchIndex(TypedDict):
    schemaVersion: int
    results: list[SearchIndexEntry]


class AuditIssue(TypedDict):
    code: str
    severity: Literal["error", "warning"]
    messageZh: str
    storylineId: NotRequired[str]
    questId: NotRequired[int]
    blockId: NotRequired[str]
    evidenceId: NotRequired[str]


class CoverageMetrics(TypedDict):
    totalMainQuests: int
    coveredMainQuests: int
    totalStorylines: int
    validStorylines: int
    totalEvidenceItems: int
    disposedEvidenceItems: int
    screenplayEvidenceItems: int
    appendixEvidenceItems: int


class PilotAudit(TypedDict):
    storylineId: str
    expectedQuestCount: int
    actualQuestCount: int
    passed: bool


class AuditReport(TypedDict):
    schemaVersion: int
    generatedAtUtc: str
    sourceDigest: str
    candidateArtifactDigest: str
    model: str
    pilot: PilotAudit
    coverage: CoverageMetrics
    errorCounts: dict[str, int]
    warningCounts: dict[str, int]
    issues: list[AuditIssue]
    candidateContentPassed: bool
    publishable: Literal[False]
    characterAttributions: NotRequired[CharacterCounts]
    adaptations: NotRequired[dict[AdaptationKind, int]]
    storylines: NotRequired[list[dict[str, str | int]]]


class ValidationResult(TypedDict):
    coverage: CoverageMetrics
    issues: list[AuditIssue]
    errorCounts: dict[str, int]
    warningCounts: dict[str, int]
    characterAttributions: CharacterCounts
    adaptations: dict[AdaptationKind, int]
    candidateContentPassed: bool
    publishable: Literal[False]
    storylineId: NotRequired[str]


class ReleaseChecks(TypedDict):
    candidateContentGate: Literal[True]
    unitTests: Literal[True]
    componentTests: Literal[True]
    endToEndTests: Literal[True]
    productionBuild: Literal[True]
    secretScan: Literal[True]


class ReleaseAttestation(TypedDict):
    schemaVersion: int
    attestedAtUtc: str
    candidateArtifactDigest: str
    auditReportDigest: str
    productionBuildDigest: str
    checks: ReleaseChecks
    publishable: Literal[True]


class FullManifestCounts(TypedDict):
    quests: int
    mainQuests: int
    nonMainQuests: int
    mainStorylines: int
    narrativeSideQuests: int
    sideStories: int
    cutscenes: int
    matches: int


class FullManifestMain(TypedDict):
    manifestPath: str
    storylineCount: int
    questCount: int


class FullManifestSide(TypedDict):
    manifestPath: str
    storyCount: int
    classifiedNonMainQuestCount: int
    narrativeQuestCount: int


class FullManifestArtifacts(TypedDict):
    questRoot: str
    cutsceneRoot: str
    matchByMainRoot: str
    matchBySideRoot: str
    searchIndexPath: str
    auditReportPath: str
    allMainJsonPath: str
    allMainMarkdownPath: str
    allSideSummariesJsonPath: str
    allSideSummariesMarkdownPath: str
    allSideScreenplaysJsonPath: str
    releaseAttestationPath: NotRequired[str]
    candidateArtifactDigest: NotRequired[str]
    auditReportDigest: NotRequired[str]
    productionBuildDigest: NotRequired[str]


class FullManifest(TypedDict):
    schemaVersion: Literal[2]
    generatedAtUtc: str
    sourceDigest: str
    counts: FullManifestCounts
    main: FullManifestMain
    side: FullManifestSide
    artifacts: FullManifestArtifacts


class FullAuditCoverage(TypedDict):
    quests: str
    mainQuests: str
    mainStorylines: str
    classifiedNonMainQuests: str
    narrativeSideSummaries: str
    sideScreenplays: str


class FullAuditReport(TypedDict):
    schemaVersion: Literal[2]
    generatedAtUtc: str
    sourceDigest: str
    coverage: FullAuditCoverage
    categoryCounts: dict[str, int]
    matchLevelCounts: dict[str, int]
    cutsceneCoverage: dict[str, str | int]
    errorCounts: dict[str, int]
    warningCounts: dict[str, int]
    issues: list[AuditIssue]
    candidateContentPassed: bool
    publishable: Literal[False]
