namespace LostArk.Archive.Core.Quests;

public sealed record QuestLoaInfo(
    int QuestId,
    string SourcePath,
    IReadOnlyList<string> ExplicitLocalizationKeys,
    IReadOnlyList<int> ReferencedQuestIds);
