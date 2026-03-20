using System.Buffers.Binary;

namespace LostArk.Archive.Core.Lpk;

public static class LpkArchiveReader
{
    public const int EntrySize = 528;
    public const int HeaderPaddingSize = 8;

    public static LpkArchiveHeader ReadHeader(string archivePath)
    {
        if (string.IsNullOrWhiteSpace(archivePath))
        {
            throw new ArgumentException("Archive path is required.", nameof(archivePath));
        }

        using var stream = File.OpenRead(archivePath);
        return ReadHeader(stream);
    }

    public static LpkArchiveHeader ReadHeader(Stream archiveStream)
    {
        if (archiveStream is null)
        {
            throw new ArgumentNullException(nameof(archiveStream));
        }

        if (!archiveStream.CanRead)
        {
            throw new ArgumentException("Archive stream must be readable.", nameof(archiveStream));
        }

        if (!archiveStream.CanSeek)
        {
            throw new ArgumentException("Archive stream must be seekable.", nameof(archiveStream));
        }

        if (archiveStream.Length < sizeof(uint))
        {
            throw new InvalidDataException("Archive is too small to contain an LPK header.");
        }

        archiveStream.Seek(0, SeekOrigin.Begin);
        Span<byte> headerBytes = stackalloc byte[sizeof(uint)];
        var read = archiveStream.Read(headerBytes);
        if (read != sizeof(uint))
        {
            throw new InvalidDataException("Failed to read LPK header file count.");
        }

        var fileCount = BinaryPrimitives.ReadUInt32LittleEndian(headerBytes);
        var indexSize = checked((long)fileCount * EntrySize);
        var payloadOffset = checked(indexSize + HeaderPaddingSize);
        var archiveSize = archiveStream.Length;

        if (payloadOffset > archiveSize)
        {
            throw new InvalidDataException(
                $"Computed payload offset ({payloadOffset}) is outside archive size ({archiveSize}).");
        }

        return new LpkArchiveHeader(
            FileCount: fileCount,
            IndexSize: indexSize,
            PayloadOffset: payloadOffset,
            ArchiveSize: archiveSize);
    }
}
