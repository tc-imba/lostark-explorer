using System.Text;

namespace LostArk.Archive.Core.NameObfuscation;

public static class LostArkNameDeobfuscator
{
    private static readonly (string Key, char Value, int PositionMod4)[] OptionalKeyTable =
    [
        ("QP", 'Q', 0), ("QD", 'Q', 1), ("QW", 'Q', 2), ("Q4", 'Q', 3),
        ("QL", '-', 0), ("QB", '-', 1), ("QO", '-', 2), ("Q5", '-', 3),
        ("QC", '_', 0), ("QN", '_', 1), ("QT", '_', 2), ("Q9", '_', 3),
        ("XU", 'X', 0), ("XN", 'X', 1), ("XH", 'X', 2), ("X3", 'X', 3),
        ("XW", '!', 0), ("XS", '!', 1), ("XZ", '!', 2), ("X0", '!', 3),
    ];

    public static bool LooksObfuscated(string source)
    {
        if (string.IsNullOrWhiteSpace(source))
        {
            return false;
        }

        var text = RemoveWhitespace(source.Trim());
        if (text.Length < 20)
        {
            return false;
        }

        var hasDigit = false;
        foreach (var c in text)
        {
            if (char.IsDigit(c))
            {
                hasDigit = true;
                continue;
            }

            if (c is >= 'A' and <= 'Z')
            {
                continue;
            }

            if (c is >= 'a' and <= 'z')
            {
                continue;
            }

            return false;
        }

        return hasDigit;
    }

    public static string Deobfuscate(string source)
    {
        if (string.IsNullOrWhiteSpace(source))
        {
            return source;
        }

        var compact = RemoveWhitespace(source);
        if (string.IsNullOrWhiteSpace(compact))
        {
            return source;
        }

        var normalized = compact.ToUpperInvariant();
        var result = new StringBuilder(normalized.Length);
        foreach (var c in normalized)
        {
            var x = (int)c;
            if (c is >= '0' and <= '9')
            {
                x += 43;
            }

            var mapped = (31 * (x - normalized.Length - 65) % 36 + 36) % 36 + 65;
            if (mapped >= 91)
            {
                mapped -= 43;
            }

            result.Append((char)mapped);
        }

        var cleaned = ApplyOptionalSubstitutions(result.ToString());
        var bang = cleaned.IndexOf('!');
        return bang >= 0 ? cleaned[..bang] : cleaned;
    }

    public static bool TryDeobfuscateWithAffix(string source, out string decoded)
    {
        decoded = source;
        if (string.IsNullOrWhiteSpace(source))
        {
            return false;
        }

        if (LooksObfuscated(source))
        {
            decoded = Deobfuscate(source);
            return true;
        }

        var affixStart = source.IndexOf('.');
        if (affixStart <= 0)
        {
            return false;
        }

        var stem = source[..affixStart].TrimEnd();
        if (!LooksObfuscated(stem))
        {
            return false;
        }

        decoded = Deobfuscate(stem) + source[affixStart..];
        return true;
    }

    private static string ApplyOptionalSubstitutions(string source)
    {
        var output = new StringBuilder(source.Length);
        var i = 0;
        while (i < source.Length)
        {
            var matched = false;
            foreach (var (key, value, positionMod4) in OptionalKeyTable)
            {
                if (i % 4 != positionMod4)
                {
                    continue;
                }

                if (!source.AsSpan(i).StartsWith(key, StringComparison.Ordinal))
                {
                    continue;
                }

                output.Append(value);
                i += key.Length;
                matched = true;
                break;
            }

            if (matched)
            {
                continue;
            }

            output.Append(source[i]);
            i++;
        }

        return output.ToString();
    }

    private static string RemoveWhitespace(string source)
    {
        if (string.IsNullOrEmpty(source))
        {
            return source;
        }

        StringBuilder? output = null;
        for (var i = 0; i < source.Length; i++)
        {
            var ch = source[i];
            if (!char.IsWhiteSpace(ch))
            {
                output?.Append(ch);
                continue;
            }

            output ??= new StringBuilder(source.Length);
            if (output.Length == 0 && i > 0)
            {
                output.Append(source.AsSpan(0, i));
            }
        }

        return output is null ? source : output.ToString();
    }
}
