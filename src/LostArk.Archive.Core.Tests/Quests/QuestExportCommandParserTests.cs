using LostArk.Archive.Cli;
using LostArk.Archive.Core.Quests;
using Xunit;

namespace LostArk.Archive.Core.Tests.Quests;

public sealed class QuestExportCommandParserTests
{
    [Fact]
    public void TryParse_applies_defaults()
    {
        var parsed = QuestExportCommandParser.TryParse(
            ["quest-export", "D:\\game"],
            out var options,
            out var error);

        Assert.True(parsed, error);
        Assert.Equal("D:\\game", options.SourcePath);
        Assert.Equal(Path.GetFullPath("quest-export.json"), options.OutputPath);
        Assert.Equal(QuestLanguages.Both, options.Languages);
        Assert.Equal(QuestExportScope.All, options.Scope);
        Assert.True(options.Indented);
    }

    [Fact]
    public void TryParse_reads_all_supported_options()
    {
        var output = Path.Combine(Path.GetTempPath(), "quests.json");

        var parsed = QuestExportCommandParser.TryParse(
            [
                "quest-export", "D:\\game",
                "--output", output,
                "--language", "korean",
                "--scope", "main",
                "--compact"
            ],
            out var options,
            out var error);

        Assert.True(parsed, error);
        Assert.Equal(Path.GetFullPath(output), options.OutputPath);
        Assert.Equal(QuestLanguages.Korean, options.Languages);
        Assert.Equal(QuestExportScope.Main, options.Scope);
        Assert.False(options.Indented);
    }

    [Theory]
    [InlineData("--unknown", "value")]
    [InlineData("--language", "english")]
    [InlineData("--scope", "side")]
    public void TryParse_rejects_invalid_options(string option, string value)
    {
        var parsed = QuestExportCommandParser.TryParse(
            ["quest-export", "D:\\game", option, value],
            out _,
            out var error);

        Assert.False(parsed);
        Assert.False(string.IsNullOrWhiteSpace(error));
    }

    [Fact]
    public void TryParse_rejects_duplicate_options()
    {
        var parsed = QuestExportCommandParser.TryParse(
            ["quest-export", "D:\\game", "--scope", "all", "--scope", "main"],
            out _,
            out var error);

        Assert.False(parsed);
        Assert.Contains("once", error, StringComparison.OrdinalIgnoreCase);
    }
}
