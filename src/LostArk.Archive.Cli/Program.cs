using LostArk.Archive.Core.Archives;
using LostArk.Archive.Core.Ipk;
using LostArk.Archive.Core.Lpk;
using LostArk.Archive.Core.Quests;

namespace LostArk.Archive.Cli;

internal static class Program
{
    internal static int Main(string[] args)
    {
        if (args.Length == 0 || HasHelpFlag(args))
        {
            PrintUsage();
            return 0;
        }

        var command = args[0];
        return command.ToLowerInvariant() switch
        {
            "inspect" => HandleInspect(args),
            "patch" => HandlePatch(args),
            "quest-export" => HandleQuestExport(args),
            _ => HandleUnknownCommand(command)
        };
    }

    private static int HandleQuestExport(string[] args)
    {
        if (!QuestExportCommandParser.TryParse(args, out var options, out var parseError))
        {
            Console.Error.WriteLine(parseError);
            PrintQuestExportUsage();
            return 2;
        }

        try
        {
            var result = QuestExporter.Export(options);
            Console.WriteLine("Quest export completed.");
            Console.WriteLine($"Output: {result.OutputPath}");
            Console.WriteLine($"Source quests: {result.Document.SourceQuestCount}");
            Console.WriteLine($"Exported quests: {result.Document.ExportedQuestCount}");
            Console.WriteLine($"Localization rows: {result.Document.LocalizationRowCount}");
            Console.WriteLine($"Main-story warnings: {result.Document.Warnings.Count}");
            return 0;
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine($"Quest export failed: {ex.Message}");
            return 1;
        }
    }

    private static int HandleInspect(string[] args)
    {
        if (args.Length < 2)
        {
            Console.Error.WriteLine("Missing archive path.");
            PrintUsage();
            return 2;
        }

        var archivePath = args[1];
        try
        {
            var result = ArchiveInspector.Inspect(archivePath);
            Console.WriteLine($"Archive: {Path.GetFullPath(archivePath)}");
            Console.WriteLine($"Format: {result.Format}");
            Console.WriteLine($"Entries: {result.Entries.Count}");
            foreach (var pair in result.Summary)
            {
                Console.WriteLine($"{pair.Key}: {pair.Value}");
            }

            if (result.Entries.Count > 0)
            {
                Console.WriteLine();
                Console.WriteLine("First 10 entries:");
                foreach (var entry in result.Entries.Take(10))
                {
                    Console.WriteLine(
                        $"{entry.Index:D5} {entry.Kind,-4} off=0x{entry.Offset:x} " +
                        $"stored={entry.StoredSize} packed={entry.PackedSize} out={entry.UnpackedSize} " +
                        $"{entry.FullPath}");
                }
            }

            return 0;
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine($"Failed to inspect archive: {ex.Message}");
            return 1;
        }
    }

    private static int HandlePatch(string[] args)
    {
        if (args.Length < 2)
        {
            Console.Error.WriteLine("Missing archive path.");
            PrintPatchUsage();
            return 2;
        }

        var archivePath = args[1];
        var extension = Path.GetExtension(archivePath).ToLowerInvariant();
        var parseResult = TryParseOptions(args, startAt: 2, out var options, out var parseError);
        if (!parseResult)
        {
            Console.Error.WriteLine(parseError);
            PrintPatchUsage();
            return 2;
        }

        return extension switch
        {
            ".lpk" => HandlePatchLpk(archivePath, options),
            ".ipk" => HandlePatchIpk(archivePath, options),
            _ => HandlePatchUnsupported(extension)
        };
    }

    private static int HandlePatchLpk(string archivePath, ParsedOptions options)
    {
        if (!TryValidateAllowedOptions(
                options,
                allowedOptions: ["--replace", "--output", "--blowfish-key"],
                out var optionError))
        {
            Console.Error.WriteLine(optionError);
            return 2;
        }

        if (options.HasMultiple("--output"))
        {
            Console.Error.WriteLine("Option --output can only be provided once.");
            return 2;
        }

        if (options.HasMultiple("--blowfish-key"))
        {
            Console.Error.WriteLine("Option --blowfish-key can only be provided once.");
            return 2;
        }

        if (options.TryGetSingle("--file", out _))
        {
            Console.Error.WriteLine("Option --file is only valid for .ipk patching.");
            return 2;
        }

        var replaceSpecs = options.GetMany("--replace");
        if (replaceSpecs.Count == 0)
        {
            Console.Error.WriteLine("LPK patch requires at least one --replace \"<entry-query>=<source-file>\" option.");
            return 2;
        }

        var replacements = new List<LpkReplacementRequest>(replaceSpecs.Count);
        foreach (var spec in replaceSpecs)
        {
            if (!TryParseReplacementSpec(spec, out var request, out var parseError))
            {
                Console.Error.WriteLine(parseError);
                return 2;
            }

            replacements.Add(request);
        }

        if (!TryResolveLpkOutputPaths(archivePath, options, out var outputPath, out var writePath, out var outputError))
        {
            Console.Error.WriteLine(outputError);
            return 2;
        }

        string? blowfishKey = null;
        if (options.TryGetSingle("--blowfish-key", out var key))
        {
            if (string.IsNullOrWhiteSpace(key))
            {
                Console.Error.WriteLine("Blowfish key cannot be empty.");
                return 2;
            }

            blowfishKey = key;
        }

        try
        {
            var result = LpkArchivePatcher.Patch(
                archivePath: archivePath,
                replacements: replacements,
                outputPath: writePath,
                blowfishKey: blowfishKey);
            FinalizeInPlaceWriteIfNeeded(writePath, outputPath, options.InPlace);
            PrintLpkPatchResult(result with { OutputPath = outputPath });
            return 0;
        }
        catch (Exception ex)
        {
            CleanupTempWritePath(writePath, outputPath, options.InPlace);
            Console.Error.WriteLine($"LPK patch failed: {ex.Message}");
            return 1;
        }
    }

    private static int HandlePatchIpk(string archivePath, ParsedOptions options)
    {
        if (!TryValidateAllowedOptions(
                options,
                allowedOptions: ["--file", "--output"],
                out var optionError))
        {
            Console.Error.WriteLine(optionError);
            return 2;
        }

        if (options.HasMultiple("--output"))
        {
            Console.Error.WriteLine("Option --output can only be provided once.");
            return 2;
        }

        if (options.HasMultiple("--file"))
        {
            Console.Error.WriteLine("Option --file can only be provided once.");
            return 2;
        }

        if (options.GetMany("--replace").Count > 0)
        {
            Console.Error.WriteLine("Option --replace is only valid for .lpk patching.");
            return 2;
        }

        if (!options.TryGetSingle("--file", out var replacementPath))
        {
            Console.Error.WriteLine("IPK patch requires --file <source-file>.");
            return 2;
        }

        if (!TryResolveIpkOutputPaths(archivePath, options, out var outputPath, out var writePath, out var outputError))
        {
            Console.Error.WriteLine(outputError);
            return 2;
        }

        try
        {
            var result = IpkArchivePatcher.Patch(
                archivePath: archivePath,
                replacementPath: replacementPath,
                outputPath: writePath);
            FinalizeInPlaceWriteIfNeeded(writePath, outputPath, options.InPlace);
            PrintIpkPatchResult(result with { OutputPath = outputPath });
            return 0;
        }
        catch (Exception ex)
        {
            CleanupTempWritePath(writePath, outputPath, options.InPlace);
            Console.Error.WriteLine($"IPK patch failed: {ex.Message}");
            return 1;
        }
    }

    private static bool TryResolveLpkOutputPaths(
        string archivePath,
        ParsedOptions options,
        out string outputPath,
        out string writePath,
        out string error)
    {
        outputPath = string.Empty;
        writePath = string.Empty;
        error = string.Empty;

        if (options.InPlace && options.TryGetSingle("--output", out _))
        {
            error = "Options --in-place and --output are mutually exclusive.";
            return false;
        }

        var fullArchivePath = Path.GetFullPath(archivePath);
        if (options.InPlace)
        {
            outputPath = fullArchivePath;
            writePath = BuildTempSiblingPath(fullArchivePath);
            return true;
        }

        if (options.TryGetSingle("--output", out var explicitOutput))
        {
            outputPath = Path.GetFullPath(explicitOutput);
        }
        else
        {
            outputPath = BuildDefaultPatchedPath(fullArchivePath);
        }

        writePath = outputPath;
        if (string.Equals(fullArchivePath, outputPath, StringComparison.OrdinalIgnoreCase))
        {
            error = "Output path resolves to the input path. Use --in-place for in-place patching.";
            return false;
        }

        return true;
    }

    private static bool TryResolveIpkOutputPaths(
        string archivePath,
        ParsedOptions options,
        out string outputPath,
        out string writePath,
        out string error)
    {
        outputPath = string.Empty;
        writePath = string.Empty;
        error = string.Empty;

        if (options.InPlace && options.TryGetSingle("--output", out _))
        {
            error = "Options --in-place and --output are mutually exclusive.";
            return false;
        }

        var fullArchivePath = Path.GetFullPath(archivePath);
        if (options.InPlace)
        {
            outputPath = fullArchivePath;
            writePath = BuildTempSiblingPathWithSameFileName(fullArchivePath);
            return true;
        }

        if (options.TryGetSingle("--output", out var explicitOutput))
        {
            outputPath = Path.GetFullPath(explicitOutput);
        }
        else
        {
            outputPath = BuildDefaultIpkPatchedPath(fullArchivePath);
        }

        var inputFileName = Path.GetFileName(fullArchivePath);
        var outputFileName = Path.GetFileName(outputPath);
        if (!string.Equals(inputFileName, outputFileName, StringComparison.OrdinalIgnoreCase))
        {
            error =
                "IPK output file name must match input file name. " +
                $"Expected '{inputFileName}', got '{outputFileName}'.";
            return false;
        }

        writePath = outputPath;
        if (string.Equals(fullArchivePath, outputPath, StringComparison.OrdinalIgnoreCase))
        {
            error = "Output path resolves to the input path. Use --in-place for in-place patching.";
            return false;
        }

        return true;
    }

    private static bool TryValidateAllowedOptions(
        ParsedOptions options,
        IReadOnlyCollection<string> allowedOptions,
        out string error)
    {
        error = string.Empty;
        var allowed = new HashSet<string>(allowedOptions, StringComparer.OrdinalIgnoreCase);
        foreach (var option in options.OptionNames)
        {
            if (allowed.Contains(option))
            {
                continue;
            }

            error = $"Unknown option for this archive type: {option}";
            return false;
        }

        return true;
    }

    private static void FinalizeInPlaceWriteIfNeeded(string writePath, string outputPath, bool inPlace)
    {
        if (!inPlace)
        {
            return;
        }

        File.Move(writePath, outputPath, overwrite: true);
        TryDeleteEmptyTempParent(writePath, outputPath);
    }

    private static void CleanupTempWritePath(string writePath, string outputPath, bool inPlace)
    {
        if (!inPlace)
        {
            return;
        }

        if (string.Equals(writePath, outputPath, StringComparison.OrdinalIgnoreCase))
        {
            return;
        }

        try
        {
            if (File.Exists(writePath))
            {
                File.Delete(writePath);
            }

            TryDeleteEmptyTempParent(writePath, outputPath);
        }
        catch
        {
        }
    }

    private static string BuildDefaultPatchedPath(string archivePath)
    {
        var directory = Path.GetDirectoryName(archivePath) ?? string.Empty;
        var stem = Path.GetFileNameWithoutExtension(archivePath);
        var extension = Path.GetExtension(archivePath);
        return Path.Combine(directory, $"{stem}_patched{extension}");
    }

    private static string BuildDefaultIpkPatchedPath(string archivePath)
    {
        var directory = Path.GetDirectoryName(archivePath) ?? string.Empty;
        var fileName = Path.GetFileName(archivePath);
        return Path.Combine(directory, "patched", fileName);
    }

    private static string BuildTempSiblingPath(string archivePath)
    {
        var directory = Path.GetDirectoryName(archivePath) ?? string.Empty;
        var fileName = Path.GetFileName(archivePath);
        return Path.Combine(directory, $"{fileName}.tmp.{Guid.NewGuid():N}");
    }

    private static string BuildTempSiblingPathWithSameFileName(string archivePath)
    {
        var directory = Path.GetDirectoryName(archivePath) ?? string.Empty;
        var fileName = Path.GetFileName(archivePath);
        var tempDirectory = Path.Combine(directory, $".tmp_{fileName}_{Guid.NewGuid():N}");
        return Path.Combine(tempDirectory, fileName);
    }

    private static void TryDeleteEmptyTempParent(string writePath, string outputPath)
    {
        if (string.Equals(writePath, outputPath, StringComparison.OrdinalIgnoreCase))
        {
            return;
        }

        try
        {
            var parent = Path.GetDirectoryName(writePath);
            if (string.IsNullOrWhiteSpace(parent))
            {
                return;
            }

            var parentName = Path.GetFileName(parent);
            if (!parentName.StartsWith(".tmp_", StringComparison.Ordinal))
            {
                return;
            }

            if (Directory.Exists(parent) && !Directory.EnumerateFileSystemEntries(parent).Any())
            {
                Directory.Delete(parent);
            }
        }
        catch
        {
        }
    }

    private static void PrintLpkPatchResult(LpkPatchResult result)
    {
        Console.WriteLine("LPK patch completed.");
        Console.WriteLine($"Input: {result.ArchivePath}");
        Console.WriteLine($"Output: {result.OutputPath}");
        Console.WriteLine($"Entries patched: {result.PatchedEntries.Count}/{result.TotalEntries}");
        Console.WriteLine($"Archive size: {result.OriginalArchiveSize} -> {result.NewArchiveSize}");
        Console.WriteLine();
        Console.WriteLine("Patched entries:");
        foreach (var entry in result.PatchedEntries)
        {
            Console.WriteLine(
                $"{entry.Index:D5} {entry.Kind,-4} {entry.EntryPath}\n" +
                $"  source={entry.ReplacementPath}\n" +
                $"  type {entry.OriginalKind} -> {entry.ReplacementKind}\n" +
                $"  unpacked {entry.OldUnpackedSize} -> {entry.NewUnpackedSize}, " +
                $"stored {entry.OldStoredSize} -> {entry.NewStoredSize}, " +
                $"packed {entry.OldPackedSize} -> {entry.NewPackedSize}");
        }
    }

    private static void PrintIpkPatchResult(IpkPatchResult result)
    {
        Console.WriteLine("IPK patch completed.");
        Console.WriteLine($"Input: {result.ArchivePath}");
        Console.WriteLine($"Output: {result.OutputPath}");
        Console.WriteLine($"Source payload: {result.ReplacementPath}");
        Console.WriteLine($"Archive size: {result.OriginalSize} -> {result.NewSize}");
        Console.WriteLine($"Resolved region: {result.Region}");
        Console.WriteLine($"Resolved logical prefix: {result.LogicalPathPrefix}");
        Console.WriteLine($"Original payload kind: {result.OriginalPayloadKind}");
        Console.WriteLine($"Replacement payload kind: {result.ReplacementPayloadKind}");
    }

    private static bool TryParseReplacementSpec(
        string spec,
        out LpkReplacementRequest request,
        out string error)
    {
        request = default!;
        error = string.Empty;
        if (string.IsNullOrWhiteSpace(spec))
        {
            error = "Replacement spec is empty. Use --replace \"<entry-query>=<source-file>\".";
            return false;
        }

        var separator = spec.IndexOf('=');
        if (separator <= 0 || separator >= spec.Length - 1)
        {
            error = $"Invalid --replace value '{spec}'. Expected \"<entry-query>=<source-file>\".";
            return false;
        }

        var entryQuery = spec[..separator].Trim();
        var sourcePath = spec[(separator + 1)..].Trim();
        if (string.IsNullOrWhiteSpace(entryQuery) || string.IsNullOrWhiteSpace(sourcePath))
        {
            error = $"Invalid --replace value '{spec}'. Expected non-empty entry query and source file.";
            return false;
        }

        request = new LpkReplacementRequest(entryQuery, sourcePath);
        return true;
    }

    private static bool TryParseOptions(
        IReadOnlyList<string> args,
        int startAt,
        out ParsedOptions options,
        out string error)
    {
        options = new ParsedOptions();
        error = string.Empty;

        for (var i = startAt; i < args.Count; i++)
        {
            var token = args[i];
            if (string.Equals(token, "--in-place", StringComparison.OrdinalIgnoreCase))
            {
                options.InPlace = true;
                continue;
            }

            if (!token.StartsWith("--", StringComparison.Ordinal))
            {
                error = $"Unexpected positional argument: {token}";
                return false;
            }

            if (i + 1 >= args.Count)
            {
                error = $"Missing value for option {token}.";
                return false;
            }

            var value = args[++i];
            options.Add(token, value);
        }

        return true;
    }

    private static bool HasHelpFlag(string[] args)
    {
        return args.Any(x =>
            string.Equals(x, "-h", StringComparison.OrdinalIgnoreCase) ||
            string.Equals(x, "--help", StringComparison.OrdinalIgnoreCase));
    }

    private static int HandleUnknownCommand(string command)
    {
        Console.Error.WriteLine($"Unknown command: {command}");
        PrintUsage();
        return 2;
    }

    private static int HandlePatchUnsupported(string extension)
    {
        Console.Error.WriteLine(
            $"Unsupported archive type '{extension}' for patching. Expected .lpk or .ipk.");
        return 2;
    }

    private static void PrintUsage()
    {
        Console.WriteLine("Lost Ark Explorer CLI");
        Console.WriteLine();
        Console.WriteLine("Usage:");
        Console.WriteLine("  LostArk.Archive.Cli inspect <path-to-archive.(lpk|ipk|upk)>");
        Console.WriteLine("  LostArk.Archive.Cli patch <path-to-archive.(lpk|ipk)> [options]");
        Console.WriteLine("  LostArk.Archive.Cli quest-export <game-root-or-EFGame> [options]");
        Console.WriteLine();
        PrintPatchUsage();
        Console.WriteLine();
        PrintQuestExportUsage();
    }

    private static void PrintPatchUsage()
    {
        Console.WriteLine("Patch options:");
        Console.WriteLine("  Common:");
        Console.WriteLine("    --output <path>           Write patched archive to this path.");
        Console.WriteLine("    --in-place                Replace input archive atomically.");
        Console.WriteLine();
        Console.WriteLine("  For .lpk:");
        Console.WriteLine("    --replace \"<entry-query>=<source-file>\"   Repeat per entry.");
        Console.WriteLine("    --blowfish-key <key>      Override LPK Blowfish key.");
        Console.WriteLine("    Entry query matching order: exact path, exact filename, then contains.");
        Console.WriteLine();
        Console.WriteLine("  For .ipk:");
        Console.WriteLine("    --file <source-file>      Replacement payload file.");
        Console.WriteLine("    Output filename must match input filename (enforced).");
    }

    private static void PrintQuestExportUsage()
    {
        Console.WriteLine("Quest export options:");
        Console.WriteLine("  --output <path>           Output JSON path (default: ./quest-export.json).");
        Console.WriteLine("  --language <value>       both, chinese, or korean (default: both).");
        Console.WriteLine("  --scope <value>          all or main (inferred main story; default: all).");
        Console.WriteLine("  --compact                Write compact JSON instead of indented JSON.");
    }

    private sealed class ParsedOptions
    {
        private readonly Dictionary<string, List<string>> _values =
            new(StringComparer.OrdinalIgnoreCase);

        public bool InPlace { get; set; }

        public IEnumerable<string> OptionNames => _values.Keys;

        public void Add(string option, string value)
        {
            if (!_values.TryGetValue(option, out var list))
            {
                list = [];
                _values[option] = list;
            }

            list.Add(value);
        }

        public IReadOnlyList<string> GetMany(string option)
        {
            return _values.TryGetValue(option, out var list)
                ? list
                : [];
        }

        public bool TryGetSingle(string option, out string value)
        {
            value = string.Empty;
            if (!_values.TryGetValue(option, out var list) || list.Count == 0)
            {
                return false;
            }

            value = list[0];
            return true;
        }

        public bool HasMultiple(string option)
        {
            return _values.TryGetValue(option, out var list) && list.Count > 1;
        }
    }
}
