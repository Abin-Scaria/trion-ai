param(
    [int]$BackendPort = 8000,
    [ValidateSet(5173, 4173)][int]$FrontendPort = 5173
)
$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python -PathType Leaf)) { throw 'The project virtual environment is missing.' }
Push-Location -LiteralPath $PSScriptRoot
try {
    & $python -m scripts.trion_launcher stop --backend-port $BackendPort --frontend-port $FrontendPort
    if ($LASTEXITCODE) { throw 'TRION did not confirm a managed shutdown. Check the local launcher log.' }
} finally { Pop-Location }
