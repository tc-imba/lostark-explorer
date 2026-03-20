using LostArk.Archive.Core.Archives;
using LostArk.Archive.Core.NameObfuscation;

namespace LostArk.Archive.Core.Ipk;

public static class IpkArchiveInspector
{
    public static ArchiveInspectionResult Inspect(string archivePath)
    {
        if (string.IsNullOrWhiteSpace(archivePath))
        {
            throw new ArgumentException("Archive path is required.", nameof(archivePath));
        }

        var fullPath = Path.GetFullPath(archivePath);
        var stem = Path.GetFileNameWithoutExtension(fullPath);
        var isObfuscated = LostArkNameDeobfuscator.TryDeobfuscateWithAffix(stem, out var decoded);
        var probe = IpkPayloadDecoder.Probe(fullPath);
        var size = new FileInfo(fullPath).Length;
        var kind = probe.PayloadKind switch
        {
            IpkPayloadKind.Png => "PNG",
            IpkPayloadKind.Jpeg => "JPG",
            IpkPayloadKind.Bk2 => "BK2",
            IpkPayloadKind.Text => "TXT",
            _ => "IPK"
        };
        var displayPath = EnsureExtension(decoded, probe.SuggestedExtension);

        var summary = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
        {
            ["InputFileName"] = Path.GetFileName(fullPath),
            ["DeobfuscatedName"] = decoded,
            ["NameWasObfuscated"] = isObfuscated.ToString(),
            ["ParseMode"] = "EncryptedSingleFile",
            ["DetectedPayload"] = probe.PayloadKind.ToString()
        };
        if (probe.Success)
        {
            summary["DecryptRegion"] = probe.Region;
            summary["DecryptLogicalPath"] = probe.LogicalPathPrefix;
            summary["DecryptStatus"] = "Signature match found";
        }
        else
        {
            summary["DecryptStatus"] = probe.Message;
        }

        var entry = new ArchiveEntryInfo(
            Index: 0,
            FullPath: displayPath,
            Offset: 0,
            StoredSize: checked((uint)Math.Min(size, uint.MaxValue)),
            PackedSize: 0,
            UnpackedSize: checked((uint)Math.Min(size, uint.MaxValue)),
            Unknown0: 0,
            Kind: kind);

        return new ArchiveInspectionResult(
            Format: ArchiveFormat.Ipk,
            ArchivePath: fullPath,
            ArchiveSize: size,
            Entries: [entry],
            Summary: summary);
    }

    private static string EnsureExtension(string fileName, string extension)
    {
        if (string.IsNullOrWhiteSpace(extension))
        {
            return fileName;
        }

        return fileName.EndsWith(extension, StringComparison.OrdinalIgnoreCase)
            ? fileName
            : $"{fileName}{extension}";
    }
}
