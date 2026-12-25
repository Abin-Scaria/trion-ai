using System.Text.Json;

namespace Trion;

internal sealed class LivePanel : Form
{
    private static readonly Color Ink = Color.FromArgb(226, 232, 240);
    private static readonly Color Muted = Color.FromArgb(164, 180, 197);
    private static readonly Color Orange = Color.FromArgb(249, 115, 22);
    private static readonly Color Dark = Color.FromArgb(8, 11, 15);
    private readonly Func<string, string?, Task> command;
    private readonly Label status = Caption("Connecting", 10);
    private readonly Label detail = Caption("", 9);
    private readonly Label task = Caption("", 9);
    private readonly RichTextBox conversation = new() {
        BackColor = Dark, ForeColor = Ink, ReadOnly = true, DetectUrls = false, BorderStyle = BorderStyle.None,
        ScrollBars = RichTextBoxScrollBars.Vertical, AccessibleName = "Live conversation history",
        Font = new Font("Segoe UI", 11), ShortcutsEnabled = false
    };
    private readonly TextBox entry = new() {
        BackColor = Dark, ForeColor = Ink, BorderStyle = BorderStyle.FixedSingle, MaxLength = 500,
        PlaceholderText = "Ask about CPU, RAM or storage", AccessibleName = "Live message",
        Font = new Font("Segoe UI", 11)
    };
    private readonly Button send, mic, speech, pause, cancel, retry;
    private readonly TableLayoutPanel grid = new() { ColumnCount = 1, Dock = DockStyle.Fill, Padding = new(14) };
    private string previous = "";
    private bool sending, ready, muted, silent, paused, hasTask;
    private bool applicationActive;
    private long sentAt;
    private int previousTurn;
    private readonly Action collapse;

    private sealed class PanelButton : Button
    {
        protected override void OnPaint(PaintEventArgs e)
        {
            if (Enabled) { base.OnPaint(e); return; }
            e.Graphics.Clear(Color.FromArgb(24, 32, 42));
            TextRenderer.DrawText(e.Graphics, Text, Font, ClientRectangle, Muted,
                TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter);
        }
    }

    public LivePanel(Func<string, string?, Task> command, Action collapse)
    {
        this.command = command;
        this.collapse = collapse;
        FormBorderStyle = FormBorderStyle.None;
        StartPosition = FormStartPosition.Manual;
        ShowInTaskbar = false;
        TopMost = true;
        Text = "TRION Live";
        BackColor = Color.FromArgb(17, 24, 32);
        ForeColor = Ink;
        Font = new Font("Segoe UI", 9);
        AutoScaleMode = AutoScaleMode.Dpi;
        KeyPreview = true;
        Controls.Add(grid);
        grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        var brand = Caption("TRION   /   LIVE", 13);
        brand.ForeColor = Orange;
        Row(brand, 33);
        Row(status, 30);
        Row(conversation, 0);
        Row(detail, 40);
        send = ButtonFor("Send", "text", Orange);
        Row(Columns(entry, send), 42);
        mic = ButtonFor("Mic off", "mic");
        speech = ButtonFor("Speech", "speech");
        Row(Columns(mic, speech, ButtonFor("Interrupt", "interrupt")), 38);
        Row(Columns(ButtonFor("Vision", "vision"), ButtonFor("Workbench", "workbench"),
                    ButtonFor("Apps", "applications")), 38);
        Row(task, 48);
        pause = ButtonFor("Pause", "pause");
        cancel = ButtonFor("Cancel task", "task_cancel");
        retry = ButtonFor("Retry", "retry");
        Row(Columns(pause, cancel, retry), 38);
        Row(Columns(ButtonFor("Dashboard", "restore"), ButtonFor("End Live", "end"),
                    ButtonFor("Emergency stop", "emergency", Color.FromArgb(255, 121, 116))), 42);
        entry.TextChanged += (_, _) => EnableSend();
        entry.KeyDown += (_, e) => {
            if (e.KeyCode != Keys.Enter) return;
            e.SuppressKeyPress = true;
            send.PerformClick();
        };
        KeyDown += (_, e) => { if (e.KeyCode == Keys.Escape) collapse(); };
        FormClosing += (_, e) => {
            if (e.CloseReason == CloseReason.UserClosing) { e.Cancel = true; collapse(); }
        };
        Resize += (_, _) => LayoutRows();
        LayoutRows();
    }

    private static Label Caption(string text, int size) => new() {
        Text = text, Font = new Font("Segoe UI", size, FontStyle.Bold), ForeColor = Muted,
        TextAlign = ContentAlignment.MiddleLeft, AutoEllipsis = true
    };

    private void Row(Control control, int height)
    {
        control.Dock = DockStyle.Fill;
        control.Margin = new Padding(0, 2, 0, 2);
        grid.RowStyles.Add(new RowStyle(height == 0 ? SizeType.Percent : SizeType.Absolute, height == 0 ? 100 : height));
        grid.Controls.Add(control, 0, grid.RowCount++);
    }

    private static Control Columns(params Control[] items)
    {
        var row = new TableLayoutPanel { ColumnCount = items.Length, RowCount = 1 };
        for (int i = 0; i < items.Length; i++)
        {
            row.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, items[i] is TextBox ? 72 : items.Length == 2 ? 28 : 33.33f));
            items[i].Dock = DockStyle.Fill;
            items[i].Margin = new Padding(2);
            row.Controls.Add(items[i], i, 0);
        }
        return row;
    }

    private void LayoutRows()
    {
        if (grid.RowStyles.Count != 10) return;
        var heights = new[] { 33, 30, 0, 40, 42, 38, 38, 48, 38, 42 };
        float scale = DeviceDpi / 96f;
        float compact = Math.Min(1, ClientSize.Height / (485f * scale));
        grid.Padding = new Padding((int)(12 * scale));
        for (int i = 0; i < heights.Length; i++)
            if (heights[i] > 0) grid.RowStyles[i].Height = heights[i] * scale * compact;
    }

    private Button ButtonFor(string caption, string action, Color? emphasis = null)
    {
        var button = new PanelButton { Text = caption, FlatStyle = FlatStyle.Flat, Cursor = Cursors.Hand,
            BackColor = emphasis ?? Color.FromArgb(29, 40, 53), ForeColor = emphasis.HasValue ? Dark : Ink,
            Font = new Font("Segoe UI", 9, FontStyle.Bold), UseVisualStyleBackColor = false };
        button.FlatAppearance.BorderSize = 0;
        button.Click += async (_, _) => {
            if (action == "collapse") { collapse(); return; }
            string op = action switch {
                "mic" => muted ? "unmute" : "mute",
                "speech" => silent ? "speech_on" : "speech_off",
                "pause" when applicationActive => hasTask ? "app_pause" : "applications",
                "task_cancel" when applicationActive => "app_cancel",
                "pause" when !hasTask => paused ? "resume" : "pause",
                "pause" => "task_pause",
                _ => action
            };
            if (op != "text") { await command(op, null); return; }
            string question = entry.Text.Trim();
            if (sending || question.Length == 0) return;
            sending = true;
            sentAt = Environment.TickCount64;
            EnableSend();
            detail.Text = "Sending…";
            await command(op, question);
            if (!IsDisposed && entry.Text.Trim() == question) entry.Clear();
        };
        return button;
    }

    private void EnableSend() => send.Enabled = ready && !sending && entry.Text.Trim().Length != 0;

    private void Line(string text, Color color)
    {
        conversation.SelectionStart = conversation.TextLength;
        conversation.SelectionColor = color;
        conversation.AppendText(text + Environment.NewLine);
    }

    public void UpdateState(JsonElement json, string phase, Color accent)
    {
        var provider = LiveOrb.Read(json, "reasoning_provider");
        if (provider == "") provider = LiveOrb.Read(json, "provider");
        status.Text = "Connected   /   " + (provider == "ollama" ? "Ollama" : "Local diagnostics") + "   /   " + phase.Replace('_', ' ');
        status.ForeColor = accent;
        muted = LiveOrb.Flag(json, "muted");
        mic.Enabled = LiveOrb.Flag(json, "mic_enabled");
        mic.Text = !mic.Enabled ? "Mic off" : muted ? "Unmute mic" : "Mute mic";
        var prefs = json.GetProperty("preferences");
        bool locked = LiveOrb.Flag(json, "speaker_muted") || prefs.GetProperty("volume").GetInt32() == 0
            || json.GetProperty("voices").GetArrayLength() == 0;
        silent = LiveOrb.Read(prefs, "mode") == "silent";
        speech.Enabled = !locked;
        speech.Text = locked ? "Speech off" : silent ? "Enable speech" : "Mute speech";
        paused = LiveOrb.Flag(json, "paused");
        ready = !paused && phase is not ("connecting" or "executing" or "awaiting_confirmation" or "ended");
        retry.Enabled = LiveOrb.Flag(json, "retry_available");
        var vision = json.GetProperty("vision");
        var workbench = json.GetProperty("computer");
        var workflow = json.GetProperty("automation");
        var workflowPhase = LiveOrb.Read(workflow, "phase");
        hasTask = workflowPhase == "executing";
        pause.Text = hasTask ? "Pause task" : paused ? "Resume Live" : "Pause Live";
        pause.Enabled = !paused || !mic.Enabled;
        cancel.Enabled = workflowPhase is "executing" or "paused" or "awaiting_authorization";
        task.Text = "Vision " + LiveOrb.Read(vision, "phase") + "   ·   Workbench " + LiveOrb.Read(workbench, "phase")
            + Environment.NewLine + "Open dashboard for consent or task review.";
        if (workflow.ValueKind == JsonValueKind.Object)
        {
            var steps = workflow.GetProperty("steps");
            int index = workflow.GetProperty("index").GetInt32();
            var next = index < steps.GetArrayLength() ? LiveOrb.Read(steps[index], "expected") : "All steps verified";
            task.Text = LiveOrb.Read(workflow, "label") + " · " + workflowPhase + " · " + index + "/" + steps.GetArrayLength()
                + Environment.NewLine + next;
        }
        applicationActive = false;
        if (json.TryGetProperty("application", out var app) && app.ValueKind == JsonValueKind.Object)
        {
            string state = LiveOrb.Read(app, "phase");
            int index = app.GetProperty("index").GetInt32();
            var steps = app.GetProperty("steps");
            applicationActive = state is "executing" or "paused" or "awaiting_authorization";
            hasTask = state == "executing";
            if (applicationActive || workflow.ValueKind != JsonValueKind.Object)
            {
                var operation = LiveOrb.Read(app, "operation");
                string scope = operation == "calculate" ? LiveOrb.Read(app, "value") : operation;
                task.Text = LiveOrb.Read(app, "app") + " · " + scope + " · " + state
                    + " · " + index + "/" + steps.GetArrayLength() + Environment.NewLine
                    + (hasTask && index < steps.GetArrayLength() ? LiveOrb.Read(steps[index], "expected")
                        : state == "awaiting_authorization" ? "Review and approve in the dashboard."
                        : state == "completed" && operation == "calculate" ? "Verified result  " + LiveOrb.Read(app, "result")
                        : LiveOrb.Read(app, "detail"));
                cancel.Enabled = applicationActive;
                if (applicationActive)
                {
                    pause.Text = hasTask ? "Pause task" : "Review task";
                    pause.Enabled = !LiveOrb.Flag(app, "pause_requested");
                }
            }
        }
        if (!json.TryGetProperty("history", out var history))
        {
            detail.Text = "Earlier backend · latest answer only";
            conversation.Text = LiveOrb.Read(json, "response");
            sending = false;
            EnableSend();
            return;
        }
        int turn = history.GetArrayLength() > 0 ? history[history.GetArrayLength()-1].GetProperty("id").GetInt32() : 0;
        if (turn != previousTurn || phase is "interrupted" or "error" || Environment.TickCount64 - sentAt > 10000)
            sending = false;
        previousTurn = turn;
        detail.Text = sending ? "Waiting for reply…" : phase == "thinking" ? "Checking your question…" : LiveOrb.Read(json, "detail");
        EnableSend();
        string current = history.GetRawText();
        if (current == previous) return;
        previous = current;
        conversation.Clear();
        foreach (var item in history.EnumerateArray())
        {
            string input = LiveOrb.Read(item, "input");
            string answer = LiveOrb.Read(item, "answer");
            if (input.Length > 0) Line((LiveOrb.Flag(item, "speech") ? "Heard   " : "You   ") + input, Muted);
            if (answer.Length > 0) Line("TRION   " + answer + Environment.NewLine, Ink);
        }
        conversation.ScrollToCaret();
    }

    internal void FocusInput() { Activate(); entry.Focus(); }
    internal void ShowError(string message) { sending = false; detail.Text = message; EnableSend(); }
    internal string Conversation => conversation.Text;
    internal bool HasTaskReview => task.Text.Contains("calculator") && task.Text.Contains("awaiting_authorization");
    internal void SubmitTestQuestion() { entry.Text = "Check my CPU"; send.PerformClick(); }
}
