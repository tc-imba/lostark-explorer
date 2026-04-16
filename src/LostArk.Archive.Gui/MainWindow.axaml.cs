using System.Collections.ObjectModel;
using System.Text;
using Avalonia.Controls;
using Avalonia.Interactivity;
using Avalonia.Media.Imaging;
using Avalonia.Platform.Storage;
using Avalonia.Threading;
using Microsoft.Data.Sqlite;
using LostArk.Archive.Core.Archives;
using LostArk.Archive.Core.Ipk;
using LostArk.Archive.Core.Loa;
using LostArk.Archive.Core.Lpk;
using LostArk.Archive.Core.Upk;

namespace LostArk.Archive.Gui;

public partial class MainWindow : Window
{
    private const int MaxIndexedTreeEntries = 5000;
    private const int IpkSearchDebounceMs = 180;
    private const string IndexedIpkPayloadKind = "IPK_PAYLOAD";
    private const string IndexedIpkPayloadNodeName = "[Decoded Payload]";
    private readonly TextBox _archivePathTextBox;
    private readonly TextBox _ipkFolderPathTextBox;
    private readonly TextBox _ipkSearchTextBox;
    private readonly TextBlock _summaryTextBlock;
    private readonly TextBlock _detailsTextBlock;
    private readonly TreeView _entryTreeView;
    private readonly Image _previewImage;
    private readonly ScrollViewer _previewTextScrollViewer;
    private readonly TextBlock _previewTextBlock;
    private readonly TextBlock _previewHintTextBlock;
    private readonly ObservableCollection<ExplorerNode> _treeRoots = [];
    private ArchiveInspectionResult? _currentInspection;
    private string? _cachedIpkDecodePath;
    private IpkDecryptionResult? _cachedIpkDecryption;
    private string? _cachedDbPreviewKey;
    private string? _cachedDbPreviewText;
    private string? _cachedLoaPreviewKey;
    private string? _cachedLoaPreviewText;
    private bool _isIpkFolderIndexMode;
    private string? _indexedIpkRootPath;
    private IReadOnlyList<IpkFolderIndexEntry> _indexedIpkEntries = [];
    private readonly Dictionary<int, IpkFolderIndexEntry> _indexedIpkEntriesByIndex = [];
    private readonly DispatcherTimer _ipkSearchDebounceTimer;
    private string? _pendingIpkSearchText;

    public MainWindow()
    {
        InitializeComponent();
        _archivePathTextBox = this.FindControl<TextBox>("ArchivePathTextBox")
            ?? throw new InvalidOperationException("ArchivePathTextBox not found.");
        _ipkFolderPathTextBox = this.FindControl<TextBox>("IpkFolderPathTextBox")
            ?? throw new InvalidOperationException("IpkFolderPathTextBox not found.");
        _ipkSearchTextBox = this.FindControl<TextBox>("IpkSearchTextBox")
            ?? throw new InvalidOperationException("IpkSearchTextBox not found.");
        _summaryTextBlock = this.FindControl<TextBlock>("SummaryTextBlock")
            ?? throw new InvalidOperationException("SummaryTextBlock not found.");
        _detailsTextBlock = this.FindControl<TextBlock>("DetailsTextBlock")
            ?? throw new InvalidOperationException("DetailsTextBlock not found.");
        _entryTreeView = this.FindControl<TreeView>("EntryTreeView")
            ?? throw new InvalidOperationException("EntryTreeView not found.");
        _previewImage = this.FindControl<Image>("PreviewImage")
            ?? throw new InvalidOperationException("PreviewImage not found.");
        _previewTextScrollViewer = this.FindControl<ScrollViewer>("PreviewTextScrollViewer")
            ?? throw new InvalidOperationException("PreviewTextScrollViewer not found.");
        _previewTextBlock = this.FindControl<TextBlock>("PreviewTextBlock")
            ?? throw new InvalidOperationException("PreviewTextBlock not found.");
        _previewHintTextBlock = this.FindControl<TextBlock>("PreviewHintTextBlock")
            ?? throw new InvalidOperationException("PreviewHintTextBlock not found.");
        _entryTreeView.ItemsSource = _treeRoots;
        _ipkSearchDebounceTimer = new DispatcherTimer
        {
            Interval = TimeSpan.FromMilliseconds(IpkSearchDebounceMs)
        };
        _ipkSearchDebounceTimer.Tick += IpkSearchDebounceTimer_Tick;
        SetPreviewHint("Select an entry to preview.");
    }

    public void TryInspectArchive(string? archivePath)
    {
        if (string.IsNullOrWhiteSpace(archivePath))
        {
            _detailsTextBlock.Text = "Select an archive path first.";
            return;
        }

        _archivePathTextBox.Text = archivePath;
        ExitIpkFolderIndexMode();

        try
        {
            _currentInspection = ArchiveInspector.Inspect(archivePath);
            ResetPreviewCaches();
            BuildTree(_currentInspection.Entries);
            _summaryTextBlock.Text = BuildSummaryText(_currentInspection);
            _detailsTextBlock.Text = BuildArchiveDetailsText(_currentInspection);
            SetPreviewHint("Select an entry to preview.");
        }
        catch (Exception ex)
        {
            ResetPreviewCaches();
            _treeRoots.Clear();
            _summaryTextBlock.Text = "No archive loaded.";
            _detailsTextBlock.Text = $"Unable to open archive:\n{ex.Message}";
            SetPreviewHint("Preview unavailable.");
        }
    }

    private async void BrowseButton_Click(object? sender, RoutedEventArgs e)
    {
        var files = await StorageProvider.OpenFilePickerAsync(new FilePickerOpenOptions
        {
            Title = "Select archive",
            AllowMultiple = false,
            FileTypeFilter = new List<FilePickerFileType>
            {
                new("Lost Ark archive")
                {
                    Patterns = ["*.lpk", "*.ipk", "*.upk", "*.bnk"]
                },
                FilePickerFileTypes.All
            }
        });

        var selected = files.FirstOrDefault();
        if (selected is null)
        {
            return;
        }

        if (selected.TryGetLocalPath() is { } localPath)
        {
            _archivePathTextBox.Text = localPath;
        }
        else
        {
            _archivePathTextBox.Text = selected.Path.AbsolutePath;
        }
    }

    private void InspectButton_Click(object? sender, RoutedEventArgs e)
    {
        TryInspectArchive(_archivePathTextBox.Text);
    }

    private async void BrowseIpkFolderButton_Click(object? sender, RoutedEventArgs e)
    {
        var folders = await StorageProvider.OpenFolderPickerAsync(new FolderPickerOpenOptions
        {
            Title = "Select Lost Ark folder, EFGame, Movies, or ExtRes",
            AllowMultiple = false
        });

        var selected = folders.FirstOrDefault();
        if (selected is null)
        {
            return;
        }

        if (selected.TryGetLocalPath() is { } localPath)
        {
            _ipkFolderPathTextBox.Text = localPath;
        }
        else
        {
            _ipkFolderPathTextBox.Text = selected.Path.AbsolutePath;
        }
    }

    private void IndexIpkFolderButton_Click(object? sender, RoutedEventArgs e)
    {
        TryIndexIpkFolder(_ipkFolderPathTextBox.Text);
    }

    private void IpkSearchTextBox_TextChanged(object? sender, TextChangedEventArgs e)
    {
        if (!_isIpkFolderIndexMode)
        {
            return;
        }

        _pendingIpkSearchText = _ipkSearchTextBox.Text;
        _ipkSearchDebounceTimer.Stop();
        _ipkSearchDebounceTimer.Start();
    }

    private void OpenIndexedIpkButton_Click(object? sender, RoutedEventArgs e)
    {
        if (!_isIpkFolderIndexMode)
        {
            _detailsTextBlock.Text = "Index an archive folder first, then select an indexed file.";
            return;
        }

        if (_entryTreeView.SelectedItem is not ExplorerNode node || node.IsDirectory || node.Entry is null)
        {
            _detailsTextBlock.Text = "Select an indexed archive file in the tree first.";
            return;
        }

        if (!_indexedIpkEntriesByIndex.TryGetValue(node.Entry.Index, out var indexed))
        {
            _detailsTextBlock.Text = "The selected indexed file is no longer available.";
            return;
        }

        _archivePathTextBox.Text = indexed.SourcePath;
        TryInspectArchive(indexed.SourcePath);
    }

    private async void PatchSelectedButton_Click(object? sender, RoutedEventArgs e)
    {
        if (_currentInspection is null)
        {
            _detailsTextBlock.Text = "Open an archive before patching.";
            return;
        }

        if (_isIpkFolderIndexMode)
        {
            _detailsTextBlock.Text = "Open an indexed archive first, then patch in normal archive mode.";
            return;
        }

        if (_entryTreeView.SelectedItem is not ExplorerNode selectedNode || selectedNode.IsDirectory || selectedNode.Entry is null)
        {
            _detailsTextBlock.Text = "Select a specific file entry to patch.";
            return;
        }

        if (_currentInspection.Format is not ArchiveFormat.Lpk and not ArchiveFormat.Ipk)
        {
            _detailsTextBlock.Text = "Patch Selected is currently supported for .lpk and .ipk archives.";
            return;
        }

        var replacementFiles = await StorageProvider.OpenFilePickerAsync(new FilePickerOpenOptions
        {
            Title = "Select replacement file",
            AllowMultiple = false,
            FileTypeFilter = [FilePickerFileTypes.All]
        });
        var replacement = replacementFiles.FirstOrDefault();
        if (replacement is null)
        {
            return;
        }

        var replacementPath = replacement.TryGetLocalPath();
        if (string.IsNullOrWhiteSpace(replacementPath))
        {
            _detailsTextBlock.Text = "Replacement file must be a local filesystem path.";
            return;
        }

        var outputPath = BuildPatchedOutputPath(_currentInspection.ArchivePath, _currentInspection.Format);
        try
        {
            if (_currentInspection.Format == ArchiveFormat.Lpk)
            {
                var patchResult = LpkArchivePatcher.Patch(
                    archivePath: _currentInspection.ArchivePath,
                    replacements:
                    [
                        new LpkReplacementRequest(
                            EntryQuery: selectedNode.Entry.FullPath,
                            SourcePath: replacementPath)
                    ],
                    outputPath: outputPath);
                _detailsTextBlock.Text = BuildLpkPatchDetails(patchResult);
                _archivePathTextBox.Text = patchResult.OutputPath;
                TryInspectArchive(patchResult.OutputPath);
                return;
            }

            var ipkResult = IpkArchivePatcher.Patch(
                archivePath: _currentInspection.ArchivePath,
                replacementPath: replacementPath,
                outputPath: outputPath);
            _detailsTextBlock.Text = BuildIpkPatchDetails(ipkResult);
            _archivePathTextBox.Text = ipkResult.OutputPath;
            TryInspectArchive(ipkResult.OutputPath);
        }
        catch (Exception ex)
        {
            _detailsTextBlock.Text = $"Patch failed:\n{ex.Message}";
        }
    }

    private async void ExtractSelectedButton_Click(object? sender, RoutedEventArgs e)
    {
        if (_currentInspection is null)
        {
            _detailsTextBlock.Text = "Open an archive before extracting.";
            return;
        }

        if (_entryTreeView.SelectedItem is not ExplorerNode selectedNode)
        {
            _detailsTextBlock.Text = "Select a file or folder in the tree first.";
            return;
        }

        var entries = CollectEntriesForNode(selectedNode);
        if (entries.Count == 0)
        {
            _detailsTextBlock.Text = "No extractable files were found in the selected node.";
            return;
        }

        await ExtractEntriesAsync(entries);
    }

    private async void ExtractAllButton_Click(object? sender, RoutedEventArgs e)
    {
        if (_currentInspection is null)
        {
            _detailsTextBlock.Text = "Open an archive before extracting.";
            return;
        }

        await ExtractEntriesAsync(_currentInspection.Entries);
    }

    private void EntryTreeView_SelectionChanged(object? sender, SelectionChangedEventArgs e)
    {
        if (_entryTreeView.SelectedItem is not ExplorerNode node)
        {
            return;
        }

        if (_isIpkFolderIndexMode)
        {
            if (TryGetIndexedIpkPayloadNode(node, out var payloadIndexed))
            {
                _detailsTextBlock.Text = BuildIndexedIpkPayloadDetails(node, payloadIndexed);
                RenderIpkPreview(payloadIndexed.SourcePath);
                return;
            }

            if (TryGetIndexedIpkArchiveNode(node, out var indexed))
            {
                EnsureIndexedIpkPayloadChild(node, indexed);
            }

            _detailsTextBlock.Text = node.IsDirectory
                ? BuildDirectoryDetails(node)
                : BuildIndexedIpkDetails(node);
            SetPreviewHint(
                "Index mode: expand indexed .ipk files and select [Decoded Payload] to preview PNG/JPG/BK2/TXT.");
            return;
        }

        _detailsTextBlock.Text = node.IsDirectory
            ? BuildDirectoryDetails(node)
            : BuildEntryDetails(node);
        UpdatePreviewForSelection(node);
    }

    private async Task ExtractEntriesAsync(IReadOnlyCollection<ArchiveEntryInfo> entries)
    {
        if (_currentInspection is null)
        {
            _detailsTextBlock.Text = "No archive loaded.";
            return;
        }

        var folders = await StorageProvider.OpenFolderPickerAsync(new FolderPickerOpenOptions
        {
            Title = "Select extraction folder",
            AllowMultiple = false
        });
        var selectedFolder = folders.FirstOrDefault();
        if (selectedFolder is null)
        {
            return;
        }

        var outputRoot = selectedFolder.TryGetLocalPath();
        if (string.IsNullOrWhiteSpace(outputRoot))
        {
            _detailsTextBlock.Text = "The selected folder is not a local filesystem path.";
            return;
        }

        var succeeded = 0;
        var failed = 0;
        var logs = new List<string>();
        foreach (var entry in entries)
        {
            try
            {
                if (!ArchiveExtractor.TryExtractEntry(
                        _currentInspection.ArchivePath,
                        _currentInspection.Format,
                        entry,
                        out var data,
                        out var suggestedRelativePath,
                        out var note,
                        out var extractError))
                {
                    failed++;
                    if (logs.Count < 12)
                    {
                        logs.Add($"[fail] {entry.FullPath}: {extractError}");
                    }

                    continue;
                }

                var safeRelative = ToSafeRelativePath(suggestedRelativePath, entry.Index);
                var outPath = Path.Combine(outputRoot, safeRelative);
                var parent = Path.GetDirectoryName(outPath);
                if (!string.IsNullOrWhiteSpace(parent))
                {
                    Directory.CreateDirectory(parent);
                }

                File.WriteAllBytes(outPath, data);
                succeeded++;
                if (logs.Count < 12)
                {
                    logs.Add($"[ok] {entry.FullPath} -> {safeRelative} ({data.Length} bytes)");
                    if (!string.IsNullOrWhiteSpace(note))
                    {
                        logs.Add($"      {note}");
                    }
                }
            }
            catch (Exception ex)
            {
                failed++;
                if (logs.Count < 12)
                {
                    logs.Add($"[fail] {entry.FullPath}: {ex.Message}");
                }
            }
        }

        var summary = new StringBuilder()
            .AppendLine("Extraction")
            .AppendLine("----------")
            .AppendLine($"Archive: {_currentInspection.ArchivePath}")
            .AppendLine($"Requested entries: {entries.Count}")
            .AppendLine($"Succeeded: {succeeded}")
            .AppendLine($"Failed: {failed}")
            .AppendLine($"Output: {outputRoot}")
            .AppendLine();
        foreach (var line in logs)
        {
            summary.AppendLine(line);
        }

        if (failed > 0 && logs.Count >= 12)
        {
            summary.AppendLine("... additional messages omitted.");
        }

        _detailsTextBlock.Text = summary.ToString();
    }

    private static List<ArchiveEntryInfo> CollectEntriesForNode(ExplorerNode node)
    {
        var entries = new List<ArchiveEntryInfo>();
        CollectEntriesRecursive(node, entries);
        return entries;
    }

    private static void CollectEntriesRecursive(ExplorerNode node, List<ArchiveEntryInfo> output)
    {
        if (!node.IsDirectory)
        {
            if (node.Entry is not null)
            {
                output.Add(node.Entry);
            }

            return;
        }

        foreach (var child in node.ChildrenMap.Values)
        {
            CollectEntriesRecursive(child, output);
        }
    }

    private static string ToSafeRelativePath(string value, int fallbackIndex)
    {
        var normalized = value.Replace('\\', '/').Trim().TrimStart('/');
        var parts = normalized.Split('/', StringSplitOptions.RemoveEmptyEntries)
            .Where(x => x != "." && x != "..")
            .ToArray();
        if (parts.Length == 0)
        {
            return $"entry_{fallbackIndex:D5}.bin";
        }

        return Path.Combine(parts);
    }

    private static string BuildPatchedOutputPath(string archivePath, ArchiveFormat format)
    {
        var fullArchivePath = Path.GetFullPath(archivePath);
        var directory = Path.GetDirectoryName(fullArchivePath) ?? string.Empty;
        var patchedDirectory = Path.Combine(directory, "patched");
        Directory.CreateDirectory(patchedDirectory);

        var fileName = Path.GetFileName(fullArchivePath);
        if (format == ArchiveFormat.Ipk)
        {
            return Path.Combine(patchedDirectory, fileName);
        }

        var stem = Path.GetFileNameWithoutExtension(fullArchivePath);
        var extension = Path.GetExtension(fullArchivePath);
        return Path.Combine(patchedDirectory, $"{stem}_patched{extension}");
    }

    private static string BuildLpkPatchDetails(LpkPatchResult result)
    {
        var builder = new StringBuilder()
            .AppendLine("Patch completed")
            .AppendLine("---------------")
            .AppendLine($"Input: {result.ArchivePath}")
            .AppendLine($"Output: {result.OutputPath}")
            .AppendLine($"Entries patched: {result.PatchedEntries.Count}/{result.TotalEntries}")
            .AppendLine($"Archive size: {result.OriginalArchiveSize} -> {result.NewArchiveSize}")
            .AppendLine();

        foreach (var entry in result.PatchedEntries)
        {
            builder.AppendLine($"{entry.Index:D5} {entry.EntryPath}");
            builder.AppendLine($"  source: {entry.ReplacementPath}");
            builder.AppendLine($"  type: {entry.OriginalKind} -> {entry.ReplacementKind}");
            builder.AppendLine(
                $"  unpacked {entry.OldUnpackedSize} -> {entry.NewUnpackedSize}, " +
                $"stored {entry.OldStoredSize} -> {entry.NewStoredSize}, " +
                $"packed {entry.OldPackedSize} -> {entry.NewPackedSize}");
        }

        return builder.ToString();
    }

    private static string BuildIpkPatchDetails(IpkPatchResult result)
    {
        return new StringBuilder()
            .AppendLine("Patch completed")
            .AppendLine("---------------")
            .AppendLine($"Input: {result.ArchivePath}")
            .AppendLine($"Output: {result.OutputPath}")
            .AppendLine($"Source payload: {result.ReplacementPath}")
            .AppendLine($"Archive size: {result.OriginalSize} -> {result.NewSize}")
            .AppendLine($"Resolved region: {result.Region}")
            .AppendLine($"Logical prefix: {result.LogicalPathPrefix}")
            .AppendLine($"Payload type: {result.OriginalPayloadKind} -> {result.ReplacementPayloadKind}")
            .ToString();
    }

    private void TryIndexIpkFolder(string? rootPath)
    {
        if (string.IsNullOrWhiteSpace(rootPath))
        {
            _detailsTextBlock.Text = "Choose a folder to index first.";
            return;
        }

        _ipkFolderPathTextBox.Text = rootPath;
        try
        {
            var fullRoot = Path.GetFullPath(rootPath);
            var indexed = IpkFolderIndexer.Index(fullRoot);
            EnterIpkFolderIndexMode(fullRoot, indexed);
        }
        catch (Exception ex)
        {
            ExitIpkFolderIndexMode();
            _treeRoots.Clear();
            _summaryTextBlock.Text = "Archive folder index unavailable.";
            _detailsTextBlock.Text = $"Unable to index folder:\n{ex.Message}";
            SetPreviewHint("Preview unavailable.");
        }
    }

    private void EnterIpkFolderIndexMode(string rootPath, IReadOnlyList<IpkFolderIndexEntry> indexed)
    {
        _isIpkFolderIndexMode = true;
        _currentInspection = null;
        _indexedIpkRootPath = rootPath;
        _indexedIpkEntries = indexed;
        _indexedIpkEntriesByIndex.Clear();
        foreach (var item in indexed)
        {
            _indexedIpkEntriesByIndex[item.Index] = item;
        }

        _ipkSearchDebounceTimer.Stop();
        _pendingIpkSearchText = _ipkSearchTextBox.Text;
        ResetPreviewCaches();
        ApplyIpkFolderSearch(_pendingIpkSearchText);
    }

    private void ExitIpkFolderIndexMode()
    {
        _isIpkFolderIndexMode = false;
        _indexedIpkRootPath = null;
        _indexedIpkEntries = [];
        _indexedIpkEntriesByIndex.Clear();
        _ipkSearchDebounceTimer.Stop();
        _pendingIpkSearchText = null;
    }

    private void ApplyIpkFolderSearch(string? searchText)
    {
        if (!_isIpkFolderIndexMode)
        {
            return;
        }

        _pendingIpkSearchText = searchText;
        var normalizedSearch = string.IsNullOrWhiteSpace(searchText) ? null : searchText.Trim();

        var filteredCount = 0;
        var visibleEntries = new List<ArchiveEntryInfo>();
        if (string.IsNullOrWhiteSpace(normalizedSearch))
        {
            filteredCount = _indexedIpkEntries.Count;
            var visibleCount = Math.Min(filteredCount, MaxIndexedTreeEntries);
            visibleEntries = new List<ArchiveEntryInfo>(visibleCount);
            for (var i = 0; i < visibleCount; i++)
            {
                visibleEntries.Add(ToArchiveEntry(_indexedIpkEntries[i]));
            }
        }
        else
        {
            foreach (var entry in _indexedIpkEntries)
            {
                if (!MatchesIpkFolderSearch(entry, normalizedSearch))
                {
                    continue;
                }

                filteredCount++;
                if (visibleEntries.Count < MaxIndexedTreeEntries)
                {
                    visibleEntries.Add(ToArchiveEntry(entry));
                }
            }
        }

        var wasTruncated = filteredCount > visibleEntries.Count;
        BuildTree(visibleEntries);
        _summaryTextBlock.Text = BuildIpkFolderIndexSummary(
            rootPath: _indexedIpkRootPath ?? string.Empty,
            totalCount: _indexedIpkEntries.Count,
            filteredCount: filteredCount,
            displayedCount: visibleEntries.Count,
            wasTruncated: wasTruncated,
            searchText: normalizedSearch);
        _detailsTextBlock.Text = filteredCount == 0
            ? "No indexed archive files matched the current search."
            : wasTruncated
                ? $"Showing first {visibleEntries.Count} files (of {filteredCount} matched). Refine search to narrow results."
            : "Select an indexed .ipk file, expand it, then click [Decoded Payload] to preview PNG/JPG/BK2/TXT.";
        SetPreviewHint("Index mode: expand indexed .ipk files and select [Decoded Payload] for preview.");
    }

    private static bool MatchesIpkFolderSearch(IpkFolderIndexEntry entry, string? searchText)
    {
        if (string.IsNullOrWhiteSpace(searchText))
        {
            return true;
        }

        var terms = searchText.Split(' ', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        foreach (var term in terms)
        {
            if (!ContainsIgnoreCase(entry.DisplayPath, term) &&
                !ContainsIgnoreCase(entry.InputFileName, term) &&
                !ContainsIgnoreCase(entry.DeobfuscatedFileName, term) &&
                !ContainsIgnoreCase(entry.RelativePath, term) &&
                !ContainsIgnoreCase(entry.SourcePath, term))
            {
                return false;
            }
        }

        return true;
    }

    private static bool ContainsIgnoreCase(string value, string term)
    {
        return value.Contains(term, StringComparison.OrdinalIgnoreCase);
    }

    private static ArchiveEntryInfo ToArchiveEntry(IpkFolderIndexEntry entry)
    {
        var storedSize = checked((uint)Math.Min(entry.Size, uint.MaxValue));
        var extension = Path.GetExtension(entry.DeobfuscatedFileName);
        if (string.IsNullOrWhiteSpace(extension))
        {
            extension = Path.GetExtension(entry.InputFileName);
        }

        var kind = string.Equals(extension, ".upk", StringComparison.OrdinalIgnoreCase) ? "UPK" : "IPK";
        return new ArchiveEntryInfo(
            Index: entry.Index,
            FullPath: entry.DisplayPath,
            Offset: 0,
            StoredSize: storedSize,
            PackedSize: 0,
            UnpackedSize: storedSize,
            Unknown0: 0,
            Kind: kind);
    }

    private static ArchiveEntryInfo ToIndexedIpkPayloadEntry(IpkFolderIndexEntry entry)
    {
        return new ArchiveEntryInfo(
            Index: entry.Index,
            FullPath: $"{entry.DisplayPath}/{IndexedIpkPayloadNodeName}",
            Offset: 0,
            StoredSize: 0,
            PackedSize: 0,
            UnpackedSize: 0,
            Unknown0: 0,
            Kind: IndexedIpkPayloadKind);
    }

    private bool TryGetIndexedIpkArchiveNode(ExplorerNode node, out IpkFolderIndexEntry indexed)
    {
        indexed = default!;
        if (node.Entry is null ||
            node.Entry.Kind.Equals(IndexedIpkPayloadKind, StringComparison.OrdinalIgnoreCase))
        {
            return false;
        }

        if (!_indexedIpkEntriesByIndex.TryGetValue(node.Entry.Index, out var resolved) || resolved is null)
        {
            return false;
        }

        indexed = resolved;
        return IsIpkFile(indexed);
    }

    private bool TryGetIndexedIpkPayloadNode(ExplorerNode node, out IpkFolderIndexEntry indexed)
    {
        indexed = default!;
        if (node.Entry is null ||
            !node.Entry.Kind.Equals(IndexedIpkPayloadKind, StringComparison.OrdinalIgnoreCase))
        {
            return false;
        }

        if (!_indexedIpkEntriesByIndex.TryGetValue(node.Entry.Index, out var resolved) || resolved is null)
        {
            return false;
        }

        indexed = resolved;
        return IsIpkFile(indexed);
    }

    private static bool IsIpkFile(IpkFolderIndexEntry entry)
    {
        var extension = Path.GetExtension(entry.InputFileName);
        if (string.IsNullOrWhiteSpace(extension))
        {
            extension = Path.GetExtension(entry.DeobfuscatedFileName);
        }

        return string.Equals(extension, ".ipk", StringComparison.OrdinalIgnoreCase);
    }

    private static bool HasPayloadChild(ExplorerNode node)
    {
        return node.ChildrenMap.ContainsKey(IndexedIpkPayloadNodeName);
    }

    private void EnsureIndexedIpkPayloadChild(ExplorerNode node, IpkFolderIndexEntry indexed)
    {
        if (HasPayloadChild(node))
        {
            return;
        }

        var payloadEntry = ToIndexedIpkPayloadEntry(indexed);
        var payloadNode = new ExplorerNode
        {
            Name = IndexedIpkPayloadNodeName,
            FullPath = payloadEntry.FullPath,
            IsDirectory = false,
            Entry = payloadEntry
        };

        node.ChildrenMap[IndexedIpkPayloadNodeName] = payloadNode;
        node.Children.Add(payloadNode);
    }

    private static string BuildIpkFolderIndexSummary(
        string rootPath,
        int totalCount,
        int filteredCount,
        int displayedCount,
        bool wasTruncated,
        string? searchText)
    {
        var text = new StringBuilder()
            .AppendLine("Mode: Archive Folder Index (IPK/UPK)")
            .AppendLine($"Root: {rootPath}")
            .AppendLine($"Indexed files: {totalCount}")
            .AppendLine($"Matched files: {filteredCount}")
            .AppendLine(
                wasTruncated
                    ? $"Displayed in tree: {displayedCount} (capped at {MaxIndexedTreeEntries})"
                    : $"Displayed in tree: {displayedCount}");

        if (!string.IsNullOrWhiteSpace(searchText))
        {
            text.AppendLine($"Search: {searchText}");
        }

        return text.ToString();
    }

    private void IpkSearchDebounceTimer_Tick(object? sender, EventArgs e)
    {
        _ipkSearchDebounceTimer.Stop();
        ApplyIpkFolderSearch(_pendingIpkSearchText);
    }

    private void BuildTree(IReadOnlyList<ArchiveEntryInfo> entries)
    {
        var rootMap = new Dictionary<string, ExplorerNode>(StringComparer.OrdinalIgnoreCase);
        foreach (var entry in entries.OrderBy(x => x.FullPath, StringComparer.OrdinalIgnoreCase))
        {
            var parts = entry.FullPath.Split('/', StringSplitOptions.RemoveEmptyEntries);
            if (parts.Length == 0)
            {
                continue;
            }

            Dictionary<string, ExplorerNode> currentMap = rootMap;
            ExplorerNode? currentNode = null;
            var pathBuilder = new StringBuilder();

            for (var i = 0; i < parts.Length; i++)
            {
                var part = parts[i];
                if (pathBuilder.Length > 0)
                {
                    pathBuilder.Append('/');
                }

                pathBuilder.Append(part);
                var currentPath = pathBuilder.ToString();
                var isLeaf = i == parts.Length - 1;

                if (!currentMap.TryGetValue(part, out var node))
                {
                    node = new ExplorerNode
                    {
                        Name = part,
                        FullPath = currentPath,
                        IsDirectory = !isLeaf
                    };
                    currentMap[part] = node;
                    if (currentNode is not null)
                    {
                        currentNode.ChildrenMap[part] = node;
                    }
                }

                if (isLeaf)
                {
                    node.Entry = entry;
                    node.IsDirectory = false;
                }

                currentNode = node;
                currentMap = node.ChildrenMap;
            }
        }

        _treeRoots.Clear();
        foreach (var node in SortNodes(rootMap.Values))
        {
            _treeRoots.Add(node);
        }
    }

    private static IEnumerable<ExplorerNode> SortNodes(IEnumerable<ExplorerNode> nodes)
    {
        foreach (var node in nodes
                     .OrderByDescending(x => x.IsDirectory)
                     .ThenBy(x => x.Name, StringComparer.OrdinalIgnoreCase))
        {
            node.Children.Clear();
            foreach (var child in SortNodes(node.ChildrenMap.Values))
            {
                node.Children.Add(child);
            }

            yield return node;
        }
    }

    private static string BuildSummaryText(ArchiveInspectionResult inspection)
    {
        var text = new StringBuilder()
            .AppendLine($"Format: {inspection.Format}")
            .AppendLine($"Archive: {inspection.ArchivePath}")
            .AppendLine($"Entries: {inspection.Entries.Count}")
            .AppendLine($"Size: {inspection.ArchiveSize}");

        foreach (var pair in inspection.Summary)
        {
            text.AppendLine($"{pair.Key}: {pair.Value}");
        }

        return text.ToString();
    }

    private static string BuildArchiveDetailsText(ArchiveInspectionResult inspection)
    {
        return inspection.Entries.Count == 0
            ? "Archive opened, but no entries were discovered."
            : "Select a file or folder in the tree to inspect details.";
    }

    private static string BuildDirectoryDetails(ExplorerNode node)
    {
        var fileCount = CountFiles(node);
        var dirCount = CountDirectories(node);
        return new StringBuilder()
            .AppendLine("Directory")
            .AppendLine("---------")
            .AppendLine($"Path: {node.FullPath}")
            .AppendLine($"Folders: {dirCount}")
            .AppendLine($"Files: {fileCount}")
            .ToString();
    }

    private static int CountFiles(ExplorerNode node)
    {
        var count = 0;
        foreach (var child in node.ChildrenMap.Values)
        {
            if (child.IsDirectory)
            {
                count += CountFiles(child);
            }
            else
            {
                count++;
            }
        }

        return count;
    }

    private static int CountDirectories(ExplorerNode node)
    {
        var count = 0;
        foreach (var child in node.ChildrenMap.Values)
        {
            if (!child.IsDirectory)
            {
                continue;
            }

            count++;
            count += CountDirectories(child);
        }

        return count;
    }

    private static string BuildEntryDetails(ExplorerNode node)
    {
        if (node.Entry is null)
        {
            return "Entry metadata is unavailable.";
        }

        var entry = node.Entry;
        return new StringBuilder()
            .AppendLine("File Entry")
            .AppendLine("----------")
            .AppendLine($"Path: {entry.FullPath}")
            .AppendLine($"Index: {entry.Index}")
            .AppendLine($"Kind: {entry.Kind}")
            .AppendLine($"Offset: {entry.Offset} (0x{entry.Offset:x})")
            .AppendLine($"Stored size: {entry.StoredSize}")
            .AppendLine($"Packed size: {entry.PackedSize}")
            .AppendLine($"Unpacked size: {entry.UnpackedSize}")
            .AppendLine($"Unknown0: {entry.Unknown0}")
            .ToString();
    }

    private string BuildIndexedIpkDetails(ExplorerNode node)
    {
        if (node.Entry is null)
        {
            return "Entry metadata is unavailable.";
        }

        if (!_indexedIpkEntriesByIndex.TryGetValue(node.Entry.Index, out var indexed))
        {
            return BuildEntryDetails(node);
        }

        return new StringBuilder()
            .AppendLine("Indexed Archive File")
            .AppendLine("--------------------")
            .AppendLine($"DisplayPath: {indexed.DisplayPath}")
            .AppendLine($"InputFileName: {indexed.InputFileName}")
            .AppendLine($"DeobfuscatedFileName: {indexed.DeobfuscatedFileName}")
            .AppendLine($"NameWasObfuscated: {indexed.NameWasObfuscated}")
            .AppendLine($"ScanRoot: {indexed.ScanRootLabel}")
            .AppendLine($"RelativePath: {indexed.RelativePath}")
            .AppendLine($"SourcePath: {indexed.SourcePath}")
            .AppendLine($"Size: {indexed.Size}")
            .AppendLine()
            .AppendLine("Hint: expand this .ipk and select [Decoded Payload] to preview PNG/JPG/BK2/TXT.")
            .ToString();
    }

    private string BuildIndexedIpkPayloadDetails(ExplorerNode node, IpkFolderIndexEntry indexed)
    {
        IpkDecryptionResult? decryption = null;
        string? decryptError = null;
        try
        {
            decryption = GetOrDecryptCurrentIpk(indexed.SourcePath);
        }
        catch (Exception ex)
        {
            decryptError = ex.Message;
        }

        var builder = new StringBuilder()
            .AppendLine("Indexed IPK Payload")
            .AppendLine("-------------------")
            .AppendLine($"Path: {node.FullPath}")
            .AppendLine($"SourcePath: {indexed.SourcePath}")
            .AppendLine($"InputFileName: {indexed.InputFileName}")
            .AppendLine($"DeobfuscatedFileName: {indexed.DeobfuscatedFileName}");

        if (decryption is null)
        {
            builder.AppendLine($"DecodeError: {decryptError}");
            return builder.ToString();
        }

        builder
            .AppendLine($"DecodeSuccess: {decryption.Success}")
            .AppendLine($"DetectedKind: {decryption.PayloadKind}")
            .AppendLine($"DetectedRegion: {decryption.Region}")
            .AppendLine($"LogicalPath: {decryption.LogicalPathPrefix}")
            .AppendLine($"SuggestedExtension: {decryption.SuggestedExtension}")
            .AppendLine($"DecodeMessage: {decryption.Message}");

        if (decryption.Payload is not null)
        {
            builder.AppendLine($"PayloadBytes: {decryption.Payload.Length}");
        }

        return builder.ToString();
    }

    private void ResetPreviewCaches()
    {
        _cachedIpkDecodePath = null;
        _cachedIpkDecryption = null;
        _cachedDbPreviewKey = null;
        _cachedDbPreviewText = null;
        _cachedLoaPreviewKey = null;
        _cachedLoaPreviewText = null;
    }

    private void UpdatePreviewForSelection(ExplorerNode node)
    {
        if (node.IsDirectory || node.Entry is null || _currentInspection is null)
        {
            SetPreviewHint("Select a file entry to preview.");
            return;
        }

        if (_currentInspection.Format == ArchiveFormat.Ipk)
        {
            RenderIpkPreview(_currentInspection.ArchivePath);
            return;
        }

        if (_currentInspection.Format == ArchiveFormat.Upk)
        {
            RenderUpkPreview(node.Entry);
            return;
        }

        if (_currentInspection.Format == ArchiveFormat.Lpk && IsDbCandidate(node.Entry))
        {
            var text = GetOrBuildDbPreview(_currentInspection.ArchivePath, node.Entry);
            SetPreviewText(text);
            return;
        }

        if (_currentInspection.Format == ArchiveFormat.Lpk && IsLoaCandidate(node.Entry))
        {
            var text = GetOrBuildLoaPreview(_currentInspection.ArchivePath, node.Entry);
            SetPreviewText(text);
            return;
        }

        if (_currentInspection.Format == ArchiveFormat.Lpk)
        {
            SetPreviewHint("Preview is available for IPK payloads, UPK PNG entries, and LPK DB/LOA entries.");
            return;
        }

        SetPreviewHint("Preview unavailable for this archive format.");
    }

    private void RenderIpkPreview(string archivePath)
    {
        IpkDecryptionResult decryption;
        try
        {
            decryption = GetOrDecryptCurrentIpk(archivePath);
        }
        catch (Exception ex)
        {
            SetPreviewHint($"Preview error: {ex.Message}");
            return;
        }

        if (!decryption.Success)
        {
            SetPreviewHint($"Preview unavailable.\n{decryption.Message}");
            return;
        }

        if ((decryption.PayloadKind == IpkPayloadKind.Png || decryption.PayloadKind == IpkPayloadKind.Jpeg) &&
            decryption.Payload is not null)
        {
            try
            {
                using var stream = new MemoryStream(decryption.Payload, writable: false);
                var bitmap = new Bitmap(stream);
                SetPreviewImage(bitmap);
                return;
            }
            catch (Exception ex)
            {
                SetPreviewHint($"Image preview failed: {ex.Message}");
                return;
            }
        }

        if (decryption.PayloadKind == IpkPayloadKind.Bk2)
        {
            SetPreviewHint(
                $"Detected BK2 video ({decryption.Region}, {decryption.LogicalPathPrefix}).\nInline playback is not implemented yet.");
            return;
        }

        if (decryption.PayloadKind == IpkPayloadKind.Text && decryption.Payload is not null)
        {
            SetPreviewText(BuildTextPayloadPreview(decryption.Payload));
            return;
        }

        SetPreviewHint("Preview unavailable for this payload type.");
    }

    private static string BuildTextPayloadPreview(byte[] payload)
    {
        if (payload.Length == 0)
        {
            return "Text payload is empty.";
        }

        var maxBytes = Math.Min(payload.Length, 32 * 1024);
        var text = Encoding.UTF8.GetString(payload, 0, maxBytes);
        if (payload.Length > maxBytes)
        {
            return text + "\n\n--- preview truncated ---";
        }

        return text;
    }

    private void RenderUpkPreview(ArchiveEntryInfo entry)
    {
        if (_currentInspection is null)
        {
            SetPreviewHint("Preview unavailable.");
            return;
        }

        if (!ArchiveExtractor.TryExtractEntry(
                _currentInspection.ArchivePath,
                _currentInspection.Format,
                entry,
                out var data,
                out _,
                out var note,
                out var extractError))
        {
            SetPreviewHint($"UPK preview unavailable.\n{extractError}");
            return;
        }

        try
        {
            using var stream = new MemoryStream(data, writable: false);
            var bitmap = new Bitmap(stream);
            SetPreviewImage(bitmap);
        }
        catch (Exception ex)
        {
            var suffix = string.IsNullOrWhiteSpace(note) ? string.Empty : $"\n{note}";
            SetPreviewHint($"UPK PNG preview failed: {ex.Message}{suffix}");
        }
    }

    private string GetOrBuildDbPreview(string archivePath, ArchiveEntryInfo entry)
    {
        var key = string.Join(
            '|',
            Path.GetFullPath(archivePath),
            entry.Index.ToString(),
            entry.Offset.ToString(),
            entry.StoredSize.ToString(),
            entry.FullPath);

        if (string.Equals(_cachedDbPreviewKey, key, StringComparison.OrdinalIgnoreCase)
            && _cachedDbPreviewText is not null)
        {
            return _cachedDbPreviewText;
        }

        var text = BuildDbPreview(archivePath, entry);
        _cachedDbPreviewKey = key;
        _cachedDbPreviewText = text;
        return text;
    }

    private string GetOrBuildLoaPreview(string archivePath, ArchiveEntryInfo entry)
    {
        var key = string.Join(
            '|',
            Path.GetFullPath(archivePath),
            entry.Index.ToString(),
            entry.Offset.ToString(),
            entry.StoredSize.ToString(),
            entry.FullPath);

        if (string.Equals(_cachedLoaPreviewKey, key, StringComparison.OrdinalIgnoreCase)
            && _cachedLoaPreviewText is not null)
        {
            return _cachedLoaPreviewText;
        }

        var text = LoaPreviewBuilder.BuildPreview(archivePath, entry);
        _cachedLoaPreviewKey = key;
        _cachedLoaPreviewText = text;
        return text;
    }

    private static string BuildDbPreview(string archivePath, ArchiveEntryInfo entry)
    {
        if (!LpkDbDecryptor.TryDecryptEntry(archivePath, entry, out var decrypted, out var decryptError))
        {
            return $"DB preview unavailable.\n{decryptError}";
        }

        if (!LooksLikeSqlite(decrypted))
        {
            var prefix = Convert.ToHexString(decrypted.AsSpan(0, Math.Min(16, decrypted.Length)));
            return
                "DB payload decrypted, but it does not look like SQLite.\n" +
                $"Header bytes: {prefix}";
        }

        var tempPath = Path.Combine(Path.GetTempPath(), $"lae_db_{Guid.NewGuid():N}.db");
        try
        {
            File.WriteAllBytes(tempPath, decrypted);
            using var connection = new SqliteConnection(new SqliteConnectionStringBuilder
            {
                DataSource = tempPath,
                Mode = SqliteOpenMode.ReadOnly,
                Pooling = false
            }.ToString());
            connection.Open();

            var tables = ReadUserTableNames(connection);
            var builder = new StringBuilder()
                .AppendLine("SQLite DB")
                .AppendLine("---------")
                .AppendLine($"Entry: {entry.FullPath}")
                .AppendLine($"Size: {decrypted.Length} bytes")
                .AppendLine($"Tables: {tables.Count}");

            if (tables.Count == 0)
            {
                builder.AppendLine().AppendLine("No user tables found.");
                return builder.ToString();
            }

            builder.AppendLine().AppendLine("Table row counts (first 12):");
            foreach (var table in tables.Take(12))
            {
                var count = ReadTableRowCount(connection, table);
                builder.AppendLine($"- {table}: {count}");
            }

            if (tables.Count > 12)
            {
                builder.AppendLine($"- ... ({tables.Count - 12} more tables)");
            }

            var firstTable = tables[0];
            var columns = ReadTableColumns(connection, firstTable, maxColumns: 16);
            builder.AppendLine()
                .AppendLine($"Columns in {firstTable}:");
            foreach (var column in columns)
            {
                builder.AppendLine($"- {column}");
            }

            return builder.ToString();
        }
        catch (Exception ex)
        {
            return $"DB preview unavailable.\nSQLite query failed: {ex.Message}";
        }
        finally
        {
            try
            {
                if (File.Exists(tempPath))
                {
                    File.Delete(tempPath);
                }
            }
            catch
            {
            }
        }
    }

    private static bool IsDbCandidate(ArchiveEntryInfo entry)
    {
        return entry.PackedSize == 0 &&
               (entry.Kind.Equals("DB", StringComparison.OrdinalIgnoreCase) ||
                entry.FullPath.EndsWith(".db", StringComparison.OrdinalIgnoreCase));
    }

    private static bool IsLoaCandidate(ArchiveEntryInfo entry)
    {
        return entry.PackedSize != 0 &&
               entry.FullPath.EndsWith(".loa", StringComparison.OrdinalIgnoreCase);
    }

    private static bool LooksLikeSqlite(byte[] data)
    {
        ReadOnlySpan<byte> magic = "SQLite format 3\0"u8;
        return data.Length >= magic.Length &&
               data.AsSpan(0, magic.Length).SequenceEqual(magic);
    }

    private static List<string> ReadUserTableNames(SqliteConnection connection)
    {
        using var command = connection.CreateCommand();
        command.CommandText =
            "SELECT name FROM sqlite_master " +
            "WHERE type='table' AND name NOT LIKE 'sqlite_%' " +
            "ORDER BY name;";

        var tables = new List<string>();
        using var reader = command.ExecuteReader();
        while (reader.Read())
        {
            if (!reader.IsDBNull(0))
            {
                tables.Add(reader.GetString(0));
            }
        }

        return tables;
    }

    private static long ReadTableRowCount(SqliteConnection connection, string tableName)
    {
        using var command = connection.CreateCommand();
        command.CommandText = $"SELECT COUNT(*) FROM \"{EscapeIdentifier(tableName)}\";";
        var scalar = command.ExecuteScalar();
        return scalar is long value ? value : Convert.ToInt64(scalar ?? 0);
    }

    private static List<string> ReadTableColumns(SqliteConnection connection, string tableName, int maxColumns)
    {
        using var command = connection.CreateCommand();
        command.CommandText = $"PRAGMA table_info(\"{EscapeIdentifier(tableName)}\");";
        var columns = new List<string>();
        using var reader = command.ExecuteReader();
        while (reader.Read() && columns.Count < maxColumns)
        {
            var name = reader.IsDBNull(1) ? "<unnamed>" : reader.GetString(1);
            var type = reader.IsDBNull(2) ? "<unknown>" : reader.GetString(2);
            columns.Add($"{name} ({type})");
        }

        return columns;
    }

    private static string EscapeIdentifier(string value)
    {
        return value.Replace("\"", "\"\"");
    }

    private IpkDecryptionResult GetOrDecryptCurrentIpk(string archivePath)
    {
        var fullPath = Path.GetFullPath(archivePath);
        if (_cachedIpkDecryption is not null &&
            string.Equals(_cachedIpkDecodePath, fullPath, StringComparison.OrdinalIgnoreCase))
        {
            return _cachedIpkDecryption;
        }

        _cachedIpkDecodePath = fullPath;
        _cachedIpkDecryption = IpkPayloadDecoder.Decrypt(fullPath);
        return _cachedIpkDecryption;
    }

    private void SetPreviewHint(string text)
    {
        if (_previewImage.Source is IDisposable disposable)
        {
            disposable.Dispose();
        }

        _previewImage.Source = null;
        _previewTextScrollViewer.IsVisible = false;
        _previewTextBlock.Text = string.Empty;
        _previewHintTextBlock.IsVisible = true;
        _previewHintTextBlock.Text = text;
    }

    private void SetPreviewText(string text)
    {
        if (_previewImage.Source is IDisposable disposable)
        {
            disposable.Dispose();
        }

        _previewImage.Source = null;
        _previewHintTextBlock.IsVisible = false;
        _previewHintTextBlock.Text = string.Empty;
        _previewTextScrollViewer.IsVisible = true;
        _previewTextBlock.Text = text;
    }

    private void SetPreviewImage(Bitmap bitmap)
    {
        if (_previewImage.Source is IDisposable disposable)
        {
            disposable.Dispose();
        }

        _previewImage.Source = bitmap;
        _previewTextScrollViewer.IsVisible = false;
        _previewTextBlock.Text = string.Empty;
        _previewHintTextBlock.IsVisible = false;
        _previewHintTextBlock.Text = string.Empty;
    }

    private sealed class ExplorerNode
    {
        public required string Name { get; init; }
        public required string FullPath { get; init; }
        public bool IsDirectory { get; set; }
        public ArchiveEntryInfo? Entry { get; set; }
        public Dictionary<string, ExplorerNode> ChildrenMap { get; } =
            new(StringComparer.OrdinalIgnoreCase);
        public ObservableCollection<ExplorerNode> Children { get; } = [];
    }
}
