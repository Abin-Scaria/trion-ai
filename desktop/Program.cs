using System.IO.Pipes;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace Trion;

internal sealed record LaunchOptions(string Root, string Profile, string Database, int Port,
    bool SignIn, string? TestOutput, bool TestRegistration, string Instance)
{
    public static LaunchOptions Read(string[] args)
    {
        var directory = new DirectoryInfo(AppContext.BaseDirectory);
        while (directory != null && !File.Exists(Path.Combine(directory.FullName, "requirements.txt")))
            directory = directory.Parent;
        string root = directory?.FullName ?? throw new InvalidOperationException("TRION project files are missing.");
        string? fixture = null;
        string? output = null;
        bool signIn = false, testRegistration = false;
        int port = 8000;
        for (int i = 0; i < args.Length; i++)
        {
            switch (args[i])
            {
                case "--sign-in": signIn = true; break;
                case "--test-profile" when i + 1 < args.Length: fixture = Path.GetFullPath(args[++i]); break;
                case "--test-output" when i + 1 < args.Length: output = Path.GetFullPath(args[++i]); break;
                case "--test-registration": testRegistration = true; break;
                case "--backend-port" when i + 1 < args.Length:
                    if (!int.TryParse(args[++i], out port) || port is < 1024 or > 65535)
                        throw new ArgumentException("Select an unprivileged backend port.");
                    break;
                default: throw new ArgumentException("Invalid desktop argument.");
            }
        }
        if (fixture is null && (output is not null || testRegistration || port != 8000))
            throw new ArgumentException("Test overrides require an isolated profile.");
        string? archive = fixture;
        if (archive is null && File.Exists(Path.Combine(root, ".portable")))
            archive = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "TRION AI");
        archive ??= Path.Combine(root, "data");
        string id = fixture is null ? "Owner" :
            Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(fixture.ToUpperInvariant())))[..20];
        return new(root, Path.Combine(archive, "desktop"), Path.Combine(archive, "telemetry.sqlite3"),
            port, signIn, output, testRegistration, "TrionDesktop." + id);
    }
}

internal static class Program
{
    [STAThread]
    public static void Main(string[] args)
    {
        ApplicationConfiguration.Initialize();
        try
        {
            var options = LaunchOptions.Read(args);
            using var single = new Mutex(true, @"Local\" + options.Instance, out bool owns);
            if (!owns)
            {
                try
                {
                    using var pipe = new NamedPipeClientStream(".", options.Instance, PipeDirection.Out);
                    pipe.Connect(2500);
                    pipe.WriteByte(1);
                }
                catch (Exception e) when (e is IOException or TimeoutException or UnauthorizedAccessException) { }
                if (options.TestOutput is { } output) File.WriteAllText(output + ".second.json", "{\"activatedExisting\":true}");
                return;
            }
            using var form = new MainWindow(options);
            Application.Run(form);
        }
        catch (Exception error) when (error is IOException or InvalidOperationException or ArgumentException or UnauthorizedAccessException)
        {
            MessageBox.Show(error.Message, "TRION AI", MessageBoxButtons.OK, MessageBoxIcon.Warning);
        }
    }
}

internal sealed record StartupStep(string Label, string State, string Detail);
internal sealed record StartupAssessment(double? Cpu, double? Ram, long? AvailableBytes, string Freshness,
    string[] Findings, string[] Limitations);
internal sealed record BootState(StartupStep[] Steps, bool Complete, bool Degraded, StartupAssessment? Assessment,
    string? Greeting);

internal static class StartupEvidence
{
    internal static string Greeting(Preferences prefs, DateTime now)
    {
        string time = now.Hour < 12 ? "morning" : now.Hour < 18 ? "afternoon" : "evening";
        return $"Good {time}{(string.IsNullOrWhiteSpace(prefs.Name) ? "" : ", " + prefs.Name.Trim())}. TRION is online.";
    }

    internal static StartupAssessment Read(JsonElement report, JsonElement latest)
    {
        var sample = latest.GetProperty("sample");
        bool stale = latest.TryGetProperty("stale", out var state) && state.ValueKind == JsonValueKind.True;
        var freshness = stale ? "Stale" : latest.TryGetProperty("stale", out _) ? "Fresh" : "Unverified";
        double? Metric(string field) => sample.TryGetProperty(field, out var value) && value.ValueKind == JsonValueKind.Number
            && value.TryGetDouble(out var number) && number is >= 0 and <= 100 ? number : null;
        long? Size(string field) => sample.TryGetProperty(field, out var value) && value.ValueKind == JsonValueKind.Number
            && value.TryGetInt64(out long bytes) && bytes >= 0 ? bytes : null;
        long? total = Size("disk_total_bytes"), used = Size("disk_used_bytes");
        string[] ArrayText(string field) => report.TryGetProperty(field, out var items) && items.ValueKind == JsonValueKind.Array
            ? items.EnumerateArray().Where(x => x.ValueKind == JsonValueKind.String).Take(3)
                .Select(x => x.GetString()!).Where(x => x.Length <= 320).ToArray()
            : [];
        var findings = report.TryGetProperty("findings", out var rows) && rows.ValueKind == JsonValueKind.Array
            ? rows.EnumerateArray().Where(item => item.TryGetProperty("status", out var status) &&
                status.GetString() == "observed").Take(5).Select(item =>
                item.TryGetProperty("title", out var title) ? title.GetString() : null).OfType<string>().ToArray()
            : [];
        return new(Metric("cpu_pct"), Metric("ram_pct"), total >= used ? total - used : null, freshness, findings,
            [.. ArrayText("limitations"), "This startup check covers available resource observations."]);
    }
}
