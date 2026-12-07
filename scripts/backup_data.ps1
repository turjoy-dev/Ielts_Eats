<#
.SYNOPSIS
    1-Click SQLite Online Backup CLI for IELTS Eats (retains latest 10 snapshots).
.DESCRIPTION
    Uses Python's sqlite3.Connection.backup() Online Backup API to produce a
    transactionally consistent, SHA-256 verified .zip snapshot of ielts_prep.db,
    vocab.db, and question_bank.db into data\backups\ without ever copying API keys
    or .env secrets. Automatically retains the latest 10 snapshots.
.PARAMETER KeepLatest
    Maximum number of backup snapshots to retain in data\backups\ (default: 10).
.EXAMPLE
    .\scripts\backup_data.ps1
    .\scripts\backup_data.ps1 -KeepLatest 14
#>
[CmdletBinding()]
param(
    [ValidateRange(1, 100)]
    [int]$KeepLatest = 10
)

$ErrorActionPreference = "Stop"

$RootDir = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$ApiDir = Join-Path $RootDir "apps\api"
$VenvPython = Join-Path $ApiDir ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Host "[ERROR] Python virtual environment not found at: $VenvPython" -ForegroundColor Red
    exit 1
}

$pyCode = @"
import json, sys
sys.path.insert(0, r'$ApiDir')
from app.application.backup_service import BackupService
res = BackupService().write_local_backup(prefix='ielts_eats_backup', keep_latest=$KeepLatest)
print(json.dumps({
    'filename': res['filename'],
    'path': res['path'],
    'size_bytes': res['size_bytes'],
    'created_at_utc': res['created_at_utc'],
    'pruned_count': res['pruned_count'],
    'databases': {k: {'size_bytes': v['size_bytes'], 'sha256_prefix': v['sha256'][:12]} for k, v in res['manifest']['databases'].items()}
}, indent=2))
"@

Write-Host "Running SQLite Online Backup (zero raw file copy, zero secrets)..." -ForegroundColor Cyan
$output = & $VenvPython -c $pyCode
if ($LASTEXITCODE -ne 0) {
    Write-Host "[ERROR] Backup failed with exit code $LASTEXITCODE" -ForegroundColor Red
    exit $LASTEXITCODE
}

Write-Host "[OK] Online Backup completed cleanly:" -ForegroundColor Green
Write-Host $output
