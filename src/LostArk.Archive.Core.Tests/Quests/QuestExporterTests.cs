using System.Buffers.Binary;
using System.Text;
using System.Text.Json;
using LostArk.Archive.Core.Quests;
using Microsoft.Data.Sqlite;
using Xunit;

namespace LostArk.Archive.Core.Tests.Quests;

public sealed class QuestExporterTests
{
    [Fact]
    public void Export_writes_all_current_quests_with_prefix_expansion_and_both_languages()
    {
        using var fixture = ExportFixture.Create();
        File.WriteAllText(fixture.OutputPath, "old content");

        var result = QuestExporter.Export(new QuestExportOptions
        {
            SourcePath = fixture.Root,
            OutputPath = fixture.OutputPath,
            Languages = QuestLanguages.Both,
            Scope = QuestExportScope.All,
            Indented = false
        });

        Assert.Equal(3, result.Document.SourceQuestCount);
        Assert.Equal(3, result.Document.ExportedQuestCount);
        Assert.Equal(4, result.Document.LocalizationRowCount);
        Assert.Equal([1001, 1002, 1003], result.Document.Quests.Select(quest => quest.QuestId));

        var first = result.Document.Quests[0];
        Assert.True(first.IsMainStoryInferred);
        Assert.Equal([1], first.MainGroupIds);
        Assert.Equal([1002], first.ReferencedQuestIds);
        Assert.Equal(["que.1001.title"], first.ExplicitLocalizationKeys);
        Assert.Collection(
            first.Texts,
            talk =>
            {
                Assert.Equal("que.1001.talk_01", talk.Key);
                Assert.Equal(QuestTextKind.Talk, talk.Kind);
                Assert.Equal("Chinese talk", talk.Chinese);
                Assert.Equal("talk_sound", talk.Sound);
                Assert.False(talk.ExplicitlyReferenced);
            },
            title =>
            {
                Assert.Equal("que.1001.title", title.Key);
                Assert.Equal("Chinese title", title.Chinese);
                Assert.Equal("Korean title", title.Korean);
                Assert.True(title.ExplicitlyReferenced);
            });

        using var json = JsonDocument.Parse(File.ReadAllText(fixture.OutputPath));
        Assert.Equal(1, json.RootElement.GetProperty("schemaVersion").GetInt32());
        Assert.Equal(3, json.RootElement.GetProperty("quests").GetArrayLength());
    }

    [Fact]
    public void Export_can_filter_to_inferred_main_story()
    {
        using var fixture = ExportFixture.Create();

        var result = QuestExporter.Export(new QuestExportOptions
        {
            SourcePath = fixture.EfGameRoot,
            OutputPath = fixture.OutputPath,
            Languages = QuestLanguages.Both,
            Scope = QuestExportScope.Main,
            Indented = true
        });

        Assert.Equal([1001, 1002], result.Document.Quests.Select(quest => quest.QuestId));
        Assert.Equal(2, result.Document.ExportedQuestCount);
        Assert.Equal(3, result.Document.LocalizationRowCount);
    }

    [Fact]
    public void Export_can_include_only_chinese_rows()
    {
        using var fixture = ExportFixture.Create();

        var result = QuestExporter.Export(new QuestExportOptions
        {
            SourcePath = fixture.Root,
            OutputPath = fixture.OutputPath,
            Languages = QuestLanguages.Chinese
        });

        Assert.All(
            result.Document.Quests.SelectMany(quest => quest.Texts),
            text => Assert.Null(text.Korean));
        Assert.Equal(4, result.Document.LocalizationRowCount);
    }

    [Fact]
    public void Export_rejects_an_output_path_inside_efgame()
    {
        using var fixture = ExportFixture.Create();
        var unsafeOutput = Path.Combine(fixture.EfGameRoot, "quest-export.json");

        var error = Assert.Throws<InvalidOperationException>(() => QuestExporter.Export(new QuestExportOptions
        {
            SourcePath = fixture.Root,
            OutputPath = unsafeOutput
        }));

        Assert.Contains("EFGame", error.Message, StringComparison.OrdinalIgnoreCase);
        Assert.False(File.Exists(unsafeOutput));
    }

    [Fact]
    public void Export_writes_localized_text_as_readable_utf8()
    {
        using var fixture = ExportFixture.Create();

        QuestExporter.Export(new QuestExportOptions
        {
            SourcePath = fixture.Root,
            OutputPath = fixture.OutputPath,
            Languages = QuestLanguages.Chinese,
            Indented = false
        });

        Assert.Contains("中文标题", File.ReadAllText(fixture.OutputPath), StringComparison.Ordinal);
    }

    private sealed class ExportFixture : IDisposable
    {
        private ExportFixture(string root)
        {
            Root = root;
            EfGameRoot = Path.Combine(root, "EFGame");
            QuestDirectory = Path.Combine(EfGameRoot, "data1", "Common_Extra", "XMLData", "Quest");
            var tables = Path.Combine(EfGameRoot, "data2", "EFGame_Extra", "ClientData", "TableData");
            GameMsgPath = Path.Combine(tables, "EFTable_GameMsg.db");
            MainGroupPath = Path.Combine(tables, "EFTable_QuestMainGroup.db");
            OutputPath = Path.Combine(root, "output", "quests.json");
        }

        public string Root { get; }
        public string EfGameRoot { get; }
        public string QuestDirectory { get; }
        public string GameMsgPath { get; }
        public string MainGroupPath { get; }
        public string OutputPath { get; }

        public static ExportFixture Create()
        {
            var fixture = new ExportFixture(
                Path.Combine(Path.GetTempPath(), $"lostark-export-tests-{Guid.NewGuid():N}"));
            Directory.CreateDirectory(fixture.QuestDirectory);
            Directory.CreateDirectory(Path.GetDirectoryName(fixture.GameMsgPath)!);
            Directory.CreateDirectory(Path.GetDirectoryName(fixture.OutputPath)!);
            WriteLoa(Path.Combine(fixture.QuestDirectory, "1001.loa"), 1001, ["que.1001.title"], [1002]);
            WriteLoa(Path.Combine(fixture.QuestDirectory, "1002.loa"), 1002, ["que.1002.title"], [1001, 1003]);
            WriteLoa(Path.Combine(fixture.QuestDirectory, "1003.loa"), 1003, ["que.1003.title"], [1002]);
            CreateGameMsg(fixture.GameMsgPath);
            CreateMainGroups(fixture.MainGroupPath);
            return fixture;
        }

        private static void WriteLoa(
            string path,
            int questId,
            IReadOnlyList<string> keys,
            IReadOnlyList<int> references)
        {
            var payload = new byte[600];
            BinaryPrimitives.WriteInt32LittleEndian(payload.AsSpan(8, sizeof(int)), questId);
            var offset = 32;
            foreach (var key in keys)
            {
                var bytes = Encoding.ASCII.GetBytes(key);
                bytes.CopyTo(payload, offset);
                offset += bytes.Length + 4;
            }

            offset = 500;
            foreach (var reference in references)
            {
                BinaryPrimitives.WriteInt32LittleEndian(payload.AsSpan(offset, sizeof(int)), reference);
                offset += 8;
            }

            File.WriteAllBytes(path, payload);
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
                INSERT INTO GameMsg_Chinese VALUES ('que.1002.title', 'Second title', '');
                INSERT INTO GameMsg_Chinese VALUES ('que.1003.title', '中文标题', '');
                INSERT INTO GameMsg_Chinese VALUES ('que.9999.title', 'Obsolete', '');
                INSERT INTO GameMsg_Korean VALUES ('que.1001.title', 'Korean title', '');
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
                INSERT INTO QuestMainGroup VALUES (1, 1001, 1002);
                """;
            command.ExecuteNonQuery();
        }

        public void Dispose()
        {
            Directory.Delete(Root, recursive: true);
        }
    }
}
