<#
.SYNOPSIS
    Nightly backup: pg_dump to the local disk, copy to S3, and keep only the
    newest 14 copies (plus ever fewer locally).  Uses the EC2 instance role,
    so no access keys are stored on the server.

.DESCRIPTION
    Run from Task Scheduler every night, for example:
        powershell.exe -NoProfile -ExecutionPolicy Bypass -File
            C:\labregister\deploy\backup.ps1 -Bucket s3://labregister-backups

    The script keeps the newest <Keep> objects under <S3Prefix> in the bucket
    and the newest <Keep> local dumps in $BackupDir.

.PARAMETER Bucket
    S3 bucket (with s3:// prefix) to copy backups to. Required.
.PARAMETER Prefix
    Folder inside the bucket to keep backups under. Default: labregister.
.PARAMETER Keep
    How many backups to keep. Default: 14.
.PARAMETER DbName
    Database to dump. Default: labregister.
.PARAMETER DbUser
    Database user. Default: labregister.
.PARAMETER DbHost
    Database host. Default: 127.0.0.1.
.PARAMETER PgDump
    Full path to pg_dump.exe. Default: C:\Program Files\PostgreSQL\16\bin\pg_dump.exe.
.PARAMETER AwsExe
    Path to the AWS CLI or "aws" if on PATH. Default: aws.
.PARAMETER BackupDir
    Local folder for dumps. Default: C:\labregister\backups.
.PARAMETER KeepLocal
    How many local dumps to keep. Defaults to the same value as -Keep.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Bucket,
    [string]$Prefix = "labregister",
    [int]$Keep = 14,
    [string]$DbName = "labregister",
    [string]$DbUser = "labregister",
    [string]$DbHost = "127.0.0.1",
    [string]$PgDump = "C:\Program Files\PostgreSQL\16\bin\pg_dump.exe",
    [string]$AwsExe = "aws",
    [string]$BackupDir = "C:\labregister\backups",
    [int]$KeepLocal = $Keep
)

$ErrorActionPreference = "Stop"
$stamp = Get-Date -Format "yyyy-MM-dd_HHmmss"
$dumpFile = Join-Path $BackupDir "$Prefix-$stamp.dump"
$logFile = Join-Path $BackupDir "backup.log"

function Write-Log([string]$msg) {
    $line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')  $msg"
    Write-Host $line
    Add-Content -Path $logFile -Value $line
}

try {
    New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
    if (-not (Test-Path $PgDump)) { throw "pg_dump.exe not found at $PgDump" }

    Write-Log "Starting backup of $DbName"
    # Custom format (-F c) with compression; -Z 9 shrinks the S3 copy.
    & $PgDump -h $DbHost -U $DbUser -d $DbName -F c -Z 9 -f $dumpFile 2>&1 | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "pg_dump failed (exit $LASTEXITCODE) - see output above" }
    if (-not (Test-Path $dumpFile)) { throw "pg_dump wrote no file: $dumpFile" }

    Write-Log "Uploading $dumpFile to $Bucket/$Prefix/"
    & $AwsExe s3 cp $dumpFile "$Bucket/$Prefix/" --only-show-errors
    if ($LASTEXITCODE -ne 0) { throw "aws s3 cp failed (exit $LASTEXITCODE)" }

    # Keep only the newest <Keep> objects under the prefix.
    $json = & $AwsExe s3api list-objects-v2 --bucket $Bucket.Replace("s3://", "") --prefix "$Prefix/" --query "Contents[].{Key:Key,LastModified:LastModified}" --output json
    if ($LASTEXITCODE -ne 0) { throw "aws s3api list-objects-v2 failed (exit $LASTEXITCODE)" }
    $objects = $json | ConvertFrom-Json
    if ($objects) {
        $toDelete = $objects | Sort-Object LastModified -Descending | Select-Object -Skip $Keep
        if ($toDelete) {
            $keys = $toDelete | ForEach-Object { @{ Key = $_.Key } }
            Write-Log "Pruning $($keys.Count) old backup(s) from S3"
            & $AwsExe s3api delete-objects --bucket $Bucket.Replace("s3://", "") `
                --delete (ConvertTo-Json @{ Objects = @($keys); Quiet = $true } -Compress) `
                --only-show-errors
            if ($LASTEXITCODE -ne 0) { throw "aws s3api delete-objects failed (exit $LASTEXITCODE)" }
        }
    }

    # Prune local dumps too.
    Get-ChildItem $BackupDir -Filter "$Prefix-*.dump" -File |
        Sort-Object LastWriteTime -Descending |
        Select-Object -Skip $KeepLocal |
        ForEach-Object { Remove-Item $_.FullName -Force }

    Write-Log "Backup finished OK: $dumpFile"
}
catch {
    Write-Log "BACKUP FAILED: $($_.Exception.Message)"
    exit 1
}