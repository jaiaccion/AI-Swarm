using System.Net;
using System.Net.Http;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using Microsoft.Graph.Communications.Common.Telemetry;
using Serilog;
using TeamsMediaBot;

var builder = WebApplication.CreateBuilder(args);
builder.Host.UseSerilog((ctx, cfg) => cfg
    .MinimumLevel.Information()
    .WriteTo.Console()
    .WriteTo.File("logs/teams-bot-.log", rollingInterval: RollingInterval.Day, retainedFileCountLimit: 14));

var settings = builder.Configuration.GetSection("Bot").Get<BotSettings>() ?? new BotSettings();
var problem = settings.Validate();
if (problem != null) { Console.Error.WriteLine("Configuration error: " + problem); return 2; }

builder.Host.UseWindowsService();
builder.WebHost.ConfigureKestrel(k =>
{
    using var store = new X509Store(StoreName.My, StoreLocation.LocalMachine);
    store.Open(OpenFlags.ReadOnly);
    var cert = store.Certificates.Find(X509FindType.FindByThumbprint, settings.CertificateThumbprint, false)
        .OfType<X509Certificate2>().FirstOrDefault()
        ?? throw new InvalidOperationException("Certificate thumbprint not found in LocalMachine\\My");
    k.Listen(IPAddress.Any, settings.CallSignalingPort, o => o.UseHttps(cert));
});

builder.Services.AddSingleton(settings);
builder.Services.AddSingleton<IGraphLogger>(sp =>
{
    var gl = new GraphLogger("TeamsMediaBot", redirectToTrace: false);
    gl.Subscribe(new GraphLogObserver(sp.GetRequiredService<ILoggerFactory>().CreateLogger("Graph")));
    return gl;
});
builder.Services.AddSingleton<BotService>();

var app = builder.Build();
var bot = app.Services.GetRequiredService<BotService>();
bot.Initialize();

static bool SecretOk(string? given, string expected)
{
    if (given == null) return false;
    var a = SHA256.HashData(Encoding.UTF8.GetBytes(given));
    var b = SHA256.HashData(Encoding.UTF8.GetBytes(expected));
    return CryptographicOperations.FixedTimeEquals(a, b);
}

app.MapGet("/health", () => Results.Json(new { ok = true }));

// Graph notification webhook (authenticated by JWT inside the SDK, not by shared secret).
app.MapPost("/api/calling", async (HttpRequest req, HttpResponse res) =>
{
    var msg = new HttpRequestMessage(HttpMethod.Post, $"{req.Scheme}://{req.Host}{req.Path}{req.QueryString}")
    { Content = new StreamContent(req.Body) };
    foreach (var h in req.Headers)
        if (!msg.Headers.TryAddWithoutValidation(h.Key, h.Value.ToArray()))
            msg.Content.Headers.TryAddWithoutValidation(h.Key, h.Value.ToArray());
    var r = await bot.Client.ProcessNotificationAsync(msg).ConfigureAwait(false);
    res.StatusCode = (int)r.StatusCode;
    if (r.Content != null) await r.Content.CopyToAsync(res.Body);
});

var calls = app.MapGroup("/calls");
calls.AddEndpointFilter(async (ctx, next) =>
{
    var given = ctx.HttpContext.Request.Headers["X-Bot-Secret"].FirstOrDefault();
    return SecretOk(given, settings.SharedSecret) ? await next(ctx) : Results.StatusCode(401);
});

calls.MapPost("/join", async (JoinRequest body) =>
{
    var (s, err, status) = await bot.JoinAsync(body.JoinUrl ?? "", body.InterviewId ?? "", body.InterviewerAadId);
    return s != null
        ? Results.Json(new { callId = s.CallId, state = "establishing" }, statusCode: 202)
        : Results.Json(new { error = err }, statusCode: status);
});

calls.MapDelete("/{callId}", async (string callId) =>
    await bot.LeaveAsync(callId) ? Results.NoContent() : Results.NotFound());

calls.MapGet("/{callId}", (string callId) =>
{
    var s = bot.Get(callId);
    if (s == null) return Results.NotFound();
    return Results.Json(new
    {
        callId = s.CallId, interviewId = s.InterviewId, state = s.State, recording = s.Recording,
        participants = s.Participants.Select(p => new { msi = p.Msi, aadId = p.AadId, displayName = p.DisplayName, kind = p.Kind }),
        error = s.Error
    });
});

app.Run();
return 0;

public record JoinRequest(string? JoinUrl, string? InterviewId, string? InterviewerAadId);
