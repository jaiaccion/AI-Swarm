namespace TeamsMediaBot;

public sealed class BotSettings
{
    public string AppId { get; set; } = "";
    public string AppSecret { get; set; } = "";
    public string TenantId { get; set; } = "";
    public string ServiceDnsName { get; set; } = "";
    public string CertificateThumbprint { get; set; } = "";
    public int InstancePublicPort { get; set; } = 8445;
    public int InstanceInternalPort { get; set; } = 8445;
    public int MediaPort { get; set; } = 8445;
    public int CallSignalingPort { get; set; } = 9441;
    public string BackendWsUrl { get; set; } = "";
    public string SharedSecret { get; set; } = "";

    public string? Validate()
    {
        if (string.IsNullOrWhiteSpace(AppId)) return "Bot:AppId missing";
        if (string.IsNullOrWhiteSpace(AppSecret)) return "Bot:AppSecret missing";
        if (string.IsNullOrWhiteSpace(TenantId)) return "Bot:TenantId missing";
        if (string.IsNullOrWhiteSpace(ServiceDnsName)) return "Bot:ServiceDnsName missing";
        if (string.IsNullOrWhiteSpace(CertificateThumbprint)) return "Bot:CertificateThumbprint missing";
        if (string.IsNullOrWhiteSpace(BackendWsUrl)) return "Bot:BackendWsUrl missing";
        if (SharedSecret.Length < 32) return "Bot:SharedSecret must be >= 32 chars";
        return null;
    }
}
