using System.Text;
using LostArk.Archive.Core.Archives;
using LostArk.Archive.Core.NameObfuscation;

namespace LostArk.Archive.Core.Upk;

public static class UpkArchiveInspector
{
    public static ArchiveInspectionResult Inspect(string archivePath)
    {
        if (string.IsNullOrWhiteSpace(archivePath))
        {
            throw new ArgumentException("Archive path is required.", nameof(archivePath));
        }

        if (!File.Exists(archivePath))
        {
            throw new FileNotFoundException("Archive file not found.", archivePath);
        }

        var fullPath = Path.GetFullPath(archivePath);
        var info = new FileInfo(fullPath);
        var inputFileName = Path.GetFileName(fullPath);
        var stem = Path.GetFileNameWithoutExtension(fullPath);

        var mapLookupEnabled = IsMapLookupEnabled();
        var resolvedFromMap = false;
        var mapPath = string.Empty;

        var nameWasObfuscated = LostArkNameDeobfuscator.TryDeobfuscateWithAffix(stem, out var deobfuscated);
        if (string.IsNullOrWhiteSpace(deobfuscated))
        {
            deobfuscated = stem;
        }

        if (mapLookupEnabled)
        {
            resolvedFromMap = TryResolveNameFromMap(fullPath, out var mapName, out mapPath);
            if (resolvedFromMap && !string.IsNullOrWhiteSpace(mapName))
            {
                deobfuscated = mapName;
                nameWasObfuscated = true;
            }
        }

        var entries = UpkPngCatalog.BuildArchiveEntries(
            fullPath,
            out var catalogSource,
            out var catalogStatus);

        var summary = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
        {
            ["InputFileName"] = inputFileName,
            ["DeobfuscatedName"] = deobfuscated,
            ["NameWasObfuscated"] = nameWasObfuscated.ToString(),
            ["DeobfuscationMapEnabled"] = mapLookupEnabled.ToString(),
            ["ParseMode"] = "UpkPngCatalog",
            ["PngEntries"] = entries.Count.ToString(),
            ["PngCatalogSource"] = catalogSource,
            ["PngCatalogStatus"] = catalogStatus
        };
        if (resolvedFromMap && !string.IsNullOrWhiteSpace(mapPath))
        {
            summary["DeobfuscationMapPath"] = mapPath;
        }

        return new ArchiveInspectionResult(
            Format: ArchiveFormat.Upk,
            ArchivePath: fullPath,
            ArchiveSize: info.Length,
            Entries: entries,
            Summary: summary);
    }

    private static bool IsMapLookupEnabled()
    {
        var raw = Environment.GetEnvironmentVariable("LOSTARK_USE_DEOBFUSCATION_MAP");
        if (string.IsNullOrWhiteSpace(raw))
        {
            return false;
        }

        return raw.Trim() is "1" or "true" or "TRUE" or "yes" or "YES";
    }

    private static bool TryResolveNameFromMap(string archivePath, out string deobfuscated, out string mapPath)
    {
        deobfuscated = Path.GetFileNameWithoutExtension(archivePath);
        mapPath = string.Empty;

        var releasePcPath = TryFindReleasePcDirectory(archivePath);
        if (string.IsNullOrWhiteSpace(releasePcPath))
        {
            return false;
        }

        mapPath = Path.Combine(releasePcPath, "deobfuscation_map.csv");
        if (!File.Exists(mapPath))
        {
            return false;
        }

        var stem = Path.GetFileNameWithoutExtension(archivePath);
        var compactStem = RemoveWhitespace(stem);
        foreach (var line in File.ReadLines(mapPath))
        {
            var columns = ParseCsvColumns(line);
            if (columns.Count < 3)
            {
                continue;
            }

            var mappedInput = columns[1].Trim();
            if (!string.Equals(mappedInput, stem, StringComparison.OrdinalIgnoreCase) &&
                !string.Equals(RemoveWhitespace(mappedInput), compactStem, StringComparison.OrdinalIgnoreCase))
            {
                continue;
            }

            var mappedName = columns[2].Trim();
            if (string.IsNullOrWhiteSpace(mappedName))
            {
                continue;
            }

            deobfuscated = mappedName;
            return true;
        }

        return false;
    }

    private static List<string> ParseCsvColumns(string line)
    {
        var columns = new List<string>(capacity: 5);
        var current = new StringBuilder(line.Length);
        var quoted = false;
        for (var i = 0; i < line.Length; i++)
        {
            var ch = line[i];
            if (quoted)
            {
                if (ch == '"')
                {
                    var nextIsQuote = i + 1 < line.Length && line[i + 1] == '"';
                    if (nextIsQuote)
                    {
                        current.Append('"');
                        i++;
                    }
                    else
                    {
                        quoted = false;
                    }
                }
                else
                {
                    current.Append(ch);
                }

                continue;
            }

            if (ch == '"')
            {
                quoted = true;
                continue;
            }

            if (ch == ',')
            {
                columns.Add(current.ToString());
                current.Clear();
                continue;
            }

            current.Append(ch);
        }

        columns.Add(current.ToString());
        return columns;
    }

    private static string? TryFindReleasePcDirectory(string archivePath)
    {
        var cursor = new DirectoryInfo(Path.GetDirectoryName(archivePath) ?? string.Empty);
        while (cursor is not null && !string.Equals(cursor.Name, "ReleasePC", StringComparison.OrdinalIgnoreCase))
        {
            cursor = cursor.Parent;
        }

        return cursor?.FullName;
    }

    private static string RemoveWhitespace(string source)
    {
        if (string.IsNullOrWhiteSpace(source))
        {
            return string.Empty;
        }

        return string.Concat(source.Where(ch => !char.IsWhiteSpace(ch)));
    }
}
