using System.Security.Cryptography;
using System.Text;
using System.Globalization;

namespace LostArk.Archive.Core.Ipk;

public static class IpkPayloadDecoder
{
    private static readonly byte[] PngSignature = [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A];
    private static readonly byte[] JpegSignature = [0xFF, 0xD8, 0xFF];
    private static readonly UTF8Encoding StrictUtf8 = new(encoderShouldEmitUTF8Identifier: false, throwOnInvalidBytes: true);
    private static readonly RegionKey[] RegionKeys =
    [
        new("NAEU", [0xE2, 0xC8, 0x4E, 0x1B, 0x78, 0xC7]),
        new("CN", [0xD7, 0x48, 0xB1, 0x22, 0x11, 0x44])
    ];

    public static IpkDecryptionResult Probe(string archivePath)
    {
        return Evaluate(archivePath, includePayload: false);
    }

    public static IpkDecryptionResult Decrypt(string archivePath)
    {
        return Evaluate(archivePath, includePayload: true);
    }

    private static IpkDecryptionResult Evaluate(string archivePath, bool includePayload)
    {
        if (string.IsNullOrWhiteSpace(archivePath))
        {
            throw new ArgumentException("Archive path is required.", nameof(archivePath));
        }

        var fullPath = Path.GetFullPath(archivePath);
        if (!File.Exists(fullPath))
        {
            throw new FileNotFoundException("IPK file not found.", fullPath);
        }

        var encryptedData = File.ReadAllBytes(fullPath);
        if (encryptedData.Length == 0)
        {
            return new IpkDecryptionResult(
                Success: false,
                PayloadKind: IpkPayloadKind.Unknown,
                Region: string.Empty,
                LogicalPathPrefix: string.Empty,
                SuggestedExtension: ".ipk",
                Message: "IPK file is empty.",
                Payload: null);
        }

        var fileNameUpper = Path.GetFileName(fullPath).ToUpperInvariant();
        var logicalPathCandidates = BuildLogicalPathCandidates(fullPath, fileNameUpper);
        foreach (var logicalPath in logicalPathCandidates)
        {
            var md5 = MD5.HashData(Encoding.UTF8.GetBytes(logicalPath + fileNameUpper));
            foreach (var region in RegionKeys)
            {
                var header = DecryptPrefix(encryptedData, md5, region.Key, maxLength: 256);
                var payloadKind = DetectPayloadKind(header);
                if (payloadKind == IpkPayloadKind.Unknown)
                {
                    continue;
                }

                var payload = includePayload ? XorDecrypt(encryptedData, md5, region.Key) : null;
                return new IpkDecryptionResult(
                    Success: true,
                    PayloadKind: payloadKind,
                    Region: region.Name,
                    LogicalPathPrefix: logicalPath,
                    SuggestedExtension: GetExtension(payloadKind),
                    Message: $"Detected {payloadKind} payload using {region.Name} region key.",
                    Payload: payload);
            }
        }

        return new IpkDecryptionResult(
            Success: false,
            PayloadKind: IpkPayloadKind.Unknown,
            Region: string.Empty,
            LogicalPathPrefix: string.Empty,
            SuggestedExtension: ".ipk",
            Message: "No valid PNG/JPG/BK2/TEXT signature matched with known region keys and logical path guesses.",
            Payload: null);
    }

    private static IReadOnlyList<string> BuildLogicalPathCandidates(string fullPath, string fileNameUpper)
    {
        var candidates = new List<string>();
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

        static string BuildBasePrefix(bool extRes)
        {
            return extRes ? @"EXT://EXTRES\" : @"EXT://MOVIES\";
        }

        void AddCandidate(string candidate)
        {
            if (seen.Add(candidate))
            {
                candidates.Add(candidate);
            }
        }

        var directory = Path.GetDirectoryName(fullPath) ?? string.Empty;
        var normalized = directory.Replace(Path.AltDirectorySeparatorChar, Path.DirectorySeparatorChar);
        var segments = normalized.Split(Path.DirectorySeparatorChar, StringSplitOptions.RemoveEmptyEntries);
        for (var i = 0; i < segments.Length; i++)
        {
            var segment = segments[i];
            var isExtRes = string.Equals(segment, "ExtRes", StringComparison.OrdinalIgnoreCase);
            var isMovies = string.Equals(segment, "Movies", StringComparison.OrdinalIgnoreCase);
            if (!isExtRes && !isMovies)
            {
                continue;
            }

            var prefix = new StringBuilder(BuildBasePrefix(isExtRes));
            for (var j = i + 1; j < segments.Length; j++)
            {
                prefix.Append(segments[j].ToUpperInvariant()).Append('\\');
            }

            AddCandidate(prefix.ToString());
        }

        AddCandidate(BuildBasePrefix(extRes: true));
        AddCandidate(BuildBasePrefix(extRes: false));

        foreach (var resolved in IpkInstallPathResolver.ResolveLogicalPrefixes(fileNameUpper))
        {
            AddCandidate(resolved);
        }

        return candidates;
    }

    private static byte[] DecryptPrefix(byte[] source, byte[] md5, byte[] regionKey, int maxLength)
    {
        var length = Math.Min(maxLength, source.Length);
        var output = new byte[length];
        for (var i = 0; i < length; i++)
        {
            output[i] = (byte)(source[i] ^ md5[i % md5.Length] ^ regionKey[i % regionKey.Length]);
        }

        return output;
    }

    private static byte[] XorDecrypt(byte[] source, byte[] md5, byte[] regionKey)
    {
        var output = new byte[source.Length];
        for (var i = 0; i < source.Length; i++)
        {
            output[i] = (byte)(source[i] ^ md5[i % md5.Length] ^ regionKey[i % regionKey.Length]);
        }

        return output;
    }

    private static IpkPayloadKind DetectPayloadKind(ReadOnlySpan<byte> header)
    {
        if (header.Length >= PngSignature.Length && header[..PngSignature.Length].SequenceEqual(PngSignature))
        {
            return IpkPayloadKind.Png;
        }

        if (header.Length >= JpegSignature.Length && header[..JpegSignature.Length].SequenceEqual(JpegSignature))
        {
            return IpkPayloadKind.Jpeg;
        }

        if (header.Length >= 3)
        {
            if (header[0] == (byte)'K' && header[1] == (byte)'B' && header[2] == (byte)'2')
            {
                return IpkPayloadKind.Bk2;
            }

            if (header[0] == (byte)'B' && header[1] == (byte)'I' && header[2] == (byte)'K')
            {
                return IpkPayloadKind.Bk2;
            }
        }

        if (LooksLikeUtf8Text(header))
        {
            return IpkPayloadKind.Text;
        }

        return IpkPayloadKind.Unknown;
    }

    private static string GetExtension(IpkPayloadKind payloadKind)
    {
        return payloadKind switch
        {
            IpkPayloadKind.Png => ".png",
            IpkPayloadKind.Jpeg => ".jpg",
            IpkPayloadKind.Bk2 => ".bk2",
            IpkPayloadKind.Text => ".txt",
            _ => ".ipk"
        };
    }

    private static bool LooksLikeUtf8Text(ReadOnlySpan<byte> data)
    {
        if (data.Length < 8)
        {
            return false;
        }

        var probeLength = Math.Min(data.Length, 256);
        var probe = data[..probeLength];
        if (probe.IndexOf((byte)0) >= 0)
        {
            return false;
        }

        string text;
        try
        {
            text = StrictUtf8.GetString(probe.ToArray());
        }
        catch
        {
            return false;
        }

        if (string.IsNullOrWhiteSpace(text))
        {
            return false;
        }

        var usefulCount = 0;
        foreach (var ch in text)
        {
            if (ch is '\r' or '\n' or '\t')
            {
                usefulCount++;
                continue;
            }

            if (char.IsControl(ch))
            {
                return false;
            }

            if (char.IsLetterOrDigit(ch) || char.IsWhiteSpace(ch) || char.IsPunctuation(ch))
            {
                usefulCount++;
                continue;
            }

            if (char.GetUnicodeCategory(ch) == UnicodeCategory.OtherLetter)
            {
                usefulCount++;
            }
        }

        return usefulCount >= Math.Max(4, (text.Length * 6) / 10);
    }

    private readonly record struct RegionKey(string Name, byte[] Key);
}
