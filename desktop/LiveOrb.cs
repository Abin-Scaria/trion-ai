using System.Drawing.Drawing2D;
using System.Text.Json;

namespace Trion;

internal sealed partial class LiveOrb : Form
{
    private readonly Func<string, string?, Task> command;
    private readonly Action<Point, int> save;
    private readonly ContextMenuStrip menu = new();
    private readonly ToolTip tooltip = new();
    private readonly System.Windows.Forms.Timer paint = new() { Interval = 250 };
    private string state = "connecting";
    private string response = "";
    private readonly LivePanel panel;
    private Color accent;
    private bool muted, micEnabled, reduced;
    private float level;
    private Point down, initial;
    private bool dragged;
    private int size, angle;
    public bool Expanded => panel.Visible;

    public LiveOrb(Func<string, string?, Task> command, Action<Point, int> save, Point? initialLocation, int diameter)
    {
        this.command = command;
        panel = new LivePanel(command, TogglePanel);
        this.save = save;
        size = Math.Clamp(diameter, 72, 100);
        Text = "TRION Live Companion";
        AccessibleName = Text;
        FormBorderStyle = FormBorderStyle.None;
        StartPosition = FormStartPosition.Manual;
        ShowInTaskbar = false;
        TopMost = true;
        DoubleBuffered = true;
        BackColor = Color.FromArgb(8, 11, 15);
        var area = Screen.FromPoint(initialLocation ?? Cursor.Position).WorkingArea;
        Location = initialLocation ?? new Point(area.Right - 114, area.Bottom - 114);
        paint.Tick += (_, _) => { angle = (angle + 8) % 360; Invalidate(); };
        menu.Opening += (_, _) => BuildMenu();
        ContextMenuStrip = menu;
        DpiChanged += (_, _) => BeginInvoke(ApplySize);
        VisibleChanged += (_, _) => UpdateAnimation();
        Shown += (_, _) => ApplySize();
        UpdateTip();
    }

    protected override bool ShowWithoutActivation => true;
    protected override CreateParams CreateParams
    {
        get { var p = base.CreateParams; p.ExStyle |= 0x08000000 | 0x00000080; return p; }
    }

    private void ApplySize()
    {
        if (IsDisposed) return;
        int diameter = LogicalToDeviceUnits(size);
        Size = new Size(diameter, diameter);
        var area = Screen.FromPoint(Location).WorkingArea;
        Location = new Point(Math.Clamp(Left, area.Left, Math.Max(area.Left, area.Right - Width)),
                             Math.Clamp(Top, area.Top, Math.Max(area.Top, area.Bottom - Height)));
        using var path = new GraphicsPath();
        path.AddEllipse(ClientRectangle);
        Region?.Dispose();
        Region = new Region(path);
        PlacePanel();
        Invalidate();
    }

    public void UpdateState(JsonElement json)
    {
        state = Read(json, "phase");
        muted = Flag(json, "muted");
        micEnabled = Flag(json, "mic_enabled");
        if ((state == "listening" && !Flag(json, "mic_active")) || (state == "speaking" && !Flag(json, "speaker_active"))) state = "ready";
        level = state == "listening" && json.TryGetProperty("level", out var audio) && audio.TryGetSingle(out var value)
            ? Math.Clamp(value, 0, 1) : 0;
        response = Read(json, "response");
        accent = state switch {
            "listening" => Color.FromArgb(34, 211, 238), "thinking" or "understanding" => Color.FromArgb(184, 145, 255),
            "connecting" or "awaiting_confirmation" => Color.FromArgb(255, 180, 84),
            "executing" => Color.FromArgb(74, 222, 128), "error" => Color.FromArgb(255, 121, 116),
            "paused" or "inactive" or "ended" => Color.Gray, _ => Color.FromArgb(249, 115, 22)
        };
        panel.UpdateState(json, state, accent);
        UpdateAnimation();
        UpdateTip();
        Invalidate();
    }

    internal static string Read(JsonElement json, string key) => json.ValueKind == JsonValueKind.Object &&
        json.TryGetProperty(key, out var item) && item.ValueKind == JsonValueKind.String ? item.GetString() ?? "" : "";
    internal static bool Flag(JsonElement json, string key) => json.TryGetProperty(key, out var item) && item.ValueKind == JsonValueKind.True;
    private void UpdateTip() => tooltip.SetToolTip(this, "TRION Live · " + state);
    private void UpdateAnimation() => paint.Enabled = Visible && !reduced && SystemInformation.UIEffectsEnabled &&
        state is "connecting" or "thinking" or "listening" or "speaking" or "executing";

    private void BuildMenu()
    {
        menu.Items.Clear();
        menu.Items.Add("TRION Live · " + state).Enabled = false;
        menu.Items.Add(Expanded ? "Collapse" : "Open conversation", null, (_, _) => TogglePanel());
        Add(muted ? "Unmute microphone" : "Mute microphone", muted ? "unmute" : "mute").Enabled = micEnabled;
        Add("Stop speaking / interrupt", "interrupt");
        var appearance = new ToolStripMenuItem("Orb appearance");
        foreach (int diameter in new[] { 74, 86, 98 })
            appearance.DropDownItems.Add($"{diameter} px", null, (_, _) => { size = diameter; ApplySize(); save(Location, size); });
        appearance.DropDownItems.Add("Toggle reduced motion", null, (_, _) => { reduced = !reduced; UpdateAnimation(); });
        menu.Items.Add(appearance);
        Add("Restore dashboard", "restore");
        Add("End Live", "end");
        Add("Emergency stop", "emergency");
    }

    private ToolStripItem Add(string label, string operation) =>
        menu.Items.Add(label, null, async (_, _) => await command(operation, null));

    private void TogglePanel()
    {
        if (panel.Visible) { panel.Hide(); return; }
        PlacePanel();
        panel.Show();
        panel.FocusInput();
    }

    private void PlacePanel()
    {
        var area = Screen.FromControl(this).WorkingArea;
        int gap = LogicalToDeviceUnits(8);
        int width = Math.Min(area.Width, LogicalToDeviceUnits(438));
        int height = Math.Min(area.Height, LogicalToDeviceUnits(584));
        int left = Left - area.Left >= area.Right - Right ? Left - width - gap : Right + gap;
        int top = Top + Height / 2 - height / 2;
        if (area.Width < width + Width + gap)
            top = Top - area.Top >= area.Bottom - Bottom ? Top - height - gap : Bottom + gap;
        panel.Bounds = new Rectangle(Math.Clamp(left, area.Left, area.Right - width),
                                     Math.Clamp(top, area.Top, area.Bottom - height), width, height);
    }

    internal void ShowError(string message) => panel.ShowError(message);

    protected override void OnMouseDown(MouseEventArgs e)
    {
        base.OnMouseDown(e);
        if (e.Button != MouseButtons.Left) return;
        down = PointToScreen(e.Location);
        initial = Location;
        dragged = false;
        Capture = true;
    }

    protected override void OnMouseMove(MouseEventArgs e)
    {
        base.OnMouseMove(e);
        if (!Capture || e.Button != MouseButtons.Left) return;
        var now = PointToScreen(e.Location);
        var delta = new Size(now.X - down.X, now.Y - down.Y);
        if (!dragged && Math.Abs(delta.Width) + Math.Abs(delta.Height) < 6) return;
        dragged = true;
        Location = initial + delta;
        if (Expanded) PlacePanel();
    }

    protected override void OnMouseUp(MouseEventArgs e)
    {
        base.OnMouseUp(e);
        if (e.Button != MouseButtons.Left) return;
        Capture = false;
        if (dragged) { ApplySize(); save(Location, size); }
        else TogglePanel();
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        base.OnPaint(e);
        e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
        var color = accent;
        float inset = Width * .11f;
        var ring = new RectangleF(inset, inset, Width - inset * 2, Height - inset * 2);
        using var shadow = new Pen(Color.FromArgb(52, color), 6);
        using var edge = new Pen(color, 2);
        e.Graphics.DrawEllipse(shadow, ring);
        for (int i = 0; i < 4; i++) e.Graphics.DrawArc(edge, ring, angle + i * 90, 68);
        using var inner = new Pen(Color.FromArgb(90, color), 1);
        ring.Inflate(-Width * .07f, -Width * .07f);
        e.Graphics.DrawEllipse(inner, ring);
        using var font = new Font("Segoe UI", 10, FontStyle.Bold);
        TextRenderer.DrawText(e.Graphics, "TRION", font, ClientRectangle, Color.Gainsboro,
            TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter);
        if (level > 0)
            e.Graphics.DrawLine(edge, Width * (.5f - level * .22f), Height * .69f, Width * (.5f + level * .22f), Height * .69f);
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing) { paint.Dispose(); menu.Dispose(); tooltip.Dispose(); panel.Dispose(); }
        base.Dispose(disposing);
    }
}
