using System.Collections.Concurrent;
using System.Net;
using System.Net.Sockets;
using Microsoft.Graph;
using Microsoft.Graph.Communications.Calls;
using Microsoft.Graph.Communications.Calls.Media;
using Microsoft.Graph.Communications.Client;
using Microsoft.Graph.Communications.Common.Telemetry;
using Microsoft.Graph.Communications.Resources;
using Microsoft.Skype.Bots.Media;

namespace TeamsMediaBot;

public sealed class BotService : IAsyncDisposable
{
    private readonly BotSettings _s;
    private readonly ILogger<BotService> _log;
    private readonly IGraphLogger _graphLogger;
    private readonly ConcurrentDictionary<string, CallSession> _calls = new();       // callId -> session
    private readonly ConcurrentDictionary<string, string> _byInterview = new();     // interviewId -> callId
    private readonly object _joinLock = new();
    private ICommunicationsClient? _client;

    public BotService(BotSettings s, ILogger<BotService> log, IGraphLogger graphLogger)
    { _s = s; _log = log; _graphLogger = graphLogger; }

    public void Initialize()
    {
        var ip = Dns.GetHostAddresses(_s.ServiceDnsName).FirstOrDefault(a => a.AddressFamily == AddressFamily.InterNetwork)
                 ?? throw new InvalidOperationException($"Cannot resolve {_s.ServiceDnsName} to IPv4");
        var media = new MediaPlatformSettings
        {
            ApplicationId = _s.AppId,
            MediaPlatformInstanceSettings = new MediaPlatformInstanceSettings
            {
                CertificateThumbprint = _s.CertificateThumbprint,
                InstanceInternalPort = _s.InstanceInternalPort,
                InstancePublicIPAddress = ip,
                InstancePublicPort = _s.InstancePublicPort,
                ServiceFqdn = _s.ServiceDnsName
            }
        };
        var notificationUrl = new Uri($"https://{_s.ServiceDnsName}:{_s.CallSignalingPort}/api/calling");
        var builder = new CommunicationsClientBuilder("TeamsMediaBot", _s.AppId, _graphLogger);
        builder.SetAuthenticationProvider(new AuthenticationProvider(_s, _graphLogger));
        builder.SetNotificationUrl(notificationUrl);
        builder.SetMediaPlatformSettings(media);
        builder.SetServiceBaseUrl(new Uri("https://graph.microsoft.com/v1.0"));
        _client = builder.Build();
        _log.LogInformation("Communications client ready, webhook {Url}, media ip {Ip}", notificationUrl, ip);
    }

    public ICommunicationsClient Client => _client ?? throw new InvalidOperationException("not initialized");

    public CallSession? Get(string callId) => _calls.TryGetValue(callId, out var c) ? c : null;

    public async Task<(CallSession? Session, string? Error, int Status)> JoinAsync(string joinUrl, string interviewId, string? interviewerAadId)
    {
        if (!JoinUrlParser.TryParse(joinUrl, out var info, out var err)) return (null, err, 400);
        if (string.IsNullOrWhiteSpace(interviewId)) return (null, "interviewId required", 400);

        var session = new CallSession(_s, interviewId, interviewerAadId, info!.OrganizerAadId, _log, OnSessionEnded);
        lock (_joinLock)
        {
            if (_byInterview.ContainsKey(interviewId)) return (null, "already joined for interview", 409);
            _byInterview[interviewId] = "pending";
        }
        try
        {
            var chatInfo = new ChatInfo { ThreadId = info.ThreadId, MessageId = info.MessageId };
            var meetingInfo = new OrganizerMeetingInfo
            {
                Organizer = new IdentitySet { User = new Identity { Id = info.OrganizerAadId } }
            };
            meetingInfo.Organizer.User.AdditionalData = new Dictionary<string, object> { ["tenantId"] = info.TenantId };

            var scenarioId = Guid.NewGuid();
            var mediaSession = Client.CreateMediaSession(
                new AudioSocketSettings
                {
                    StreamDirections = StreamDirection.Recvonly,
                    SupportedAudioFormat = AudioFormat.Pcm16K,
                    ReceiveUnmixedMeetingAudio = true
                },
                new VideoSocketSettings { StreamDirections = StreamDirection.Inactive },
                mediaSessionId: scenarioId);

            session.AttachAudio(mediaSession);
            var joinParams = new JoinMeetingParameters(chatInfo, meetingInfo, mediaSession) { TenantId = info.TenantId };
            var call = await Client.Calls().AddAsync(joinParams, scenarioId).ConfigureAwait(false);
            session.CallId = call.Id;
            session.AttachCall(call);
            session.StartBackend();
            _calls[call.Id] = session;
            _byInterview[interviewId] = call.Id;
            _log.LogInformation("Joining meeting callId={CallId} interviewId={InterviewId}", call.Id, interviewId);
            return (session, null, 202);
        }
        catch (Exception ex)
        {
            _byInterview.TryRemove(interviewId, out _);
            await session.DisposeAsync().ConfigureAwait(false);
            _log.LogError(ex, "Join failed interviewId={InterviewId}", interviewId);
            return (null, "join failed: " + ex.Message, 502);
        }
    }

    public async Task<bool> LeaveAsync(string callId)
    {
        if (!_calls.TryGetValue(callId, out var s)) return false;
        await s.LeaveAsync().ConfigureAwait(false);
        return true;
    }

    private void OnSessionEnded(CallSession s)
    {
        // Keep terminated sessions queryable for GET, but free the interview slot.
        _byInterview.TryRemove(s.InterviewId, out _);
        _ = Task.Delay(TimeSpan.FromMinutes(10)).ContinueWith(_ => _calls.TryRemove(s.CallId, out CallSession? __));
    }

    public async ValueTask DisposeAsync()
    {
        foreach (var s in _calls.Values) { try { await s.LeaveAsync(); } catch { } }
        _client?.Dispose();
    }
}
