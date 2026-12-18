namespace LostArk.Archive.Core.Quests;

[Flags]
public enum QuestLanguages
{
    None = 0,
    Chinese = 1,
    Korean = 2,
    Both = Chinese | Korean
}
