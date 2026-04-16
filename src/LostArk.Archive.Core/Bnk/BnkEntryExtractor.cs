using LostArk.Archive.Core.Archives;

namespace LostArk.Archive.Core.Bnk;

public static class BnkEntryExtractor
{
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

        BnkArchiveDocument document;
        try
        {
            document = BnkArchiveReader.Read(archivePath);
        }
        catch (Exception ex)
        {
            error = $"BNK parse failed: {ex.Message}";
            return false;
        }

        BnkEmbeddedWem? match = null;
        foreach (var candidate in document.Entries)
        {
            if (candidate.Index != entry.Index)
            {
                continue;
            }

            match = candidate;
            break;
        }

        if (match is null)
        {
            error = $"Unable to locate BNK entry {entry.Index} ({entry.FullPath}).";
            return false;
        }

        data = document.DecryptedBytes.AsSpan(match.AbsoluteOffset, match.Size).ToArray();
        note = document.WasEncrypted
            ? $"Decrypted with Lost Ark Wwise {document.DecryptProfile} profile and extracted embedded WEM 0x{match.WemId:x8}."
            : $"Extracted embedded WEM 0x{match.WemId:x8} from plain BNK.";
        return true;
    }
}
