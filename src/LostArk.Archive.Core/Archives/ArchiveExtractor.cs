using LostArk.Archive.Core.Bnk;
using LostArk.Archive.Core.Ipk;
using LostArk.Archive.Core.Lpk;
using LostArk.Archive.Core.Upk;

namespace LostArk.Archive.Core.Archives;

public static class ArchiveExtractor
{
    public static bool TryExtractEntry(
        string archivePath,
        ArchiveFormat format,
        ArchiveEntryInfo entry,
        out byte[] data,
        out string suggestedRelativePath,
        out string note,
        out string error)
    {
        data = [];
        suggestedRelativePath = entry.FullPath;
        note = string.Empty;
        error = string.Empty;

        switch (format)
        {
            case ArchiveFormat.Ipk:
                return TryExtractIpk(archivePath, entry, out data, out suggestedRelativePath, out note, out error);
            case ArchiveFormat.Lpk:
                return LpkEntryExtractor.TryExtractEntry(
                    archivePath,
                    entry,
                    out data,
                    out note,
                    out error);
            case ArchiveFormat.Upk:
                return TryExtractUpk(archivePath, entry, out data, out suggestedRelativePath, out note, out error);
            case ArchiveFormat.Bnk:
                return TryExtractBnk(archivePath, entry, out data, out suggestedRelativePath, out note, out error);
            default:
                error = $"Extraction is not implemented for archive format {format}.";
                return false;
        }
    }

    private static bool TryExtractIpk(
        string archivePath,
        ArchiveEntryInfo entry,
        out byte[] data,
        out string suggestedRelativePath,
        out string note,
        out string error)
    {
        data = [];
        suggestedRelativePath = entry.FullPath;
        note = string.Empty;
        error = string.Empty;

        IpkDecryptionResult decrypted;
        try
        {
            decrypted = IpkPayloadDecoder.Decrypt(archivePath);
        }
        catch (Exception ex)
        {
            error = $"IPK decrypt failed: {ex.Message}";
            return false;
        }

        if (!decrypted.Success || decrypted.Payload is null)
        {
            error = decrypted.Message;
            return false;
        }

        data = decrypted.Payload;
        suggestedRelativePath = EnsureExtension(entry.FullPath, decrypted.SuggestedExtension);
        note = $"Decrypted using {decrypted.Region} key with logical path {decrypted.LogicalPathPrefix}";
        return true;
    }

    private static string EnsureExtension(string value, string extension)
    {
        if (string.IsNullOrWhiteSpace(extension))
        {
            return value;
        }

        return value.EndsWith(extension, StringComparison.OrdinalIgnoreCase)
            ? value
            : value + extension;
    }

    private static bool TryExtractBnk(
        string archivePath,
        ArchiveEntryInfo entry,
        out byte[] data,
        out string suggestedRelativePath,
        out string note,
        out string error)
    {
        if (!BnkEntryExtractor.TryExtractEntry(archivePath, entry, out var extracted, out var extractNote, out error))
        {
            data = [];
            suggestedRelativePath = entry.FullPath;
            note = string.Empty;
            return false;
        }

        data = extracted;
        suggestedRelativePath = EnsureExtension(entry.FullPath, ".wem");
        note = extractNote;
        return true;
    }

    private static bool TryExtractUpk(
        string archivePath,
        ArchiveEntryInfo entry,
        out byte[] data,
        out string suggestedRelativePath,
        out string note,
        out string error)
    {
        if (!UpkPngCatalog.TryExtractEntry(archivePath, entry, out var extracted, out var catalogNote, out error))
        {
            data = [];
            suggestedRelativePath = entry.FullPath;
            note = string.Empty;
            return false;
        }

        data = extracted;
        suggestedRelativePath = EnsureExtension(entry.FullPath, ".png");
        note = catalogNote;
        return true;
    }
}
