using System.Buffers.Binary;

namespace TeamsMediaBot;

/// <summary>
/// TAUD binary frame (little-endian): magic "TAUD", version=1, flags, uint32 msi, uint64 ts ms (unix),
/// uint16 payload_len, payload (PCM16 16 kHz mono). Header = 20 bytes.
/// </summary>
public static class TaudFrame
{
    public const int HeaderSize = 20;
    public const byte Version = 1;
    public const byte FlagSpeech = 0x01;
    public const int MaxPayload = ushort.MaxValue;
    private static readonly byte[] Magic = { 0x54, 0x41, 0x55, 0x44 };

    public static byte[] Build(uint msi, long unixMs, ReadOnlySpan<byte> pcm, bool speech = false)
    {
        if (pcm.Length > MaxPayload) throw new ArgumentException("payload too large", nameof(pcm));
        var buf = new byte[HeaderSize + pcm.Length];
        Magic.CopyTo(buf, 0);
        buf[4] = Version;
        buf[5] = speech ? FlagSpeech : (byte)0;
        BinaryPrimitives.WriteUInt32LittleEndian(buf.AsSpan(6, 4), msi);
        BinaryPrimitives.WriteUInt64LittleEndian(buf.AsSpan(10, 8), (ulong)unixMs);
        BinaryPrimitives.WriteUInt16LittleEndian(buf.AsSpan(18, 2), (ushort)pcm.Length);
        pcm.CopyTo(buf.AsSpan(HeaderSize));
        return buf;
    }

    public readonly record struct Parsed(byte Version, byte Flags, uint Msi, long UnixMs, byte[] Payload);

    public static bool TryParse(ReadOnlySpan<byte> frame, out Parsed parsed)
    {
        parsed = default;
        if (frame.Length < HeaderSize) return false;
        if (!frame[..4].SequenceEqual(Magic)) return false;
        if (frame[4] != Version) return false;
        int len = BinaryPrimitives.ReadUInt16LittleEndian(frame.Slice(18, 2));
        if (frame.Length != HeaderSize + len) return false;
        parsed = new Parsed(
            frame[4], frame[5],
            BinaryPrimitives.ReadUInt32LittleEndian(frame.Slice(6, 4)),
            (long)BinaryPrimitives.ReadUInt64LittleEndian(frame.Slice(10, 8)),
            frame.Slice(HeaderSize, len).ToArray());
        return true;
    }
}
