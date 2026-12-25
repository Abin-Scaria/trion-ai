param(
    [int]$BackendPort = 8000,
    [ValidateSet(5173, 4173)][int]$FrontendPort = 5173,
    [string]$Database,
    [switch]$NoBrowser
)
$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Run setup.ps1 before starting TRION.' }
$arguments = @('--backend-port', $BackendPort, '--frontend-port', $FrontendPort)
if ($Database) { $arguments += @('--database', [IO.Path]::GetFullPath($Database)) }
if ($NoBrowser) { $arguments += '--no-browser' }
Push-Location -LiteralPath $PSScriptRoot
try {
    & $python -m scripts.trion_launcher start @arguments
    if ($LASTEXITCODE) { throw 'TRION startup failed. See the launcher message and local logs.' }
} finally { Pop-Location }
