namespace LostArk.Archive.Core.Quests;

public static class QuestMainStoryResolver
{
    public static QuestMainStoryResolution Resolve(
        IReadOnlyList<QuestLoaInfo> quests,
        IReadOnlyList<QuestMainGroup> groups)
    {
        ArgumentNullException.ThrowIfNull(quests);
        ArgumentNullException.ThrowIfNull(groups);

        var questIds = quests.Select(quest => quest.QuestId).ToHashSet();
        var graph = questIds.ToDictionary(id => id, _ => new SortedSet<int>());
        foreach (var quest in quests)
        {
            foreach (var reference in quest.ReferencedQuestIds)
            {
                if (!questIds.Contains(reference))
                {
                    continue;
                }

                graph[quest.QuestId].Add(reference);
            }
        }

        var memberships = new Dictionary<int, SortedSet<int>>();
        var warnings = new List<string>();
        foreach (var group in groups.OrderBy(group => group.GroupId))
        {
            var firstExists = questIds.Contains(group.FirstQuestId);
            var lastExists = questIds.Contains(group.LastQuestId);
            if (!firstExists || !lastExists)
            {
                if (firstExists)
                {
                    AddMembership(memberships, group.FirstQuestId, group.GroupId);
                }

                if (lastExists)
                {
                    AddMembership(memberships, group.LastQuestId, group.GroupId);
                }

                warnings.Add(
                    $"Main group {group.GroupId} has a missing endpoint " +
                    $"({group.FirstQuestId} -> {group.LastQuestId}).");
                continue;
            }

            var path = FindShortestPath(graph, group.FirstQuestId, group.LastQuestId);
            if (path.Count == 0)
            {
                AddMembership(memberships, group.FirstQuestId, group.GroupId);
                AddMembership(memberships, group.LastQuestId, group.GroupId);
                warnings.Add(
                    $"No quest-reference path found for main group {group.GroupId} " +
                    $"({group.FirstQuestId} -> {group.LastQuestId}); endpoints retained.");
                continue;
            }

            foreach (var questId in path)
            {
                AddMembership(memberships, questId, group.GroupId);
            }
        }

        var result = memberships
            .OrderBy(pair => pair.Key)
            .ToDictionary(
                pair => pair.Key,
                pair => (IReadOnlyList<int>)pair.Value.ToArray());
        return new QuestMainStoryResolution(result, warnings);
    }

    private static IReadOnlyList<int> FindShortestPath(
        IReadOnlyDictionary<int, SortedSet<int>> graph,
        int start,
        int target)
    {
        var queue = new Queue<int>();
        var previous = new Dictionary<int, int?> { [start] = null };
        queue.Enqueue(start);

        while (queue.Count > 0 && !previous.ContainsKey(target))
        {
            var current = queue.Dequeue();
            foreach (var neighbor in graph[current])
            {
                if (previous.ContainsKey(neighbor))
                {
                    continue;
                }

                previous[neighbor] = current;
                queue.Enqueue(neighbor);
            }
        }

        if (!previous.ContainsKey(target))
        {
            return [];
        }

        var path = new List<int>();
        int? cursor = target;
        while (cursor.HasValue)
        {
            path.Add(cursor.Value);
            cursor = previous[cursor.Value];
        }

        path.Reverse();
        return path;
    }

    private static void AddMembership(
        Dictionary<int, SortedSet<int>> memberships,
        int questId,
        int groupId)
    {
        if (!memberships.TryGetValue(questId, out var groupIds))
        {
            groupIds = [];
            memberships.Add(questId, groupIds);
        }

        groupIds.Add(groupId);
    }
}
