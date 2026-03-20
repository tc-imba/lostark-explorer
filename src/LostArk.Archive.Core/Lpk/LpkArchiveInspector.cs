using System.Buffers.Binary;
using System.Text;
using LostArk.Archive.Core.Archives;

namespace LostArk.Archive.Core.Lpk;

public static class LpkArchiveInspector
{
    public const int EntrySize = 528;
    public const int HeaderPaddingSize = 8;
    public const string DefaultBlowfishKey = "83657ea6ffa1e671375c689a2e99a598";

    public static ArchiveInspectionResult Inspect(
        string archivePath,
        ArchiveFormat format = ArchiveFormat.Lpk,
        string blowfishKey = DefaultBlowfishKey)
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
        using var stream = File.OpenRead(fullPath);
        if (stream.Length < sizeof(uint))
        {
            throw new InvalidDataException("Archive is too small.");
        }

        Span<byte> fileCountBytes = stackalloc byte[sizeof(uint)];
        if (stream.Read(fileCountBytes) != sizeof(uint))
        {
            throw new InvalidDataException("Failed to read archive file count.");
        }

        var fileCount = BinaryPrimitives.ReadUInt32LittleEndian(fileCountBytes);
        var indexSize = checked((long)fileCount * EntrySize);
        var payloadOffset = checked(indexSize + HeaderPaddingSize);
        if (payloadOffset > stream.Length)
        {
            throw new InvalidDataException(
                $"Invalid payload offset {payloadOffset} for archive size {stream.Length}.");
        }

        var encryptedTable = new byte[indexSize];
        if (stream.Read(encryptedTable, 0, encryptedTable.Length) != encryptedTable.Length)
        {
            throw new InvalidDataException("Failed to read encrypted LPK index table.");
        }

        var decryptedTable = LpkBlowfishCodec.Decrypt(encryptedTable, blowfishKey);
        var entries = new List<ArchiveEntryInfo>(checked((int)fileCount));
        long currentOffset = payloadOffset;
        for (var index = 0; index < fileCount; index++)
        {
            var baseOffset = checked(index * EntrySize);
            var nameLength = (int)BinaryPrimitives.ReadUInt32LittleEndian(
                decryptedTable.AsSpan(baseOffset, sizeof(uint)));
            if (nameLength is < 0 or > EntrySize - 16)
            {
                throw new InvalidDataException($"Entry {index}: invalid name length {nameLength}.");
            }

            var rawName = Encoding.Latin1.GetString(decryptedTable, baseOffset + 4, nameLength);
            var normalizedPath = NormalizePath(rawName, index);
            var tail = baseOffset + EntrySize - 16;
            var unknown0 = BinaryPrimitives.ReadUInt32LittleEndian(decryptedTable.AsSpan(tail, 4));
            var unpackedSize = BinaryPrimitives.ReadUInt32LittleEndian(decryptedTable.AsSpan(tail + 4, 4));
            var storedSize = BinaryPrimitives.ReadUInt32LittleEndian(decryptedTable.AsSpan(tail + 8, 4));
            var packedSize = BinaryPrimitives.ReadUInt32LittleEndian(decryptedTable.AsSpan(tail + 12, 4));

            var kind = packedSize == 0 ? "DB" : "ZLIB";
            entries.Add(new ArchiveEntryInfo(
                Index: index,
                FullPath: normalizedPath,
                Offset: currentOffset,
                StoredSize: storedSize,
                PackedSize: packedSize,
                UnpackedSize: unpackedSize,
                Unknown0: unknown0,
                Kind: kind));
            currentOffset += storedSize;
        }

        if (currentOffset != stream.Length)
        {
            throw new InvalidDataException(
                $"Payload size mismatch. Computed end={currentOffset}, file size={stream.Length}.");
        }

        var summary = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
        {
            ["FileCount"] = fileCount.ToString(),
            ["IndexSize"] = indexSize.ToString(),
            ["PayloadOffset"] = $"{payloadOffset} (0x{payloadOffset:x})",
            ["ArchiveSize"] = stream.Length.ToString(),
            ["DbLikeEntries"] = entries.Count(x => x.PackedSize == 0).ToString(),
            ["PackedEntries"] = entries.Count(x => x.PackedSize != 0).ToString(),
            ["BlowfishKey"] = blowfishKey
        };

        return new ArchiveInspectionResult(
            Format: format,
            ArchivePath: fullPath,
            ArchiveSize: stream.Length,
            Entries: entries,
            Summary: summary);
    }

    private static string NormalizePath(string rawName, int index)
    {
        var normalized = rawName.Replace('\\', '/').Trim().TrimStart('/');
        if (string.IsNullOrEmpty(normalized))
        {
            return $"entry_{index:D5}.bin";
        }

        var parts = normalized.Split('/', StringSplitOptions.RemoveEmptyEntries)
            .Where(x => x != "." && x != "..");
        var safePath = string.Join('/', parts);
        return string.IsNullOrWhiteSpace(safePath) ? $"entry_{index:D5}.bin" : safePath;
    }
}
