using System.Security.Cryptography;
using System.Text;
using LostArk.Archive.Core.Archives;

namespace LostArk.Archive.Core.Ipk;

public static class IpkArchivePatcher
{
    private static readonly RegionKey[] RegionKeys =
    [
        new("NAEU", [0xE2, 0xC8, 0x4E, 0x1B, 0x78, 0xC7]),
        new("CN", [0xD7, 0x48, 0xB1, 0x22, 0x11, 0x44])
    ];

    public static IpkPatchResult Patch(
        string archivePath,
        string replacementPath,
        string outputPath)
    {
        if (string.IsNullOrWhiteSpace(archivePath))
        {
            throw new ArgumentException("Archive path is required.", nameof(archivePath));
        }

        if (string.IsNullOrWhiteSpace(replacementPath))
        {
            throw new ArgumentException("Replacement path is required.", nameof(replacementPath));
        }

        if (string.IsNullOrWhiteSpace(outputPath))
        {
            throw new ArgumentException("Output path is required.", nameof(outputPath));
        }

        var fullArchivePath = Path.GetFullPath(archivePath);
        var fullReplacementPath = Path.GetFullPath(replacementPath);
        var fullOutputPath = Path.GetFullPath(outputPath);
        if (!File.Exists(fullArchivePath))
        {
            throw new FileNotFoundException("IPK file not found.", fullArchivePath);
        }

        if (!File.Exists(fullReplacementPath))
        {
            throw new FileNotFoundException("Replacement file not found.", fullReplacementPath);
        }

        if (string.Equals(fullArchivePath, fullOutputPath, StringComparison.OrdinalIgnoreCase))
        {
            throw new InvalidOperationException(
                "Input and output paths must differ. Use a temp output path for in-place replacement.");
        }

        var inputFileName = Path.GetFileName(fullArchivePath);
        var outputFileName = Path.GetFileName(fullOutputPath);
        if (!string.Equals(inputFileName, outputFileName, StringComparison.OrdinalIgnoreCase))
        {
            throw new InvalidOperationException(
                $"Output file name must match input file name for IPK patching. " +
                $"Expected '{inputFileName}', got '{outputFileName}'.");
        }

        var probe = IpkPayloadDecoder.Probe(fullArchivePath);
        if (!probe.Success)
        {
            throw new InvalidOperationException(
                $"Unable to resolve IPK decrypt context from existing file: {probe.Message} " +
                "The archive file name must match the original game file name.");
        }

        if (string.IsNullOrWhiteSpace(probe.Region) || string.IsNullOrWhiteSpace(probe.LogicalPathPrefix))
        {
            throw new InvalidOperationException("Resolved IPK decrypt context is incomplete.");
        }

        var regionKey = ResolveRegionKey(probe.Region);
        var fileNameUpper = Path.GetFileName(fullArchivePath).ToUpperInvariant();
        var md5 = MD5.HashData(Encoding.UTF8.GetBytes(probe.LogicalPathPrefix + fileNameUpper));

        var replacementPayload = File.ReadAllBytes(fullReplacementPath);
        if (replacementPayload.Length == 0)
        {
            throw new InvalidDataException("Replacement payload is empty.");
        }

        var originalKind = ToPatchContentKind(probe.PayloadKind);
        var replacementKind = PatchContentGuard.Detect(replacementPayload, fullReplacementPath);
        PatchContentGuard.EnsureCompatibleKinds(
            targetPathHint: fullArchivePath,
            targetKind: originalKind,
            replacementPathHint: fullReplacementPath,
            replacementKind: replacementKind);

        var encryptedPayload = XorTransform(replacementPayload, md5, regionKey);
        ValidateRoundTrip(replacementPayload, encryptedPayload, md5, regionKey);
        EnsureOutputDirectory(fullOutputPath);
        File.WriteAllBytes(fullOutputPath, encryptedPayload);

        return new IpkPatchResult(
            ArchivePath: fullArchivePath,
            ReplacementPath: fullReplacementPath,
            OutputPath: fullOutputPath,
            OriginalSize: new FileInfo(fullArchivePath).Length,
            NewSize: encryptedPayload.LongLength,
            Region: probe.Region,
            LogicalPathPrefix: probe.LogicalPathPrefix,
            OriginalPayloadKind: probe.PayloadKind,
            ReplacementPayloadKind: replacementKind);
    }

    private static PatchContentKind ToPatchContentKind(IpkPayloadKind payloadKind)
    {
        return payloadKind switch
        {
            IpkPayloadKind.Png => PatchContentKind.Png,
            IpkPayloadKind.Jpeg => PatchContentKind.Jpeg,
            IpkPayloadKind.Bk2 => PatchContentKind.Bk2,
            IpkPayloadKind.Text => PatchContentKind.Text,
            _ => PatchContentKind.Unknown
        };
    }

    private static byte[] ResolveRegionKey(string region)
    {
        foreach (var candidate in RegionKeys)
        {
            if (string.Equals(candidate.Name, region, StringComparison.OrdinalIgnoreCase))
            {
                return candidate.Key;
            }
        }

        throw new InvalidOperationException($"Unknown IPK region key '{region}'.");
    }

    private static byte[] XorTransform(byte[] source, byte[] md5, byte[] regionKey)
    {
        var output = new byte[source.Length];
        for (var i = 0; i < source.Length; i++)
        {
            output[i] = (byte)(source[i] ^ md5[i % md5.Length] ^ regionKey[i % regionKey.Length]);
        }

        return output;
    }

    private static void ValidateRoundTrip(byte[] expected, byte[] encrypted, byte[] md5, byte[] regionKey)
    {
        var roundTrip = XorTransform(encrypted, md5, regionKey);
        if (!roundTrip.AsSpan().SequenceEqual(expected))
        {
            throw new InvalidDataException("Internal validation failed for IPK replacement roundtrip.");
        }
    }

    private static void EnsureOutputDirectory(string outputPath)
    {
        var directory = Path.GetDirectoryName(outputPath);
        if (!string.IsNullOrWhiteSpace(directory))
        {
            Directory.CreateDirectory(directory);
        }
    }

    private readonly record struct RegionKey(string Name, byte[] Key);
}

public sealed record IpkPatchResult(
    string ArchivePath,
    string ReplacementPath,
    string OutputPath,
    long OriginalSize,
    long NewSize,
    string Region,
    string LogicalPathPrefix,
    IpkPayloadKind OriginalPayloadKind,
    PatchContentKind ReplacementPayloadKind);
