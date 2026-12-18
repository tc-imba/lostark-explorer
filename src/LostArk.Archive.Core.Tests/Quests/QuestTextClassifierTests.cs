using LostArk.Archive.Core.Quests;
using Xunit;

namespace LostArk.Archive.Core.Tests.Quests;

public sealed class QuestTextClassifierTests
{
    [Theory]
    [InlineData("que.1001.title", QuestTextKind.Title)]
    [InlineData("que.1001.summary", QuestTextKind.Summary)]
    [InlineData("que.1001.success", QuestTextKind.Success)]
    [InlineData("que.1001.01_02", QuestTextKind.StageObjective)]
    [InlineData("que.1001.Stagefail_01_01", QuestTextKind.Failure)]
    [InlineData("que.1001.talk_01", QuestTextKind.Talk)]
    [InlineData("que.1001.balloon_01", QuestTextKind.Balloon)]
    [InlineData("que.1001.pop_01", QuestTextKind.Popup)]
    [InlineData("que.1001.select_01", QuestTextKind.Choice)]
    [InlineData("que.1001.choice_02", QuestTextKind.Choice)]
    [InlineData("que.1001.fail_ui", QuestTextKind.Failure)]
    [InlineData("que.1001.summary_hint", QuestTextKind.Other)]
    public void Classify_maps_known_suffixes(string key, QuestTextKind expected)
    {
        Assert.Equal(expected, QuestTextClassifier.Classify(1001, key));
    }

    [Fact]
    public void Classify_rejects_a_key_for_another_quest()
    {
        Assert.Throws<ArgumentException>(
            () => QuestTextClassifier.Classify(1001, "que.2002.title"));
    }
}
