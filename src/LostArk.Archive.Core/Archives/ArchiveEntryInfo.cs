namespace LostArk.Archive.Core.Archives;

public sealed record ArchiveEntryInfo(
    int Index,
    string FullPath,
    long Offset,
    uint StoredSize,
    uint PackedSize,
    uint UnpackedSize,
    uint Unknown0,
    string Kind
);
