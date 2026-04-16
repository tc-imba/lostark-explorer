using LostArk.Archive.Core.Bnk;
using LostArk.Archive.Core.Ipk;
using LostArk.Archive.Core.Lpk;
using LostArk.Archive.Core.Upk;

namespace LostArk.Archive.Core.Archives;

public static class ArchiveInspector
{
    public static ArchiveInspectionResult Inspect(string archivePath)
    {
        if (string.IsNullOrWhiteSpace(archivePath))
        {
            throw new ArgumentException("Archive path is required.", nameof(archivePath));
        }

        var extension = Path.GetExtension(archivePath).ToLowerInvariant();
        return extension switch
        {
            ".lpk" => LpkArchiveInspector.Inspect(archivePath),
            ".ipk" => IpkArchiveInspector.Inspect(archivePath),
            ".upk" => UpkArchiveInspector.Inspect(archivePath),
            ".bnk" => BnkArchiveInspector.Inspect(archivePath),
            _ => throw new NotSupportedException(
                $"Unsupported archive type '{extension}'. Expected .lpk, .ipk, .upk, or .bnk.")
        };
    }
}
