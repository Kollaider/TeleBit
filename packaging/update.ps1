# Обновление TeleBit: меняет только программные файлы, папку data не трогает.
param(
    [string]$Target = "",
    [switch]$NoStart,
    [switch]$NoStop
)

$ErrorActionPreference = "Stop"
$Source = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProgramItems = @(
    "TeleBit.exe",
    "_internal",
    "ui",
    "licensing",
    "README.txt",
    "update.bat",
    "update.ps1"
)
$BackupNames = @(
    "telebit.db",
    "telebit.db-wal",
    "telebit.db-shm",
    "license.dat",
    "secret.key",
    "sessions"
)

function Test-InstallDir([string]$Path) {
    if (-not $Path) { return $false }
    return Test-Path (Join-Path $Path "TeleBit.exe")
}

function Test-UserData([string]$Path) {
    $data = Join-Path $Path "data"
    if (-not (Test-Path $data)) { return $false }
    foreach ($name in @("telebit.db", "license.dat", "secret.key", "sessions")) {
        if (Test-Path (Join-Path $data $name)) { return $true }
    }
    return $false
}

function Resolve-Target([string]$Requested) {
    if ($Requested) {
        return [System.IO.Path]::GetFullPath($Requested)
    }
    if (Test-UserData $Source) {
        throw "Этот каталог уже рабочий: в data есть сессии или база. Распакуйте архив в другую папку и запустите update.bat с путём к рабочей установке."
    }
    $candidates = @(
        (Join-Path (Split-Path -Parent $Source) "TeleBit"),
        "C:\TeleBit",
        "D:\TeleBit"
    )
    foreach ($candidate in $candidates) {
        if ((Test-InstallDir $candidate) -and ([System.IO.Path]::GetFullPath($candidate) -ne $Source)) {
            return [System.IO.Path]::GetFullPath($candidate)
        }
    }
    $typed = Read-Host "Путь к рабочей папке TeleBit на сервере"
    if (-not $typed) {
        throw "Не указан путь к рабочей папке TeleBit."
    }
    return [System.IO.Path]::GetFullPath($typed)
}

function Stop-TeleBit {
    $procs = Get-Process -Name "TeleBit" -ErrorAction SilentlyContinue
    if (-not $procs) { return }
    Write-Host "Останавливаю TeleBit.exe..."
    $procs | Stop-Process -Force
    $deadline = (Get-Date).AddSeconds(20)
    while ((Get-Date) -lt $deadline) {
        if (-not (Get-Process -Name "TeleBit" -ErrorAction SilentlyContinue)) { return }
        Start-Sleep -Milliseconds 300
    }
    throw "TeleBit.exe всё ещё запущен. Закройте его и повторите обновление."
}

function Backup-UserData([string]$InstallDir) {
    $data = Join-Path $InstallDir "data"
    if (-not (Test-Path $data)) { return }
    $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
    $backup = Join-Path $data "update-backup-$stamp"
    New-Item -ItemType Directory -Path $backup | Out-Null
    foreach ($name in $BackupNames) {
        $from = Join-Path $data $name
        if (Test-Path $from) {
            Copy-Item -Path $from -Destination (Join-Path $backup $name) -Recurse -Force
        }
    }
    Write-Host "Резервная копия данных: $backup"
}

function Copy-ProgramFiles([string]$From, [string]$To) {
    New-Item -ItemType Directory -Path $To -Force | Out-Null
    foreach ($name in $ProgramItems) {
        $src = Join-Path $From $name
        if (-not (Test-Path $src)) { continue }
        $dst = Join-Path $To $name
        if (Test-Path $dst) {
            Remove-Item -Path $dst -Recurse -Force
        }
        Copy-Item -Path $src -Destination $dst -Recurse -Force
    }
}

$Target = Resolve-Target $Target
if (-not (Test-Path (Join-Path $Source "TeleBit.exe"))) {
    throw "В папке обновления нет TeleBit.exe: $Source"
}
if ([System.IO.Path]::GetFullPath($Target) -eq $Source) {
    throw "Папка обновления и рабочая папка совпадают. Распакуйте архив отдельно."
}

Write-Host "Источник: $Source"
Write-Host "Рабочая папка: $Target"
Write-Host "Папка data не изменяется."

if (-not $NoStop) {
    Stop-TeleBit
}
if (Test-UserData $Target) {
    Backup-UserData $Target
}
Copy-ProgramFiles $Source $Target

Write-Host "Обновление установлено. Сессии, лицензия и база сохранены в $Target\data"
if (-not $NoStart) {
    Start-Process -FilePath (Join-Path $Target "TeleBit.exe") -WorkingDirectory $Target
    Write-Host "TeleBit запущен."
}
