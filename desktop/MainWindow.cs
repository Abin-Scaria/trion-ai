using System.Diagnostics;
using System.IO.Pipes;
using System.Text.Json;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace Trion;

internal sealed partial class MainWindow : Form
{
    private const string DesktopVersion = "2.0.0-preview.1";
    private readonly LaunchOptions options;
    private readonly DesktopBackend backend;
    private readonly DesktopGateway gateway;
    private readonly PreferenceStore store;
    private readonly StartupShortcut startup;
    private readonly NotifyIcon tray;
    private readonly Label fallback = new() { Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleCenter,
        Font = new("Segoe UI", 15), Text = "TRION  •  Starting desktop host" };
    private readonly Button retry = new() { Text = "Retry startup", Dock = DockStyle.Bottom, Height = 40, Visible = false };
    private readonly WebView2 web = new() { Dock = DockStyle.Fill, Visible = false };
    private readonly System.Windows.Forms.Timer watchdog = new() { Interval = 12_000 };
    private readonly CancellationTokenSource lifetime = new();
    private readonly Stopwatch started = Stopwatch.StartNew();
    private readonly StartupStep[] steps = [
        new("Starting desktop host", "working", "Opening the local Obsidian Core."),
        new("Checking backend", "pending", ""), new("Initializing telemetry", "pending", ""),
        new("Checking diagnostic engine", "pending", ""), new("Checking system memory", "pending", ""),
        new("Checking assistant availability", "pending", ""), new("Checking Action Engine", "pending", "")
    ];
    private Preferences settings;
    private ShortcutRegistration? shortcut;
    private StartupAssessment? assessment;
    private bool ready, degraded, checking, closing, closed, greeted, shortcutActive, startedWeb;
    private string? greeting;
    private int activations;

    public MainWindow(LaunchOptions options)
    {
        this.options = options;
        Directory.CreateDirectory(options.Profile);
        store = new(options.Profile);
        settings = store.Load();
        backend = new(options.Root, options.Port, options.Database);
        gateway = new(backend, Path.Combine(options.Root, "frontend", "dist")) { Muted = settings.Muted };
        startup = new(options.TestRegistration ? Path.Combine(options.Profile, "Test Startup") :
            Environment.GetFolderPath(Environment.SpecialFolder.Startup), Environment.ProcessPath!, options.Root);
        Text = "TRION AI • Obsidian Core";
        BackColor = Color.FromArgb(8, 11, 15);
        ForeColor = Color.FromArgb(226, 232, 240);
        MinimumSize = new Size(400, 500);
        Size = new Size(1400, 900);
        StartPosition = FormStartPosition.CenterScreen;
        Icon = new Icon(typeof(MainWindow).Assembly.GetManifestResourceStream("TRION.Icon")!);
        Controls.Add(web);
        Controls.Add(fallback);
        Controls.Add(retry);
        retry.Click += async (_, _) => await InitializeAsync();
        RestorePlacement();

        var menu = new ContextMenuStrip();
        menu.Items.Add("Open TRION", null, (_, _) => ShowWindow());
        menu.Items.Add("Open AI Assistant", null, (_, _) => ShowWindow("/assistant"));
        menu.Items.Add("Open Overview", null, (_, _) => ShowWindow("/"));
        var connection = menu.Items.Add("Connection: checking");
        connection.Enabled = false;
        var mute = menu.Items.Add("Mute spoken responses", null, async (_, _) =>
        {
            try { await SaveAsync(settings with { Muted = !settings.Muted }); }
            catch { ShowWindow("/settings"); }
        });
        menu.Items.Add("Disable microphone access", null, async (_, _) => await gateway.OwnerControlAsync("disable"));
        menu.Items.Add("Settings", null, (_, _) => ShowWindow("/settings"));
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add("Exit TRION", null, async (_, _) => await ExitAsync());
        menu.Opening += (_, _) =>
        {
            connection.Text = "Connection: " + (backend.Available ? backend.State : "unavailable");
            mute.Text = settings.Muted ? "Unmute future spoken responses" : "Mute spoken responses";
        };
        tray = new NotifyIcon { Icon = Icon, Text = "TRION AI", ContextMenuStrip = menu, Visible = true };
        tray.DoubleClick += (_, _) => ShowWindow();
        FormClosing += OnClosing;
        Microsoft.Win32.SystemEvents.SessionSwitch += OnVisionSessionSwitch;
        Microsoft.Win32.SystemEvents.PowerModeChanged += OnVisionPowerMode;
        FormClosed += (_, _) =>
        {
            Microsoft.Win32.SystemEvents.SessionSwitch -= OnVisionSessionSwitch;
            Microsoft.Win32.SystemEvents.PowerModeChanged -= OnVisionPowerMode;
        };
        Resize += (_, _) => { if (WindowState == FormWindowState.Minimized && settings.MinimizeToTray) HideWindow(); };
        Shown += async (_, _) =>
        {
            if (options.SignIn && settings.StartupMode == "disabled") { await ExitAsync(); return; }
            shortcut = new(Handle);
            shortcutActive = settings.Shortcut.Length > 0 && shortcut.Apply(settings.Shortcut);
            _ = ReceiveActivationAsync();
            if (options.SignIn && settings.StartupMode == "tray") HideWindow();
            if (options.SignIn && settings.Delay > 0)
            {
                fallback.Text = "TRION  •  Waiting for the configured post-sign-in delay";
                try { await Task.Delay(TimeSpan.FromSeconds(settings.Delay), lifetime.Token); }
                catch (OperationCanceledException) { return; }
            }
            await InitializeAsync();
        };
        watchdog.Tick += async (_, _) =>
        {
            if (!checking && !closing && !backend.Available && ready) await CheckServicesAsync();
        };
    }

    private async Task InitializeAsync()
    {
        if (checking || closing) return;
        try
        {
            if (!startedWeb)
            {
                if (gateway.Origin.Length == 0) await gateway.StartAsync();
                var environment = await CoreWebView2Environment.CreateAsync(null, Path.Combine(options.Profile, "WebView2"));
                await web.EnsureCoreWebView2Async(environment);
                ConfigureView(environment);
                startedWeb = true;
                fallback.Visible = retry.Visible = false;
                web.Visible = Visible;
                web.Source = new Uri(gateway.Origin + "/assistant");
            }
            await CheckServicesAsync();
            if (!Visible) await SuspendViewAsync();
            if (options.TestOutput is not null && !closing) await VerifyAsync(options.TestOutput);
        }
        catch (Exception error) when (error is IOException or InvalidOperationException or
                                      System.Runtime.InteropServices.COMException or ArgumentException)
        {
            fallback.Text = "TRION AI is unavailable.\n" + (error is FileNotFoundException ? error.Message :
                "Verify the local .NET and WebView2 runtimes, then retry.");
            fallback.Visible = retry.Visible = true;
        }
    }

    private void ConfigureView(CoreWebView2Environment environment)
    {
        var view = web.CoreWebView2;
        view.Settings.AreHostObjectsAllowed = false;
        view.Settings.AreDevToolsEnabled = false;
        view.Settings.AreDefaultContextMenusEnabled = false;
        view.Settings.AreBrowserAcceleratorKeysEnabled = false;
        view.Settings.IsStatusBarEnabled = false;
        view.Settings.IsSwipeNavigationEnabled = false;
        view.NavigationStarting += (_, args) => args.Cancel = !gateway.IsPage(args.Uri);
        view.FrameNavigationStarting += (_, args) => args.Cancel = true;
        view.NewWindowRequested += (_, args) =>
        {
            args.Handled = true;
            if (args.IsUserInitiated && Uri.TryCreate(args.Uri, UriKind.Absolute, out var link) &&
                link.Scheme == "https" && string.IsNullOrEmpty(link.UserInfo) && !link.IsLoopback)
            {
                try { Process.Start(new ProcessStartInfo(link.AbsoluteUri) { UseShellExecute = true }); }
                catch (System.ComponentModel.Win32Exception) { }
            }
        };
        view.PermissionRequested += (_, args) =>
        {
            args.SavesInProfile = false;
            args.State = CoreWebView2PermissionState.Deny;
        };
        view.ScreenCaptureStarting += (_, args) =>
        {
            args.Cancel = !Visible || closing || !backend.Available || web.Source?.AbsolutePath != "/live" ||
                !gateway.ConsumeVisionPicker();
        };
        view.DownloadStarting += (_, args) => args.Cancel = true;
        view.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All, CoreWebView2WebResourceRequestSourceKinds.All);
        view.WebResourceRequested += (_, args) =>
        {
            if (gateway.IsLocal(args.Request.Uri)) args.Request.Headers.SetHeader(DesktopGateway.HostHeader, gateway.Token);
            else if (!args.Request.Uri.StartsWith("data:", StringComparison.Ordinal))
                args.Response = environment.CreateWebResourceResponse(null, 403, "Blocked", "");
        };
        view.WebMessageReceived += async (_, args) =>
        {
            if (gateway.IsPage(args.Source) && !closing) await HandleMessageAsync(args.WebMessageAsJson);
        };
        view.ProcessFailed += (_, args) =>
        {
            if (args.ProcessFailedKind is not (CoreWebView2ProcessFailedKind.BrowserProcessExited or CoreWebView2ProcessFailedKind.RenderProcessExited))
                return;
            _ = gateway.OwnerControlAsync("revoke");
            CloseOrb();
            if (args.ProcessFailedKind == CoreWebView2ProcessFailedKind.RenderProcessExited)
                view.Reload();
            else
            {
                web.Visible = false;
                fallback.Text = "The WebView2 browser process exited. Reopen TRION to restore the interface.";
                fallback.Visible = true;
            }
        };
    }

    private async Task CheckServicesAsync()
    {
        if (checking || closing) return;
        bool recovering = ready;
        checking = true;
        ready = degraded = false;
        assessment = null;
        for (int i = 1; i < steps.Length; i++) Step(i, "pending", "");
        Step(0, "ok", "Native Windows window and private WebView are running.");
        try
        {
            Step(1, "working", "Checking the local TRION service identity.");
            await backend.ConnectAsync();
            Step(1, backend.Available ? "ok" : "error", backend.Detail);
            if (!backend.Available)
            {
                for (int i = 2; i < steps.Length; i++) Step(i, "unavailable", "Waiting for a verified backend.");
                degraded = true;
                return;
            }
            Step(2, "working", "Reading live collector status.");
            var health = await gateway.ProbeAsync("/health");
            var latest = await gateway.ProbeAsync("/api/v1/metrics/latest");
            var warmup = Stopwatch.StartNew();
            while (settings.Assessment && !closing && warmup.Elapsed < TimeSpan.FromSeconds(8) &&
                   latest is { } initial && initial.GetProperty("sample").GetProperty("cpu_pct").ValueKind == JsonValueKind.Null)
            {
                Step(2, "working", "Waiting for an interval-based CPU measurement.");
                await Task.Delay(500);
                latest = await gateway.ProbeAsync("/api/v1/metrics/latest");
            }
            bool telemetry = health is { } sample && sample.GetProperty("status").GetString() == "ok" && latest.HasValue;
            Step(2, telemetry ? "ok" : "unavailable", telemetry ? "The collector is publishing Windows readings." : "Current readings are unavailable.");
            Step(3, "working", "Requesting local diagnostic evidence.");
            var report = await gateway.ProbeAsync("/api/v1/diagnostics/report");
            if (settings.Assessment && latest is { } values && report is { } doc)
                assessment = StartupEvidence.Read(doc, values);
            Step(3, report.HasValue ? "ok" : "unavailable", report.HasValue ? "The evidence engine returned a report." : "Diagnostic report unavailable.");
            Step(4, "working", "Checking the owner archive boundary.");
            bool memory = IsLocked(await gateway.ProbeAsync("/api/v1/memory/summary", true));
            Step(4, memory ? "locked" : "unavailable", memory ? "System Memory requires the owner key." : "Archive protection could not be verified.");
            Step(5, "working", "Checking the local assistant provider.");
            var provider = await gateway.ProbeAsync("/api/v1/assistant/config");
            bool assistant = provider is { } info && info.GetProperty("local_available").GetBoolean();
            Step(5, assistant ? "ok" : "unavailable", assistant ? "The local diagnostic assistant is available." : "Assistant status unavailable.");
            Step(6, "working", "Checking the Windows action boundary.");
            bool actions = IsLocked(await gateway.ProbeAsync("/api/v1/desktop/status?session_id=" + Guid.NewGuid(), true));
            Step(6, actions ? "locked" : "unavailable", actions ? "Actions remain disarmed until owner authorization." : "Action protection could not be verified.");
            degraded = !(telemetry && report.HasValue && memory && assistant && actions);
        }
        catch (Exception e) when (e is JsonException or InvalidOperationException or IOException or KeyNotFoundException)
        {
            Step(1, "error", "Unexpected local service response. Retry startup.");
            degraded = true;
        }
        finally
        {
            ready = true;
            checking = false;
            Broadcast();
            if (!closing && (backend.Available || recovering)) watchdog.Start();
        }

        if (!closing && !degraded && !greeted && settings.Greeting && !settings.Muted && settings.Volume > 0 &&
            !(options.SignIn && settings.StartupMode == "tray"))
        {
            greeted = true;
            greeting = StartupEvidence.Greeting(settings, DateTime.Now);
            Broadcast();
            if (!await backend.GreetAsync(greeting, settings.Volume))
            {
                greeting = "Local speech did not finish.";
                Broadcast();
            }
        }
    }

    private static bool IsLocked(JsonElement? status) => status is { } value && value.GetProperty("locked").GetBoolean();
    private void Step(int i, string state, string detail)
    {
        steps[i] = steps[i] with { State = state, Detail = detail };
        Broadcast();
    }

    private BootState Boot() => new(steps, ready, degraded, assessment, greeting);
    private object State() => new
    {
        version = DesktopVersion, settings, startup = startup.Status(), shortcutActive,
        backend = backend.Available ? backend.State : "offline", service = checking ? "checking" : ready && !degraded ? "ready" : "degraded", boot = Boot()
    };

    private void Broadcast() => Send(new { type = "trion:desktop-state", value = State() });

    private void Send(object message)
    {
        if (startedWeb && !closing && web.Source is { } uri && gateway.IsPage(uri.AbsoluteUri))
        {
            try { web.CoreWebView2.PostWebMessageAsJson(JsonSerializer.Serialize(message, PreferenceStore.Json)); }
            catch (Exception e) when (e is InvalidOperationException or System.Runtime.InteropServices.COMException) { }
        }
    }

    private async Task HandleMessageAsync(string raw)
    {
        if (raw.Length > 4096) return;
        string? id = null;
        try
        {
            using var message = JsonDocument.Parse(raw, new JsonDocumentOptions { MaxDepth = 8 });
            var body = message.RootElement;
            if (body.ValueKind != JsonValueKind.Object || body.EnumerateObject().Any(p => p.Name is not ("id" or "op" or "value"))) return;
            id = body.GetProperty("id").GetString();
            if (!Guid.TryParseExact(id, "D", out _)) return;
            switch (body.GetProperty("op").GetString())
            {
                case "get": break;
                case "retry":
                    _ = CheckServicesAsync();
                    break;
                case "save":
                    if (closing) return;
                    var proposed = body.GetProperty("value").Deserialize<Preferences>(PreferenceStore.Json)
                        ?? throw new ArgumentException("Missing desktop preferences.");
                    await SaveAsync(proposed);
                    break;
                case "live-orb":
                    await PrepareOrbAsync(body.GetProperty("value").GetGuid());
                    break;
                case "live-orb-hide":
                    await HideForOrbAsync(body.GetProperty("value").GetGuid());
                    break;
                default: throw new ArgumentException("Desktop operation is unavailable.");
            }
            Send(new { id, ok = true, value = State() });
        }
        catch (Exception e) when (e is JsonException or KeyNotFoundException or ArgumentException or InvalidOperationException
                                   or IOException or UnauthorizedAccessException or System.Runtime.InteropServices.COMException)
        {
            if (id is not null) Send(new { id, ok = false, error = e is ArgumentException or InvalidOperationException
                ? e.Message : "The local desktop preference request could not be completed." });
        }
    }

    private async Task SaveAsync(Preferences proposed)
    {
        proposed.Validate();
        var previous = settings;
        var priorShortcut = shortcutActive;
        var priorRegistered = startup.Status() == "registered";
        bool changeStartup = proposed.StartupMode != previous.StartupMode ||
            (proposed.StartupMode == "disabled" && priorRegistered) ||
            (proposed.StartupMode != "disabled" && startup.Status() == "not_registered");
        if (changeStartup && proposed.StartupMode != "disabled" && !options.TestRegistration &&
            MessageBox.Show(this, "Create a visible TRION shortcut in your Windows Startup folder? It runs after sign-in.",
                "TRION startup confirmation", MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes)
            throw new InvalidOperationException("Windows startup was not changed.");
        if (proposed.Shortcut != previous.Shortcut && shortcut is not null)
        {
            if (!shortcut.Apply(proposed.Shortcut))
            {
                shortcutActive = previous.Shortcut != "" && shortcut.Apply(previous.Shortcut);
                throw new InvalidOperationException("Windows could not register that shortcut. It may already be in use.");
            }
            shortcutActive = proposed.Shortcut.Length > 0;
        }
        try
        {
            if (changeStartup) startup.Apply(proposed.StartupMode != "disabled");
            store.Save(proposed);
        }
        catch
        {
            if (changeStartup && (startup.Status() == "registered") != priorRegistered) startup.Apply(priorRegistered);
            shortcutActive = priorShortcut && shortcut is not null && shortcut.Apply(previous.Shortcut);
            if (!priorShortcut) shortcut?.Dispose();
            throw;
        }
        settings = proposed;
        gateway.Muted = proposed.Muted;
        if (proposed.Muted)
        {
            backend.StopSpeech();
            await gateway.OwnerControlAsync("mute");
        }
        else if (previous.Muted) await gateway.OwnerControlAsync("unmute");
        Broadcast();
    }

    private async Task ReceiveActivationAsync()
    {
        while (!lifetime.IsCancellationRequested)
        {
            try
            {
                using var pipe = new NamedPipeServerStream(options.Instance, PipeDirection.In, 1,
                    PipeTransmissionMode.Byte, PipeOptions.Asynchronous | PipeOptions.CurrentUserOnly);
                await pipe.WaitForConnectionAsync(lifetime.Token);
                byte[] buffer = new byte[1];
                using var deadline = CancellationTokenSource.CreateLinkedTokenSource(lifetime.Token);
                deadline.CancelAfter(1500);
                if (await pipe.ReadAsync(buffer, deadline.Token) == 1 && buffer[0] == 1)
                {
                    activations++;
                    if (!closing) ShowWindow();
                }
            }
            catch (OperationCanceledException) when (!lifetime.IsCancellationRequested) { }
            catch (OperationCanceledException) { break; }
            catch (IOException) { await Task.Delay(250); }
        }
    }

    protected override void WndProc(ref Message m)
    {
        if (m.Msg == ShortcutRegistration.Message && m.WParam == ShortcutRegistration.Id) ShowWindow();
        base.WndProc(ref m);
    }

    private async void HideWindow()
    {
        if (!Visible) return;
        CloseOrb();
        Send(new { type = "trion:vision-stop" });
        web.Visible = false;
        Hide();
        await gateway.OwnerControlAsync("live_end");
        await SuspendViewAsync();
    }

    private void OnVisionSessionSwitch(object sender, Microsoft.Win32.SessionSwitchEventArgs args)
    {
        if (args.Reason is Microsoft.Win32.SessionSwitchReason.SessionLock or Microsoft.Win32.SessionSwitchReason.SessionLogoff)
            StopVisionOnDesktopChange();
    }

    private void OnVisionPowerMode(object sender, Microsoft.Win32.PowerModeChangedEventArgs args)
    {
        if (args.Mode is Microsoft.Win32.PowerModes.Suspend or Microsoft.Win32.PowerModes.Resume)
            StopVisionOnDesktopChange();
    }

    private void StopVisionOnDesktopChange()
    {
        if (!IsHandleCreated || IsDisposed) return;
        try
        {
            BeginInvoke(() =>
            {
                CloseOrb();
                Send(new { type = "trion:vision-stop" });
                _ = gateway.OwnerControlAsync("live_end");
            });
        }
        catch (InvalidOperationException) { }
    }

    private async Task SuspendViewAsync()
    {
        try
        {
            for (int attempt = 0; attempt < 3 && startedWeb && !Visible && !closing; attempt++)
            {
                await Task.Delay(100);
                if (Visible || closing) return;
                if (await web.CoreWebView2.TrySuspendAsync()) break;
            }
            if (Visible && startedWeb) web.CoreWebView2.Resume();
        }
        catch (Exception e) when (e is InvalidOperationException or System.Runtime.InteropServices.COMException) { }
    }

    private void ShowWindow(string? path = null)
    {
        if (closing) return;
        if (orb is not null)
        {
            CloseOrb();
            path ??= "/live";
        }
        Show();
        WindowState = WindowState == FormWindowState.Minimized ? FormWindowState.Normal : WindowState;
        if (startedWeb)
        {
            try
            {
                web.Visible = true;
                web.CoreWebView2.Resume();
                Send(new { type = "trion:orb-restored" });
                if (path is not null && gateway.IsPage(gateway.Origin + path))
                    Send(new { type = "trion:desktop-navigate", path });
                Broadcast();
            }
            catch (Exception e) when (e is InvalidOperationException or System.Runtime.InteropServices.COMException) { }
        }
        Activate();
    }

    private void RestorePlacement()
    {
        try
        {
            var saved = JsonSerializer.Deserialize<Rectangle>(File.ReadAllText(Path.Combine(options.Profile, "window.json")));
            if (saved.Width >= MinimumSize.Width && saved.Height >= MinimumSize.Height &&
                Screen.AllScreens.Any(screen => Rectangle.Intersect(screen.WorkingArea, saved).Width >= 120))
            {
                StartPosition = FormStartPosition.Manual;
                Bounds = saved;
            }
        }
        catch (Exception e) when (e is IOException or JsonException or UnauthorizedAccessException) { }
    }

    private void OnClosing(object? sender, FormClosingEventArgs e)
    {
        if (closed) return;
        if (e.CloseReason == CloseReason.WindowsShutDown)
        {
            shortcut?.Dispose();
            backend.StopSpeech();
            tray.Visible = false;
            return; // Process-owned pipe closure handles collector cleanup without vetoing Windows.
        }
        e.Cancel = true;
        if (e.CloseReason == CloseReason.UserClosing && settings.MinimizeToTray) HideWindow();
        else _ = ExitAsync();
    }

    private async Task ExitAsync()
    {
        if (closing) return;
        closing = true;
        CloseOrb();
        orbHeartbeat.Dispose();
        watchdog.Stop();
        shortcut?.Dispose();
        tray.Visible = false;
        lifetime.Cancel();
        try
        {
            File.WriteAllText(Path.Combine(options.Profile, "window.json"),
                JsonSerializer.Serialize(WindowState == FormWindowState.Normal ? Bounds : RestoreBounds));
        }
        catch (IOException) { }
        backend.StopSpeech();
        await gateway.OwnerControlAsync("revoke");
        await backend.StopAsync();
        try { await gateway.DisposeAsync(); }
        catch (OperationCanceledException) { }
        tray.Dispose();
        watchdog.Dispose();
        lifetime.Dispose();
        closed = true;
        Close();
    }
}
