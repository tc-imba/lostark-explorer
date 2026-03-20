using System.Globalization;
using System.Text;

namespace LostArk.Archive.Core.Archives;

public enum PatchContentKind
{
    Unknown = 0,
    Png = 1,
    Jpeg = 2,
    Bk2 = 3,
    Text = 4,
    Ttf = 5,
    Otf = 6,
    Sqlite = 7
}

public static class PatchContentGuard
{
    private static readonly byte[] PngSignature = [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A];
    private static readonly byte[] JpegSignature = [0xFF, 0xD8, 0xFF];
    private static readonly byte[] SqliteSignature = Encoding.ASCII.GetBytes("SQLite format 3");
    private static readonly byte[] OtfSignature = Encoding.ASCII.GetBytes("OTTO");
    private static readonly byte[] TtfTrueSignature = Encoding.ASCII.GetBytes("true");
    private static readonly UTF8Encoding StrictUtf8 = new(encoderShouldEmitUTF8Identifier: false, throwOnInvalidBytes: true);

    public static PatchContentKind Detect(byte[] payload, string? pathHint)
    {
        return Detect(payload.AsSpan(), pathHint);
    }

    public static PatchContentKind Detect(ReadOnlySpan<byte> payload, string? pathHint)
    {
        var byHeader = DetectByHeader(payload);
        if (byHeader != PatchContentKind.Unknown)
        {
            return byHeader;
        }

        var byExtension = DetectByExtension(pathHint);
        if (byExtension != PatchContentKind.Unknown)
        {
            return byExtension;
        }

        return PatchContentKind.Unknown;
    }

    public static void EnsureCompatibleKinds(
        string targetPathHint,
        PatchContentKind targetKind,
        string replacementPathHint,
        PatchContentKind replacementKind)
    {
        if (targetKind == PatchContentKind.Unknown)
        {
            return;
        }

        if (replacementKind == targetKind)
        {
            return;
        }

        throw new InvalidDataException(
            $"Replacement content kind mismatch for '{targetPathHint}'. " +
            $"Expected {targetKind}, got {replacementKind} from '{replacementPathHint}'.");
    }

    private static PatchContentKind DetectByHeader(ReadOnlySpan<byte> payload)
    {
        if (payload.Length >= PngSignature.Length &&
            payload[..PngSignature.Length].SequenceEqual(PngSignature))
        {
            return PatchContentKind.Png;
        }

        if (payload.Length >= JpegSignature.Length &&
            payload[..JpegSignature.Length].SequenceEqual(JpegSignature))
        {
            return PatchContentKind.Jpeg;
        }

        if (payload.Length >= SqliteSignature.Length &&
            payload[..SqliteSignature.Length].SequenceEqual(SqliteSignature))
        {
            return PatchContentKind.Sqlite;
        }

        if (payload.Length >= OtfSignature.Length &&
            payload[..OtfSignature.Length].SequenceEqual(OtfSignature))
        {
            return PatchContentKind.Otf;
        }

        if (payload.Length >= 4)
        {
            if (payload[0] == 0x00 && payload[1] == 0x01 && payload[2] == 0x00 && payload[3] == 0x00)
            {
                return PatchContentKind.Ttf;
            }

            if (payload[..4].SequenceEqual(TtfTrueSignature))
            {
                return PatchContentKind.Ttf;
            }

            if ((payload[0] == (byte)'K' && payload[1] == (byte)'B' && payload[2] == (byte)'2') ||
                (payload[0] == (byte)'B' && payload[1] == (byte)'I' && payload[2] == (byte)'K'))
            {
                return PatchContentKind.Bk2;
            }
        }

        if (LooksLikeUtf8Text(payload))
        {
            return PatchContentKind.Text;
        }

        return PatchContentKind.Unknown;
    }

    private static PatchContentKind DetectByExtension(string? pathHint)
    {
        if (string.IsNullOrWhiteSpace(pathHint))
        {
            return PatchContentKind.Unknown;
        }

        var extension = Path.GetExtension(pathHint).ToLowerInvariant();
        return extension switch
        {
            ".png" => PatchContentKind.Png,
            ".jpg" => PatchContentKind.Jpeg,
            ".jpeg" => PatchContentKind.Jpeg,
            ".bk2" => PatchContentKind.Bk2,
            ".bik" => PatchContentKind.Bk2,
            ".ttf" => PatchContentKind.Ttf,
            ".otf" => PatchContentKind.Otf,
            ".db" => PatchContentKind.Sqlite,
            ".txt" => PatchContentKind.Text,
            ".xml" => PatchContentKind.Text,
            ".json" => PatchContentKind.Text,
            ".csv" => PatchContentKind.Text,
            ".ini" => PatchContentKind.Text,
            ".loa" => PatchContentKind.Text,
            _ => PatchContentKind.Unknown
        };
    }

    private static bool LooksLikeUtf8Text(ReadOnlySpan<byte> payload)
    {
        if (payload.Length < 8)
        {
            return false;
        }

        var probeLength = Math.Min(payload.Length, 512);
        var probe = payload[..probeLength];
        if (probe.IndexOf((byte)0) >= 0)
        {
            return false;
        }

        string text;
        try
        {
            text = StrictUtf8.GetString(probe.ToArray());
        }
        catch
        {
            return false;
        }

        if (string.IsNullOrWhiteSpace(text))
        {
            return false;
        }

        var usefulCount = 0;
        foreach (var ch in text)
        {
            if (ch is '\r' or '\n' or '\t')
            {
                usefulCount++;
                continue;
            }

            if (char.IsControl(ch))
            {
                return false;
            }

            if (char.IsLetterOrDigit(ch) || char.IsWhiteSpace(ch) || char.IsPunctuation(ch))
            {
                usefulCount++;
                continue;
            }

            if (char.GetUnicodeCategory(ch) == UnicodeCategory.OtherLetter)
            {
                usefulCount++;
            }
        }

        return usefulCount >= Math.Max(4, (text.Length * 6) / 10);
    }
}
