using System.Text;
using LostArk.Archive.Core.Archives;
using LostArk.Archive.Core.Lpk;

namespace LostArk.Archive.Core.Loa;

public static class LoaPreviewBuilder
{
    private const int MinAsciiStringLength = 4;
    private const int MinUtf16StringLength = 4;
    private const int HeaderPreviewBytes = 64;
    private const int MaxListedResourceKeys = 48;
    private const int MaxListedPaths = 40;
    private const int MaxListedStrings = 120;
    private const int MaxLineStringLength = 180;

    public static string BuildPreview(string archivePath, ArchiveEntryInfo entry)
    {
        if (!LpkEntryExtractor.TryExtractEntry(
                archivePath,
                entry,
                out var payload,
                out var note,
                out var extractError))
        {
            return $"LOA preview unavailable.\n{extractError}";
        }

        return BuildPreview(entry, payload, note);
    }

    public static string BuildPreview(ArchiveEntryInfo entry, byte[] payload, string? extractionNote = null)
    {
        if (payload.Length == 0)
        {
            return "LOA preview unavailable.\nPayload is empty.";
        }

        var asciiStrings = ExtractAsciiStrings(payload);
        var utf16Strings = ExtractUtf16LeStrings(payload);
        var allStrings = MergeUniqueStrings(asciiStrings, utf16Strings);
        var likelyResourceKeys = allStrings
            .Where(x => LooksLikeResourceKey(x.Value))
            .Take(MaxListedResourceKeys)
            .ToList();
        var likelyPaths = allStrings
            .Where(x => LooksLikePath(x.Value))
            .Take(MaxListedPaths)
            .ToList();
        var prefixCounts = CountNamespacePrefixes(allStrings)
            .OrderByDescending(x => x.Value)
            .ThenBy(x => x.Key, StringComparer.OrdinalIgnoreCase)
            .Take(20)
            .ToList();
        var builder = new StringBuilder()
            .AppendLine("LOA Preview (Heuristic)")
            .AppendLine("-----------------------")
            .AppendLine($"Entry: {entry.FullPath}")
            .AppendLine($"Kind: {entry.Kind}")
            .AppendLine($"Decoded size: {payload.Length} bytes");

        if (!string.IsNullOrWhiteSpace(extractionNote))
        {
            builder.AppendLine($"Extraction: {extractionNote}");
        }

        builder.AppendLine($"Printable-byte ratio: {ComputePrintableRatio(payload):0.00}%")
            .AppendLine($"ASCII strings (len >= {MinAsciiStringLength}): {asciiStrings.Count}")
            .AppendLine($"UTF-16LE strings (len >= {MinUtf16StringLength}): {utf16Strings.Count}")
            .AppendLine($"Merged unique strings: {allStrings.Count}")
            .AppendLine()
            .AppendLine($"Header bytes (first {Math.Min(HeaderPreviewBytes, payload.Length)}):");

        AppendHexDump(builder, payload.AsSpan(0, Math.Min(HeaderPreviewBytes, payload.Length)));

        builder.AppendLine();
        AppendStringHitsSection(
            builder,
            "Likely Resource Keys",
            likelyResourceKeys,
            "No likely resource keys detected.");

        builder.AppendLine();
        AppendStringHitsSection(
            builder,
            "Likely Path-like Strings",
            likelyPaths,
            "No path-like strings detected.");

        builder.AppendLine("Namespace Prefixes (top 20)");
        builder.AppendLine("----------------------------");
        if (prefixCounts.Count == 0)
        {
            builder.AppendLine("No prefix-style string namespaces detected.");
        }
        else
        {
            foreach (var pair in prefixCounts)
            {
                builder.AppendLine($"- {pair.Key}: {pair.Value}");
            }
        }

        builder.AppendLine()
            .AppendLine($"Extracted Strings (first {Math.Min(MaxListedStrings, allStrings.Count)})")
            .AppendLine("--------------------------------");
        if (allStrings.Count == 0)
        {
            builder.AppendLine("No printable strings detected in payload.");
        }
        else
        {
            foreach (var hit in allStrings.Take(MaxListedStrings))
            {
                builder.AppendLine(
                    $"- [0x{hit.Offset:x8}] ({hit.Encoding}) {TruncateSingleLine(hit.Value, MaxLineStringLength)}");
            }
        }

        if (allStrings.Count > MaxListedStrings)
        {
            builder.AppendLine($"... {allStrings.Count - MaxListedStrings} additional strings omitted.");
        }

        return builder.ToString();
    }

    private static void AppendStringHitsSection(
        StringBuilder builder,
        string title,
        IReadOnlyList<StringHit> hits,
        string emptyMessage)
    {
        builder.AppendLine(title)
            .AppendLine(new string('-', title.Length));
        if (hits.Count == 0)
        {
            builder.AppendLine(emptyMessage);
            return;
        }

        foreach (var hit in hits)
        {
            builder.AppendLine(
                $"- [0x{hit.Offset:x8}] ({hit.Encoding}) {TruncateSingleLine(hit.Value, MaxLineStringLength)}");
        }
    }

    private static void AppendHexDump(StringBuilder builder, ReadOnlySpan<byte> data)
    {
        for (var i = 0; i < data.Length; i += 16)
        {
            var lineSize = Math.Min(16, data.Length - i);
            builder.Append($"0x{i:x4}: ");
            for (var j = 0; j < lineSize; j++)
            {
                if (j > 0)
                {
                    builder.Append(' ');
                }

                builder.Append(data[i + j].ToString("x2"));
            }

            builder.AppendLine();
        }
    }

    private static double ComputePrintableRatio(byte[] data)
    {
        if (data.Length == 0)
        {
            return 0;
        }

        var printable = 0;
        foreach (var b in data)
        {
            if (IsAsciiPrintable(b))
            {
                printable++;
            }
        }

        return printable * 100.0 / data.Length;
    }

    private static bool IsAsciiPrintable(byte value)
    {
        return value is >= 0x20 and <= 0x7e;
    }

    private static List<StringHit> ExtractAsciiStrings(byte[] data)
    {
        var hits = new List<StringHit>();
        var start = -1;

        for (var i = 0; i < data.Length; i++)
        {
            if (IsAsciiPrintable(data[i]))
            {
                if (start < 0)
                {
                    start = i;
                }

                continue;
            }

            FlushAsciiHit(data, hits, start, i);
            start = -1;
        }

        FlushAsciiHit(data, hits, start, data.Length);
        return hits;
    }

    private static void FlushAsciiHit(byte[] data, List<StringHit> output, int start, int endExclusive)
    {
        if (start < 0)
        {
            return;
        }

        var length = endExclusive - start;
        if (length < MinAsciiStringLength)
        {
            return;
        }

        var value = Encoding.Latin1.GetString(data, start, length).Trim();
        if (value.Length < MinAsciiStringLength)
        {
            return;
        }

        output.Add(new StringHit(start, value, "ascii"));
    }

    private static List<StringHit> ExtractUtf16LeStrings(byte[] data)
    {
        var hits = new List<StringHit>();
        var i = 0;
        while (i < data.Length - 1)
        {
            if (!IsAsciiPrintable(data[i]) || data[i + 1] != 0x00)
            {
                i++;
                continue;
            }

            var start = i;
            var chars = new StringBuilder();
            while (i < data.Length - 1 && IsAsciiPrintable(data[i]) && data[i + 1] == 0x00)
            {
                chars.Append((char)data[i]);
                i += 2;
            }

            if (chars.Length < MinUtf16StringLength)
            {
                continue;
            }

            var value = chars.ToString().Trim();
            if (value.Length < MinUtf16StringLength)
            {
                continue;
            }

            hits.Add(new StringHit(start, value, "utf16"));
        }

        return hits;
    }

    private static List<StringHit> MergeUniqueStrings(
        IReadOnlyList<StringHit> asciiStrings,
        IReadOnlyList<StringHit> utf16Strings)
    {
        var merged = new List<StringHit>(asciiStrings.Count + utf16Strings.Count);
        var seen = new HashSet<string>(StringComparer.Ordinal);

        foreach (var hit in asciiStrings)
        {
            if (seen.Add(hit.Value))
            {
                merged.Add(hit);
            }
        }

        foreach (var hit in utf16Strings)
        {
            if (seen.Add(hit.Value))
            {
                merged.Add(hit);
            }
        }

        merged.Sort(static (a, b) => a.Offset.CompareTo(b.Offset));
        return merged;
    }

    private static bool LooksLikePath(string value)
    {
        return value.IndexOfAny(['/', '\\']) >= 0 && value.Length >= 6;
    }

    private static bool LooksLikeResourceKey(string value)
    {
        if (value.Length < 6)
        {
            return false;
        }

        if (value.Contains(' ') || value.Contains('\t'))
        {
            return false;
        }

        if (!value.Any(char.IsLetter))
        {
            return false;
        }

        return value.Contains('.') || value.Contains('_') || LooksLikePath(value);
    }

    private static Dictionary<string, int> CountNamespacePrefixes(IReadOnlyList<StringHit> values)
    {
        var counts = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
        foreach (var hit in values)
        {
            if (hit.Value.Length < 3 || !LooksLikeResourceKey(hit.Value))
            {
                continue;
            }

            var value = hit.Value;
            var split = value.IndexOfAny(['.', '/', '\\', ':']);
            if (split <= 0)
            {
                split = value.IndexOf('_');
            }

            if (split <= 0)
            {
                continue;
            }

            var prefix = value[..split].Trim();
            if (prefix.Length < 2)
            {
                continue;
            }

            counts.TryGetValue(prefix, out var current);
            counts[prefix] = current + 1;
        }

        return counts;
    }

    private static string TruncateSingleLine(string value, int maxChars)
    {
        var sanitized = value
            .Replace('\r', ' ')
            .Replace('\n', ' ')
            .Replace('\t', ' ')
            .Trim();
        if (sanitized.Length <= maxChars)
        {
            return sanitized;
        }

        return sanitized[..maxChars] + "...";
    }

    private readonly record struct StringHit(int Offset, string Value, string Encoding);
}
