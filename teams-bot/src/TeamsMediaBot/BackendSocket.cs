using System.Net.WebSockets;
using System.Text;
using System.Text.Json;
using System.Threading.Channels;

namespace TeamsMediaBot;

/// <summary>One outbound WebSocket per call to the backend. Bounded queue (drop oldest), reconnect with backoff, roster replay.</summary>
public sealed class BackendSocket : IAsyncDisposable
{
    private readonly Uri _uri;
    private readonly string _secret;
    private readonly Func<IReadOnlyList<string>> _rosterSnapshot; // hello + participants + recording JSON lines
    private readonly ILogger _log;
    private readonly Channel<(bool Text, byte[] Data)> _queue =
        Channel.CreateBounded<(bool, byte[])>(new BoundedChannelOptions(500) { FullMode = BoundedChannelFullMode.DropOldest, SingleReader = true });
    private readonly CancellationTokenSource _cts = new();
    private Task? _pump;
    private static readonly int[] BackoffSeconds = { 1, 2, 5, 10 };

    public BackendSocket(string backendWsUrl, string interviewId, string secret,
        Func<IReadOnlyList<string>> rosterSnapshot, ILogger log)
    {
        var url = backendWsUrl.Replace("{iid}", Uri.EscapeDataString(interviewId));
        url += (url.Contains('?') ? "&" : "?") + "secret=" + Uri.EscapeDataString(secret);
        _uri = new Uri(url);
        _secret = secret;
        _rosterSnapshot = rosterSnapshot;
        _log = log;
    }

    public void Start() => _pump = Task.Run(RunAsync);

    public void SendText(string json) => _queue.Writer.TryWrite((true, Encoding.UTF8.GetBytes(json)));
    public void SendBinary(byte[] frame) => _queue.Writer.TryWrite((false, frame));

    private async Task RunAsync()
    {
        int attempt = 0;
        var ct = _cts.Token;
        while (!ct.IsCancellationRequested)
        {
            using var ws = new ClientWebSocket();
            ws.Options.SetRequestHeader("X-Bot-Secret", _secret);
            try
            {
                await ws.ConnectAsync(_uri, ct).ConfigureAwait(false);
                _log.LogInformation("Backend WS connected");
                attempt = 0;
                // Replay roster state (hello first) so a reconnected backend is consistent.
                foreach (var line in _rosterSnapshot())
                    await ws.SendAsync(Encoding.UTF8.GetBytes(line), WebSocketMessageType.Text, true, ct).ConfigureAwait(false);

                var recv = DrainReceiveAsync(ws, ct);
                await foreach (var (isText, data) in _queue.Reader.ReadAllAsync(ct).ConfigureAwait(false))
                {
                    if (ws.State != WebSocketState.Open) { await RequeueAsync(isText, data); break; }
                    await ws.SendAsync(data, isText ? WebSocketMessageType.Text : WebSocketMessageType.Binary, true, ct).ConfigureAwait(false);
                    if (recv.IsCompleted) break;
                }
            }
            catch (OperationCanceledException) when (ct.IsCancellationRequested) { break; }
            catch (Exception ex)
            {
                _log.LogWarning("Backend WS error: {Message}", ex.Message);
            }
            var delay = BackoffSeconds[Math.Min(attempt++, BackoffSeconds.Length - 1)];
            try { await Task.Delay(TimeSpan.FromSeconds(delay), ct).ConfigureAwait(false); } catch { break; }
        }
    }

    private async Task RequeueAsync(bool isText, byte[] data) => await _queue.Writer.WriteAsync((isText, data));

    private static async Task DrainReceiveAsync(ClientWebSocket ws, CancellationToken ct)
    {
        var buf = new byte[1024];
        try { while (ws.State == WebSocketState.Open && (await ws.ReceiveAsync(buf, ct)).MessageType != WebSocketMessageType.Close) { } }
        catch { }
    }

    /// <summary>Flush the queue best-effort, then close.</summary>
    public async ValueTask DisposeAsync()
    {
        _queue.Writer.TryComplete();
        if (_pump != null)
            await Task.WhenAny(_pump, Task.Delay(3000)).ConfigureAwait(false);
        _cts.Cancel();
        if (_pump != null) await Task.WhenAny(_pump, Task.Delay(1000)).ConfigureAwait(false);
        _cts.Dispose();
    }
}
