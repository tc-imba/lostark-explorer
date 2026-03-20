using System.Collections.Concurrent;
using System.Security.Cryptography;
using System.Text;
using System.Buffers.Binary;
using LostArk.Archive.Core.Archives;

namespace LostArk.Archive.Core.Upk;

public static class UpkPngCatalog
{
    private const int MaxPreviewPngCount = 4096;
    private static readonly byte[] PngSignature = [0x89, (byte)'P', (byte)'N', (byte)'G', 0x0D, 0x0A, 0x1A, 0x0A];
    private static readonly byte[] PngIendTrailer = [0x00, 0x00, 0x00, 0x00, (byte)'I', (byte)'E', (byte)'N', (byte)'D', 0xAE, 0x42, 0x60, 0x82];
    private static readonly ConcurrentDictionary<string, CatalogData> Cache =
        new(StringComparer.OrdinalIgnoreCase);

    public static IReadOnlyList<ArchiveEntryInfo> BuildArchiveEntries(
        string archivePath,
        out string catalogSource,
        out string catalogStatus)
    {
        var catalog = GetOrBuildCatalog(archivePath);
        catalogSource = catalog.Source;
        catalogStatus = catalog.Status;

        var entries = new List<ArchiveEntryInfo>(catalog.Entries.Count);
        for (var i = 0; i < catalog.Entries.Count; i++)
        {
            var item = catalog.Entries[i];
            var storedSize = checked((uint)Math.Min(item.Size, uint.MaxValue));
            entries.Add(new ArchiveEntryInfo(
                Index: i,
                FullPath: item.RelativePath,
                Offset: item.Offset,
                StoredSize: storedSize,
                PackedSize: 0,
                UnpackedSize: storedSize,
                Unknown0: 0,
                Kind: "PNG"));
        }

        return entries;
    }

    public static bool TryExtractEntry(
        string archivePath,
        ArchiveEntryInfo entry,
        out byte[] data,
        out string note,
        out string error)
    {
        data = [];
        note = string.Empty;
        error = string.Empty;

        var catalog = GetOrBuildCatalog(archivePath);
        var key = NormalizeRelativePath(entry.FullPath);
        if (!catalog.EntryByRelativePath.TryGetValue(key, out var item))
        {
            error = $"UPK catalog entry was not found for '{entry.FullPath}'.";
            return false;
        }

        if (!File.Exists(item.FilePath))
        {
            error = $"Cached preview file is missing: {item.FilePath}";
            return false;
        }

        try
        {
            data = File.ReadAllBytes(item.FilePath);
            note = $"UPK PNG source: {catalog.Source}";
            return true;
        }
        catch (Exception ex)
        {
            error = $"Failed reading cached preview file: {ex.Message}";
            return false;
        }
    }

    private static CatalogData GetOrBuildCatalog(string archivePath)
    {
        var fullPath = Path.GetFullPath(archivePath);
        var stamp = BuildFileStamp(fullPath);
        var cacheKey = $"{fullPath}|{stamp}";
        if (Cache.TryGetValue(cacheKey, out var cached))
        {
            return cached;
        }

        var built = BuildCatalog(fullPath, stamp);
        Cache[cacheKey] = built;
        return built;
    }

    private static CatalogData BuildCatalog(string archivePath, string fileStamp)
    {
        var fileHash = ComputeHash(fileStamp);
        var cacheRoot = Path.Combine(Path.GetTempPath(), "lostark-explorer", "upk-png-cache");
        var workDir = Path.Combine(cacheRoot, fileHash);
        var exportDir = Path.Combine(workDir, "export");
        var stampFile = Path.Combine(workDir, "stamp.txt");

        try
        {
            var cachedEntries = TryReadCachedEntries(exportDir, stampFile, fileStamp);
            if (cachedEntries.Count > 0)
            {
                return BuildCatalogData(
                    fileStamp,
                    source: "cache",
                    status: $"Loaded {cachedEntries.Count} PNG preview(s) from cache.",
                    cachedEntries);
            }
        }
        catch
        {
        }

        Directory.CreateDirectory(workDir);
        if (Directory.Exists(exportDir))
        {
            try
            {
                Directory.Delete(exportDir, recursive: true);
            }
            catch
            {
            }
        }

        Directory.CreateDirectory(exportDir);

        var statusMessages = new List<string>();
        var embeddedCount = ExtractEmbeddedPngStreams(archivePath, exportDir);
        statusMessages.Add(
            embeddedCount > 0
                ? $"Embedded PNG scanner extracted {embeddedCount} PNG file(s)."
                : "Embedded PNG scanner found no valid PNG streams.");
        var embeddedEntries = ReadEntriesFromExportDir(exportDir);
        if (embeddedEntries.Count > 0)
        {
            WriteStampFile(stampFile, fileStamp);
            return BuildCatalogData(
                fileStamp,
                source: "embedded-png-scan",
                status: string.Join('\n', statusMessages),
                embeddedEntries);
        }

        WriteStampFile(stampFile, fileStamp);
        statusMessages.Add(
            "No extractable raw PNG streams were found in this UPK. " +
            "Texture data may be stored as serialized/compressed Unreal assets.");

        return BuildCatalogData(
            fileStamp,
            source: "none",
            status: string.Join('\n', statusMessages),
            entries: []);
    }

    private static List<CatalogEntry> TryReadCachedEntries(string exportDir, string stampFile, string expectedStamp)
    {
        if (!File.Exists(stampFile) || !Directory.Exists(exportDir))
        {
            return [];
        }

        var actualStamp = File.ReadAllText(stampFile).Trim();
        if (!string.Equals(actualStamp, expectedStamp, StringComparison.Ordinal))
        {
            return [];
        }

        return ReadEntriesFromExportDir(exportDir);
    }

    private static List<CatalogEntry> ReadEntriesFromExportDir(string exportDir)
    {
        if (!Directory.Exists(exportDir))
        {
            return [];
        }

        var output = new List<CatalogEntry>();
        foreach (var file in Directory.EnumerateFiles(exportDir, "*.png", SearchOption.AllDirectories))
        {
            var relative = NormalizeRelativePath(Path.GetRelativePath(exportDir, file));
            var size = new FileInfo(file).Length;
            output.Add(new CatalogEntry(
                RelativePath: relative,
                FilePath: file,
                Size: size,
                Offset: 0));
        }

        output.Sort(static (left, right) =>
            string.Compare(left.RelativePath, right.RelativePath, StringComparison.OrdinalIgnoreCase));
        return output;
    }

    private static int ExtractEmbeddedPngStreams(string archivePath, string exportDir)
    {
        byte[] data;
        try
        {
            data = File.ReadAllBytes(archivePath);
        }
        catch
        {
            return 0;
        }

        var embeddedDir = Path.Combine(exportDir, "embedded");
        Directory.CreateDirectory(embeddedDir);

        var span = data.AsSpan();
        var extracted = 0;
        for (var offset = 0; offset <= span.Length - PngSignature.Length && extracted < MaxPreviewPngCount; offset++)
        {
            if (!span.Slice(offset, PngSignature.Length).SequenceEqual(PngSignature))
            {
                continue;
            }

            if (!TryLocatePngEnd(span, offset, out var endExclusive))
            {
                continue;
            }

            var fileName = $"embedded_{extracted:D5}_0x{offset:X8}.png";
            var outPath = Path.Combine(embeddedDir, fileName);
            File.WriteAllBytes(outPath, data.AsSpan(offset, endExclusive - offset).ToArray());
            extracted++;
            offset = endExclusive - 1;
        }

        return extracted;
    }

    private static bool TryLocatePngEnd(ReadOnlySpan<byte> data, int startOffset, out int endExclusive)
    {
        if (TryLocatePngEndByChunks(data, startOffset, out endExclusive))
        {
            return true;
        }

        endExclusive = 0;
        if (startOffset < 0 || startOffset > data.Length - PngSignature.Length)
        {
            return false;
        }

        var searchStart = startOffset + PngSignature.Length;
        if (searchStart >= data.Length)
        {
            return false;
        }

        var iendRelative = data[searchStart..].IndexOf(PngIendTrailer);
        if (iendRelative < 0)
        {
            return false;
        }

        endExclusive = searchStart + iendRelative + PngIendTrailer.Length;
        return true;
    }

    private static bool TryLocatePngEndByChunks(ReadOnlySpan<byte> data, int startOffset, out int endExclusive)
    {
        endExclusive = 0;
        if (startOffset < 0 || startOffset > data.Length - PngSignature.Length)
        {
            return false;
        }

        if (!data.Slice(startOffset, PngSignature.Length).SequenceEqual(PngSignature))
        {
            return false;
        }

        var cursor = startOffset + PngSignature.Length;
        while (cursor + 12 <= data.Length)
        {
            var chunkLength = BinaryPrimitives.ReadUInt32BigEndian(data.Slice(cursor, 4));
            if (chunkLength > 128 * 1024 * 1024)
            {
                return false;
            }

            var chunkType = data.Slice(cursor + 4, 4);
            cursor += 8;
            var payloadAndCrc = checked((long)chunkLength + 4L);
            if (cursor + payloadAndCrc > data.Length)
            {
                return false;
            }

            var next = checked(cursor + (int)payloadAndCrc);
            if (chunkLength == 0 && chunkType.SequenceEqual("IEND"u8))
            {
                endExclusive = next;
                return true;
            }

            cursor = next;
        }

        return false;
    }

    private static string BuildFileStamp(string archivePath)
    {
        var info = new FileInfo(archivePath);
        return $"{archivePath}|{info.Length}|{info.LastWriteTimeUtc.Ticks}";
    }

    private static string ComputeHash(string value)
    {
        var bytes = SHA256.HashData(Encoding.UTF8.GetBytes(value));
        return Convert.ToHexString(bytes).ToLowerInvariant();
    }

    private static string NormalizeRelativePath(string value)
    {
        return value.Replace('\\', '/').Trim().TrimStart('/');
    }

    private static void WriteStampFile(string stampFile, string stamp)
    {
        try
        {
            File.WriteAllText(stampFile, stamp);
        }
        catch
        {
        }
    }

    private static CatalogData BuildCatalogData(
        string fileStamp,
        string source,
        string status,
        IReadOnlyList<CatalogEntry> entries)
    {
        var map = new Dictionary<string, CatalogEntry>(StringComparer.OrdinalIgnoreCase);
        foreach (var entry in entries)
        {
            map[NormalizeRelativePath(entry.RelativePath)] = entry;
        }

        return new CatalogData
        {
            FileStamp = fileStamp,
            Source = source,
            Status = status,
            Entries = entries,
            EntryByRelativePath = map
        };
    }

    private sealed class CatalogData
    {
        public required string FileStamp { get; init; }
        public required string Source { get; init; }
        public required string Status { get; init; }
        public required IReadOnlyList<CatalogEntry> Entries { get; init; }
        public required Dictionary<string, CatalogEntry> EntryByRelativePath { get; init; }
    }

    private sealed record CatalogEntry(
        string RelativePath,
        string FilePath,
        long Size,
        long Offset);

}
