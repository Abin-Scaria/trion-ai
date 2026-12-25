param([string]$ShortcutRoot)
$ErrorActionPreference = 'Stop'
$exe = Join-Path $PSScriptRoot 'app\TRION AI.exe'
$shell = New-Object -ComObject WScript.Shell
$folders = if ($ShortcutRoot) {
    'Programs','Desktop','Startup' | ForEach-Object { Join-Path $ShortcutRoot $_ }
} else {
    'Programs','DesktopDirectory','Startup' | ForEach-Object { [Environment]::GetFolderPath($_) }
}
foreach ($folder in $folders) {
    if (!$folder) { continue }
    $path = Join-Path $folder 'TRION AI.lnk'
    if (!(Test-Path -LiteralPath $path -PathType Leaf)) { continue }
    $link = $shell.CreateShortcut($path)
    if ($link.TargetPath -eq $exe -and $link.Arguments -in @('', '--sign-in')) {
        Remove-Item -LiteralPath $path
    }
}
Write-Host 'Matching shortcuts were removed. Exit TRION before removing the extracted package. Owner data was preserved.'
