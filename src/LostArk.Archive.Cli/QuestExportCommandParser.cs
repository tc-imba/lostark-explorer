using LostArk.Archive.Core.Quests;

namespace LostArk.Archive.Cli;

internal static class QuestExportCommandParser
{
    public static bool TryParse(
        IReadOnlyList<string> args,
        out QuestExportOptions options,
        out string error)
    {
        options = default!;
        error = string.Empty;
        if (args.Count < 2 || string.IsNullOrWhiteSpace(args[1]))
        {
            error = "Missing game root or EFGame path.";
            return false;
        }

        var sourcePath = args[1];
        var outputPath = Path.GetFullPath("quest-export.json");
        var languages = QuestLanguages.Both;
        var scope = QuestExportScope.All;
        var indented = true;
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

        for (var index = 2; index < args.Count; index++)
        {
            var option = args[index];
            if (!seen.Add(option))
            {
                error = $"Option {option} can only be provided once.";
                return false;
            }

            if (string.Equals(option, "--compact", StringComparison.OrdinalIgnoreCase))
            {
                indented = false;
                continue;
            }

            if (!IsValueOption(option))
            {
                error = $"Unknown quest-export option: {option}";
                return false;
            }

            if (index + 1 >= args.Count || args[index + 1].StartsWith("--", StringComparison.Ordinal))
            {
                error = $"Missing value for option {option}.";
                return false;
            }

            var value = args[++index];
            if (string.Equals(option, "--output", StringComparison.OrdinalIgnoreCase))
            {
                outputPath = Path.GetFullPath(value);
                continue;
            }

            if (string.Equals(option, "--language", StringComparison.OrdinalIgnoreCase))
            {
                if (!TryParseLanguages(value, out languages))
                {
                    error = $"Invalid --language value '{value}'. Expected both, chinese, or korean.";
                    return false;
                }

                continue;
            }

            if (!TryParseScope(value, out scope))
            {
                error = $"Invalid --scope value '{value}'. Expected all or main.";
                return false;
            }
        }

        options = new QuestExportOptions
        {
            SourcePath = sourcePath,
            OutputPath = outputPath,
            Languages = languages,
            Scope = scope,
            Indented = indented
        };
        return true;
    }

    private static bool IsValueOption(string option)
    {
        return string.Equals(option, "--output", StringComparison.OrdinalIgnoreCase) ||
               string.Equals(option, "--language", StringComparison.OrdinalIgnoreCase) ||
               string.Equals(option, "--scope", StringComparison.OrdinalIgnoreCase);
    }

    private static bool TryParseLanguages(string value, out QuestLanguages languages)
    {
        languages = value.ToLowerInvariant() switch
        {
            "both" => QuestLanguages.Both,
            "chinese" => QuestLanguages.Chinese,
            "korean" => QuestLanguages.Korean,
            _ => QuestLanguages.None
        };
        return languages != QuestLanguages.None;
    }

    private static bool TryParseScope(string value, out QuestExportScope scope)
    {
        switch (value.ToLowerInvariant())
        {
            case "all":
                scope = QuestExportScope.All;
                return true;
            case "main":
                scope = QuestExportScope.Main;
                return true;
            default:
                scope = default;
                return false;
        }
    }
}
