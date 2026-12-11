namespace TeamsMediaBot;

public static class ParticipantClassifier
{
    /// <summary>Returns "internal" | "guest" | "anonymous", or null to skip (applications/bots).</summary>
    public static (string? Kind, string? AadId) Classify(
        string? userId, string? userIdentityType, string? userTenantId, string botTenantId, bool isApplication)
    {
        if (isApplication) return (null, null);
        var t = userIdentityType?.ToLowerInvariant();
        if (t is "anonymousguest" or "encryptedauthtokenuser" or "phoneuser")
            return ("anonymous", null);
        if (string.IsNullOrEmpty(userId)) return ("anonymous", null);
        if (t is "federateduser" or "personalmicrosoftaccountuser")
            return ("guest", string.IsNullOrEmpty(userId) ? null : userId);
        if (!string.IsNullOrEmpty(userTenantId) &&
            !string.Equals(userTenantId, botTenantId, StringComparison.OrdinalIgnoreCase))
            return ("guest", userId);
        return ("internal", userId);
    }
}
