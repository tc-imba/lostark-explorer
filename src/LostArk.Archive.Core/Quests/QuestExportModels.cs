namespace LostArk.Archive.Core.Quests;

public sealed record QuestExportText(
    string Key,
    QuestTextKind Kind,
    string? Chinese,
    string? Korean,
    string Sound,
    bool ExplicitlyReferenced);

public sealed record QuestExportQuest(
    int QuestId,
    string SourcePath,
    bool IsMainStoryInferred,
    IReadOnlyList<int> MainGroupIds,
    IReadOnlyList<int> ReferencedQuestIds,
    IReadOnlyList<string> ExplicitLocalizationKeys,
    IReadOnlyList<QuestExportText> Texts);

public sealed record QuestExportDocument(
    int SchemaVersion,
    DateTimeOffset GeneratedAtUtc,
    string EfGameRoot,
    QuestLanguages Languages,
    QuestExportScope Scope,
    bool MainStoryMembershipInferred,
    int SourceQuestCount,
    int ExportedQuestCount,
    int LocalizationRowCount,
    IReadOnlyList<string> Warnings,
    IReadOnlyList<QuestExportQuest> Quests);

public sealed record QuestExportResult(string OutputPath, QuestExportDocument Document);
