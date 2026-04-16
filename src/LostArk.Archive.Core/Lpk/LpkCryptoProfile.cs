namespace LostArk.Archive.Core.Lpk;

internal enum LpkDbCryptoMode
{
    DerivedFromBase,
    FixedAesKey
}

internal sealed class LpkCryptoProfile
{
    public LpkCryptoProfile(
        string name,
        string blowfishKey,
        string dbKeyHex,
        LpkDbCryptoMode dbCryptoMode)
    {
        if (string.IsNullOrWhiteSpace(name))
        {
            throw new ArgumentException("Profile name is required.", nameof(name));
        }

        if (string.IsNullOrWhiteSpace(blowfishKey))
        {
            throw new ArgumentException("Blowfish key is required.", nameof(blowfishKey));
        }

        if (string.IsNullOrWhiteSpace(dbKeyHex))
        {
            throw new ArgumentException("DB key hex is required.", nameof(dbKeyHex));
        }

        var dbKeyBytes = Convert.FromHexString(dbKeyHex);
        if (dbKeyBytes.Length != 16)
        {
            throw new ArgumentException("DB key hex must decode to 16 bytes.", nameof(dbKeyHex));
        }

        Name = name;
        BlowfishKey = blowfishKey;
        DbKeyHex = dbKeyHex;
        DbCryptoMode = dbCryptoMode;
        DbKeyBytes = dbKeyBytes;
    }

    public string Name { get; }

    public string BlowfishKey { get; }

    public string DbKeyHex { get; }

    public LpkDbCryptoMode DbCryptoMode { get; }

    public byte[] DbKeyBytes { get; }
}

internal static class LpkCryptoProfiles
{
    public static LpkCryptoProfile Default { get; } = new(
        name: "NAEU",
        blowfishKey: "83657ea6ffa1e671375c689a2e99a598",
        dbKeyHex: "1069d88738c5c75f82b44a1f0a382768",
        dbCryptoMode: LpkDbCryptoMode.DerivedFromBase);

    public static LpkCryptoProfile Kr { get; } = new(
        name: "KR",
        blowfishKey: "e3235b518eb04c8ef81b938839f2fea7",
        dbKeyHex: "b5c3862e3e51b8863090694c528cb396",
        dbCryptoMode: LpkDbCryptoMode.DerivedFromBase);

    public static LpkCryptoProfile Cn { get; } = new(
        name: "CN",
        blowfishKey: "a2e587d2fac8d6836cad3fd144f0cf2b",
        dbKeyHex: "c7db380e7d8d9e4771c7eaf5b1f3a78c",
        dbCryptoMode: LpkDbCryptoMode.DerivedFromBase);

    public static IReadOnlyList<LpkCryptoProfile> All { get; } =
    [
        Default,
        Kr,
        Cn
    ];

    public static LpkCryptoProfile? FindByBlowfishKey(string blowfishKey)
    {
        foreach (var profile in All)
        {
            if (string.Equals(profile.BlowfishKey, blowfishKey, StringComparison.OrdinalIgnoreCase))
            {
                return profile;
            }
        }

        return null;
    }
}

internal static class LpkCryptoProfileResolver
{
    private static readonly object CacheGate = new();
    private static readonly Dictionary<string, CachedProfile> Cache = new(StringComparer.OrdinalIgnoreCase);

    public static LpkCryptoProfile Resolve(string archivePath, string? blowfishKey = null)
    {
        if (string.IsNullOrWhiteSpace(archivePath))
        {
            throw new ArgumentException("Archive path is required.", nameof(archivePath));
        }

        if (!string.IsNullOrWhiteSpace(blowfishKey))
        {
            return LpkCryptoProfiles.FindByBlowfishKey(blowfishKey) ??
                   new LpkCryptoProfile(
                       name: "Custom",
                       blowfishKey: blowfishKey,
                       dbKeyHex: LpkCryptoProfiles.Default.DbKeyHex,
                       dbCryptoMode: LpkCryptoProfiles.Default.DbCryptoMode);
        }

        var fullPath = Path.GetFullPath(archivePath);
        var fingerprint = CachedProfileFingerprint.FromFile(fullPath);

        lock (CacheGate)
        {
            if (Cache.TryGetValue(fullPath, out var cached) && cached.Fingerprint == fingerprint)
            {
                return cached.Profile;
            }
        }

        foreach (var profile in LpkCryptoProfiles.All)
        {
            if (!LpkArchiveInspector.CanReadWithBlowfishKey(fullPath, profile.BlowfishKey))
            {
                continue;
            }

            lock (CacheGate)
            {
                Cache[fullPath] = new CachedProfile(fingerprint, profile);
            }

            return profile;
        }

        throw new InvalidDataException(
            "No known LPK crypto profile matched this archive. " +
            "If this is a different Lost Ark build, add its Blowfish/DB keys.");
    }

    private readonly record struct CachedProfileFingerprint(long Length, DateTime LastWriteTimeUtc)
    {
        public static CachedProfileFingerprint FromFile(string path)
        {
            var info = new FileInfo(path);
            return new CachedProfileFingerprint(info.Length, info.LastWriteTimeUtc);
        }
    }

    private sealed record CachedProfile(CachedProfileFingerprint Fingerprint, LpkCryptoProfile Profile);
}
