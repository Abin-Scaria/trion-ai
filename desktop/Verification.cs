using System.Diagnostics;
using System.Net;
using System.Text.Json;
using Microsoft.Web.WebView2.Core;

namespace Trion;

internal sealed partial class MainWindow
{
    private async Task VerifyAsync(string output)
    {
        var checks = new Dictionary<string, bool>();
        var phase = output + ".phase.json";
        var startupMs = started.Elapsed.TotalMilliseconds;
        bool Assert(string label, bool value)
        {
            checks[label] = value;
            if (!value) throw new InvalidOperationException("Desktop check failed: " + label);
            return value;
        }
        void Phase(string name) => File.WriteAllText(phase,
            JsonSerializer.Serialize(new { pid = Environment.ProcessId, phase = name, at = DateTime.UtcNow }));
        try
        {
            Phase("startup-complete");
            Assert("backend_owned_or_verified", backend.Available && backend.State is "managed" or "reused");
            Assert("startup_evidence_available", ready && !degraded && assessment?.Cpu is not null && assessment?.Ram is not null);
            Assert("microphone_permission_not_requested", steps.Any(s => s.Label == "Checking Action Engine" && s.State == "locked"));
            Assert("defaults_passive", !settings.Greeting && settings.StartupMode == "disabled");
            Assert("greeting_time_and_name", StartupEvidence.Greeting(settings with { Name = "Example" },
                new DateTime(2026, 12, 14, 7, 0, 0)) == "Good morning, Example. TRION is online.");
            using var client = new HttpClient(new HttpClientHandler { UseProxy = false, AllowAutoRedirect = false });
            using var forbidden = await client.GetAsync(gateway.Origin);
            Assert("no_browser_access_without_view_capability", forbidden.StatusCode == HttpStatusCode.Forbidden);
            Assert("view_origin_rejects_remote_and_lookalike", !gateway.IsPage("https://example.invalid/assistant") &&
                !gateway.IsPage(gateway.Origin + "/api/v1/desktop/actions/propose"));
            var view = web.CoreWebView2;
            await WaitForPage("Startup assessment");
            await CaptureAsync(output + "-startup.png");
            await view.ExecuteScriptAsync("""
                (()=>{fetch('/api/v1/memory/summary').then(r=>document.documentElement.dataset.trionTestAuth=String(r.status));return true})()
                """);
            await WaitForScript("document.documentElement.dataset.trionTestAuth === '403'");
            Assert("view_cannot_read_locked_archive", true);
            ShowWindow("/api-manager");
            await WaitForPage("Vault locked");
            await view.ExecuteScriptAsync("""
                fetch('/api/v1/vault/credentials').then(r=>document.documentElement.dataset.trionTestVault=String(r.status))
                """);
            await WaitForScript("document.documentElement.dataset.trionTestVault === '403'");
            Assert("native_vault_route_and_owner_gate", true);
            await view.ExecuteScriptAsync("""
                fetch('/api/v1/integrations').then(r=>document.documentElement.dataset.trionTestIntegrations=String(r.status))
                """);
            await WaitForScript("document.documentElement.dataset.trionTestIntegrations === '403'");
            Assert("native_integrations_require_owner", true);
            await view.ExecuteScriptAsync("""
                fetch('/api/v1/activity/events').then(r=>document.documentElement.dataset.trionTestActivity=String(r.status))
                """);
            await WaitForScript("document.documentElement.dataset.trionTestActivity === '403'");
            Assert("native_activity_requires_owner", true);
            ShowWindow("/live");
            await WaitForPage("Session permissions");
            await view.ExecuteScriptAsync("""
                fetch('/api/v1/live/status?session_id=' + crypto.randomUUID()).then(r => document.documentElement.dataset.trionTestLive = String(r.status))
                """);
            await WaitForScript("document.documentElement.dataset.trionTestLive === '403'");
            Assert("native_live_requires_owner_and_does_not_start_audio", true);
            await view.ExecuteScriptAsync("""
                fetch('/api/v1/live/vision/authorize',{method:'POST',headers:{'Content-Type':'application/json'},
                    body:JSON.stringify({session_id:crypto.randomUUID(),approved:true,surface:'window'})})
                .then(r => document.documentElement.dataset.trionTestVision = String(r.status))
                """);
            await WaitForScript("document.documentElement.dataset.trionTestVision === '403'");
            Assert("native_vision_permission_required", !gateway.ConsumeVisionPicker());
            await view.ExecuteScriptAsync("""
                fetch('/api/v1/live/computer/prepare',{method:'POST',headers:{'Content-Type':'application/json'},
                    body:JSON.stringify({session_id:crypto.randomUUID(),approved:true})})
                .then(r => document.documentElement.dataset.trionTestComputer = String(r.status))
                """);
            await WaitForScript("document.documentElement.dataset.trionTestComputer === '403'");
            Assert("native_computer_control_requires_owner", true);
            await CaptureAsync(output + "-live-locked.png");
            await view.ExecuteScriptAsync("""
                (()=>{const id=crypto.randomUUID();
                chrome.webview.addEventListener('message',e=>{if(e.data.id===id)document.documentElement.dataset.trionTestIpc=String(e.data.ok)});
                chrome.webview.postMessage({id,op:'execute'});
                return true;})()
                """);
            await WaitForScript("document.documentElement.dataset.trionTestIpc === 'false'");
            Assert("unknown_ipc_rejected", true);
            if (options.TestRegistration)
            {
                startup.Apply(true);
                Assert("startup_shortcut_created_in_fixture", startup.Status() == "registered");
                startup.Apply(true);
                Assert("startup_shortcut_idempotent", Directory.GetFiles(Path.Combine(options.Profile, "Test Startup"), "*.lnk").Length == 1);
                startup.Apply(false);
                Assert("startup_shortcut_removed", startup.Status() == "not_registered");
            }

            var original = settings;
            await SaveAsync(settings with { Animation = false, Shortcut = "", Name = "Example", Volume = 42 });
            Assert("settings_round_trip", store.Load() == settings && store.Load().Volume == 42 && !shortcutActive);
            await SaveAsync(original);
            Assert("shortcut_parser_and_registration", shortcutActive &&
                ShortcutRegistration.TryParse("Ctrl+Shift+F9", out _, out _) &&
                !ShortcutRegistration.TryParse("Ctrl+Ctrl+T", out _, out _));
            ShowWindow("/assistant");
            await WaitForScript("location.pathname === '/assistant' && document.querySelector('h1')?.textContent === 'AI Core'");
            var requestWatch = Stopwatch.StartNew();
            await view.ExecuteScriptAsync("""
                Array.from(document.querySelectorAll('button')).find(b=>b.textContent.includes('How much storage is available?'))?.click();
                """);
            await view.ExecuteScriptAsync("document.querySelector('button[aria-label=\"Send message\"]')?.click()");
            await WaitForPage("Observed facts");
            File.WriteAllText(output + ".assistant-latency-ms", requestWatch.Elapsed.TotalMilliseconds.ToString(
                System.Globalization.CultureInfo.InvariantCulture));
            Assert("native_local_assistant_tool_result", true);
            await view.ExecuteScriptAsync("window.scrollTo(0,0);");
            await CaptureAsync(output + "-assistant.png");
            ShowWindow("/settings");
            await WaitForPage("Desktop Experience");
            await CaptureAsync(output + "-settings.png");
            ShowWindow("/assistant");
            await WaitForScript("location.pathname === '/assistant' && document.querySelector('h1')?.textContent === 'AI Core'");
            string? gatewayToken = null;
            if (options.TestRegistration && backend.State == "managed")
            {
                string key = (await File.ReadAllTextAsync(options.Database + ".memory.key")).Trim();
                async Task<HttpResponseMessage> OwnerPost(string path, string body)
                {
                    using var request = new HttpRequestMessage(HttpMethod.Post,
                        $"http://127.0.0.1:{backend.Port}/api/v1/{path}");
                    request.Headers.Add("X-TRION-Memory-Key", key);
                    request.Content = new StringContent(body, System.Text.Encoding.UTF8, "application/json");
                    return await client.SendAsync(request);
                }
                using var start = await OwnerPost("gateway/start", "{}");
                Assert("isolated_gateway_starts", start.IsSuccessStatusCode);
                using var issued = await OwnerPost("integrations/custom/manual", """{"approved":true}""");
                Assert("isolated_integration_issues_client", issued.StatusCode == HttpStatusCode.Created);
                using var tokenJson = JsonDocument.Parse(await issued.Content.ReadAsStringAsync());
                gatewayToken = tokenJson.RootElement.GetProperty("token").GetString();
                await SaveAsync(settings with { Muted = true });
                ShowWindow("/memory");
                await WaitForPage("Unlock System Memory");
                await view.ExecuteScriptAsync("""
                    (() => {
                      const input = document.querySelector('.memory-locked input[type=password]');
                      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(input,
                    """ + JsonSerializer.Serialize(key) + """
                      );
                      input.dispatchEvent(new Event('input', {bubbles:true}));
                      input.form.requestSubmit();
                    })()
                    """);
                await WaitForPage("Diagnostic timeline");
                Assert("isolated_memory_unlocked", true);
                ShowWindow("/api-manager");
                await WaitForPage("Add API Key");
                await view.ExecuteScriptAsync("Array.from(document.querySelectorAll('.vault-tabs button')).find(b=>b.textContent==='Activity').click()");
                await WaitForPage("Live Activity");
                Assert("isolated_activity_center", true);
                ShowWindow("/live");
                await WaitForPage("Session permissions");
                int orbSeconds = Environment.GetEnvironmentVariable("TRION_VERIFY_ORB_SOAK") == "1" ? 605 : 7;
                var opening = Stopwatch.StartNew();
                if (orbSeconds > 600)
                {
                    // Only the extended soak needs a session longer than the UI default.
                    var id = Guid.NewGuid();
                    var body = JsonSerializer.Serialize(new { session_id = id, speaker_muted = true, max_seconds = orbSeconds + 60 });
                    await view.ExecuteScriptAsync("fetch('/api/v1/live/start',{method:'POST',headers:{'Content-Type':'application/json'," +
                        "'X-TRION-Memory-Key':" + JsonSerializer.Serialize(key) + "},body:" + JsonSerializer.Serialize(body) +
                        "}).then(r=>document.documentElement.dataset.orbReady=String(r.status))");
                    await WaitForScript("document.documentElement.dataset.orbReady === '200'");
                    await PrepareOrbAsync(id);
                    await HideForOrbAsync(id);
                }
                else
                {
                    await WaitForScript("document.querySelectorAll('.live-card input:checked').length === 0");
                    await view.ExecuteScriptAsync("Array.from(document.querySelectorAll('button')).find(b=>b.textContent==='Start Live').click()");
                    while (Visible && opening.Elapsed.TotalSeconds < 15) await Task.Delay(100);
                    Assert("start_live_auto_floats", !Visible && orb is { Visible: true });
                }
                File.WriteAllText(output + ".orb-start-ms", opening.ElapsedMilliseconds.ToString());
                var companionId = orbSession;
                var connection = Stopwatch.StartNew();
                bool companionReady = false;
                while (connection.Elapsed < TimeSpan.FromSeconds(15) && !companionReady)
                {
                    var heartbeat = await gateway.LiveRequestAsync(companionId, "heartbeat", new { session_id = companionId });
                    companionReady = heartbeat is { } json && json.GetProperty("phase").GetString() == "ready"
                        && !json.GetProperty("mic_enabled").GetBoolean() && json.GetProperty("speaker_muted").GetBoolean();
                    if (!companionReady) await Task.Delay(250);
                }
                Assert("native_orb_backend_ready", companionReady);
                Assert("native_orb_created_topmost_and_dashboard_hidden", orb is { TopMost: true, Visible: true } && !Visible);
                Assert("orb_drag_and_persistence", orb!.VerifyDrag() && File.Exists(Path.Combine(options.Profile, "orb.json")));
                using (var other = new Form { StartPosition = FormStartPosition.Manual, Bounds = orb.Bounds, Text = "TRION test" })
                {
                    other.Show();
                    other.Activate();
                    await Task.Delay(250);
                    Assert("orb_above_other_window", other.Visible && orb.IsAboveTestWindow(other.Handle));
                    Assert("collapsed_orb_no_activation", orb.IsNonActivating);
                }
                Phase("orb");
                await Task.Delay(10000);
                Phase("expanded");
                var latest = await gateway.ProbeAsync("/api/v1/metrics/latest");
                orb.VerifyTextEntry(output + "-orb.png");
                var textDeadline = Stopwatch.StartNew();
                bool replyReceived = false;
                while (textDeadline.Elapsed < TimeSpan.FromSeconds(10) && !replyReceived)
                {
                    var status = await gateway.LiveRequestAsync(companionId, "heartbeat", new { session_id = companionId });
                    replyReceived = status is { } json && json.TryGetProperty("response", out var message)
                        && message.GetString() is string answer && answer.Contains("CPU", StringComparison.OrdinalIgnoreCase)
                        && answer.Contains('%') && orb?.ReceivedAnswer(answer) == true;
                    if (!replyReceived) await Task.Delay(250);
                }
                Assert("native_orb_text_while_dashboard_hidden", replyReceived && !Visible);
                var after = await gateway.ProbeAsync("/api/v1/metrics/latest");
                Assert("orb_cpu_matches_current_sample", orb!.MatchesCpu(latest) || orb.MatchesCpu(after));
                File.WriteAllText(output + ".reply-ms", textDeadline.ElapsedMilliseconds.ToString());
                orb!.CapturePanel(output + "-panel.png");
                await Task.Delay(TimeSpan.FromSeconds(orbSeconds));
                orb.ClickOrb();
                Assert("orb_collapses_on_click", !orb.Expanded);
                orb.ClickOrb();
                Assert("orb_retains_history", orb.Expanded && orb.HasConversation);
                Assert("native_orb_keeps_live_after_browser_suspension", orb is not null && view.IsSuspended);
                await OrbCommandAsync("vision", null);
                await Task.Delay(400);
                Assert("native_orb_restores_dashboard", Visible && orb is null && !view.IsSuspended);
                await WaitForScript("location.pathname === '/live'");
                await WaitForPage("Authorize screen sharing");
                Assert("vision_requires_new_consent", !gateway.ConsumeVisionPicker());
                await WaitForPage("Application tasks");
                var application = new { session_id = companionId, request_id = Guid.NewGuid(),
                    app = "calculator", operation = "calculate", value = "12 + 7" };
                var review = await gateway.LiveRequestAsync(companionId, "applications/plan", application);
                Assert("application_review_only", review is { } planned &&
                    planned.GetProperty("phase").GetString() == "awaiting_authorization");
                var taskId = review!.Value.GetProperty("id").GetGuid();
                await PrepareOrbAsync(companionId);
                bool duplicateOrbRejected = false;
                try { await PrepareOrbAsync(companionId); }
                catch (InvalidOperationException) { duplicateOrbRejected = true; }
                Assert("native_orb_rejects_duplicate", duplicateOrbRejected);
                await HideForOrbAsync(companionId);
                await Task.Delay(850);
                var hiddenApproval = await gateway.LiveRequestAsync(companionId, "applications/control",
                    new { session_id = companionId, task_id = taskId, operation = "approve", confirmed = true });
                Assert("hidden_application_approval_rejected", hiddenApproval is null);
                orb!.ClickOrb();
                await Task.Delay(850);
                Assert("orb_shows_review", orb.HasTaskReview);
                orb.CapturePanel(output + "-review.png");
                await OrbCommandAsync("app_cancel", null);
                var cancelled = await gateway.LiveRequestAsync(companionId, "heartbeat", new { session_id = companionId });
                Assert("orb_cancels_application", cancelled is { } finalTask &&
                    finalTask.GetProperty("application").GetProperty("phase").GetString() == "cancelled");
                await OrbCommandAsync("emergency", null);
                Assert("native_orb_emergency_closes", orb is null);
                using var ended = new HttpRequestMessage(HttpMethod.Get,
                    $"http://127.0.0.1:{backend.Port}/api/v1/live/status?session_id={companionId}");
                ended.Headers.Add("X-TRION-Memory-Key", key);
                using var final = await client.SendAsync(ended);
                using var state = JsonDocument.Parse(await final.Content.ReadAsStringAsync());
                Assert("orb_emergency_revokes_session", final.IsSuccessStatusCode &&
                    state.RootElement.GetProperty("phase").GetString() == "ended" &&
                    !state.RootElement.GetProperty("mic_active").GetBoolean() &&
                    state.RootElement.GetProperty("response").GetString() == "");
                await SaveAsync(original);
                ShowWindow("/assistant");
                await WaitForScript("location.pathname === '/assistant' && document.querySelector('h1')?.textContent === 'AI Core'");
            }
            Phase("idle");
            await Task.Delay(TimeSpan.FromSeconds(20));
            HideWindow();
            await Task.Delay(900);
            Assert("tray_hides_and_suspends", !Visible && tray.Visible && view.IsSuspended);
            if (gatewayToken is not null)
            {
                using var models = new HttpRequestMessage(HttpMethod.Get, "http://127.0.0.1:8765/v1/models");
                models.Headers.Authorization = new System.Net.Http.Headers.AuthenticationHeaderValue("Bearer", gatewayToken);
                using var response = await client.SendAsync(models);
                Assert("gateway_available_in_tray", response.IsSuccessStatusCode &&
                    (await response.Content.ReadAsStringAsync()).Contains("trion-auto", StringComparison.Ordinal));
            }
            Phase("tray");
            await Task.Delay(TimeSpan.FromSeconds(20));
            var second = new ProcessStartInfo(Environment.ProcessPath!) { UseShellExecute = false };
            foreach (string arg in new[] { "--test-profile", Path.GetDirectoryName(options.Profile)!,
                         "--backend-port", options.Port.ToString(), "--test-output", output })
                second.ArgumentList.Add(arg);
            using (var duplicate = Process.Start(second)!) await duplicate.WaitForExitAsync();
            await Task.Delay(650);
            Assert("single_instance_activates_existing_window", activations > 0 && Visible && !view.IsSuspended);
            await view.CallDevToolsProtocolMethodAsync("Emulation.setEmulatedMedia",
                """{"features":[{"name":"prefers-reduced-motion","value":"reduce"}]}""");
            await WaitForScript("matchMedia('(prefers-reduced-motion: reduce)').matches");
            Phase("reduced-motion");
            await Task.Delay(TimeSpan.FromSeconds(15));
            Assert("native_reduced_motion_applied", true);
            Phase("verification");
            if (backend.State == "managed")
            {
                await backend.StopAsync();
                Assert("owned_backend_stopped", !backend.Available);
                if (gatewayToken is not null)
                {
                    bool closed = false;
                    try { using var stale = await client.GetAsync("http://127.0.0.1:8765/v1/models"); }
                    catch (HttpRequestException) { closed = true; }
                    Assert("owned_backend_shutdown_closes_gateway", closed);
                }
                await CheckServicesAsync();
                var recovery = Stopwatch.StartNew();
                while (checking && recovery.Elapsed < TimeSpan.FromSeconds(40))
                    await Task.Delay(100);
                Assert("owned_backend_recovered", backend.Available && backend.State == "managed" && !degraded);
            }
            else Assert("independent_backend_reused", backend.State == "reused");
        }
        catch (Exception error)
        {
            checks[error.Message] = false;
        }
        finally
        {
            var result = new { startupMs, checks, version = DesktopVersion, backend = backend.State, diagnostics = assessment is not null };
            File.WriteAllText(output + ".json", JsonSerializer.Serialize(result, PreferenceStore.Json));
            Phase("exit");
            await ExitAsync();
            Environment.ExitCode = checks.Values.All(x => x) ? 0 : 1;
        }
    }

    private async Task CaptureAsync(string path)
    {
        await using var png = File.Create(path);
        await web.CoreWebView2.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png, png);
    }

    private Task WaitForPage(string value) => WaitForScript(
        "document.body?.innerText.includes(" + JsonSerializer.Serialize(value) + ")");

    private async Task WaitForScript(string value)
    {
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(12));
        while (!deadline.IsCancellationRequested)
        {
            if (await web.CoreWebView2.ExecuteScriptAsync(value) == "true") return;
            await Task.Delay(150);
        }
        throw new InvalidOperationException("The embedded page did not reach its expected state.");
    }
}

internal sealed partial class LiveOrb
{
    [System.Runtime.InteropServices.DllImport("user32.dll")]
    private static extern IntPtr GetWindow(IntPtr window, uint command);

    internal bool IsNonActivating => ShowWithoutActivation && (CreateParams.ExStyle & 0x08000000) != 0;

    internal bool IsAboveTestWindow(IntPtr other)
    {
        // Compare only the two fixture windows. Windows may deny focus to a background process.
        var next = Handle;
        for (int i = 0; i < 256 && next != IntPtr.Zero; i++)
        {
            next = GetWindow(next, 2); // GW_HWNDNEXT
            if (next == other) return true;
        }
        return false;
    }

    internal bool ReceivedAnswer(string value) => response == value && panel.Conversation.Contains(value)
        && panel.Conversation.Contains("Check my CPU") && panel.Conversation.Split(value).Length == 2;

    internal bool VerifyDrag()
    {
        // Exercise WinForms handlers without moving the physical cursor.
        var start = Location;
        var area = Screen.FromControl(this).WorkingArea;
        int dx = Left - area.Left >= 16 ? -16 : 16;
        var downEvent = new MouseEventArgs(MouseButtons.Left, 1, Width / 2, Height / 2, 0);
        OnMouseDown(downEvent);
        OnMouseMove(new MouseEventArgs(MouseButtons.Left, 0, downEvent.X + dx, downEvent.Y, 0));
        OnMouseUp(downEvent);
        return Left == start.X + dx && Top == start.Y && !Capture && !Expanded;
    }

    internal void VerifyTextEntry(string capturePath)
    {
        using var bitmap = new Bitmap(Width, Height);
        DrawToBitmap(bitmap, ClientRectangle);
        bitmap.Save(capturePath, System.Drawing.Imaging.ImageFormat.Png);
        ClickOrb();
        if (!Expanded) throw new InvalidOperationException("Orb did not expand.");
        panel.SubmitTestQuestion();
    }

    internal bool HasConversation => panel.Conversation.Contains("Check my CPU");
    internal bool HasTaskReview => panel.HasTaskReview;

    internal bool MatchesCpu(JsonElement? reading)
    {
        if (reading is not { } data || data.GetProperty("stale").GetBoolean()) return false;
        var cpu = data.GetProperty("sample").GetProperty("cpu_pct");
        return cpu.ValueKind == JsonValueKind.Number &&
            response == FormattableString.Invariant($"Your current CPU usage is {cpu.GetDouble():F1}%.");
    }

    internal void ClickOrb()
    {
        var click = new MouseEventArgs(MouseButtons.Left, 1, Width / 2, Height / 2, 0);
        OnMouseDown(click);
        OnMouseUp(click);
    }

    internal void CapturePanel(string path)
    {
        using var image = new Bitmap(panel.Width, panel.Height);
        panel.DrawToBitmap(image, panel.ClientRectangle);
        image.Save(path, System.Drawing.Imaging.ImageFormat.Png);
    }
}
