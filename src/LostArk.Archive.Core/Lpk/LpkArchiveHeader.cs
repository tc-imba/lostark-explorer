namespace LostArk.Archive.Core.Lpk;

public readonly record struct LpkArchiveHeader(
    uint FileCount,
    long IndexSize,
    long PayloadOffset,
    long ArchiveSize
);
