namespace LostArk.Archive.Core.Quests;

public enum QuestExportScope
{
    All,
    Main
}

public sealed class QuestExportOptions
{
    public required string SourcePath { get; init; }
    public required string OutputPath { get; init; }
    public QuestLanguages Languages { get; init; } = QuestLanguages.Both;
    public QuestExportScope Scope { get; init; } = QuestExportScope.All;
    public bool Indented { get; init; } = true;
}
