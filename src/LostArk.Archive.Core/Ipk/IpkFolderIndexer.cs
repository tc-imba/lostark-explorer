using LostArk.Archive.Core.NameObfuscation;

namespace LostArk.Archive.Core.Ipk;

public static class IpkFolderIndexer
{
    public static IReadOnlyList<IpkFolderIndexEntry> Index(string rootPath)
    {
        if (string.IsNullOrWhiteSpace(rootPath))
        {
            throw new ArgumentException("Folder path is required.", nameof(rootPath));
        }

        var fullRoot = Path.GetFullPath(rootPath);
        if (!Directory.Exists(fullRoot))
        {
            throw new DirectoryNotFoundException($"Folder not found: {fullRoot}");
        }

        var scanRoots = ResolveScanRoots(fullRoot);
        var candidates = new List<IpkCandidate>();
        foreach (var scanRoot in scanRoots)
        {
            foreach (var sourcePath in EnumerateArchiveFiles(scanRoot.RootPath))
            {
                var fullPath = Path.GetFullPath(sourcePath);
                var inputFileName = Path.GetFileName(fullPath);
                var stem = Path.GetFileNameWithoutExtension(inputFileName);
                var extension = Path.GetExtension(inputFileName).ToLowerInvariant();
                if (extension is not ".ipk" and not ".upk")
                {
                    continue;
                }

                var nameWasObfuscated = LostArkNameDeobfuscator.TryDeobfuscateWithAffix(stem, out var decodedStem);
                var deobfuscatedFileName = EnsureExtension(decodedStem, extension);

                var relativePath = NormalizeRelativePath(Path.GetRelativePath(scanRoot.RootPath, fullPath));
                var relativeDir = NormalizeRelativePath(Path.GetDirectoryName(relativePath) ?? string.Empty);
                var displayPath = string.IsNullOrWhiteSpace(relativeDir)
                    ? deobfuscatedFileName
                    : $"{relativeDir}/{deobfuscatedFileName}";
                if (!string.IsNullOrWhiteSpace(scanRoot.DisplayPrefix))
                {
                    displayPath = $"{scanRoot.DisplayPrefix}/{displayPath}";
                }

                var size = new FileInfo(fullPath).Length;
                candidates.Add(new IpkCandidate(
                    SourcePath: fullPath,
                    DisplayPath: displayPath,
                    RelativePath: relativePath,
                    InputFileName: inputFileName,
                    DeobfuscatedFileName: deobfuscatedFileName,
                    NameWasObfuscated: nameWasObfuscated,
                    Size: size,
                    ScanRootLabel: scanRoot.DisplayPrefix));
            }
        }

        var ordered = candidates
            .OrderBy(x => x.DisplayPath, StringComparer.OrdinalIgnoreCase)
            .ThenBy(x => x.SourcePath, StringComparer.OrdinalIgnoreCase)
            .ToList();

        var indexed = new List<IpkFolderIndexEntry>(ordered.Count);
        for (var i = 0; i < ordered.Count; i++)
        {
            var item = ordered[i];
            indexed.Add(new IpkFolderIndexEntry(
                Index: i,
                SourcePath: item.SourcePath,
                DisplayPath: item.DisplayPath,
                RelativePath: item.RelativePath,
                InputFileName: item.InputFileName,
                DeobfuscatedFileName: item.DeobfuscatedFileName,
                NameWasObfuscated: item.NameWasObfuscated,
                Size: item.Size,
                ScanRootLabel: item.ScanRootLabel));
        }

        return indexed;
    }

    private static IEnumerable<string> EnumerateArchiveFiles(string rootPath)
    {
        foreach (var sourcePath in Directory.EnumerateFiles(rootPath, "*.ipk", SearchOption.AllDirectories))
        {
            yield return sourcePath;
        }

        foreach (var sourcePath in Directory.EnumerateFiles(rootPath, "*.upk", SearchOption.AllDirectories))
        {
            yield return sourcePath;
        }
    }

    private static IReadOnlyList<ScanRoot> ResolveScanRoots(string selectedRoot)
    {
        var roots = new Dictionary<string, ScanRoot>(StringComparer.OrdinalIgnoreCase);

        void AddIfExists(string path, string displayPrefix)
        {
            if (!Directory.Exists(path))
            {
                return;
            }

            var full = Path.GetFullPath(path);
            roots[full] = new ScanRoot(full, displayPrefix);
        }

        var efGameFromGameRoot = Path.Combine(selectedRoot, "EFGame");
        if (Directory.Exists(efGameFromGameRoot))
        {
            AddIfExists(Path.Combine(efGameFromGameRoot, "Movies"), "Movies");
            AddIfExists(Path.Combine(efGameFromGameRoot, "ReleasePC", "Packages", "Movies"), "Movies");
            AddIfExists(Path.Combine(efGameFromGameRoot, "ExtRes"), "ExtRes");
            AddIfExists(Path.Combine(efGameFromGameRoot, "ReleasePC", "Packages", "ExtRes"), "ExtRes");
        }

        if (string.Equals(Path.GetFileName(selectedRoot), "EFGame", StringComparison.OrdinalIgnoreCase))
        {
            AddIfExists(Path.Combine(selectedRoot, "Movies"), "Movies");
            AddIfExists(Path.Combine(selectedRoot, "ReleasePC", "Packages", "Movies"), "Movies");
            AddIfExists(Path.Combine(selectedRoot, "ExtRes"), "ExtRes");
            AddIfExists(Path.Combine(selectedRoot, "ReleasePC", "Packages", "ExtRes"), "ExtRes");
        }

        if (roots.Count == 0)
        {
            var fallbackPrefix = Path.GetFileName(selectedRoot);
            if (string.IsNullOrWhiteSpace(fallbackPrefix))
            {
                fallbackPrefix = "Root";
            }

            roots[selectedRoot] = new ScanRoot(selectedRoot, fallbackPrefix);
        }

        return roots.Values
            .OrderBy(x => x.DisplayPrefix, StringComparer.OrdinalIgnoreCase)
            .ThenBy(x => x.RootPath, StringComparer.OrdinalIgnoreCase)
            .ToList();
    }

    private static string NormalizeRelativePath(string value)
    {
        if (string.IsNullOrWhiteSpace(value) || value == ".")
        {
            return string.Empty;
        }

        return value.Replace('\\', '/').Trim('/');
    }

    private static string EnsureExtension(string fileName, string extension)
    {
        if (string.IsNullOrWhiteSpace(extension))
        {
            return fileName;
        }

        return fileName.EndsWith(extension, StringComparison.OrdinalIgnoreCase)
            ? fileName
            : fileName + extension;
    }

    private sealed record ScanRoot(string RootPath, string DisplayPrefix);

    private sealed record IpkCandidate(
        string SourcePath,
        string DisplayPath,
        string RelativePath,
        string InputFileName,
        string DeobfuscatedFileName,
        bool NameWasObfuscated,
        long Size,
        string ScanRootLabel);
}
