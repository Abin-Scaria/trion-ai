param([switch]$Development, [switch]$Assistant)
$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $node = Get-Command node.exe -ErrorAction Stop
    $npm = Get-Command npm.cmd -ErrorAction Stop
    $version = [version]((& $node.Source --version).TrimStart('v'))
    if (!(($version.Major -eq 20 -and $version.Minor -ge 19) -or $version -ge [version]'22.12')) {
        throw 'Install Node.js 20.19+ on the 20 line, or Node.js 22.12 or newer.'
    }
    $python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    if (!(Test-Path -LiteralPath $python -PathType Leaf)) {
        & py.exe -3.12 -m venv .venv
        if ($LASTEXITCODE) { throw 'Python 3.12 could not create the local virtual environment.' }
    }
    & $python -c "import sys; sys.exit(sys.version_info[:2] != (3, 12))"
    if ($LASTEXITCODE) { throw 'This release expects Python 3.12 in .venv.' }
    $requirements = @('-r', 'requirements.txt')
    if ($Development) { $requirements += @('-r', 'requirements-dev.txt') }
    if ($Assistant) { $requirements += @('-r', 'requirements-assistant.txt') }
    & $python -m pip install @requirements
    if ($LASTEXITCODE) { throw 'Python dependency installation failed.' }
    & $python -m pip check
    if ($LASTEXITCODE) { throw 'Python dependency consistency check failed.' }
    if (Test-Path -LiteralPath 'frontend/node_modules') {
        Write-Host 'Reusing existing node_modules. Run npm.cmd ci in frontend to refresh it from the lockfile.'
    } else {
        & $npm.Source --prefix frontend ci
        if ($LASTEXITCODE) { throw 'Frontend dependency installation failed.' }
    }
    Write-Host 'Start TRION to initialize its ignored SQLite database and owner key. Gemini, web research and microphone access start disabled.'
} finally {
    Pop-Location
}
