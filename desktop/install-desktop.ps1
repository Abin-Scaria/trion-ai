param([switch]$DesktopShortcut, [switch]$Assistant, [string]$ShortcutRoot)
$ErrorActionPreference = 'Stop'
$exe = Join-Path $PSScriptRoot 'app\TRION AI.exe'
if (!(Test-Path -LiteralPath $exe -PathType Leaf)) { throw 'Extract the complete TRION portable package first.' }
$dotnet = Get-Command dotnet.exe -ErrorAction Stop
$runtimes = & $dotnet.Source --list-runtimes
if (!($runtimes -match '^Microsoft.WindowsDesktop.App 10\.') -or !($runtimes -match '^Microsoft.AspNetCore.App 10\.')) {
    throw 'Install the .NET 10 x64 Windows Desktop and ASP.NET Core runtimes from Microsoft.'
}
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
Push-Location -LiteralPath $PSScriptRoot
try {
    if (!(Test-Path -LiteralPath $python)) {
        & py.exe -3.12 -m venv .venv
        if ($LASTEXITCODE) { throw 'Python 3.12 is required.' }
    }
    & $python -c "import sys; sys.exit(sys.version_info[:2] != (3, 12))"
    if ($LASTEXITCODE) { throw 'The local environment must use Python 3.12.' }
    $dependencyFile = if ($Assistant) { 'requirements-assistant.txt' } else { 'requirements.txt' }
    & $python -m pip install --disable-pip-version-check --quiet -r $dependencyFile
    if ($LASTEXITCODE) { throw 'TRION dependency setup failed.' }
    & $python -m pip check
    if ($LASTEXITCODE) { throw 'TRION dependency consistency check failed.' }
} finally { Pop-Location }

function Add-TrionLink([string]$Folder) {
    if (!$Folder) { throw 'The current user shortcut folder is unavailable.' }
    New-Item -ItemType Directory -Path $Folder -Force | Out-Null
    $file = Join-Path $Folder 'TRION AI.lnk'
    $link = $shell.CreateShortcut($file)
    if ((Test-Path -LiteralPath $file) -and ($link.TargetPath -ne $exe -or $link.Arguments)) {
        throw 'A different TRION shortcut exists in this folder. Remove or rename it explicitly first.'
    }
    $link.TargetPath = $exe
    $link.WorkingDirectory = $PSScriptRoot
    $link.IconLocation = "$exe,0"
    $link.Description = 'TRION AI local Windows desktop'
    $link.Save()
}
$shell = New-Object -ComObject WScript.Shell
if ($ShortcutRoot) {
    Add-TrionLink (Join-Path $ShortcutRoot 'Programs')
    if ($DesktopShortcut) { Add-TrionLink (Join-Path $ShortcutRoot 'Desktop') }
} else {
    Add-TrionLink ([Environment]::GetFolderPath('Programs'))
    if ($DesktopShortcut) { Add-TrionLink ([Environment]::GetFolderPath('DesktopDirectory')) }
}
Write-Host 'Open TRION AI from the shortcut or app folder. Startup and the microphone remain disabled by default.'
