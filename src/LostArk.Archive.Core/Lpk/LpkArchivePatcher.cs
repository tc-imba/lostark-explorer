using System.Buffers.Binary;
using System.IO.Compression;
using System.Text;
using LostArk.Archive.Core.Archives;

namespace LostArk.Archive.Core.Lpk;

public static class LpkArchivePatcher
{
    private const int EntrySize = LpkArchiveReader.EntrySize;
    private const int HeaderPaddingSize = LpkArchiveReader.HeaderPaddingSize;
    private const int EntryTailSize = 16;
    private const int EntryNameOffset = 4;
    private const int MaxEntryNameLength = EntrySize - EntryTailSize - EntryNameOffset;

    public static LpkPatchResult Patch(
        string archivePath,
        IReadOnlyList<LpkReplacementRequest> replacements,
        string outputPath,
        string? blowfishKey = null)
    {
        if (string.IsNullOrWhiteSpace(archivePath))
        {
            throw new ArgumentException("Archive path is required.", nameof(archivePath));
        }

        if (string.IsNullOrWhiteSpace(outputPath))
        {
            throw new ArgumentException("Output path is required.", nameof(outputPath));
        }

        if (replacements.Count == 0)
        {
            throw new ArgumentException("At least one replacement is required.", nameof(replacements));
        }

        var fullArchivePath = Path.GetFullPath(archivePath);
        var fullOutputPath = Path.GetFullPath(outputPath);
        if (!File.Exists(fullArchivePath))
        {
            throw new FileNotFoundException("LPK archive file not found.", fullArchivePath);
        }

        if (string.Equals(fullArchivePath, fullOutputPath, StringComparison.OrdinalIgnoreCase))
        {
            throw new InvalidOperationException(
                "Input and output paths must differ. Use a temp output path for in-place replacement.");
        }

        var profile = LpkCryptoProfileResolver.Resolve(fullArchivePath, blowfishKey);
        var parsed = ParseArchive(fullArchivePath, profile.BlowfishKey);
        var preparedByIndex = PrepareReplacements(
            archivePath: fullArchivePath,
            entries: parsed.Entries,
            replacements: replacements,
            profile: profile);

        var updatedEntries = parsed.Entries
            .Select(CloneEntryForWrite)
            .ToList();
        foreach (var prepared in preparedByIndex.Values)
        {
            var entry = updatedEntries[prepared.Index];
            entry.UnpackedSize = prepared.NewUnpackedSize;
            entry.StoredSize = prepared.NewStoredSize;
            entry.PackedSize = prepared.NewPackedSize;
        }

        var encryptedTable = BuildEncryptedTable(updatedEntries, profile.BlowfishKey);
        EnsureOutputDirectory(fullOutputPath);

        using var input = File.OpenRead(fullArchivePath);
        using var output = File.Create(fullOutputPath);

        Span<byte> fileCountBytes = stackalloc byte[sizeof(uint)];
        BinaryPrimitives.WriteUInt32LittleEndian(fileCountBytes, parsed.FileCount);
        output.Write(fileCountBytes);
        output.Write(encryptedTable, 0, encryptedTable.Length);
        output.Write([0, 0, 0, 0]);

        foreach (var entry in parsed.Entries)
        {
            if (preparedByIndex.TryGetValue(entry.Index, out var prepared))
            {
                output.Write(prepared.StoredPayload, 0, prepared.StoredPayload.Length);
                continue;
            }

            CopyStoredPayload(input, output, entry.Offset, entry.StoredSize);
        }

        var payloadSize = updatedEntries.Sum(static x => (long)x.StoredSize);
        var expectedSize = checked((long)HeaderPaddingSize + encryptedTable.Length + payloadSize);
        if (output.Length != expectedSize)
        {
            throw new InvalidDataException(
                $"Unexpected output size {output.Length}; expected {expectedSize}.");
        }

        var patchedEntries = preparedByIndex.Values
            .OrderBy(x => x.Index)
            .Select(x => new LpkPatchedEntryResult(
                Index: x.Index,
                EntryPath: x.EntryPath,
                ReplacementPath: x.ReplacementPath,
                OriginalKind: x.OriginalKind,
                ReplacementKind: x.ReplacementKind,
                Kind: x.Kind,
                OldUnpackedSize: x.OldUnpackedSize,
                NewUnpackedSize: x.NewUnpackedSize,
                OldStoredSize: x.OldStoredSize,
                NewStoredSize: x.NewStoredSize,
                OldPackedSize: x.OldPackedSize,
                NewPackedSize: x.NewPackedSize))
            .ToList();

        return new LpkPatchResult(
            ArchivePath: fullArchivePath,
            OutputPath: fullOutputPath,
            TotalEntries: parsed.Entries.Count,
            PatchedEntries: patchedEntries,
            OriginalArchiveSize: parsed.ArchiveSize,
            NewArchiveSize: output.Length);
    }

    private static ParsedArchive ParseArchive(string archivePath, string blowfishKey)
    {
        using var stream = File.OpenRead(archivePath);
        if (stream.Length < sizeof(uint))
        {
            throw new InvalidDataException("Archive is too small.");
        }

        Span<byte> fileCountBytes = stackalloc byte[sizeof(uint)];
        var read = stream.Read(fileCountBytes);
        if (read != sizeof(uint))
        {
            throw new InvalidDataException("Failed to read LPK file count.");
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

        Span<byte> trailer = stackalloc byte[4];
        if (stream.Read(trailer) != trailer.Length)
        {
            throw new InvalidDataException("Failed to read LPK header trailer.");
        }

        var decryptedTable = LpkBlowfishCodec.Decrypt(encryptedTable, blowfishKey);
        var entries = new List<ParsedEntry>(checked((int)fileCount));
        long currentOffset = payloadOffset;
        for (var index = 0; index < fileCount; index++)
        {
            var baseOffset = checked(index * EntrySize);
            var nameLength = checked((int)BinaryPrimitives.ReadUInt32LittleEndian(
                decryptedTable.AsSpan(baseOffset, sizeof(uint))));
            if (nameLength is < 0 or > MaxEntryNameLength)
            {
                throw new InvalidDataException($"Entry {index}: invalid name length {nameLength}.");
            }

            var nameBytes = decryptedTable.AsSpan(baseOffset + EntryNameOffset, nameLength).ToArray();
            var rawName = Encoding.Latin1.GetString(nameBytes);
            var normalizedName = NormalizePath(rawName, index);
            var tail = baseOffset + EntrySize - EntryTailSize;
            var unknown0 = BinaryPrimitives.ReadUInt32LittleEndian(decryptedTable.AsSpan(tail, 4));
            var unpackedSize = BinaryPrimitives.ReadUInt32LittleEndian(decryptedTable.AsSpan(tail + 4, 4));
            var storedSize = BinaryPrimitives.ReadUInt32LittleEndian(decryptedTable.AsSpan(tail + 8, 4));
            var packedSize = BinaryPrimitives.ReadUInt32LittleEndian(decryptedTable.AsSpan(tail + 12, 4));

            entries.Add(new ParsedEntry(
                index: index,
                nameBytes: nameBytes,
                rawName: rawName,
                normalizedName: normalizedName,
                offset: currentOffset,
                unknown0: unknown0,
                unpackedSize: unpackedSize,
                storedSize: storedSize,
                packedSize: packedSize));
            currentOffset = checked(currentOffset + storedSize);
        }

        if (currentOffset != stream.Length)
        {
            throw new InvalidDataException(
                $"Payload size mismatch. Computed end={currentOffset}, archive size={stream.Length}.");
        }

        return new ParsedArchive(
            FileCount: fileCount,
            ArchiveSize: stream.Length,
            Entries: entries);
    }

    private static Dictionary<int, PreparedReplacement> PrepareReplacements(
        string archivePath,
        IReadOnlyList<ParsedEntry> entries,
        IReadOnlyList<LpkReplacementRequest> replacements,
        LpkCryptoProfile profile)
    {
        var byNormalizedPath = entries
            .ToDictionary(x => x.NormalizedName, x => x, StringComparer.OrdinalIgnoreCase);
        var byFileName = entries
            .GroupBy(x => Path.GetFileName(x.NormalizedName), StringComparer.OrdinalIgnoreCase)
            .ToDictionary(x => x.Key, x => x.ToList(), StringComparer.OrdinalIgnoreCase);

        var preparedByIndex = new Dictionary<int, PreparedReplacement>();
        foreach (var replacement in replacements)
        {
            if (string.IsNullOrWhiteSpace(replacement.EntryQuery))
            {
                throw new ArgumentException("Replacement entry query cannot be empty.");
            }

            if (string.IsNullOrWhiteSpace(replacement.SourcePath))
            {
                throw new ArgumentException("Replacement source path cannot be empty.");
            }

            var sourcePath = Path.GetFullPath(replacement.SourcePath);
            if (!File.Exists(sourcePath))
            {
                throw new FileNotFoundException("Replacement source file not found.", sourcePath);
            }

            var query = NormalizeLookupQuery(replacement.EntryQuery);
            var matchedEntries = ResolveMatches(entries, byNormalizedPath, byFileName, query).ToList();
            if (matchedEntries.Count == 0)
            {
                throw new InvalidOperationException($"No LPK entry matched query '{replacement.EntryQuery}'.");
            }

            if (matchedEntries.Count > 1)
            {
                var preview = string.Join(", ", matchedEntries.Take(5).Select(x => x.NormalizedName));
                throw new InvalidOperationException(
                    $"Query '{replacement.EntryQuery}' matched {matchedEntries.Count} entries; refine it. " +
                    $"Examples: {preview}");
            }

            var entry = matchedEntries[0];
            if (!preparedByIndex.TryAdd(
                    entry.Index,
                    PrepareReplacement(
                        archivePath: archivePath,
                        entry: entry,
                        sourcePath: sourcePath,
                        profile: profile)))
            {
                throw new InvalidOperationException(
                    $"Entry '{entry.NormalizedName}' was targeted more than once.");
            }
        }

        return preparedByIndex;
    }

    private static IEnumerable<ParsedEntry> ResolveMatches(
        IReadOnlyList<ParsedEntry> entries,
        IReadOnlyDictionary<string, ParsedEntry> byNormalizedPath,
        IReadOnlyDictionary<string, List<ParsedEntry>> byFileName,
        string query)
    {
        if (byNormalizedPath.TryGetValue(query, out var exact))
        {
            return [exact];
        }

        if (!query.Contains('/'))
        {
            if (byFileName.TryGetValue(query, out var byNameMatches))
            {
                return byNameMatches;
            }
        }

        return entries.Where(x => x.NormalizedName.Contains(query, StringComparison.OrdinalIgnoreCase));
    }

    private static PreparedReplacement PrepareReplacement(
        string archivePath,
        ParsedEntry entry,
        string sourcePath,
        LpkCryptoProfile profile)
    {
        var replacementData = File.ReadAllBytes(sourcePath);
        if (replacementData.Length == 0)
        {
            throw new InvalidDataException($"Replacement file is empty: {sourcePath}");
        }

        var originalData = ReadDecodedEntryPayload(archivePath, entry, profile);
        var originalKind = PatchContentGuard.Detect(originalData, entry.NormalizedName);
        var replacementKind = PatchContentGuard.Detect(replacementData, sourcePath);
        PatchContentGuard.EnsureCompatibleKinds(
            targetPathHint: entry.NormalizedName,
            targetKind: originalKind,
            replacementPathHint: sourcePath,
            replacementKind: replacementKind);

        byte[] storedPayload;
        uint newPackedSize;
        uint newStoredSize;
        uint newUnpackedSize;
        if (entry.PackedSize == 0)
        {
            if (!LpkDbDecryptor.TryEncryptPayload(entry.RawName, replacementData, profile, out storedPayload, out var dbError))
            {
                throw new InvalidDataException(
                    $"Failed to prepare DB replacement for '{entry.NormalizedName}': {dbError}");
            }

            newPackedSize = 0;
            newStoredSize = checked((uint)storedPayload.Length);
            newUnpackedSize = checked((uint)replacementData.Length);
        }
        else
        {
            var packed = CompressZlib(replacementData);
            var alignedStoredSize = AlignUp(packed.Length, 8);
            var plainStored = new byte[alignedStoredSize];
            Buffer.BlockCopy(packed, 0, plainStored, 0, packed.Length);
            storedPayload = LpkBlowfishCodec.Encrypt(plainStored, profile.BlowfishKey);
            ValidatePackedRoundTrip(storedPayload, packed.Length, replacementData, profile.BlowfishKey);

            newPackedSize = checked((uint)packed.Length);
            newStoredSize = checked((uint)storedPayload.Length);
            newUnpackedSize = checked((uint)replacementData.Length);
        }

        return new PreparedReplacement(
            Index: entry.Index,
            EntryPath: entry.NormalizedName,
            ReplacementPath: sourcePath,
            OriginalKind: originalKind,
            ReplacementKind: replacementKind,
            Kind: entry.PackedSize == 0 ? "DB" : "ZLIB",
            OldUnpackedSize: entry.UnpackedSize,
            NewUnpackedSize: newUnpackedSize,
            OldStoredSize: entry.StoredSize,
            NewStoredSize: newStoredSize,
            OldPackedSize: entry.PackedSize,
            NewPackedSize: newPackedSize,
            StoredPayload: storedPayload);
    }

    private static void ValidatePackedRoundTrip(
        byte[] storedPayload,
        int packedSize,
        byte[] expectedPayload,
        string blowfishKey)
    {
        var decryptedStored = LpkBlowfishCodec.Decrypt(storedPayload, blowfishKey);
        var packedPayload = decryptedStored.AsSpan(0, packedSize).ToArray();
        using var input = new MemoryStream(packedPayload, writable: false);
        using var zlib = new ZLibStream(input, CompressionMode.Decompress);
        using var output = new MemoryStream();
        zlib.CopyTo(output);
        var roundTrip = output.ToArray();
        if (!roundTrip.AsSpan().SequenceEqual(expectedPayload))
        {
            throw new InvalidDataException("Internal validation failed for packed replacement roundtrip.");
        }
    }

    private static byte[] ReadDecodedEntryPayload(string archivePath, ParsedEntry entry, LpkCryptoProfile profile)
    {
        var storedPayload = ReadStoredPayload(archivePath, entry.Offset, entry.StoredSize);
        if (entry.PackedSize == 0)
        {
            return LpkDbDecryptor.DecryptPayload(entry.RawName, storedPayload, profile);
        }

        var decryptedStored = LpkBlowfishCodec.Decrypt(storedPayload, profile.BlowfishKey);
        if (entry.PackedSize > decryptedStored.Length)
        {
            throw new InvalidDataException(
                $"Entry packed size ({entry.PackedSize}) exceeds decrypted stored size ({decryptedStored.Length}).");
        }

        var packedPayload = decryptedStored.AsSpan(0, checked((int)entry.PackedSize)).ToArray();
        using var input = new MemoryStream(packedPayload, writable: false);
        using var zlib = new ZLibStream(input, CompressionMode.Decompress);
        using var output = new MemoryStream();
        zlib.CopyTo(output);
        return output.ToArray();
    }

    private static byte[] ReadStoredPayload(string archivePath, long offset, uint length)
    {
        using var stream = File.OpenRead(archivePath);
        stream.Seek(offset, SeekOrigin.Begin);
        var payload = new byte[length];
        var totalRead = 0;
        while (totalRead < payload.Length)
        {
            var read = stream.Read(payload, totalRead, payload.Length - totalRead);
            if (read <= 0)
            {
                break;
            }

            totalRead += read;
        }

        if (totalRead != payload.Length)
        {
            throw new InvalidDataException(
                $"Short read at offset {offset}: expected {payload.Length}, got {totalRead}.");
        }

        return payload;
    }

    private static byte[] BuildEncryptedTable(IReadOnlyList<ParsedEntry> entries, string blowfishKey)
    {
        var table = new byte[checked(entries.Count * EntrySize)];
        foreach (var entry in entries)
        {
            if (entry.NameBytes.Length > MaxEntryNameLength)
            {
                throw new InvalidDataException(
                    $"Entry {entry.Index} has unsupported name length {entry.NameBytes.Length}.");
            }

            var baseOffset = checked(entry.Index * EntrySize);
            BinaryPrimitives.WriteUInt32LittleEndian(table.AsSpan(baseOffset, sizeof(uint)), (uint)entry.NameBytes.Length);
            entry.NameBytes.CopyTo(table.AsSpan(baseOffset + EntryNameOffset, entry.NameBytes.Length));

            var tail = baseOffset + EntrySize - EntryTailSize;
            BinaryPrimitives.WriteUInt32LittleEndian(table.AsSpan(tail, 4), entry.Unknown0);
            BinaryPrimitives.WriteUInt32LittleEndian(table.AsSpan(tail + 4, 4), entry.UnpackedSize);
            BinaryPrimitives.WriteUInt32LittleEndian(table.AsSpan(tail + 8, 4), entry.StoredSize);
            BinaryPrimitives.WriteUInt32LittleEndian(table.AsSpan(tail + 12, 4), entry.PackedSize);
        }

        return LpkBlowfishCodec.Encrypt(table, blowfishKey);
    }

    private static void CopyStoredPayload(Stream input, Stream output, long offset, uint length)
    {
        input.Seek(offset, SeekOrigin.Begin);
        var remaining = checked((long)length);
        var buffer = new byte[128 * 1024];
        while (remaining > 0)
        {
            var toRead = (int)Math.Min(buffer.Length, remaining);
            var read = input.Read(buffer, 0, toRead);
            if (read <= 0)
            {
                throw new EndOfStreamException(
                    $"Unexpected end of stream while copying payload at offset {offset}.");
            }

            output.Write(buffer, 0, read);
            remaining -= read;
        }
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

    private static string NormalizeLookupQuery(string value)
    {
        var normalized = value.Replace('\\', '/').Trim().TrimStart('/');
        return string.Join(
            '/',
            normalized
                .Split('/', StringSplitOptions.RemoveEmptyEntries)
                .Where(x => x != "." && x != ".."));
    }

    private static int AlignUp(int value, int alignment)
    {
        if (alignment <= 0)
        {
            throw new ArgumentOutOfRangeException(nameof(alignment), "Alignment must be positive.");
        }

        var remainder = value % alignment;
        return remainder == 0
            ? value
            : checked(value + (alignment - remainder));
    }

    private static byte[] CompressZlib(byte[] input)
    {
        using var output = new MemoryStream();
        using (var zlib = new ZLibStream(output, CompressionLevel.Optimal, leaveOpen: true))
        {
            zlib.Write(input, 0, input.Length);
        }

        return output.ToArray();
    }

    private static ParsedEntry CloneEntryForWrite(ParsedEntry entry)
    {
        return new ParsedEntry(
            index: entry.Index,
            nameBytes: entry.NameBytes,
            rawName: entry.RawName,
            normalizedName: entry.NormalizedName,
            offset: entry.Offset,
            unknown0: entry.Unknown0,
            unpackedSize: entry.UnpackedSize,
            storedSize: entry.StoredSize,
            packedSize: entry.PackedSize);
    }

    private static void EnsureOutputDirectory(string outputPath)
    {
        var directory = Path.GetDirectoryName(outputPath);
        if (!string.IsNullOrWhiteSpace(directory))
        {
            Directory.CreateDirectory(directory);
        }
    }

    private sealed class ParsedEntry
    {
        public ParsedEntry(
            int index,
            byte[] nameBytes,
            string rawName,
            string normalizedName,
            long offset,
            uint unknown0,
            uint unpackedSize,
            uint storedSize,
            uint packedSize)
        {
            Index = index;
            NameBytes = nameBytes;
            RawName = rawName;
            NormalizedName = normalizedName;
            Offset = offset;
            Unknown0 = unknown0;
            UnpackedSize = unpackedSize;
            StoredSize = storedSize;
            PackedSize = packedSize;
        }

        public int Index { get; }

        public byte[] NameBytes { get; }

        public string RawName { get; }

        public string NormalizedName { get; }

        public long Offset { get; }

        public uint Unknown0 { get; }

        public uint UnpackedSize { get; set; }

        public uint StoredSize { get; set; }

        public uint PackedSize { get; set; }
    }

    private sealed record ParsedArchive(
        uint FileCount,
        long ArchiveSize,
        IReadOnlyList<ParsedEntry> Entries);

    private sealed record PreparedReplacement(
        int Index,
        string EntryPath,
        string ReplacementPath,
        PatchContentKind OriginalKind,
        PatchContentKind ReplacementKind,
        string Kind,
        uint OldUnpackedSize,
        uint NewUnpackedSize,
        uint OldStoredSize,
        uint NewStoredSize,
        uint OldPackedSize,
        uint NewPackedSize,
        byte[] StoredPayload);
}

public sealed record LpkReplacementRequest(string EntryQuery, string SourcePath);

public sealed record LpkPatchedEntryResult(
    int Index,
    string EntryPath,
    string ReplacementPath,
    PatchContentKind OriginalKind,
    PatchContentKind ReplacementKind,
    string Kind,
    uint OldUnpackedSize,
    uint NewUnpackedSize,
    uint OldStoredSize,
    uint NewStoredSize,
    uint OldPackedSize,
    uint NewPackedSize);

public sealed record LpkPatchResult(
    string ArchivePath,
    string OutputPath,
    int TotalEntries,
    IReadOnlyList<LpkPatchedEntryResult> PatchedEntries,
    long OriginalArchiveSize,
    long NewArchiveSize);
