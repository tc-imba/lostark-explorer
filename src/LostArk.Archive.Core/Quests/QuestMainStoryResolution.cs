namespace LostArk.Archive.Core.Quests;

public sealed record QuestMainStoryResolution(
    IReadOnlyDictionary<int, IReadOnlyList<int>> GroupIdsByQuest,
    IReadOnlyList<string> Warnings);
