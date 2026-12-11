using TeamsMediaBot;
using Xunit;

public class TaudFrameTests
{
    [Fact]
    public void RoundTrip()
    {
        var pcm = Enumerable.Range(0, 640).Select(i => (byte)i).ToArray();
        var f = TaudFrame.Build(0xDEADBEEF, 1_700_000_000_123, pcm, speech: true);
        Assert.Equal(20 + 640, f.Length);
        Assert.Equal(new byte[] { 0x54, 0x41, 0x55, 0x44, 1, 1 }, f[..6]);
        Assert.Equal(new byte[] { 0xEF, 0xBE, 0xAD, 0xDE }, f[6..10]); // little-endian msi
        Assert.Equal(new byte[] { 0x80, 0x02 }, f[18..20]);            // 640 LE
        Assert.True(TaudFrame.TryParse(f, out var p));
        Assert.Equal(0xDEADBEEFu, p.Msi);
        Assert.Equal(1_700_000_000_123, p.UnixMs);
        Assert.Equal(1, p.Flags);
        Assert.Equal(pcm, p.Payload);
    }

    [Fact]
    public void Malformed()
    {
        var f = TaudFrame.Build(1, 2, new byte[640]);
        Assert.False(TaudFrame.TryParse(f[..10], out _));
        Assert.False(TaudFrame.TryParse(f[..^1], out _));
        var bad = (byte[])f.Clone(); bad[0] = 0; Assert.False(TaudFrame.TryParse(bad, out _));
        var ver = (byte[])f.Clone(); ver[4] = 2; Assert.False(TaudFrame.TryParse(ver, out _));
    }
}

public class JoinUrlParserTests
{
    const string Tid = "11111111-2222-3333-4444-555555555555";
    const string Oid = "66666666-7777-8888-9999-000000000000";
    static string Url(string thread = "19%3ameeting_ABC123%40thread.v2") =>
        $"https://teams.microsoft.com/l/meetup-join/{thread}/1700000000000?context=%7b%22Tid%22%3a%22{Tid}%22%2c%22Oid%22%3a%22{Oid}%22%7d";

    [Fact]
    public void Valid()
    {
        Assert.True(JoinUrlParser.TryParse(Url(), out var i, out _));
        Assert.Equal("19:meeting_ABC123@thread.v2", i!.ThreadId);
        Assert.Equal("1700000000000", i.MessageId);
        Assert.Equal(Tid, i.TenantId);
        Assert.Equal(Oid, i.OrganizerAadId);
    }

    [Theory]
    [InlineData("")]
    [InlineData("not a url")]
    [InlineData("http://teams.microsoft.com/l/meetup-join/19%3ax%40thread.v2/1?context=%7b%7d")]
    [InlineData("https://evil.example.com/l/meetup-join/19%3ax%40thread.v2/1?context=%7b%7d")]
    [InlineData("https://teams.microsoft.com/meet/123456?p=abc")]
    [InlineData("https://teams.microsoft.com/l/meetup-join/19%3ax%40thread.v2/1")]
    [InlineData("https://teams.microsoft.com/l/meetup-join/19%3ax%40thread.v2/1?context=%7b%22Tid%22%3a%22x%22%7d")]
    public void Invalid(string url) => Assert.False(JoinUrlParser.TryParse(url, out _, out var err) || err == null);
}

public class ClassifierTests
{
    const string Home = "t-home";
    [Fact] public void Internal() => Assert.Equal(("internal", "u1"), ParticipantClassifier.Classify("u1", "aadUser", Home, Home, false));
    [Fact] public void OtherTenantIsGuest() => Assert.Equal(("guest", "u1"), ParticipantClassifier.Classify("u1", "aadUser", "other", Home, false));
    [Fact] public void Anonymous() => Assert.Equal(("anonymous", null), ParticipantClassifier.Classify("x", "anonymousGuest", null, Home, false));
    [Fact] public void AppSkipped() => Assert.Null(ParticipantClassifier.Classify(null, null, null, Home, true).Kind);
}
