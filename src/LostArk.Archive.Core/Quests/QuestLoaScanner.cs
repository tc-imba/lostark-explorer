using System.Buffers.Binary;
using System.Text;

namespace LostArk.Archive.Core.Quests;

public static class QuestLoaScanner
{
    private const int QuestIdOffset = 8;
    private const int ReferenceTailBytes = 320;
    private const int MinimumAsciiLength = 4;

    public static QuestLoaInfo Scan(string loaPath, IReadOnlySet<int> currentQuestIds)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(loaPath);
        ArgumentNullException.ThrowIfNull(currentQuestIds);

        var fullPath = Path.GetFullPath(loaPath);
        var payload = File.ReadAllBytes(fullPath);
        if (payload.Length < QuestIdOffset + sizeof(int))
        {
            throw new InvalidDataException($"Quest LOA payload is too short: {fullPath}");
        }

        if (!int.TryParse(Path.GetFileNameWithoutExtension(fullPath), out var fileQuestId))
        {
            throw new InvalidDataException($"Quest LOA filename is not a numeric quest ID: {fullPath}");
        }

        var payloadQuestId = BinaryPrimitives.ReadInt32LittleEndian(
            payload.AsSpan(QuestIdOffset, sizeof(int)));
        if (payloadQuestId != fileQuestId)
        {
            throw new InvalidDataException(
                $"Quest LOA filename ID {fileQuestId} does not match payload ID {payloadQuestId}: {fullPath}");
        }

        var prefix = $"que.{fileQuestId}.";
        var keys = ExtractAsciiRuns(payload)
            .Where(value => value.StartsWith(prefix, StringComparison.Ordinal))
            .Distinct(StringComparer.Ordinal)
            .OrderBy(value => value, StringComparer.Ordinal)
            .ToArray();

        var references = new SortedSet<int>();
        var tailStart = Math.Max(QuestIdOffset + sizeof(int), payload.Length - ReferenceTailBytes);
        for (var offset = tailStart; offset <= payload.Length - sizeof(int); offset++)
        {
            var candidate = BinaryPrimitives.ReadInt32LittleEndian(payload.AsSpan(offset, sizeof(int)));
            if (candidate != fileQuestId && currentQuestIds.Contains(candidate))
            {
                references.Add(candidate);
            }
        }

        return new QuestLoaInfo(fileQuestId, fullPath, keys, references.ToArray());
    }

    private static IEnumerable<string> ExtractAsciiRuns(byte[] payload)
    {
        var start = -1;
        for (var i = 0; i < payload.Length; i++)
        {
            if (payload[i] is >= 0x20 and <= 0x7e)
            {
                start = start < 0 ? i : start;
                continue;
            }

            if (start >= 0 && i - start >= MinimumAsciiLength)
            {
                yield return Encoding.ASCII.GetString(payload, start, i - start);
            }

            start = -1;
        }

        if (start >= 0 && payload.Length - start >= MinimumAsciiLength)
        {
            yield return Encoding.ASCII.GetString(payload, start, payload.Length - start);
        }
    }
}
