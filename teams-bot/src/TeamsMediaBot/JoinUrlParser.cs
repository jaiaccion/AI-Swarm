using System.Text.Json;
using System.Web;

namespace TeamsMediaBot;

public sealed record JoinUrlInfo(string ThreadId, string MessageId, string TenantId, string OrganizerAadId);

/// <summary>
/// Parses https://teams.microsoft.com/l/meetup-join/{threadId}/{messageId}?context={"Tid":"..","Oid":".."}
/// (same logic as JoinInfo.ParseJoinURL in microsoft-graph-comms-samples). Short "/meet/" links are not
/// supported: they carry no thread id and must be resolved by the caller first.
/// </summary>
public static class JoinUrlParser
{
    public static bool TryParse(string? url, out JoinUrlInfo? info, out string? error)
    {
        info = null; error = null;
        if (string.IsNullOrWhiteSpace(url)) { error = "empty join url"; return false; }
        if (!Uri.TryCreate(url.Trim(), UriKind.Absolute, out var uri) ||
            (uri.Scheme != Uri.UriSchemeHttps))
        { error = "join url must be an absolute https url"; return false; }

        var host = uri.Host.ToLowerInvariant();
        if (!(host == "teams.microsoft.com" || host.EndsWith(".teams.microsoft.com") ||
              host == "teams.live.com" || host.EndsWith(".teams.cloud.microsoft") || host == "teams.cloud.microsoft"))
        { error = "not a Teams host"; return false; }

        var path = uri.AbsolutePath; // still percent-encoded
        var segs = path.Split('/', StringSplitOptions.RemoveEmptyEntries);
        int i = Array.FindIndex(segs, s => s.Equals("meetup-join", StringComparison.OrdinalIgnoreCase));
        if (i < 0 || segs.Length < i + 3)
        { error = "unsupported join url format (expected /l/meetup-join/<thread>/<message>)"; return false; }

        var threadId = Uri.UnescapeDataString(segs[i + 1]);
        var messageId = Uri.UnescapeDataString(segs[i + 2]);
        if (!threadId.StartsWith("19:", StringComparison.Ordinal) || !threadId.Contains('@'))
        { error = "invalid thread id"; return false; }

        var ctxRaw = HttpUtility.ParseQueryString(uri.Query)["context"];
        if (string.IsNullOrEmpty(ctxRaw)) { error = "missing context parameter"; return false; }
        string tid, oid;
        try
        {
            using var doc = JsonDocument.Parse(ctxRaw);
            tid = doc.RootElement.GetProperty("Tid").GetString() ?? "";
            oid = doc.RootElement.GetProperty("Oid").GetString() ?? "";
        }
        catch (Exception ex) when (ex is JsonException or KeyNotFoundException or InvalidOperationException)
        { error = "invalid context parameter"; return false; }
        if (!Guid.TryParse(tid, out _) || !Guid.TryParse(oid, out _))
        { error = "context must contain Tid and Oid guids"; return false; }

        info = new JoinUrlInfo(threadId, messageId, tid, oid);
        return true;
    }
}
