using Microsoft.Data.Sqlite;

namespace LostArk.Archive.Core.Quests;

public static class QuestDatabaseReader
{
    public static IReadOnlyList<QuestLocalizationRow> ReadLocalizationRows(
        string databasePath,
        IReadOnlySet<int> currentQuestIds,
        QuestLanguages languages)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(databasePath);
        ArgumentNullException.ThrowIfNull(currentQuestIds);
        if (languages == QuestLanguages.None || (languages & ~QuestLanguages.Both) != 0)
        {
            throw new ArgumentOutOfRangeException(nameof(languages), languages, "Select Chinese, Korean, or both.");
        }

        using var connection = OpenReadOnly(databasePath);
        var rows = new Dictionary<string, MutableLocalizationRow>(StringComparer.Ordinal);
        if (languages.HasFlag(QuestLanguages.Chinese))
        {
            ReadLanguageTable(connection, "GameMsg_Chinese", currentQuestIds, isChinese: true, rows);
        }

        if (languages.HasFlag(QuestLanguages.Korean))
        {
            ReadLanguageTable(connection, "GameMsg_Korean", currentQuestIds, isChinese: false, rows);
        }

        return rows.Values
            .OrderBy(row => row.Key, StringComparer.Ordinal)
            .Select(row => new QuestLocalizationRow(
                row.QuestId,
                row.Key,
                row.Chinese,
                row.Korean,
                row.Sound))
            .ToArray();
    }

    public static IReadOnlyList<QuestMainGroup> ReadMainGroups(string databasePath)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(databasePath);
        using var connection = OpenReadOnly(databasePath);
        EnsureTableExists(connection, "QuestMainGroup");

        using var command = connection.CreateCommand();
        command.CommandText =
            "SELECT PrimaryKey, FirstQuestId, LastQuestId " +
            "FROM QuestMainGroup ORDER BY PrimaryKey";
        using var reader = command.ExecuteReader();
        var groups = new List<QuestMainGroup>();
        while (reader.Read())
        {
            groups.Add(new QuestMainGroup(
                reader.GetInt32(0),
                reader.GetInt32(1),
                reader.GetInt32(2)));
        }

        return groups;
    }

    private static SqliteConnection OpenReadOnly(string databasePath)
    {
        var fullPath = Path.GetFullPath(databasePath);
        if (!File.Exists(fullPath))
        {
            throw new FileNotFoundException("Quest SQLite database not found.", fullPath);
        }

        var connection = new SqliteConnection(new SqliteConnectionStringBuilder
        {
            DataSource = fullPath,
            Mode = SqliteOpenMode.ReadOnly,
            Pooling = false
        }.ToString());
        connection.Open();
        return connection;
    }

    private static void ReadLanguageTable(
        SqliteConnection connection,
        string tableName,
        IReadOnlySet<int> currentQuestIds,
        bool isChinese,
        Dictionary<string, MutableLocalizationRow> rows)
    {
        EnsureTableExists(connection, tableName);
        using var command = connection.CreateCommand();
        command.CommandText = $"SELECT [KEY], MSG, SOUND FROM [{tableName}] WHERE [KEY] GLOB 'que.[0-9]*.*'";
        using var reader = command.ExecuteReader();
        while (reader.Read())
        {
            var key = reader.GetString(0);
            if (!TryReadQuestId(key, out var questId) || !currentQuestIds.Contains(questId))
            {
                continue;
            }

            if (!rows.TryGetValue(key, out var row))
            {
                row = new MutableLocalizationRow(questId, key);
                rows.Add(key, row);
            }

            var message = reader.IsDBNull(1) ? string.Empty : reader.GetString(1);
            var sound = reader.IsDBNull(2) ? string.Empty : reader.GetString(2);
            if (isChinese)
            {
                row.Chinese = message;
            }
            else
            {
                row.Korean = message;
            }

            if (row.Sound.Length == 0 && sound.Length > 0)
            {
                row.Sound = sound;
            }
        }
    }

    private static void EnsureTableExists(SqliteConnection connection, string tableName)
    {
        using var command = connection.CreateCommand();
        command.CommandText =
            "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name = $name";
        command.Parameters.AddWithValue("$name", tableName);
        if (Convert.ToInt64(command.ExecuteScalar()) == 0)
        {
            throw new InvalidDataException($"Required SQLite table is missing: {tableName}");
        }
    }

    private static bool TryReadQuestId(string key, out int questId)
    {
        questId = 0;
        const string prefix = "que.";
        if (!key.StartsWith(prefix, StringComparison.Ordinal))
        {
            return false;
        }

        var remainder = key.AsSpan(prefix.Length);
        var separator = remainder.IndexOf('.');
        return separator > 0 && int.TryParse(remainder[..separator], out questId);
    }

    private sealed class MutableLocalizationRow(int questId, string key)
    {
        public int QuestId { get; } = questId;
        public string Key { get; } = key;
        public string? Chinese { get; set; }
        public string? Korean { get; set; }
        public string Sound { get; set; } = string.Empty;
    }
}
