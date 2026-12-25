using System.Text.Json;
using System.Text.Json.Serialization;
using System.Runtime.InteropServices;

namespace Trion;

internal sealed record Preferences(
    string StartupMode = "disabled", bool Animation = true, bool Greeting = false,
    bool Assessment = true, string Name = "", int Delay = 0,
    string Shortcut = "Ctrl+Alt+T", bool MinimizeToTray = true, bool Muted = false, int Volume = 65)
{
    public void Validate()
    {
        if (StartupMode is not ("disabled" or "window" or "tray") || Delay is < 0 or > 120 ||
            Volume is < 0 or > 100 || Name is null || Name.Length > 40 ||
            Name.Any(char.IsControl) || !ShortcutRegistration.TryParse(Shortcut, out _, out _))
            throw new ArgumentException("Choose a supported mode, shortcut, volume, name and startup delay.");
    }
}

internal sealed class PreferenceStore(string root)
{
    internal static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web)
    {
        UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow
    };
    private string FileName => Path.Combine(root, "preferences.json");
    public Preferences Load()
    {
        try
        {
            if (!File.Exists(FileName) || new FileInfo(FileName).Length > 4096) return new();
            var result = JsonSerializer.Deserialize<Preferences>(File.ReadAllText(FileName), Json) ?? new();
            result.Validate();
            return result;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or JsonException or ArgumentException)
        {
            return new();
        }
    }

    public void Save(Preferences value)
    {
        value.Validate();
        Directory.CreateDirectory(root);
        var temporary = FileName + ".new";
        File.WriteAllText(temporary, JsonSerializer.Serialize(value, Json));
        File.Move(temporary, FileName, overwrite: true);
    }
}

internal sealed class StartupShortcut(string folder, string executable, string workingDirectory)
{
    private const string Arguments = "--sign-in";
    private string PathName => Path.Combine(folder, "TRION AI.lnk");

    public string Status()
    {
        if (!File.Exists(PathName)) return "not_registered";
        try
        {
            return Read(link => string.Equals((string)link.TargetPath, executable, StringComparison.OrdinalIgnoreCase)
                && (string)link.Arguments == Arguments) ? "registered" : "different_installation";
        }
        catch { return "unavailable"; }
    }

    public void Apply(bool enabled)
    {
        var status = Status();
        if (status is "different_installation" or "unavailable")
            throw new InvalidOperationException("The existing TRION startup shortcut could not be verified.");
        if (!enabled)
        {
            if (status == "registered") File.Delete(PathName);
            return;
        }
        if (status == "registered") return;
        Directory.CreateDirectory(folder);
        Read(link =>
        {
            link.TargetPath = executable;
            link.Arguments = Arguments;
            link.WorkingDirectory = workingDirectory;
            link.Description = "TRION AI after Windows sign-in";
            link.Save();
            return true;
        });
    }

    private T Read<T>(Func<dynamic, T> operation)
    {
        var type = Type.GetTypeFromProgID("WScript.Shell", throwOnError: true)!;
        dynamic shell = Activator.CreateInstance(type)!;
        try
        {
            dynamic link = shell.CreateShortcut(PathName);
            try { return operation(link); }
            finally { Marshal.FinalReleaseComObject(link); }
        }
        finally { Marshal.FinalReleaseComObject(shell); }
    }
}

internal sealed class ShortcutRegistration(nint window) : IDisposable
{
    internal const int Id = 0x5452;
    internal const int Message = 0x0312;
    private bool registered;

    [DllImport("user32.dll", SetLastError = true)]
    private static extern bool RegisterHotKey(nint hWnd, int id, uint modifiers, uint key);
    [DllImport("user32.dll", SetLastError = true)]
    private static extern bool UnregisterHotKey(nint hWnd, int id);

    internal static bool TryParse(string? value, out uint flags, out uint key)
    {
        flags = 0x4000;
        key = 0;
        if (value == "") return true;
        if (value is null || value.Length > 26) return false;
        var parts = value.Split('+', StringSplitOptions.TrimEntries);
        if (parts.Length is < 2 or > 4) return false;
        foreach (var modifier in parts[..^1])
        {
            uint flag = modifier.ToUpperInvariant() switch { "ALT" => 1u, "CTRL" => 2u, "SHIFT" => 4u, _ => 0u };
            if (flag == 0 || (flags & flag) != 0) return false;
            flags |= flag;
        }
        var last = parts[^1].ToUpperInvariant();
        if (last.Length == 1 && char.IsAsciiLetterOrDigit(last[0])) key = last[0];
        else if (last.StartsWith('F') && int.TryParse(last.AsSpan(1), out int function) && function is >= 1 and <= 11)
            key = (uint)(111 + function);
        return key != 0;
    }

    public bool Apply(string value)
    {
        Dispose();
        if (!TryParse(value, out uint flags, out uint key)) return false;
        if (key == 0) return true;
        return registered = RegisterHotKey(window, Id, flags, key);
    }

    public void Dispose()
    {
        if (registered) UnregisterHotKey(window, Id);
        registered = false;
    }
}
