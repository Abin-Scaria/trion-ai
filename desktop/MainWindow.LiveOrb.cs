using System.Diagnostics;
using System.Text.Json;

namespace Trion;

internal sealed partial class MainWindow
{
    private LiveOrb? orb;
    private Guid orbSession;
    private readonly System.Windows.Forms.Timer orbHeartbeat = new() { Interval = 650 };
    private bool orbBusy;
    private readonly Stopwatch orbPreparation = new();
    private Guid? orbTask;
    private Guid? applicationTask;
    private JsonElement speechPreferences;
    private sealed record OrbPlacement(int X, int Y, int Size);

    private async Task PrepareOrbAsync(Guid session)
    {
        if (closing || !Visible || web.Source?.AbsolutePath != "/live" || orb is not null)
            throw new InvalidOperationException("Open Live in the visible dashboard first.");
        var current = await gateway.LiveRequestAsync(session, "heartbeat", new { session_id = session });
        if (current is not { } status || !IsOrbLive(status))
            throw new InvalidOperationException("The owner Live lease could not be confirmed.");
        if (closing || !Visible || web.Source?.AbsolutePath != "/live" || orb is not null)
            throw new InvalidOperationException("Live changed before the companion opened.");
        OrbPlacement? saved = null;
        var path = Path.Combine(options.Profile, "orb.json");
        try { if (File.Exists(path) && new FileInfo(path).Length < 512) saved = JsonSerializer.Deserialize<OrbPlacement>(File.ReadAllText(path)); }
        catch (Exception e) when (e is IOException or JsonException or UnauthorizedAccessException) { }
        Point? point = saved is { } value && Screen.AllScreens.Any(s => s.WorkingArea.Contains(value.X, value.Y))
            ? new Point(value.X, value.Y) : null;
        orbSession = session;
        orbPreparation.Restart();
        orb = new LiveOrb(OrbCommandAsync, (location, size) =>
        {
            try { File.WriteAllText(path, JsonSerializer.Serialize(new OrbPlacement(location.X, location.Y, size))); }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
        }, point, saved?.Size ?? 86);
        UpdateOrb(status);
        orbHeartbeat.Tick -= OrbTick;
        orbHeartbeat.Tick += OrbTick;
        orbHeartbeat.Start();
    }

    private async Task HideForOrbAsync(Guid session)
    {
        if (orb is null || session != orbSession || closing || !Visible || web.Source?.AbsolutePath != "/live")
            throw new InvalidOperationException("The companion is no longer prepared.");
        Send(new { type = "trion:vision-stop" });
        var cleared = await gateway.LiveRequestAsync(session, "vision/stop", new { session_id = session });
        if (cleared is null || orb is null || session != orbSession || closing || !Visible)
        {
            if (session == orbSession) CloseOrb();
            throw new InvalidOperationException("Screen permission could not be released before hiding.");
        }
        orb.Show();
        web.Visible = false;
        Hide();
        _ = SuspendViewAsync();
        _ = gateway.LiveRequestAsync(session, "companion", new { session_id = session, visible = true });
    }

    private static bool IsOrbLive(JsonElement json) => json.TryGetProperty("phase", out var phase)
        && phase.GetString() is not (null or "inactive" or "ended");

    private void UpdateOrb(JsonElement status)
    {
        applicationTask = status.TryGetProperty("application", out var app) && app.ValueKind == JsonValueKind.Object &&
            app.TryGetProperty("id", out var id) && id.TryGetGuid(out var value) ? value : null;
        speechPreferences = status.GetProperty("preferences");
        orb?.UpdateState(status);
    }

    private async void OrbTick(object? sender, EventArgs args)
    {
        if (orb is null || orbBusy) return;
        if (!orb.Visible)
        {
            if (orbPreparation.Elapsed >= TimeSpan.FromSeconds(5)) CloseOrb();
            return;
        }
        orbBusy = true;
        var session = orbSession;
        try
        {
            var current = await gateway.LiveRequestAsync(session, "heartbeat", new { session_id = session });
            if (orb is null || orbSession != session) return;
            if (current is not { } status || !IsOrbLive(status))
            {
                ShowWindow("/live");
                Send(new { type = "trion:live-ended", detail = current is null
                    ? "Connection lost. Start a new session when connected." : "Live session expired." });
                _ = gateway.LiveRequestAsync(session, "control", new { session_id = session, operation = "end" });
                return;
            }
            orbTask = status.TryGetProperty("automation", out var task) && task.ValueKind == JsonValueKind.Object &&
                task.TryGetProperty("id", out var id) && id.TryGetGuid(out var identity) ? identity : null;
            UpdateOrb(status);
        }
        finally { orbBusy = false; }
    }

    private async Task OrbCommandAsync(string action, string? text)
    {
        if (orb is null) return;
        var session = orbSession;
        if (action is "restore" or "vision" or "workbench" or "applications")
        {
            ShowWindow("/live");
            if (action != "restore") Send(new { type = "trion:live-section", section = action });
            return;
        }
        if (action is "end" or "emergency")
        {
            CloseOrb();
            await gateway.LiveRequestAsync(session, "control", new { session_id = session, operation = action });
            return;
        }
        JsonElement? result;
        if (action == "text" && text is { Length: > 0 and <= 500 })
            result = await gateway.LiveRequestAsync(session, "text", new { session_id = session, request_id = Guid.NewGuid(), text });
        else if (action is "mute" or "unmute" or "interrupt" or "pause" or "resume" or "retry")
            result = await gateway.LiveRequestAsync(session, "control", new { session_id = session, operation = action, microphone_consent = action == "unmute" });
        else if (action is "speech_off" or "speech_on")
            result = await gateway.LiveRequestAsync(session, "preferences", new {
                session_id = session, mode = action == "speech_off" ? "silent" : "intelligent",
                volume = speechPreferences.GetProperty("volume").GetInt32(),
                voice = speechPreferences.GetProperty("voice").GetString(),
                speak_errors = speechPreferences.GetProperty("speak_errors").GetBoolean()
            });
        else if (action is "app_pause" or "app_cancel" && applicationTask is { } app)
            result = await gateway.LiveRequestAsync(session, "applications/control",
                new { session_id = session, task_id = app, operation = action == "app_pause" ? "pause" : "cancel" });
        else if (action is "task_pause" or "task_cancel" && orbTask is { } task)
            result = await gateway.LiveRequestAsync(session, "automation/control",
                new { session_id = session, task_id = task, operation = action == "task_pause" ? "pause" : "cancel" });
        else return;
        if (orb is null || orbSession != session) return;
        if (result is null) orb.ShowError("Request unavailable. Check the session before retrying.");
        else if (result.Value.TryGetProperty("preferences", out _)) UpdateOrb(result.Value);
    }

    private void CloseOrb()
    {
        if (orb is null) return;
        var session = orbSession;
        bool visible = orb.Visible;
        orbHeartbeat.Stop();
        orb.Dispose();
        orb = null;
        orbSession = Guid.Empty;
        orbTask = null;
        applicationTask = null;
        if (visible) _ = gateway.LiveRequestAsync(session, "companion", new { session_id = session, visible = false });
    }
}
