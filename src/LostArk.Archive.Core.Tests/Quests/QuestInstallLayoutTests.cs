using LostArk.Archive.Core.Quests;
using Xunit;

namespace LostArk.Archive.Core.Tests.Quests;

public sealed class QuestInstallLayoutTests
{
    [Theory]
    [InlineData(false)]
    [InlineData(true)]
    public void Resolve_accepts_game_root_or_efgame(bool passEfGame)
    {
        using var fixture = ExtractedGameFixture.Create();
        var input = passEfGame ? fixture.EfGameRoot : fixture.Root;

        var layout = QuestInstallLayout.Resolve(input);

        Assert.Equal(fixture.EfGameRoot, layout.EfGameRoot);
        Assert.Equal(fixture.QuestDirectory, layout.QuestDirectory);
        Assert.Equal(fixture.GameMsgDatabasePath, layout.GameMsgDatabasePath);
        Assert.Equal(fixture.QuestMainGroupDatabasePath, layout.QuestMainGroupDatabasePath);
    }

    [Theory]
    [InlineData(false)]
    [InlineData(true)]
    public void Resolve_accepts_a_trailing_directory_separator(bool passEfGame)
    {
        using var fixture = ExtractedGameFixture.Create();
        var input = (passEfGame ? fixture.EfGameRoot : fixture.Root) + Path.DirectorySeparatorChar;

        var layout = QuestInstallLayout.Resolve(input);

        Assert.Equal(fixture.EfGameRoot, layout.EfGameRoot);
    }

    [Fact]
    public void Resolve_reports_missing_quest_directory()
    {
        using var fixture = ExtractedGameFixture.Create(createQuestDirectory: false);

        var error = Assert.Throws<DirectoryNotFoundException>(
            () => QuestInstallLayout.Resolve(fixture.EfGameRoot));

        Assert.Contains("Quest", error.Message, StringComparison.OrdinalIgnoreCase);
    }

    [Fact]
    public void Resolve_reports_missing_game_message_database()
    {
        using var fixture = ExtractedGameFixture.Create(createGameMsgDatabase: false);

        var error = Assert.Throws<FileNotFoundException>(
            () => QuestInstallLayout.Resolve(fixture.EfGameRoot));

        Assert.Contains("EFTable_GameMsg.db", error.Message, StringComparison.OrdinalIgnoreCase);
    }

    private sealed class ExtractedGameFixture : IDisposable
    {
        private ExtractedGameFixture(string root)
        {
            Root = root;
            EfGameRoot = Path.Combine(root, "EFGame");
            QuestDirectory = Path.Combine(EfGameRoot, "data1", "Common_Extra", "XMLData", "Quest");
            var tables = Path.Combine(EfGameRoot, "data2", "EFGame_Extra", "ClientData", "TableData");
            GameMsgDatabasePath = Path.Combine(tables, "EFTable_GameMsg.db");
            QuestMainGroupDatabasePath = Path.Combine(tables, "EFTable_QuestMainGroup.db");
        }

        public string Root { get; }
        public string EfGameRoot { get; }
        public string QuestDirectory { get; }
        public string GameMsgDatabasePath { get; }
        public string QuestMainGroupDatabasePath { get; }

        public static ExtractedGameFixture Create(
            bool createQuestDirectory = true,
            bool createGameMsgDatabase = true)
        {
            var root = Path.Combine(Path.GetTempPath(), $"lostark-quest-tests-{Guid.NewGuid():N}");
            var fixture = new ExtractedGameFixture(root);
            Directory.CreateDirectory(Path.GetDirectoryName(fixture.GameMsgDatabasePath)!);
            if (createQuestDirectory)
            {
                Directory.CreateDirectory(fixture.QuestDirectory);
            }

            if (createGameMsgDatabase)
            {
                File.WriteAllBytes(fixture.GameMsgDatabasePath, []);
            }

            File.WriteAllBytes(fixture.QuestMainGroupDatabasePath, []);
            return fixture;
        }

        public void Dispose()
        {
            Directory.Delete(Root, recursive: true);
        }
    }
}
