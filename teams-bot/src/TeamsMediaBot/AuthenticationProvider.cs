using System.IdentityModel.Tokens.Jwt;
using System.Net.Http.Headers;
using Microsoft.Graph.Communications.Client.Authentication;
using Microsoft.Graph.Communications.Common;
using Microsoft.Graph.Communications.Common.Telemetry;
using Microsoft.Identity.Client;
using Microsoft.IdentityModel.Protocols;
using Microsoft.IdentityModel.Protocols.OpenIdConnect;
using Microsoft.IdentityModel.Tokens;

namespace TeamsMediaBot;

/// <summary>Outbound: client-credentials token. Inbound: validate Graph/Skype notification JWT (as in the samples).</summary>
public sealed class AuthenticationProvider : IRequestAuthenticationProvider
{
    private readonly BotSettings _s;
    private readonly IConfidentialClientApplication _app;
    private readonly IGraphLogger _logger;
    private readonly ConfigurationManager<OpenIdConnectConfiguration> _oidc =
        new("https://api.aps.skype.com/v1/.well-known/OpenIdConfiguration", new OpenIdConnectConfigurationRetriever());

    public AuthenticationProvider(BotSettings s, IGraphLogger logger)
    {
        _s = s; _logger = logger;
        _app = ConfidentialClientApplicationBuilder.Create(s.AppId)
            .WithClientSecret(s.AppSecret)
            .WithAuthority($"https://login.microsoftonline.com/{s.TenantId}")
            .Build();
    }

    public async Task AuthenticateOutboundRequestAsync(HttpRequestMessage request, string tenant)
    {
        var t = string.IsNullOrEmpty(tenant) ? _s.TenantId : tenant;
        var app = string.Equals(t, _s.TenantId, StringComparison.OrdinalIgnoreCase)
            ? _app
            : ConfidentialClientApplicationBuilder.Create(_s.AppId).WithClientSecret(_s.AppSecret)
                .WithAuthority($"https://login.microsoftonline.com/{t}").Build();
        var result = await app.AcquireTokenForClient(new[] { "https://graph.microsoft.com/.default" }).ExecuteAsync().ConfigureAwait(false);
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", result.AccessToken);
    }

    public async Task<RequestValidationResult> ValidateInboundRequestAsync(HttpRequestMessage request)
    {
        var token = request.Headers.Authorization?.Parameter;
        if (string.IsNullOrWhiteSpace(token) || request.Headers.Authorization?.Scheme != "Bearer")
            return new RequestValidationResult { IsValid = false };
        try
        {
            var cfg = await _oidc.GetConfigurationAsync(CancellationToken.None).ConfigureAwait(false);
            var p = new TokenValidationParameters
            {
                ValidIssuers = new[] { "https://graph.microsoft.com", "https://api.botframework.com" },
                ValidAudience = _s.AppId,
                IssuerSigningKeys = cfg.SigningKeys,
                ValidateIssuer = true, ValidateAudience = true, ValidateLifetime = true,
                ClockSkew = TimeSpan.FromMinutes(5)
            };
            var handler = new JwtSecurityTokenHandler();
            handler.ValidateToken(token, p, out _);
            var tenant = handler.ReadJwtToken(token).Claims.FirstOrDefault(c => c.Type == "tid")?.Value ?? _s.TenantId;
            return new RequestValidationResult { IsValid = true, TenantId = tenant };
        }
        catch (Exception ex)
        {
            _logger.Error(ex, "Inbound notification JWT validation failed");
            return new RequestValidationResult { IsValid = false };
        }
    }
}
