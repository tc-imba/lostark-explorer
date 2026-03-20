namespace LostArk.Archive.Core.Ipk;

public sealed record IpkFolderIndexEntry(
    int Index,
    string SourcePath,
    string DisplayPath,
    string RelativePath,
    string InputFileName,
    string DeobfuscatedFileName,
    bool NameWasObfuscated,
    long Size,
    string ScanRootLabel
);
