namespace LostArk.Archive.Core.Archives;

public sealed record ArchiveInspectionResult(
    ArchiveFormat Format,
    string ArchivePath,
    long ArchiveSize,
    IReadOnlyList<ArchiveEntryInfo> Entries,
    IReadOnlyDictionary<string, string> Summary
);
