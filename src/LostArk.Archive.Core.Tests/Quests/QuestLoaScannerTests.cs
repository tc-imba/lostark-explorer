using System.Buffers.Binary;
using System.Text;
using LostArk.Archive.Core.Quests;
using Xunit;

namespace LostArk.Archive.Core.Tests.Quests;

public sealed class QuestLoaScannerTests
{
    [Fact]
    public void Scan_extracts_unique_sorted_keys_and_tail_references()
    {
        using var fixture = new LoaFixture(1001001);
        fixture.WriteAscii(32, "que.1001001.title");
        fixture.WriteAscii(80, "que.1001001.talk_02");
        fixture.WriteAscii(130, "que.1001001.title");
        fixture.WriteAscii(180, "que.9999999.title");
        fixture.WriteAscii(230, "CEFQuestSeq_StageEnd");
        fixture.WriteInt32(420, 1001002);
        fixture.WriteInt32(440, 1001003);
        fixture.WriteInt32(460, 1001001);
        fixture.Save();

        var result = QuestLoaScanner.Scan(
            fixture.Path,
            new HashSet<int> { 1001001, 1001002, 1001003 });

        Assert.Equal(1001001, result.QuestId);
        Assert.Equal(
            ["que.1001001.talk_02", "que.1001001.title"],
            result.ExplicitLocalizationKeys);
        Assert.Equal([1001002, 1001003], result.ReferencedQuestIds);
    }

    [Fact]
    public void Scan_rejects_filename_and_payload_id_mismatch()
    {
        using var fixture = new LoaFixture(1001001, fileQuestId: 1001002);
        fixture.Save();

        var error = Assert.Throws<InvalidDataException>(
            () => QuestLoaScanner.Scan(fixture.Path, new HashSet<int> { 1001001, 1001002 }));

        Assert.Contains("1001001", error.Message, StringComparison.Ordinal);
        Assert.Contains("1001002", error.Message, StringComparison.Ordinal);
    }

    [Fact]
    public void Scan_rejects_payloads_too_short_for_a_quest_id()
    {
        var path = System.IO.Path.Combine(System.IO.Path.GetTempPath(), $"1001001-{Guid.NewGuid():N}.loa");
        File.WriteAllBytes(path, new byte[8]);
        try
        {
            Assert.Throws<InvalidDataException>(
                () => QuestLoaScanner.Scan(path, new HashSet<int> { 1001001 }));
        }
        finally
        {
            File.Delete(path);
        }
    }

    private sealed class LoaFixture : IDisposable
    {
        private readonly byte[] _payload = new byte[500];

        public LoaFixture(int payloadQuestId, int? fileQuestId = null)
        {
            Path = System.IO.Path.Combine(
                System.IO.Path.GetTempPath(),
                $"{fileQuestId ?? payloadQuestId}.loa");
            WriteInt32(8, payloadQuestId);
        }

        public string Path { get; }

        public void WriteAscii(int offset, string value)
        {
            Encoding.ASCII.GetBytes(value).CopyTo(_payload, offset);
        }

        public void WriteInt32(int offset, int value)
        {
            BinaryPrimitives.WriteInt32LittleEndian(_payload.AsSpan(offset, sizeof(int)), value);
        }

        public void Save()
        {
            File.WriteAllBytes(Path, _payload);
        }

        public void Dispose()
        {
            File.Delete(Path);
        }
    }
}
