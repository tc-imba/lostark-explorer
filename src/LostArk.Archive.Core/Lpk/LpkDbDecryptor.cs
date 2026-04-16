using System.Security.Cryptography;
using System.Text;
using LostArk.Archive.Core.Archives;

namespace LostArk.Archive.Core.Lpk;

public static class LpkDbDecryptor
{
    public const int DbBlockSize = 1024;
    public static readonly string DefaultBaseHex = LpkCryptoProfiles.Default.DbKeyHex;

    public static bool TryDecryptEntry(
        string archivePath,
        ArchiveEntryInfo entry,
        out byte[] decrypted,
        out string error)
    {
        decrypted = [];
        error = string.Empty;

        if (string.IsNullOrWhiteSpace(archivePath))
        {
            error = "Archive path is required.";
            return false;
        }

        if (entry.StoredSize == 0)
        {
            error = "Entry has zero size.";
            return false;
        }

        if (entry.PackedSize != 0)
        {
            error = "Entry is not DB-like (packed size is non-zero).";
            return false;
        }

        if (!File.Exists(archivePath))
        {
            error = $"Archive not found: {archivePath}";
            return false;
        }

        byte[] encrypted;
        try
        {
            using var stream = File.OpenRead(archivePath);
            stream.Seek(entry.Offset, SeekOrigin.Begin);
            encrypted = new byte[entry.StoredSize];
            var totalRead = 0;
            while (totalRead < encrypted.Length)
            {
                var read = stream.Read(encrypted, totalRead, encrypted.Length - totalRead);
                if (read <= 0)
                {
                    break;
                }

                totalRead += read;
            }

            if (totalRead != encrypted.Length)
            {
                error = $"Short read for entry at offset {entry.Offset}: expected {encrypted.Length}, got {totalRead}.";
                return false;
            }
        }
        catch (Exception ex)
        {
            error = $"Failed reading entry payload: {ex.Message}";
            return false;
        }

        try
        {
            var profile = LpkCryptoProfileResolver.Resolve(archivePath);
            decrypted = DecryptPayload(entry.FullPath, encrypted, profile);
            return true;
        }
        catch (Exception ex)
        {
            error = $"DB decrypt failed: {ex.Message}";
            return false;
        }
    }

    public static bool TryEncryptPayload(
        string entryPath,
        byte[] payload,
        out byte[] encrypted,
        out string error)
    {
        encrypted = [];
        error = string.Empty;

        if (string.IsNullOrWhiteSpace(entryPath))
        {
            error = "Entry path is required.";
            return false;
        }

        if (payload.Length == 0)
        {
            error = "Payload is empty.";
            return false;
        }

        if (payload.Length % DbBlockSize != 0)
        {
            error = $"DB payload must be a multiple of {DbBlockSize} bytes. Got {payload.Length}.";
            return false;
        }

        try
        {
            encrypted = EncryptPayload(entryPath, payload, LpkCryptoProfiles.Default);
            return true;
        }
        catch (Exception ex)
        {
            error = $"DB encrypt failed: {ex.Message}";
            return false;
        }
    }

    internal static bool TryEncryptPayload(
        string entryPath,
        byte[] payload,
        LpkCryptoProfile profile,
        out byte[] encrypted,
        out string error)
    {
        encrypted = [];
        error = string.Empty;

        if (string.IsNullOrWhiteSpace(entryPath))
        {
            error = "Entry path is required.";
            return false;
        }

        if (payload.Length == 0)
        {
            error = "Payload is empty.";
            return false;
        }

        if (payload.Length % DbBlockSize != 0)
        {
            error = $"DB payload must be a multiple of {DbBlockSize} bytes. Got {payload.Length}.";
            return false;
        }

        try
        {
            encrypted = EncryptPayload(entryPath, payload, profile);
            return true;
        }
        catch (Exception ex)
        {
            error = $"DB encrypt failed: {ex.Message}";
            return false;
        }
    }

    internal static byte[] DecryptPayload(string entryPath, byte[] encrypted, LpkCryptoProfile? profile = null)
    {
        var aesKey = ResolveAesKey(entryPath, profile ?? LpkCryptoProfiles.Default);
        return TransformDbBlob(encrypted, aesKey, encrypt: false);
    }

    internal static byte[] EncryptPayload(string entryPath, byte[] payload, LpkCryptoProfile? profile = null)
    {
        var aesKey = ResolveAesKey(entryPath, profile ?? LpkCryptoProfiles.Default);
        return TransformDbBlob(payload, aesKey, encrypt: true);
    }

    private static byte[] ResolveAesKey(string entryPath, LpkCryptoProfile profile)
    {
        return profile.DbCryptoMode switch
        {
            LpkDbCryptoMode.DerivedFromBase => DeriveAesKey(entryPath, profile.DbKeyBytes),
            LpkDbCryptoMode.FixedAesKey => profile.DbKeyBytes,
            _ => throw new InvalidOperationException($"Unknown LPK DB crypto mode '{profile.DbCryptoMode}'.")
        };
    }

    private static byte[] DeriveAesKey(string entryPath, byte[] baseKey)
    {
        var normalized = entryPath.Replace('\\', '/');
        var stem = Path.GetFileNameWithoutExtension(normalized);
        var keyName = stem.StartsWith("EFTable_", StringComparison.Ordinal)
            ? stem["EFTable_".Length..]
            : stem;

        var nameUtf16Le = Encoding.Unicode.GetBytes(keyName);
        var md5 = MD5.HashData(nameUtf16Le);

        Span<byte> mixed = stackalloc byte[16];
        for (var i = 0; i < mixed.Length; i++)
        {
            mixed[i] = (byte)(baseKey[i] ^ md5[15 - i]);
        }

        var seedHexLower = Convert.ToHexString(mixed).ToLowerInvariant();
        return SHA256.HashData(Encoding.ASCII.GetBytes(seedHexLower));
    }

    private static byte[] TransformDbBlob(byte[] input, byte[] aesKey, bool encrypt)
    {
        var output = new byte[input.Length];
        using var aes = Aes.Create();
        aes.Mode = CipherMode.CBC;
        aes.Padding = PaddingMode.None;
        aes.Key = aesKey;
        aes.IV = new byte[16];

        for (var offset = 0; offset < input.Length; offset += DbBlockSize)
        {
            var chunkLength = Math.Min(DbBlockSize, input.Length - offset);
            if (chunkLength % 16 != 0)
            {
                throw new InvalidDataException(
                    $"DB chunk at 0x{offset:x} has non-AES length {chunkLength}.");
            }

            using var transform = encrypt ? aes.CreateEncryptor() : aes.CreateDecryptor();
            var written = transform.TransformBlock(
                input,
                offset,
                chunkLength,
                output,
                offset);
            if (written != chunkLength)
            {
                throw new InvalidDataException(
                    $"Unexpected DB transform length at 0x{offset:x}: {written} != {chunkLength}.");
            }
        }

        return output;
    }
}
