using LostArk.Archive.Core.Quests;
using Xunit;

namespace LostArk.Archive.Core.Tests.Quests;

public sealed class QuestMainStoryResolverTests
{
    [Fact]
    public void Resolve_uses_a_deterministic_shortest_path_and_combines_groups()
    {
        var quests = new[]
        {
            Info(1, 2, 3),
            Info(2, 1, 4),
            Info(3, 1, 4),
            Info(4, 2, 3, 5),
            Info(5, 4)
        };
        var groups = new[]
        {
            new QuestMainGroup(10, 1, 4),
            new QuestMainGroup(20, 4, 5)
        };

        var result = QuestMainStoryResolver.Resolve(quests, groups);

        Assert.Equal([10], result.GroupIdsByQuest[1]);
        Assert.Equal([10], result.GroupIdsByQuest[2]);
        Assert.False(result.GroupIdsByQuest.ContainsKey(3));
        Assert.Equal([10, 20], result.GroupIdsByQuest[4]);
        Assert.Equal([20], result.GroupIdsByQuest[5]);
        Assert.Empty(result.Warnings);
    }

    [Fact]
    public void Resolve_keeps_available_endpoints_and_warns_when_no_path_exists()
    {
        var quests = new[] { Info(100), Info(200) };
        var groups = new[] { new QuestMainGroup(7, 100, 200) };

        var result = QuestMainStoryResolver.Resolve(quests, groups);

        Assert.Equal([7], result.GroupIdsByQuest[100]);
        Assert.Equal([7], result.GroupIdsByQuest[200]);
        Assert.Single(result.Warnings);
        Assert.Contains("group 7", result.Warnings[0], StringComparison.OrdinalIgnoreCase);
    }

    [Fact]
    public void Resolve_warns_when_an_endpoint_is_absent()
    {
        var result = QuestMainStoryResolver.Resolve(
            [Info(100)],
            [new QuestMainGroup(8, 100, 999)]);

        Assert.Equal([8], result.GroupIdsByQuest[100]);
        Assert.Single(result.Warnings);
        Assert.Contains("999", result.Warnings[0], StringComparison.Ordinal);
    }

    [Fact]
    public void Resolve_does_not_reverse_incoming_references_into_shortcuts()
    {
        var quests = new[]
        {
            Info(1, 5),
            Info(3, 1, 4),
            Info(4),
            Info(5, 6),
            Info(6, 4)
        };

        var result = QuestMainStoryResolver.Resolve(
            quests,
            [new QuestMainGroup(1, 1, 4)]);

        Assert.Equal([1], result.GroupIdsByQuest[1]);
        Assert.False(result.GroupIdsByQuest.ContainsKey(3));
        Assert.Equal([1], result.GroupIdsByQuest[5]);
        Assert.Equal([1], result.GroupIdsByQuest[6]);
        Assert.Equal([1], result.GroupIdsByQuest[4]);
    }

    private static QuestLoaInfo Info(int questId, params int[] references)
    {
        return new QuestLoaInfo(questId, $"{questId}.loa", [], references);
    }
}
