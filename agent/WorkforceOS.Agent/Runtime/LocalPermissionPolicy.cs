namespace WorkforceOS.Agent.Runtime;

// Shared bounded permission policy. No employee data or credentials.
internal static class LocalPermissionPolicy
{
    internal static bool Fresh(TimeSpan age) => age >= TimeSpan.Zero && age < TimeSpan.FromSeconds(25);
    internal static string PipeName(int sessionId) => "WorkforceOS.LocalPermission.v1." + sessionId.ToString(System.Globalization.CultureInfo.InvariantCulture);
}
