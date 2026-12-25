using System.Diagnostics;
using System.Text.Json;

namespace Trion;

internal sealed class DesktopBackend(string root, int port, string database)
{
    private Process? companion;
    private Process? speech;
    public int Port => port;
    public string State { get; private set; } = "offline";
    public string Detail { get; private set; } = "Waiting for the backend.";
    public bool Available => companion is { HasExited: false } && State is "managed" or "reused";

    private Process Start(params string[] arguments)
    {
        var python = Path.Combine(root, ".venv", "Scripts", "python.exe");
        if (!File.Exists(python)) throw new FileNotFoundException("Run Windows setup to create the local Python environment.");
        var command = new ProcessStartInfo(python)
        {
            WorkingDirectory = root, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true
        };
        foreach (var value in new[] { "-m", "scripts.native_backend" }.Concat(arguments))
            command.ArgumentList.Add(value);
        return Process.Start(command) ?? throw new InvalidOperationException("Could not launch the desktop companion.");
    }

    public async Task ConnectAsync()
    {
        if (Available) return;
        await StopAsync();
        State = "checking";
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(database)!);
            companion = Start("manage", "--port", port.ToString(), "--database", database);
            using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(34));
            string? line = await companion.StandardOutput.ReadLineAsync(deadline.Token);
            using var result = JsonDocument.Parse(line ?? "{}");
            State = result.RootElement.GetProperty("state").GetString() ?? "error";
            Detail = result.RootElement.GetProperty("detail").GetString() ?? "Backend unavailable.";
        }
        catch (Exception e) when (e is IOException or InvalidOperationException or JsonException or
                                      KeyNotFoundException or OperationCanceledException or System.ComponentModel.Win32Exception)
        {
            State = "error";
            Detail = e is FileNotFoundException ? e.Message : "The desktop backend checks timed out or failed.";
        }
    }

    public async Task<bool> GreetAsync(string text, int volume)
    {
        if (!Available || volume == 0) return false;
        try
        {
            using var process = Start("speak");
            speech = process;
            await process.StandardInput.WriteAsync(JsonSerializer.Serialize(new { text, volume }));
            process.StandardInput.Close();
            using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(38));
            try { await process.WaitForExitAsync(deadline.Token); }
            catch (OperationCanceledException) { StopSpeech(); return false; }
            return process.ExitCode == 0;
        }
        catch (Exception e) when (e is IOException or InvalidOperationException or System.ComponentModel.Win32Exception)
        {
            return false;
        }
        finally { speech = null; }
    }

    public void StopSpeech()
    {
        try { if (speech is { HasExited: false }) speech.Kill(entireProcessTree: true); }
        catch (Exception e) when (e is InvalidOperationException or System.ComponentModel.Win32Exception) { }
    }

    public async Task StopAsync()
    {
        var process = companion;
        companion = null;
        State = "offline";
        if (process is null) return;
        using (process)
        {
            if (process.HasExited) return;
            process.StandardInput.Close();
            using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(15));
            try { await process.WaitForExitAsync(deadline.Token); }
            catch (OperationCanceledException) { Detail = "Backend shutdown requested. Waiting for local cleanup."; }
        }
    }
}
