using Microsoft.Graph.Communications.Common.Telemetry;

namespace TeamsMediaBot;

/// <summary>Forwards IGraphLogger events into Microsoft.Extensions.Logging (console + rolling file via Serilog).</summary>
public sealed class GraphLogObserver : IObserver<LogEvent>
{
    private readonly ILogger _log;
    public GraphLogObserver(ILogger log) => _log = log;
    public void OnCompleted() { }
    public void OnError(Exception error) { }
    public void OnNext(LogEvent e)
    {
        var level = e.Level switch
        {
            TraceLevel.Error => LogLevel.Error,
            TraceLevel.Warning => LogLevel.Warning,
            TraceLevel.Info => LogLevel.Information,
            _ => LogLevel.Debug
        };
        _log.Log(level, "{Message}", e.Message);
    }
}
