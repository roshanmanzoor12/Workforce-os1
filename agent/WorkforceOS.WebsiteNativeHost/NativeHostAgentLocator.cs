namespace WorkforceOS.WebsiteNativeHost;

public static class NativeHostAgentLocator
{
    private const string AgentExecutableName =
        "WorkforceOS.Agent.exe";

    public static string? FindAgentExecutable()
    {
        // Prefer the installed per-user Agent over development artifacts.
        string localAppData = Environment.GetFolderPath(
            Environment.SpecialFolder.LocalApplicationData);
        if (!string.IsNullOrWhiteSpace(localAppData))
        {
            string installedAgent = Path.Combine(
                localAppData, "Programs", "Workforce OS Agent", "Agent",
                AgentExecutableName);
            if (File.Exists(installedAgent))
            {
                return Path.GetFullPath(installedAgent);
            }
        }

        string baseDirectory =
            AppContext.BaseDirectory;

        string besideLauncher =
            Path.Combine(
                baseDirectory,
                AgentExecutableName
            );

        if (
            File.Exists(
                besideLauncher
            )
        )
        {
            return Path.GetFullPath(
                besideLauncher
            );
        }

        string developmentPath =
            Path.Combine(
                @"C:\workforce-os",
                "artifacts",
                "agent",
                "win-x64",
                AgentExecutableName
            );

        if (
            File.Exists(
                developmentPath
            )
        )
        {
            return Path.GetFullPath(
                developmentPath
            );
        }

        return null;
    }
}
