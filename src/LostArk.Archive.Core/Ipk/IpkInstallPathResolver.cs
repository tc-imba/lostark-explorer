using System.Collections.Concurrent;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;

namespace LostArk.Archive.Core.Ipk;

internal static class IpkInstallPathResolver
{
    private static readonly object BuildGate = new();
    private static Dictionary<string, string[]>? _fileNameToLogicalPrefixes;

    public static IReadOnlyList<string> ResolveLogicalPrefixes(string fileNameUpper)
    {
        if (string.IsNullOrWhiteSpace(fileNameUpper))
        {
            return [];
        }

        EnsureIndex();
        if (_fileNameToLogicalPrefixes is null)
        {
            return [];
        }

        return _fileNameToLogicalPrefixes.TryGetValue(fileNameUpper, out var prefixes)
            ? prefixes
            : [];
    }

    private static void EnsureIndex()
    {
        if (_fileNameToLogicalPrefixes is not null)
        {
            return;
        }

        lock (BuildGate)
        {
            if (_fileNameToLogicalPrefixes is not null)
            {
                return;
            }

            _fileNameToLogicalPrefixes = BuildIndex();
        }
    }

    private static Dictionary<string, string[]> BuildIndex()
    {
        var map = new ConcurrentDictionary<string, HashSet<string>>(StringComparer.OrdinalIgnoreCase);
        foreach (var gameRoot in EnumerateCandidateGameRoots())
        {
            IndexKnownContainerRoots(map, gameRoot);
        }

        var finalMap = new Dictionary<string, string[]>(StringComparer.OrdinalIgnoreCase);
        foreach (var pair in map)
        {
            finalMap[pair.Key] = pair.Value
                .OrderBy(x => x, StringComparer.OrdinalIgnoreCase)
                .ToArray();
        }

        return finalMap;
    }

    private static void IndexKnownContainerRoots(
        ConcurrentDictionary<string, HashSet<string>> map,
        string rootPath)
    {
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var candidate in EnumerateKnownContainerRoots(rootPath))
        {
            if (!seen.Add(candidate.RootPath))
            {
                continue;
            }

            IndexContainerRoot(map, candidate.RootPath, candidate.LogicalRoot);
        }
    }

    private static IEnumerable<(string RootPath, string LogicalRoot)> EnumerateKnownContainerRoots(string rootPath)
    {
        var fullRoot = SafeGetFullPath(rootPath);
        if (fullRoot is null)
        {
            yield break;
        }

        var efGameRoot = string.Equals(Path.GetFileName(fullRoot), "EFGame", StringComparison.OrdinalIgnoreCase)
            ? fullRoot
            : Path.Combine(fullRoot, "EFGame");

        yield return (Path.Combine(efGameRoot, "ReleasePC", "Packages", "ExtRes"), @"EXT://EXTRES\");
        yield return (Path.Combine(efGameRoot, "ExtRes"), @"EXT://EXTRES\");
        yield return (Path.Combine(efGameRoot, "ReleasePC", "Packages", "Movies"), @"EXT://MOVIES\");
        yield return (Path.Combine(efGameRoot, "Movies"), @"EXT://MOVIES\");
    }

    private static void IndexContainerRoot(
        ConcurrentDictionary<string, HashSet<string>> map,
        string rootPath,
        string logicalRoot)
    {
        if (!Directory.Exists(rootPath))
        {
            return;
        }

        IEnumerable<string> files;
        try
        {
            files = Directory.EnumerateFiles(rootPath, "*.ipk", SearchOption.AllDirectories);
        }
        catch
        {
            return;
        }

        foreach (var file in files)
        {
            try
            {
                var fileNameUpper = Path.GetFileName(file).ToUpperInvariant();
                var directory = Path.GetDirectoryName(file) ?? string.Empty;
                var relativeDir = Path.GetRelativePath(rootPath, directory);
                var logicalPrefix = BuildLogicalPrefix(logicalRoot, relativeDir);
                map.AddOrUpdate(
                    fileNameUpper,
                    _ => new HashSet<string>(StringComparer.OrdinalIgnoreCase) { logicalPrefix },
                    (_, existing) =>
                    {
                        existing.Add(logicalPrefix);
                        return existing;
                    });
            }
            catch
            {
            }
        }
    }

    private static string BuildLogicalPrefix(string logicalRoot, string relativeDir)
    {
        if (string.IsNullOrWhiteSpace(relativeDir) || relativeDir == ".")
        {
            return logicalRoot;
        }

        var segments = relativeDir
            .Split(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar)
            .Where(x => !string.IsNullOrWhiteSpace(x))
            .Select(x => x.ToUpperInvariant());

        var builder = new StringBuilder(logicalRoot);
        foreach (var segment in segments)
        {
            builder.Append(segment).Append('\\');
        }

        return builder.ToString();
    }

    private static IEnumerable<string> EnumerateCandidateGameRoots()
    {
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var configured in ReadConfiguredRoots())
        {
            var full = SafeGetFullPath(configured);
            if (full is not null && seen.Add(full))
            {
                yield return full;
            }
        }

        var home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        if (!string.IsNullOrWhiteSpace(home))
        {
            var linuxSteamPaths = new[]
            {
                Path.Combine(home, ".steam", "steam", "steamapps", "common", "Lost Ark"),
                Path.Combine(home, ".local", "share", "Steam", "steamapps", "common", "Lost Ark")
            };

            foreach (var path in linuxSteamPaths)
            {
                var full = SafeGetFullPath(path);
                if (full is not null && seen.Add(full))
                {
                    yield return full;
                }
            }
        }

        if (RuntimeInformation.IsOSPlatform(OSPlatform.Windows))
        {
            var steamInstallPaths = EnumerateWindowsSteamInstallPaths().ToArray();
            foreach (var steamAppsPath in EnumerateWindowsSteamAppsPaths(steamInstallPaths))
            {
                var windowsPath = Path.Combine(steamAppsPath, "common", "Lost Ark");
                var full = SafeGetFullPath(windowsPath);
                if (full is not null && seen.Add(full))
                {
                    yield return full;
                }
            }

            foreach (var directGameRoot in EnumerateWindowsDirectGameRoots())
            {
                var full = SafeGetFullPath(directGameRoot);
                if (full is not null && seen.Add(full))
                {
                    yield return full;
                }
            }
        }
    }

    private static IEnumerable<string> ReadConfiguredRoots()
    {
        var configured = Environment.GetEnvironmentVariable("LOSTARK_GAME_ROOT");
        if (string.IsNullOrWhiteSpace(configured))
        {
            yield break;
        }

        foreach (var part in configured.Split(Path.PathSeparator, StringSplitOptions.RemoveEmptyEntries))
        {
            var trimmed = part.Trim();
            if (!string.IsNullOrEmpty(trimmed))
            {
                yield return trimmed;
            }
        }
    }

    private static string? SafeGetFullPath(string path)
    {
        try
        {
            return Path.GetFullPath(path);
        }
        catch
        {
            return null;
        }
    }

    private static IEnumerable<string> EnumerateWindowsSteamInstallPaths()
    {
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var programFilesX86 = Environment.GetEnvironmentVariable("ProgramFiles(x86)");
        if (!string.IsNullOrWhiteSpace(programFilesX86))
        {
            var path = SafeGetFullPath(Path.Combine(programFilesX86, "Steam"));
            if (path is not null && seen.Add(path))
            {
                yield return path;
            }
        }

        var programFiles = Environment.GetEnvironmentVariable("ProgramFiles");
        if (!string.IsNullOrWhiteSpace(programFiles))
        {
            var path = SafeGetFullPath(Path.Combine(programFiles, "Steam"));
            if (path is not null && seen.Add(path))
            {
                yield return path;
            }
        }
    }

    private static IEnumerable<string> EnumerateWindowsDirectGameRoots()
    {
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

        var programFilesX86 = Environment.GetEnvironmentVariable("ProgramFiles(x86)");
        if (!string.IsNullOrWhiteSpace(programFilesX86))
        {
            var smilegatePath = SafeGetFullPath(Path.Combine(programFilesX86, "Smilegate", "Games", "LOST ARK"));
            if (smilegatePath is not null && seen.Add(smilegatePath))
            {
                yield return smilegatePath;
            }
        }

        var programFiles = Environment.GetEnvironmentVariable("ProgramFiles");
        if (!string.IsNullOrWhiteSpace(programFiles))
        {
            var smilegatePath = SafeGetFullPath(Path.Combine(programFiles, "Smilegate", "Games", "LOST ARK"));
            if (smilegatePath is not null && seen.Add(smilegatePath))
            {
                yield return smilegatePath;
            }
        }

        DriveInfo[] drives;
        try
        {
            drives = DriveInfo.GetDrives();
        }
        catch
        {
            yield break;
        }

        foreach (var drive in drives)
        {
            bool isReady;
            try
            {
                isReady = drive.IsReady && drive.DriveType == DriveType.Fixed;
            }
            catch
            {
                continue;
            }

            if (!isReady)
            {
                continue;
            }

            var weGamePath = SafeGetFullPath(Path.Combine(
                drive.RootDirectory.FullName,
                "WeGameApps",
                "rail_apps",
                "lostark(2000811)"));

            if (weGamePath is not null && seen.Add(weGamePath))
            {
                yield return weGamePath;
            }
        }
    }

    private static IEnumerable<string> EnumerateWindowsSteamAppsPaths(IEnumerable<string> steamInstallPaths)
    {
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var steamInstallPath in steamInstallPaths)
        {
            var defaultSteamApps = SafeGetFullPath(Path.Combine(steamInstallPath, "steamapps"));
            if (defaultSteamApps is not null && seen.Add(defaultSteamApps))
            {
                yield return defaultSteamApps;
            }

            var libraryFoldersVdf = Path.Combine(steamInstallPath, "steamapps", "libraryfolders.vdf");
            foreach (var libraryPath in ReadSteamLibraryPaths(libraryFoldersVdf))
            {
                var steamApps = SafeGetFullPath(Path.Combine(libraryPath, "steamapps"));
                if (steamApps is not null && seen.Add(steamApps))
                {
                    yield return steamApps;
                }
            }
        }
    }

    private static IEnumerable<string> ReadSteamLibraryPaths(string libraryFoldersVdfPath)
    {
        if (!File.Exists(libraryFoldersVdfPath))
        {
            yield break;
        }

        string text;
        try
        {
            text = File.ReadAllText(libraryFoldersVdfPath);
        }
        catch
        {
            yield break;
        }

        var matches = Regex.Matches(
            text,
            "\"path\"\\s*\"([^\"]+)\"",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);

        foreach (Match match in matches)
        {
            if (!match.Success || match.Groups.Count < 2)
            {
                continue;
            }

            var value = match.Groups[1].Value;
            if (string.IsNullOrWhiteSpace(value))
            {
                continue;
            }

            yield return value.Replace(@"\\", @"\");
        }
    }
}
