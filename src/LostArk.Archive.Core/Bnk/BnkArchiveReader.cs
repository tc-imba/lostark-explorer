using System.Buffers.Binary;
using System.Text;
using LostArk.Archive.Core.Archives;

namespace LostArk.Archive.Core.Bnk;

internal static class BnkArchiveReader
{
    public static BnkArchiveDocument Read(string archivePath)
    {
        if (string.IsNullOrWhiteSpace(archivePath))
        {
            throw new ArgumentException("Archive path is required.", nameof(archivePath));
        }

        if (!File.Exists(archivePath))
        {
            throw new FileNotFoundException("Archive file not found.", archivePath);
        }

        var fullPath = Path.GetFullPath(archivePath);
        var source = File.ReadAllBytes(fullPath);
        if (!LostArkWwiseAudioCodec.TryDecryptBnk(
                source,
                out var decrypted,
                out var profileName,
                out var wasEncrypted,
                out var decryptError))
        {
            throw new InvalidDataException(decryptError);
        }

        var sections = ReadSections(decrypted);
        if (sections.Count == 0 || !string.Equals(sections[0].Id, "BKHD", StringComparison.Ordinal))
        {
            throw new InvalidDataException("BNK does not start with a BKHD section.");
        }

        var header = sections[0];
        if (header.Size < 8)
        {
            throw new InvalidDataException("BKHD section is too small.");
        }

        var version = ReadUInt32(decrypted, header.DataOffset);
        var soundBankId = ReadUInt32(decrypted, header.DataOffset + 4);

        BnkSectionInfo? didx = null;
        BnkSectionInfo? data = null;
        foreach (var section in sections)
        {
            if (didx is null && string.Equals(section.Id, "DIDX", StringComparison.Ordinal))
            {
                didx = section;
                continue;
            }

            if (data is null && string.Equals(section.Id, "DATA", StringComparison.Ordinal))
            {
                data = section;
            }
        }

        var entries = ParseEntries(decrypted, didx, data);

        return new BnkArchiveDocument(
            ArchivePath: fullPath,
            ArchiveSize: new FileInfo(fullPath).Length,
            DecryptedBytes: decrypted,
            WasEncrypted: wasEncrypted,
            DecryptProfile: profileName,
            Version: version,
            SoundBankId: soundBankId,
            Sections: sections,
            Entries: entries);
    }

    private static List<BnkSectionInfo> ReadSections(byte[] decrypted)
    {
        var sections = new List<BnkSectionInfo>();
        var offset = 0;
        while (offset < decrypted.Length)
        {
            var remaining = decrypted.Length - offset;
            if (remaining < 8)
            {
                for (var i = offset; i < decrypted.Length; i++)
                {
                    if (decrypted[i] != 0)
                    {
                        throw new InvalidDataException(
                            $"Unexpected trailing BNK bytes at offset 0x{offset:x}.");
                    }
                }

                break;
            }

            var id = Encoding.ASCII.GetString(decrypted, offset, 4);
            var size = checked((int)ReadUInt32(decrypted, offset + 4));
            var dataOffset = checked(offset + 8);
            var endOffset = checked(dataOffset + size);
            if (endOffset > decrypted.Length)
            {
                throw new InvalidDataException(
                    $"BNK section {id} overruns file bounds: end 0x{endOffset:x}, size {decrypted.Length}.");
            }

            sections.Add(new BnkSectionInfo(
                Id: id,
                Offset: offset,
                DataOffset: dataOffset,
                Size: size));
            offset = endOffset;
        }

        return sections;
    }

    private static IReadOnlyList<BnkEmbeddedWem> ParseEntries(
        byte[] decrypted,
        BnkSectionInfo? didx,
        BnkSectionInfo? data)
    {
        if (didx is null || data is null)
        {
            return [];
        }

        if (didx.Size % 12 != 0)
        {
            throw new InvalidDataException(
                $"DIDX section size {didx.Size} is not divisible by 12.");
        }

        var entries = new List<BnkEmbeddedWem>(didx.Size / 12);
        for (var index = 0; index < didx.Size / 12; index++)
        {
            var cursor = didx.DataOffset + (index * 12);
            var wemId = ReadUInt32(decrypted, cursor);
            var relativeOffset = checked((int)ReadUInt32(decrypted, cursor + 4));
            var size = checked((int)ReadUInt32(decrypted, cursor + 8));

            var endOffset = checked(relativeOffset + size);
            if (relativeOffset < 0 || size < 0 || endOffset > data.Size)
            {
                throw new InvalidDataException(
                    $"DIDX entry {index} (0x{wemId:x8}) points outside DATA bounds.");
            }

            var absoluteOffset = checked(data.DataOffset + relativeOffset);
            var archiveEntry = new ArchiveEntryInfo(
                Index: index,
                FullPath: $"wem/{index:D4}_{wemId:x8}.wem",
                Offset: absoluteOffset,
                StoredSize: checked((uint)size),
                PackedSize: checked((uint)size),
                UnpackedSize: checked((uint)size),
                Unknown0: wemId,
                Kind: "WEM");

            entries.Add(new BnkEmbeddedWem(
                Index: index,
                WemId: wemId,
                AbsoluteOffset: absoluteOffset,
                RelativeOffset: relativeOffset,
                Size: size,
                ArchiveEntry: archiveEntry));
        }

        return entries;
    }

    private static uint ReadUInt32(byte[] buffer, int offset)
    {
        return BinaryPrimitives.ReadUInt32LittleEndian(buffer.AsSpan(offset, sizeof(uint)));
    }
}

internal sealed record BnkArchiveDocument(
    string ArchivePath,
    long ArchiveSize,
    byte[] DecryptedBytes,
    bool WasEncrypted,
    string DecryptProfile,
    uint Version,
    uint SoundBankId,
    IReadOnlyList<BnkSectionInfo> Sections,
    IReadOnlyList<BnkEmbeddedWem> Entries);

internal sealed record BnkSectionInfo(
    string Id,
    int Offset,
    int DataOffset,
    int Size);

internal sealed record BnkEmbeddedWem(
    int Index,
    uint WemId,
    int AbsoluteOffset,
    int RelativeOffset,
    int Size,
    ArchiveEntryInfo ArchiveEntry);
