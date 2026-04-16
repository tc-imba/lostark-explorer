using LostArk.Archive.Core.Archives;

namespace LostArk.Archive.Core.Bnk;

public static class BnkArchiveInspector
{
    public static ArchiveInspectionResult Inspect(string archivePath)
    {
        var document = BnkArchiveReader.Read(archivePath);
        var summary = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
        {
            ["InputFileName"] = Path.GetFileName(document.ArchivePath),
            ["ParseMode"] = document.WasEncrypted ? "LostArkWwiseDecrypt+DIDX" : "PlainBnk+DIDX",
            ["Encrypted"] = document.WasEncrypted.ToString(),
            ["DecryptProfile"] = document.DecryptProfile,
            ["Sections"] = document.Sections.Count.ToString(),
            ["EmbeddedWems"] = document.Entries.Count.ToString(),
            ["SoundBankVersion"] = document.Version.ToString(),
            ["SoundBankId"] = $"0x{document.SoundBankId:x8}"
        };

        if (!document.WasEncrypted)
        {
            summary["DecryptProfile"] = "Plain";
        }

        return new ArchiveInspectionResult(
            Format: ArchiveFormat.Bnk,
            ArchivePath: document.ArchivePath,
            ArchiveSize: document.ArchiveSize,
            Entries: document.Entries.Select(x => x.ArchiveEntry).ToList(),
            Summary: summary);
    }
}
