using System.IO.Compression;
using LostArk.Archive.Core.Archives;

namespace LostArk.Archive.Core.Lpk;

public static class LpkEntryExtractor
{
    public static bool TryExtractEntry(
        string archivePath,
        ArchiveEntryInfo entry,
        out byte[] data,
        out string note,
        out string error,
        string? blowfishKey = null)
    {
        data = [];
        note = string.Empty;
        error = string.Empty;

        if (string.IsNullOrWhiteSpace(archivePath))
        {
            error = "Archive path is required.";
            return false;
        }

        if (!File.Exists(archivePath))
        {
            error = $"Archive not found: {archivePath}";
            return false;
        }

        if (entry.StoredSize == 0)
        {
            error = "Entry has zero stored size.";
            return false;
        }

        if (!TryReadStoredPayload(archivePath, entry, out var stored, out error))
        {
            return false;
        }

        LpkCryptoProfile profile;
        try
        {
            profile = LpkCryptoProfileResolver.Resolve(archivePath, blowfishKey);
        }
        catch (Exception ex)
        {
            error = $"Failed resolving LPK crypto profile: {ex.Message}";
            return false;
        }

        if (entry.PackedSize == 0)
        {
            try
            {
                data = LpkDbDecryptor.DecryptPayload(entry.FullPath, stored, profile);
                note = "DB-like entry decrypted.";
                return true;
            }
            catch (Exception ex)
            {
                var dbError = $"DB decrypt failed: {ex.Message}";
                data = stored;
                note = $"DB decryption failed, exported raw payload instead: {dbError}";
                return true;
            }
        }

        try
        {
            var decrypted = LpkBlowfishCodec.Decrypt(stored, profile.BlowfishKey);
            if (entry.PackedSize > decrypted.Length)
            {
                error = $"Entry packed size ({entry.PackedSize}) exceeds decrypted payload length ({decrypted.Length}).";
                return false;
            }

            var packed = decrypted.AsSpan(0, checked((int)entry.PackedSize)).ToArray();
            using var input = new MemoryStream(packed, writable: false);
            using var zlib = new ZLibStream(input, CompressionMode.Decompress);
            using var output = new MemoryStream();
            zlib.CopyTo(output);
            data = output.ToArray();

            note = data.Length == entry.UnpackedSize
                ? "Packed entry decrypted and decompressed."
                : $"Packed entry extracted with size mismatch. Expected {entry.UnpackedSize}, got {data.Length}.";
            return true;
        }
        catch (Exception ex)
        {
            error = $"Packed entry extraction failed: {ex.Message}";
            return false;
        }
    }

    private static bool TryReadStoredPayload(
        string archivePath,
        ArchiveEntryInfo entry,
        out byte[] stored,
        out string error)
    {
        stored = [];
        error = string.Empty;

        try
        {
            using var stream = File.OpenRead(archivePath);
            if (entry.Offset < 0 || entry.Offset > stream.Length)
            {
                error = $"Invalid entry offset {entry.Offset} for archive size {stream.Length}.";
                return false;
            }

            stream.Seek(entry.Offset, SeekOrigin.Begin);
            stored = new byte[entry.StoredSize];
            var totalRead = 0;
            while (totalRead < stored.Length)
            {
                var read = stream.Read(stored, totalRead, stored.Length - totalRead);
                if (read <= 0)
                {
                    break;
                }

                totalRead += read;
            }

            if (totalRead != stored.Length)
            {
                error = $"Short read at offset {entry.Offset}: expected {stored.Length}, got {totalRead}.";
                return false;
            }

            return true;
        }
        catch (Exception ex)
        {
            error = $"Failed reading entry payload: {ex.Message}";
            return false;
        }
    }
}
