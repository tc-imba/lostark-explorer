namespace LostArk.Archive.Core.Ipk;

internal static class IpkRegionKeyCatalog
{
    public static IReadOnlyList<IpkRegionKey> All { get; } =
    [
        new("NAEU", [0xE2, 0xC8, 0x4E, 0x1B, 0x78, 0xC7]),
        new("CN", [0xD7, 0x48, 0xB1, 0x22, 0x11, 0x44]),
        new("KR", [0x2A, 0x4E, 0x21, 0xE6, 0x10, 0x8A])
    ];

    public static byte[] ResolveKey(string region)
    {
        foreach (var candidate in All)
        {
            if (string.Equals(candidate.Name, region, StringComparison.OrdinalIgnoreCase))
            {
                return candidate.Key;
            }
        }

        throw new InvalidOperationException($"Unknown IPK region key '{region}'.");
    }

    internal readonly record struct IpkRegionKey(string Name, byte[] Key);
}
