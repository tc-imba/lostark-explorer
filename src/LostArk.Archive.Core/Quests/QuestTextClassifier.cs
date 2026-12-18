using System.Text.RegularExpressions;

namespace LostArk.Archive.Core.Quests;

public static partial class QuestTextClassifier
{
    public static QuestTextKind Classify(int questId, string key)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(key);

        var prefix = $"que.{questId}.";
        if (!key.StartsWith(prefix, StringComparison.Ordinal))
        {
            throw new ArgumentException($"Localization key does not belong to quest {questId}: {key}", nameof(key));
        }

        var suffix = key[prefix.Length..];
        if (suffix.Equals("title", StringComparison.OrdinalIgnoreCase))
        {
            return QuestTextKind.Title;
        }

        if (suffix.Equals("summary", StringComparison.OrdinalIgnoreCase))
        {
            return QuestTextKind.Summary;
        }

        if (suffix.Equals("success", StringComparison.OrdinalIgnoreCase))
        {
            return QuestTextKind.Success;
        }

        if (suffix.Contains("balloon", StringComparison.OrdinalIgnoreCase))
        {
            return QuestTextKind.Balloon;
        }

        if (suffix.Contains("talk", StringComparison.OrdinalIgnoreCase))
        {
            return QuestTextKind.Talk;
        }

        if (suffix.Contains("pop", StringComparison.OrdinalIgnoreCase))
        {
            return QuestTextKind.Popup;
        }

        if (suffix.Contains("fail", StringComparison.OrdinalIgnoreCase))
        {
            return QuestTextKind.Failure;
        }

        if (suffix.Contains("select", StringComparison.OrdinalIgnoreCase) ||
            suffix.Contains("choice", StringComparison.OrdinalIgnoreCase))
        {
            return QuestTextKind.Choice;
        }

        return StageSuffixRegex().IsMatch(suffix)
            ? QuestTextKind.StageObjective
            : QuestTextKind.Other;
    }

    [GeneratedRegex("^[0-9]+(?:_[0-9]+)?$", RegexOptions.CultureInvariant)]
    private static partial Regex StageSuffixRegex();
}
