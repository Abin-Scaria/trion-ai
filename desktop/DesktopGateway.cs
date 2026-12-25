using System.Collections.Concurrent;
using System.Net;
using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Hosting.Server;
using Microsoft.AspNetCore.Hosting.Server.Features;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Http.Features;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;

namespace Trion;

internal sealed class DesktopGateway(DesktopBackend backend, string frontend) : IAsyncDisposable
{
    private const string OwnerHeader = "X-TRION-Memory-Key";
    private readonly HttpClient client = new(new HttpClientHandler
    {
        AllowAutoRedirect = false, UseProxy = false, UseCookies = false
    }) { Timeout = TimeSpan.FromSeconds(25) };
    private readonly ConcurrentDictionary<Guid, string> sessions = new();
    private readonly ConcurrentDictionary<Guid, bool> mutedSpeechPreferences = new();
    private readonly ConcurrentDictionary<Guid, string> liveSessions = new();
    private long visionPickerUntil;
    private WebApplication? server;
    public string Origin { get; private set; } = "";
    public string Token { get; } = Convert.ToHexString(RandomNumberGenerator.GetBytes(32));
    public bool Muted { get; set; }
    public const string HostHeader = "X-Trion-Native-View";
    private string BackendOrigin => $"http://127.0.0.1:{backend.Port}";
    private static readonly HashSet<string> Pages = ["/", "/assistant", "/overview", "/performance", "/processes",
        "/intelligence", "/predictions", "/memory", "/settings", "/api-manager", "/live"];

    public bool IsLocal(string location) =>
        Uri.TryCreate(location, UriKind.Absolute, out var uri) && uri.GetLeftPart(UriPartial.Authority) == Origin
        && string.IsNullOrEmpty(uri.UserInfo);
    public bool IsPage(string location) =>
        IsLocal(location) && Pages.Contains(new Uri(location).AbsolutePath);

    public bool ConsumeVisionPicker() => Interlocked.Exchange(ref visionPickerUntil, 0) > Environment.TickCount64;

    public void DisarmVisionPicker() => Interlocked.Exchange(ref visionPickerUntil, 0);

    public async Task StartAsync()
    {
        if (!File.Exists(Path.Combine(frontend, "index.html")))
            throw new FileNotFoundException("Build the production frontend before starting the desktop application.");
        var builder = WebApplication.CreateSlimBuilder();
        builder.Logging.ClearProviders();
        builder.WebHost.ConfigureKestrel(options =>
        {
            options.Listen(IPAddress.Loopback, 0);
            options.Limits.MaxRequestBodySize = 16_384;
            options.Limits.MaxRequestLineSize = 8192;
            options.Limits.RequestHeadersTimeout = TimeSpan.FromSeconds(5);
        });
        server = builder.Build();
        server.Run(HandleAsync);
        await server.StartAsync();
        Origin = server.Services.GetRequiredService<IServer>().Features.Get<IServerAddressesFeature>()!.Addresses.Single();
    }

    private async Task HandleAsync(HttpContext context)
    {
        var request = context.Request;
        var response = context.Response;
        var supplied = request.Headers[HostHeader].ToString();
        if (supplied.Length != Token.Length || !CryptographicOperations.FixedTimeEquals(
                Encoding.ASCII.GetBytes(supplied), Encoding.ASCII.GetBytes(Token)))
        {
            response.StatusCode = 403;
            return;
        }
        string path = request.Path.Value ?? "/";
        string browserOrigin = request.Headers.Origin.ToString();
        if ((browserOrigin.Length != 0 && browserOrigin != Origin) ||
            request.Headers["Sec-Fetch-Site"] == "cross-site")
        {
            response.StatusCode = 403;
            return;
        }
        if (path.StartsWith("/api/v1/", StringComparison.Ordinal) || path == "/health")
        {
            await ProxyAsync(context);
            return;
        }
        if (!HttpMethods.IsGet(request.Method) && !HttpMethods.IsHead(request.Method))
        {
            response.StatusCode = 405;
            return;
        }
        string? file = Pages.Contains(path) ? Path.Combine(frontend, "index.html") : Asset(path);
        if (file is null || !File.Exists(file))
        {
            response.StatusCode = 404;
            return;
        }
        response.Headers.ContentSecurityPolicy = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; " +
            "font-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-src 'none'; " +
            "frame-ancestors 'none'; form-action 'self'";
        response.Headers.XContentTypeOptions = "nosniff";
        response.Headers["Referrer-Policy"] = "no-referrer";
        response.ContentType = Path.GetExtension(file) switch
        {
            ".html" => "text/html; charset=utf-8", ".js" => "text/javascript; charset=utf-8",
            ".css" => "text/css; charset=utf-8", ".woff2" => "font/woff2",
            ".png" => "image/png", ".svg" => "image/svg+xml", _ => "application/octet-stream"
        };
        if (HttpMethods.IsGet(request.Method)) await response.SendFileAsync(file, context.RequestAborted);
    }

    private string? Asset(string path)
    {
        const string prefix = "/assets/";
        if (!path.StartsWith(prefix, StringComparison.Ordinal)) return null;
        var name = path[prefix.Length..];
        if (name.Length is 0 or > 170 || name.Contains("..", StringComparison.Ordinal) ||
            name.Any(c => !char.IsAsciiLetterOrDigit(c) && c != '-' && c != '_' && c != '.'))
            return null;
        return Path.Combine(frontend, "assets", name);
    }

    private async Task ProxyAsync(HttpContext context)
    {
        var request = context.Request;
        var response = context.Response;
        string path = request.Path.Value!;
        if (request.Method is not ("GET" or "POST" or "PUT" or "PATCH" or "DELETE") ||
            path.Contains("..", StringComparison.Ordinal) || path.Contains('%') ||
            path.Any(c => !char.IsAsciiLetterOrDigit(c) && c is not ('/' or '_' or '-')))
        {
            response.StatusCode = 400;
            return;
        }
        if (!backend.Available)
        {
            response.StatusCode = 503;
            await response.WriteAsJsonAsync(new { detail = new { code = "backend_unavailable", message = "TRION is checking its local backend." } });
            return;
        }
        bool mutation = !HttpMethods.IsGet(request.Method);
        if (mutation && request.Headers.Origin.ToString() != Origin)
        {
            response.StatusCode = 403;
            return;
        }

        using var upstream = new HttpRequestMessage(new HttpMethod(request.Method), BackendOrigin + path + request.QueryString);
        upstream.Headers.TryAddWithoutValidation("Origin", BackendOrigin);
        var owner = request.Headers[OwnerHeader].ToString();
        if (owner.Length == 43 && owner.All(c => char.IsAsciiLetterOrDigit(c) || c is '-' or '_'))
            upstream.Headers.TryAddWithoutValidation(OwnerHeader, owner);
        Guid session = default;
        bool liveStart = path == "/api/v1/live/start";
        try
        {
            if (mutation)
            {
                if (request.ContentType?.Split(';')[0].Trim() != "application/json")
                {
                    response.StatusCode = 415;
                    return;
                }
                using var content = new MemoryStream();
                if (path == "/api/v1/live/vision/frame" &&
                    context.Features.Get<IHttpMaxRequestBodySizeFeature>() is { IsReadOnly: false } size)
                    size.MaxRequestBodySize = 580_000;
                using var deadline = CancellationTokenSource.CreateLinkedTokenSource(context.RequestAborted);
                deadline.CancelAfter(5000);
                await request.Body.CopyToAsync(content, deadline.Token);
                byte[] bytes = content.ToArray();
                if (liveStart)
                {
                    var body = System.Text.Json.Nodes.JsonNode.Parse(bytes) as System.Text.Json.Nodes.JsonObject;
                    if (body?["session_id"] is System.Text.Json.Nodes.JsonValue identity
                        && identity.TryGetValue<string>(out var value)) Guid.TryParse(value, out session);
                    if (body is not null && Muted)
                    {
                        body["speaker_muted"] = true;
                        bytes = JsonSerializer.SerializeToUtf8Bytes(body);
                    }
                }
                if (path.StartsWith("/api/v1/desktop/", StringComparison.Ordinal))
                {
                    using var data = JsonDocument.Parse(bytes);
                    if (data.RootElement.TryGetProperty("session_id", out var field)) field.TryGetGuid(out session);
                    if (Muted && session != Guid.Empty && sessions.ContainsKey(session)
                        && path.EndsWith("/voice/settings", StringComparison.Ordinal))
                    {
                        var body = System.Text.Json.Nodes.JsonNode.Parse(bytes);
                        if (body?["settings"] is System.Text.Json.Nodes.JsonObject settings)
                        {
                            if (settings["speak"] is System.Text.Json.Nodes.JsonValue choice
                                && choice.TryGetValue<bool>(out var speak))
                                mutedSpeechPreferences[session] = speak;
                            settings["speak"] = false;
                            bytes = JsonSerializer.SerializeToUtf8Bytes(body);
                        }
                    }
                }
                upstream.Content = new ByteArrayContent(bytes);
                upstream.Content.Headers.ContentType = new MediaTypeHeaderValue("application/json");
            }
            using var result = await client.SendAsync(upstream, HttpCompletionOption.ResponseHeadersRead, context.RequestAborted);
            if (path == "/api/v1/live/vision/authorize" && result.IsSuccessStatusCode)
                Interlocked.Exchange(ref visionPickerUntil, Environment.TickCount64 + 30_000);
            if (path is "/api/v1/live/vision/stop" or "/api/v1/live/vision/pause" or "/api/v1/live/vision/select")
                DisarmVisionPicker();
            if (result.IsSuccessStatusCode && session != Guid.Empty && owner.Length == 43)
            {
                if (liveStart)
                {
                    liveSessions.Clear();
                    liveSessions[session] = owner;
                }
                else if (path.EndsWith("/lock-session", StringComparison.Ordinal))
                {
                    sessions.TryRemove(session, out _);
                    mutedSpeechPreferences.TryRemove(session, out _);
                }
                else if (sessions.Count < 8 || sessions.ContainsKey(session)) sessions[session] = owner;
                if (Muted && path.EndsWith("/voice/enable", StringComparison.Ordinal))
                    await ControlAsync(session, owner, "mute");
            }
            response.StatusCode = (int)result.StatusCode;
            response.ContentType = result.Content.Headers.ContentType?.ToString() ?? "application/json";
            response.Headers.CacheControl = "no-store";
            await result.Content.CopyToAsync(response.Body, context.RequestAborted);
        }
        catch (JsonException) when (!response.HasStarted) { response.StatusCode = 422; }
        catch (OperationCanceledException) when (!response.HasStarted) { response.StatusCode = 504; }
        catch (HttpRequestException) when (!response.HasStarted) { response.StatusCode = 502; }
    }

    public async Task<JsonElement?> ProbeAsync(string path, bool ownerEndpoint = false)
    {
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(4));
        try
        {
            using var result = await client.GetAsync(BackendOrigin + path, deadline.Token);
            if (ownerEndpoint) return JsonSerializer.SerializeToElement(new { locked = result.StatusCode == HttpStatusCode.Forbidden });
            if (!result.IsSuccessStatusCode) return null;
            using var document = await JsonDocument.ParseAsync(await result.Content.ReadAsStreamAsync(deadline.Token),
                cancellationToken: deadline.Token);
            return document.RootElement.Clone();
        }
        catch (Exception e) when (e is HttpRequestException or OperationCanceledException or JsonException) { return null; }
    }

    private async Task ControlAsync(Guid session, string owner, string operation)
    {
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(4));
        try
        {
            using var request = new HttpRequestMessage(HttpMethod.Post, BackendOrigin + "/api/v1/desktop/" +
                (operation == "revoke" ? "lock-session" : operation == "disable" ? "voice/disable" : "voice/settings"));
            request.Headers.Add(OwnerHeader, owner);
            request.Headers.Add("Origin", BackendOrigin);
            object body = new { session_id = session };
            if (operation is "mute" or "unmute")
            {
                using var get = new HttpRequestMessage(HttpMethod.Get, BackendOrigin + "/api/v1/desktop/status?session_id=" + session);
                get.Headers.Add(OwnerHeader, owner);
                using var state = await client.SendAsync(get, deadline.Token);
                if (!state.IsSuccessStatusCode) return;
                using var json = JsonDocument.Parse(await state.Content.ReadAsStringAsync(deadline.Token));
                if (!json.RootElement.GetProperty("enabled").GetBoolean()) return;
                var settings = System.Text.Json.Nodes.JsonNode.Parse(json.RootElement.GetProperty("settings").GetRawText())!;
                if (operation == "mute")
                {
                    mutedSpeechPreferences.TryAdd(session, settings["speak"]!.GetValue<bool>());
                    settings["speak"] = false;
                }
                else if (mutedSpeechPreferences.TryRemove(session, out bool previous)) settings["speak"] = previous;
                else return;
                body = new { session_id = session, settings };
            }
            request.Content = new StringContent(JsonSerializer.Serialize(body), Encoding.UTF8, "application/json");
            using var result = await client.SendAsync(request, deadline.Token);
        }
        catch (Exception e) when (e is HttpRequestException or OperationCanceledException or JsonException or KeyNotFoundException) { }
    }

    public async Task OwnerControlAsync(string operation)
    {
        if (operation is "mute" or "disable" or "revoke" or "live_end")
        {
            DisarmVisionPicker();
            var live = liveSessions.ToArray();
            liveSessions.Clear();
            await Task.WhenAll(live.Select(item => EndLiveAsync(item.Key, item.Value)));
        }
        if (operation == "live_end") return;
        await Task.WhenAll(sessions.Select(item => ControlAsync(item.Key, item.Value, operation)));
        if (operation == "revoke")
        {
            sessions.Clear();
            mutedSpeechPreferences.Clear();
        }
    }

    internal async Task<JsonElement?> LiveRequestAsync(Guid session, string operation, object payload)
    {
        if (!liveSessions.TryGetValue(session, out string? owner)) return null;
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(3));
        try
        {
            using var request = new HttpRequestMessage(operation == "preferences" ? HttpMethod.Put : HttpMethod.Post,
                BackendOrigin + "/api/v1/live/" + operation);
            request.Headers.Add(OwnerHeader, owner);
            request.Headers.Add("Origin", BackendOrigin);
            request.Content = new StringContent(JsonSerializer.Serialize(payload), Encoding.UTF8, "application/json");
            using var response = await client.SendAsync(request, deadline.Token);
            if (!response.IsSuccessStatusCode) return null;
            using var json = JsonDocument.Parse(await response.Content.ReadAsStringAsync(deadline.Token));
            return json.RootElement.Clone();
        }
        catch (Exception e) when (e is HttpRequestException or OperationCanceledException or JsonException or ObjectDisposedException)
        { return null; }
    }

    private async Task EndLiveAsync(Guid session, string owner)
    {
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(4));
        try
        {
            using var request = new HttpRequestMessage(HttpMethod.Post, BackendOrigin + "/api/v1/live/control");
            request.Headers.Add(OwnerHeader, owner);
            request.Headers.Add("Origin", BackendOrigin);
            request.Content = new StringContent(JsonSerializer.Serialize(new { session_id = session, operation = "end" }),
                Encoding.UTF8, "application/json");
            using var result = await client.SendAsync(request, deadline.Token);
        }
        catch (Exception e) when (e is HttpRequestException or OperationCanceledException) { }
    }

    public async ValueTask DisposeAsync()
    {
        if (server is not null)
        {
            using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(5));
            await server.StopAsync(timeout.Token);
            await server.DisposeAsync();
        }
        client.Dispose();
    }
}
