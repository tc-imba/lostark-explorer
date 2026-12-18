using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace LostArk.Archive.Core.Quests;

public static class QuestExporter
{
    private const int SchemaVersion = 1;

    public static QuestExportResult Export(QuestExportOptions options)
    {
        ArgumentNullException.ThrowIfNull(options);
        if (string.IsNullOrWhiteSpace(options.SourcePath))
        {
            throw new ArgumentException("Quest export source path is required.", nameof(options));
        }

        if (string.IsNullOrWhiteSpace(options.OutputPath))
        {
            throw new ArgumentException("Quest export output path is required.", nameof(options));
        }

        if (options.Languages == QuestLanguages.None ||
            (options.Languages & ~QuestLanguages.Both) != 0)
        {
            throw new ArgumentOutOfRangeException(nameof(options), "Select Chinese, Korean, or both.");
        }

        if (!Enum.IsDefined(options.Scope))
        {
            throw new ArgumentOutOfRangeException(nameof(options), "Quest export scope is invalid.");
        }

        var layout = QuestInstallLayout.Resolve(options.SourcePath);
        var outputPath = Path.GetFullPath(options.OutputPath);
        EnsureOutputOutsideEfGame(layout.EfGameRoot, outputPath);
        var questFiles = Directory
            .EnumerateFiles(layout.QuestDirectory, "*.loa", SearchOption.TopDirectoryOnly)
            .Select(path => new { Path = path, Parsed = int.TryParse(Path.GetFileNameWithoutExtension(path), out var id), Id = id })
            .Where(item => item.Parsed)
            .OrderBy(item => item.Id)
            .ToArray();
        if (questFiles.Length == 0)
        {
            throw new InvalidDataException($"No numeric quest LOA files found: {layout.QuestDirectory}");
        }

        var currentQuestIds = questFiles.Select(item => item.Id).ToHashSet();
        var loaInfos = questFiles
            .Select(item => QuestLoaScanner.Scan(item.Path, currentQuestIds))
            .ToArray();
        var localizationRows = QuestDatabaseReader.ReadLocalizationRows(
            layout.GameMsgDatabasePath,
            currentQuestIds,
            options.Languages);
        var localizationsByQuest = localizationRows
            .GroupBy(row => row.QuestId)
            .ToDictionary(group => group.Key, group => group.ToArray());

        var mainGroups = QuestDatabaseReader.ReadMainGroups(layout.QuestMainGroupDatabasePath);
        var mainResolution = QuestMainStoryResolver.Resolve(loaInfos, mainGroups);
        var quests = new List<QuestExportQuest>();
        foreach (var info in loaInfos)
        {
            var isMain = mainResolution.GroupIdsByQuest.TryGetValue(info.QuestId, out var groupIds);
            if (options.Scope == QuestExportScope.Main && !isMain)
            {
                continue;
            }

            var explicitKeys = info.ExplicitLocalizationKeys.ToHashSet(StringComparer.Ordinal);
            var textRows = localizationsByQuest.TryGetValue(info.QuestId, out var rows)
                ? rows
                : [];
            var texts = textRows
                .Select(row => new QuestExportText(
                    row.Key,
                    QuestTextClassifier.Classify(info.QuestId, row.Key),
                    row.Chinese,
                    row.Korean,
                    row.Sound,
                    explicitKeys.Contains(row.Key)))
                .OrderBy(row => row.Key, StringComparer.Ordinal)
                .ToArray();

            quests.Add(new QuestExportQuest(
                info.QuestId,
                NormalizeRelativePath(layout.EfGameRoot, info.SourcePath),
                isMain,
                groupIds ?? [],
                info.ReferencedQuestIds,
                info.ExplicitLocalizationKeys,
                texts));
        }

        var document = new QuestExportDocument(
            SchemaVersion,
            DateTimeOffset.UtcNow,
            layout.EfGameRoot,
            options.Languages,
            options.Scope,
            MainStoryMembershipInferred: true,
            SourceQuestCount: loaInfos.Length,
            ExportedQuestCount: quests.Count,
            LocalizationRowCount: quests.Sum(quest => quest.Texts.Count),
            Warnings: mainResolution.Warnings,
            Quests: quests);

        WriteAtomically(outputPath, document, options.Indented);
        return new QuestExportResult(outputPath, document);
    }

    private static void EnsureOutputOutsideEfGame(string efGameRoot, string outputPath)
    {
        var relative = Path.GetRelativePath(efGameRoot, outputPath);
        var outsidePrefix = ".." + Path.DirectorySeparatorChar;
        var isOutside = relative.Equals("..", StringComparison.Ordinal) ||
                        relative.StartsWith(outsidePrefix, StringComparison.Ordinal) ||
                        Path.IsPathRooted(relative);
        if (!isOutside)
        {
            throw new InvalidOperationException(
                $"Quest export output must be outside EFGame so source data cannot be overwritten: {outputPath}");
        }
    }

    private static string NormalizeRelativePath(string root, string path)
    {
        return Path.GetRelativePath(root, path).Replace('\\', '/');
    }

    private static void WriteAtomically(string outputPath, QuestExportDocument document, bool indented)
    {
        var directory = Path.GetDirectoryName(outputPath);
        if (!string.IsNullOrEmpty(directory))
        {
            Directory.CreateDirectory(directory);
        }

        var tempPath = outputPath + $".{Guid.NewGuid():N}.tmp";
        try
        {
            var serializerOptions = new JsonSerializerOptions
            {
                Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping,
                PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
                WriteIndented = indented
            };
            serializerOptions.Converters.Add(new JsonStringEnumConverter(JsonNamingPolicy.CamelCase));
            using (var stream = new FileStream(tempPath, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                JsonSerializer.Serialize(stream, document, serializerOptions);
            }

            File.Move(tempPath, outputPath, overwrite: true);
        }
        finally
        {
            if (File.Exists(tempPath))
            {
                File.Delete(tempPath);
            }
        }
    }
}
