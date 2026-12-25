$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $version = (Get-Content -LiteralPath 'frontend/package.json' -Raw | ConvertFrom-Json).version
    if ($version -notmatch '^[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9.-]+)?$') { throw 'Invalid version.' }
    $output = Join-Path $PSScriptRoot "data/desktop-build/$version"
    $env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
    $env:DOTNET_GENERATE_ASPNET_CERTIFICATE = 'false'
    $env:NUGET_PACKAGES = Join-Path $PSScriptRoot '.nuget\packages'
    Push-Location -LiteralPath frontend
    try {
        & npm.cmd run build
        if ($LASTEXITCODE) { throw 'Production frontend build failed.' }
    } finally { Pop-Location }
    & dotnet.exe restore desktop/Trion.Desktop.csproj --locked-mode
    if ($LASTEXITCODE) { throw 'WebView2 SDK restore failed.' }
    & dotnet.exe build desktop/Trion.Desktop.csproj -c Release --no-restore -o $output
    if ($LASTEXITCODE) { throw 'Native desktop build failed.' }
    Write-Host (Join-Path $output 'TRION AI.exe')
} finally { Pop-Location }
