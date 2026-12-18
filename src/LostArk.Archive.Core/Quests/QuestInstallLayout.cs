namespace LostArk.Archive.Core.Quests;

public sealed record QuestInstallLayout(
    string EfGameRoot,
    string QuestDirectory,
    string GameMsgDatabasePath,
    string QuestMainGroupDatabasePath)
{
    public static QuestInstallLayout Resolve(string gameRootOrEfGame)
    {
        if (string.IsNullOrWhiteSpace(gameRootOrEfGame))
        {
            throw new ArgumentException("A game root or EFGame directory is required.", nameof(gameRootOrEfGame));
        }

        var input = Path.TrimEndingDirectorySeparator(Path.GetFullPath(gameRootOrEfGame));
        if (!Directory.Exists(input))
        {
            throw new DirectoryNotFoundException($"Game directory not found: {input}");
        }

        var efGameRoot = string.Equals(Path.GetFileName(input), "EFGame", StringComparison.OrdinalIgnoreCase)
            ? input
            : Path.Combine(input, "EFGame");
        if (!Directory.Exists(efGameRoot))
        {
            throw new DirectoryNotFoundException($"EFGame directory not found: {efGameRoot}");
        }

        var questDirectory = Path.Combine(efGameRoot, "data1", "Common_Extra", "XMLData", "Quest");
        if (!Directory.Exists(questDirectory))
        {
            throw new DirectoryNotFoundException($"Quest LOA directory not found: {questDirectory}");
        }

        var tableDirectory = Path.Combine(
            efGameRoot,
            "data2",
            "EFGame_Extra",
            "ClientData",
            "TableData");
        var gameMsgDatabasePath = Path.Combine(tableDirectory, "EFTable_GameMsg.db");
        if (!File.Exists(gameMsgDatabasePath))
        {
            throw new FileNotFoundException(
                $"Quest localization database EFTable_GameMsg.db not found: {gameMsgDatabasePath}",
                gameMsgDatabasePath);
        }

        var questMainGroupDatabasePath = Path.Combine(tableDirectory, "EFTable_QuestMainGroup.db");
        if (!File.Exists(questMainGroupDatabasePath))
        {
            throw new FileNotFoundException(
                $"Quest main-group database EFTable_QuestMainGroup.db not found: {questMainGroupDatabasePath}",
                questMainGroupDatabasePath);
        }

        return new QuestInstallLayout(
            efGameRoot,
            questDirectory,
            gameMsgDatabasePath,
            questMainGroupDatabasePath);
    }
}
