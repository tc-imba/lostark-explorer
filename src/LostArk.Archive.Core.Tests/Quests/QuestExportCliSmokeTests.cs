using LostArk.Archive.Cli;
using Xunit;

namespace LostArk.Archive.Core.Tests.Quests;

[Collection(nameof(ConsoleCollection))]
public sealed class QuestExportCliSmokeTests
{
    [Fact]
    public void Main_help_lists_quest_export_command()
    {
        var result = Invoke(["--help"]);

        Assert.Equal(0, result.ExitCode);
        Assert.Contains("quest-export", result.StandardOutput, StringComparison.Ordinal);
    }

    [Fact]
    public void Main_invalid_quest_option_returns_usage_error()
    {
        var result = Invoke(["quest-export", "D:\\game", "--language", "english"]);

        Assert.Equal(2, result.ExitCode);
        Assert.Contains("Invalid --language", result.StandardError, StringComparison.Ordinal);
    }

    [Fact]
    public void Main_exporter_failure_returns_runtime_error()
    {
        var missing = Path.Combine(Path.GetTempPath(), $"missing-game-{Guid.NewGuid():N}");

        var result = Invoke(["quest-export", missing]);

        Assert.Equal(1, result.ExitCode);
        Assert.Contains("Quest export failed", result.StandardError, StringComparison.Ordinal);
    }

    private static InvocationResult Invoke(string[] args)
    {
        var originalOut = Console.Out;
        var originalError = Console.Error;
        using var output = new StringWriter();
        using var error = new StringWriter();
        try
        {
            Console.SetOut(output);
            Console.SetError(error);
            var exitCode = Program.Main(args);
            return new InvocationResult(exitCode, output.ToString(), error.ToString());
        }
        finally
        {
            Console.SetOut(originalOut);
            Console.SetError(originalError);
        }
    }

    private sealed record InvocationResult(int ExitCode, string StandardOutput, string StandardError);
}

[CollectionDefinition(nameof(ConsoleCollection), DisableParallelization = true)]
public sealed class ConsoleCollection;
