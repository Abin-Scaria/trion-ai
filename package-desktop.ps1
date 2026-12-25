$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $version = (Get-Content -LiteralPath 'frontend/package.json' -Raw | ConvertFrom-Json).version
    if ($version -notmatch '^[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9.-]+)?$') { throw 'Invalid version.' }
    $stage = Join-Path $PSScriptRoot ('data/desktop-package/stage-' + [guid]::NewGuid())
    $build = Join-Path $PSScriptRoot "data/desktop-build/$version"
    if (!(Test-Path -LiteralPath (Join-Path $build 'TRION AI.exe'))) { throw 'Run build-desktop.ps1 first.' }
    $desktopVersion = (Get-Item -LiteralPath (Join-Path $build 'TRION AI.dll')).VersionInfo.ProductVersion
    if (($desktopVersion -split '\+', 2)[0] -ne $version) { throw 'Build version does not match the package version.' }
    if (!(Test-Path -LiteralPath 'frontend/dist/index.html')) { throw 'Production assets are missing.' }
    foreach ($folder in ('app','agent','backend','scripts','frontend')) {
        New-Item -ItemType Directory -Path (Join-Path $stage $folder) | Out-Null
    }
    $payload = @('TRION AI.exe','TRION AI.dll','TRION AI.deps.json','TRION AI.runtimeconfig.json',
        'Microsoft.Web.WebView2.Core.dll','Microsoft.Web.WebView2.WinForms.dll')
    foreach ($file in $payload) {
        Copy-Item -LiteralPath (Join-Path $build $file) -Destination (Join-Path $stage 'app')
    }
    $loader = Join-Path $build 'runtimes/win-x64/native/WebView2Loader.dll'
    $loaderStage = New-Item -ItemType Directory -Path (Join-Path $stage 'app/runtimes/win-x64/native')
    Copy-Item -LiteralPath $loader -Destination $loaderStage.FullName
    foreach ($folder in ('agent','backend')) {
        Get-ChildItem -LiteralPath $folder -File -Filter '*.py' | Copy-Item -Destination (Join-Path $stage $folder)
    }
    Copy-Item -LiteralPath 'scripts/native_backend.py','scripts/trion_launcher.py' -Destination (Join-Path $stage 'scripts')
    Copy-Item -LiteralPath 'frontend/dist' -Destination (Join-Path $stage 'frontend') -Recurse
    Copy-Item -LiteralPath 'desktop/install-desktop.ps1','desktop/uninstall-desktop.ps1','desktop/PORTABLE.md',
        'requirements.txt','requirements-assistant.txt','constraints-windows.txt','THIRD_PARTY_NOTICES.md',
        'RELEASE_NOTES.md' -Destination $stage
    $webviewLicense = Join-Path $PSScriptRoot '.nuget/packages/microsoft.web.webview2/1.0.4370.26/LICENSE.txt'
    if (Test-Path -LiteralPath $webviewLicense) {
        Copy-Item -LiteralPath $webviewLicense -Destination (Join-Path $stage 'WebView2-LICENSE.txt')
    }
    $webviewNotice = Join-Path (Split-Path -Parent $webviewLicense) 'NOTICE.txt'
    if (Test-Path -LiteralPath $webviewNotice) {
        Copy-Item -LiteralPath $webviewNotice -Destination (Join-Path $stage 'WebView2-NOTICE.txt')
    }
    foreach ($font in ('inter','jetbrains-mono')) {
        $fontLicense = Join-Path $PSScriptRoot "frontend/node_modules/@fontsource-variable/$font/LICENSE"
        Copy-Item -LiteralPath $fontLicense -Destination (Join-Path $stage "$font-OFL.txt")
    }
    New-Item -ItemType File -Path (Join-Path $stage '.portable') | Out-Null
    $zip = Join-Path $PSScriptRoot "data/desktop-package/TRION-AI-$version-win-x64-portable.zip"
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $temporaryZip = $stage + '.zip'
    [IO.Compression.ZipFile]::CreateFromDirectory($stage, $temporaryZip, [IO.Compression.CompressionLevel]::Optimal, $false)
    Move-Item -LiteralPath $temporaryZip -Destination $zip -Force
    Write-Host $zip
} finally { Pop-Location }
