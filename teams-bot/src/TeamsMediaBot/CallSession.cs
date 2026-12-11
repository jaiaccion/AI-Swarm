using System.Collections.Concurrent;
using System.Runtime.InteropServices;
using System.Text.Json;
using Microsoft.Graph;
using Microsoft.Graph.Communications.Calls;
using Microsoft.Graph.Communications.Calls.Media;
using Microsoft.Graph.Communications.Common.Telemetry;
using Microsoft.Skype.Bots.Media;

namespace TeamsMediaBot;

public sealed record ParticipantInfo(uint Msi, string? AadId, string DisplayName, string Kind);

/// <summary>State and media handling for one joined meeting.</summary>
public sealed class CallSession : IAsyncDisposable
{
    public string InterviewId { get; }
    public string? InterviewerAadId { get; }
    public string OrganizerAadId { get; }
    public string CallId { get; set; } = "";
    public string State { get; private set; } = "establishing";
    public bool Recording { get; private set; }
    public string? Error { get; private set; }
    public ICall? Call { get; set; }
    public ILocalMediaSession? Media { get; set; }

    private readonly BotSettings _s;
    private readonly ILogger _log;
    private readonly BackendSocket _ws;
    private readonly ConcurrentDictionary<uint, (ParticipantInfo Info, string Role)> _roster = new();
    private readonly ConcurrentDictionary<string, uint> _byParticipantId = new();
    private int _recording; // 0/1, gate for audio forwarding
    private int _disposed;
    private long _aloneSinceTicks = 0;
    private Timer? _aloneTimer;
    private readonly Action<CallSession> _onTerminated;

    public CallSession(BotSettings s, string interviewId, string? interviewerAadId, string organizerAadId,
        ILogger log, Action<CallSession> onTerminated)
    {
        _s = s; InterviewId = interviewId; InterviewerAadId = interviewerAadId; OrganizerAadId = organizerAadId;
        _log = log; _onTerminated = onTerminated;
        _ws = new BackendSocket(s.BackendWsUrl, interviewId, s.SharedSecret, BuildSnapshot, log);
    }

    public void StartBackend() { _ws.Start(); _aloneTimer = new Timer(_ => CheckAlone(), null, 10_000, 10_000); }

    public IReadOnlyList<ParticipantInfo> Participants => _roster.Values.Select(v => v.Info).ToList();

    private IReadOnlyList<string> BuildSnapshot()
    {
        var list = new List<string>
        {
            JsonSerializer.Serialize(new { type = "hello", callId = CallId, interviewerAadId = InterviewerAadId, organizerAadId = OrganizerAadId })
        };
        foreach (var (info, role) in _roster.Values)
            list.Add(ParticipantJson(info, role));
        if (_recording == 1) list.Add("{\"type\":\"recording\",\"status\":\"recording\"}");
        return list;
    }

    private static string ParticipantJson(ParticipantInfo p, string role) => JsonSerializer.Serialize(new
    { type = "participant", msi = p.Msi, aadId = p.AadId, displayName = p.DisplayName, kind = p.Kind, role });

    // ---- call lifecycle ----
    public void AttachCall(ICall call)
    {
        Call = call;
        call.OnUpdated += OnCallUpdated;
        call.Participants.OnUpdated += OnParticipantsUpdated;
    }

    private void OnCallUpdated(ICall sender, ResourceEventArgs<Call> args)
    {
        _ = HandleCallUpdatedAsync(sender, args.NewResource.State);
    }

    private async Task HandleCallUpdatedAsync(ICall call, CallState? newState)
    {
        try
        {
            if (newState == CallState.Established && State != "established")
            {
                State = "established";
                _log.LogInformation("Call established callId={CallId} interviewId={InterviewId}", CallId, InterviewId);
                try
                {
                    await call.UpdateRecordingStatusAsync(RecordingStatus.Recording).ConfigureAwait(false);
                    Recording = true; Interlocked.Exchange(ref _recording, 1);
                    _ws.SendText("{\"type\":\"recording\",\"status\":\"recording\"}");
                }
                catch (Exception ex)
                {
                    Error = "recording status update failed: " + ex.Message;
                    _log.LogError(ex, "UpdateRecordingStatus failed callId={CallId}", CallId);
                }
            }
            else if (newState == CallState.Terminated)
            {
                State = "terminated";
                _log.LogInformation("Call terminated (remote) callId={CallId}", CallId);
                await DisposeAsync().ConfigureAwait(false);
                _onTerminated(this);
            }
        }
        catch (Exception ex) { _log.LogError(ex, "Call update handling failed callId={CallId}", CallId); }
    }

    private void OnParticipantsUpdated(IParticipantCollection sender, CollectionEventArgs<IParticipant> args)
    {
        try
        {
            foreach (var p in args.AddedResources) UpsertParticipant(p);
            foreach (var p in args.UpdatedResources) UpsertParticipant(p);
            foreach (var p in args.RemovedResources)
                if (_byParticipantId.TryRemove(p.Id, out var msi) && _roster.TryRemove(msi, out _))
                    _ws.SendText(JsonSerializer.Serialize(new { type = "participant_left", msi }));
            UpdateAlone();
        }
        catch (Exception ex) { _log.LogError(ex, "Participant update failed callId={CallId}", CallId); }
    }

    private void UpsertParticipant(IParticipant p)
    {
        var identity = p.Resource.Info?.Identity;
        if (identity == null) return;
        string? userId = identity.User?.Id;
        string? idType = null, tenant = null;
        if (identity.User?.AdditionalData != null)
        {
            if (identity.User.AdditionalData.TryGetValue("userIdentityType", out var t)) idType = t?.ToString();
            if (identity.User.AdditionalData.TryGetValue("tenantId", out var tn)) tenant = tn?.ToString();
        }
        var (kind, aad) = ParticipantClassifier.Classify(userId, idType, tenant, _s.TenantId, identity.Application != null && identity.User == null);
        if (kind == null) return;

        // Audio stream SourceId == MSI used by unmixed audio ActiveSpeakerId.
        var audio = p.Resource.MediaStreams?.FirstOrDefault(m => m.MediaType == Modality.Audio);
        if (audio == null || !uint.TryParse(audio.SourceId, out var msi)) return;

        var name = identity.User?.DisplayName ?? "Unknown";
        var role = string.Equals(userId, OrganizerAadId, StringComparison.OrdinalIgnoreCase) ? "organizer" : "attendee";
        var info = new ParticipantInfo(msi, aad, name, kind);
        _byParticipantId[p.Id] = msi;
        if (!_roster.TryGetValue(msi, out var old) || old.Info != info)
        {
            _roster[msi] = (info, role);
            _ws.SendText(ParticipantJson(info, role));
        }
    }

    // ---- audio ----
    public void AttachAudio(ILocalMediaSession media)
    {
        Media = media;
        media.AudioSocket.AudioMediaReceived += OnAudioMediaReceived;
    }

    private void OnAudioMediaReceived(object? sender, AudioMediaReceivedEventArgs e)
    {
        try
        {
            if (Volatile.Read(ref _recording) != 1) return;
            var bufs = e.Buffer.UnmixedAudioBuffers;
            if (bufs == null) return;
            long ts = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
            foreach (var b in bufs)
            {
                if (b.Length <= 0 || b.Length > TaudFrame.MaxPayload || b.ActiveSpeakerId == 0xFFFFFFFF) continue;
                var pcm = new byte[b.Length];
                Marshal.Copy(b.Data, pcm, 0, (int)b.Length);
                _ws.SendBinary(TaudFrame.Build(b.ActiveSpeakerId, ts, pcm));
            }
        }
        catch (Exception ex) { _log.LogError(ex, "Audio handling failed callId={CallId}", CallId); }
        finally { e.Buffer.Dispose(); }
    }

    // ---- alone detection ----
    private void UpdateAlone()
    {
        // The bot itself has no entry in the roster (application identities are skipped), so empty roster == alone.
        if (_roster.IsEmpty) Interlocked.CompareExchange(ref _aloneSinceTicks, Environment.TickCount64, 0);
        else Interlocked.Exchange(ref _aloneSinceTicks, 0);
    }

    private void CheckAlone()
    {
        var since = Interlocked.Read(ref _aloneSinceTicks);
        if (State == "established" && since != 0 && Environment.TickCount64 - since > 60_000)
        {
            _log.LogInformation("Bot alone >60s, leaving callId={CallId}", CallId);
            _ = LeaveAsync();
        }
    }

    public async Task LeaveAsync()
    {
        try
        {
            if (Call != null && State != "terminated")
            {
                if (Recording)
                    try { await Call.UpdateRecordingStatusAsync(RecordingStatus.NotRecording).ConfigureAwait(false); } catch { }
                try { await Call.DeleteAsync().ConfigureAwait(false); } catch (Exception ex) { _log.LogWarning("DeleteAsync: {M}", ex.Message); }
            }
        }
        finally
        {
            State = "terminated";
            await DisposeAsync().ConfigureAwait(false);
            _onTerminated(this);
        }
    }

    public void Fail(string error) { Error = error; State = "terminated"; }

    public async ValueTask DisposeAsync()
    {
        if (Interlocked.Exchange(ref _disposed, 1) == 1) return;
        Interlocked.Exchange(ref _recording, 0);
        Recording = false;
        _aloneTimer?.Dispose();
        try { if (Media != null) Media.AudioSocket.AudioMediaReceived -= OnAudioMediaReceived; } catch { }
        _ws.SendText("{\"type\":\"recording\",\"status\":\"stopped\"}");
        _ws.SendText("{\"type\":\"bye\"}");
        await _ws.DisposeAsync().ConfigureAwait(false);
        try { Media?.Dispose(); } catch { }
    }
}
