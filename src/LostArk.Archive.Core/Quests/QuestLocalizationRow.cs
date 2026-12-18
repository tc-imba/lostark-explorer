namespace LostArk.Archive.Core.Quests;

public sealed record QuestLocalizationRow(
    int QuestId,
    string Key,
    string? Chinese,
    string? Korean,
    string Sound);
