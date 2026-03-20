using System.Text;
using Org.BouncyCastle.Crypto.Engines;
using Org.BouncyCastle.Crypto.Parameters;

namespace LostArk.Archive.Core.Lpk;

internal static class LpkBlowfishCodec
{
    public static byte[] Decrypt(byte[] input, string key)
    {
        return Transform(input, key, encrypt: false);
    }

    public static byte[] Encrypt(byte[] input, string key)
    {
        return Transform(input, key, encrypt: true);
    }

    private static byte[] Transform(byte[] input, string key, bool encrypt)
    {
        if (input.Length % 8 != 0)
        {
            throw new InvalidDataException(
                $"Blowfish input length must be a multiple of 8 bytes. Got {input.Length}.");
        }

        var keyBytes = Encoding.Latin1.GetBytes(key);
        var swapped = Swap32Blocks(input);
        var output = new byte[swapped.Length];

        var engine = new BlowfishEngine();
        engine.Init(encrypt, new KeyParameter(keyBytes));
        for (var offset = 0; offset < swapped.Length; offset += 8)
        {
            engine.ProcessBlock(swapped, offset, output, offset);
        }

        return Swap32Blocks(output);
    }

    private static byte[] Swap32Blocks(byte[] input)
    {
        if (input.Length % 4 != 0)
        {
            throw new InvalidDataException(
                $"swap32 requires a length multiple of 4 bytes. Got {input.Length}.");
        }

        var output = new byte[input.Length];
        for (var offset = 0; offset < input.Length; offset += 4)
        {
            output[offset] = input[offset + 3];
            output[offset + 1] = input[offset + 2];
            output[offset + 2] = input[offset + 1];
            output[offset + 3] = input[offset];
        }

        return output;
    }
}
