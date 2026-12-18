using LostArk.Archive.Core.Quests;
using Microsoft.Data.Sqlite;
using Xunit;

namespace LostArk.Archive.Core.Tests.Quests;

public sealed class QuestDatabaseReaderTests
{
    [Fact]
    public void ReadLocalizationRows_merges_selected_languages_and_filters_current_ids()
    {
        using var fixture = QuestDatabaseFixture.Create();

        var rows = QuestDatabaseReader.ReadLocalizationRows(
            fixture.GameMsgPath,
            new HashSet<int> { 1001 },
            QuestLanguages.Both);

        Assert.Collection(
            rows,
            row =>
            {
                Assert.Equal("que.1001.summary", row.Key);
                Assert.Null(row.Chinese);
                Assert.Equal("Korean summary", row.Korean);
                Assert.Equal("summary_sound", row.Sound);
            },
            row =>
            {
                Assert.Equal("que.1001.talk_01", row.Key);
                Assert.Equal("Chinese talk", row.Chinese);
                Assert.Null(row.Korean);
                Assert.Equal("talk_sound", row.Sound);
            },
            row =>
            {
                Assert.Equal("que.1001.title", row.Key);
                Assert.Equal("Chinese title", row.Chinese);
                Assert.Equal("Korean title", row.Korean);
                Assert.Equal(string.Empty, row.Sound);
            });
    }

    [Fact]
    public void ReadLocalizationRows_reads_only_requested_language()
    {
        using var fixture = QuestDatabaseFixture.Create();

        var rows = QuestDatabaseReader.ReadLocalizationRows(
            fixture.GameMsgPath,
            new HashSet<int> { 1001 },
            QuestLanguages.Chinese);

        Assert.Equal(2, rows.Count);
        Assert.All(rows, row => Assert.Null(row.Korean));
        Assert.DoesNotContain(rows, row => row.Key.EndsWith("summary", StringComparison.Ordinal));
    }

    [Fact]
    public void ReadLocalizationRows_returns_empty_for_unknown_current_id()
    {
        using var fixture = QuestDatabaseFixture.Create();

        var rows = QuestDatabaseReader.ReadLocalizationRows(
            fixture.GameMsgPath,
            new HashSet<int> { 9999 },
            QuestLanguages.Both);

        Assert.Empty(rows);
    }

    [Fact]
    public void ReadMainGroups_returns_rows_in_group_order()
    {
        using var fixture = QuestDatabaseFixture.Create();

        var groups = QuestDatabaseReader.ReadMainGroups(fixture.MainGroupPath);

        Assert.Equal(
            [
                new QuestMainGroup(1, 1001, 1003),
                new QuestMainGroup(2, 2001, 2002)
            ],
            groups);
    }

    private sealed class QuestDatabaseFixture : IDisposable
    {
        private QuestDatabaseFixture(string directory)
        {
            Directory = directory;
            GameMsgPath = Path.Combine(directory, "EFTable_GameMsg.db");
            MainGroupPath = Path.Combine(directory, "EFTable_QuestMainGroup.db");
        }

        public string Directory { get; }
        public string GameMsgPath { get; }
        public string MainGroupPath { get; }

        public static QuestDatabaseFixture Create()
        {
            var directory = Path.Combine(Path.GetTempPath(), $"lostark-db-tests-{Guid.NewGuid():N}");
            System.IO.Directory.CreateDirectory(directory);
            var fixture = new QuestDatabaseFixture(directory);
            CreateGameMsg(fixture.GameMsgPath);
            CreateMainGroups(fixture.MainGroupPath);
            return fixture;
        }

        private static void CreateGameMsg(string path)
        {
            using var connection = new SqliteConnection($"Data Source={path};Pooling=False");
            connection.Open();
            using var command = connection.CreateCommand();
            command.CommandText = """
                CREATE TABLE GameMsg_Chinese ([KEY] TEXT PRIMARY KEY, MSG TEXT NOT NULL, SOUND TEXT NOT NULL);
                CREATE TABLE GameMsg_Korean ([KEY] TEXT PRIMARY KEY, MSG TEXT NOT NULL, SOUND TEXT NOT NULL);
                INSERT INTO GameMsg_Chinese VALUES ('que.1001.title', 'Chinese title', '');
                INSERT INTO GameMsg_Chinese VALUES ('que.1001.talk_01', 'Chinese talk', 'talk_sound');
                INSERT INTO GameMsg_Chinese VALUES ('que.2002.title', 'Other quest', '');
                INSERT INTO GameMsg_Korean VALUES ('que.1001.title', 'Korean title', '');
                INSERT INTO GameMsg_Korean VALUES ('que.1001.summary', 'Korean summary', 'summary_sound');
                """;
            command.ExecuteNonQuery();
        }

        private static void CreateMainGroups(string path)
        {
            using var connection = new SqliteConnection($"Data Source={path};Pooling=False");
            connection.Open();
            using var command = connection.CreateCommand();
            command.CommandText = """
                CREATE TABLE QuestMainGroup (
                    PrimaryKey INTEGER PRIMARY KEY,
                    FirstQuestId INTEGER NOT NULL,
                    LastQuestId INTEGER NOT NULL);
                INSERT INTO QuestMainGroup VALUES (2, 2001, 2002);
                INSERT INTO QuestMainGroup VALUES (1, 1001, 1003);
                """;
            command.ExecuteNonQuery();
        }

        public void Dispose()
        {
            System.IO.Directory.Delete(Directory, recursive: true);
        }
    }
}
