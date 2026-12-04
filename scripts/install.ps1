<#
.SYNOPSIS
  Installs the Zavisha marketplace and its plugins into Claude Code (idempotent).
.PARAMETER ConfigDir
  Existing Claude config dir of another account (sets CLAUDE_CONFIG_DIR for this process only; restored on exit).
.PARAMETER DryRun
  Print the commands without running them (does not call claude at all).
#>
param(
    [string]$ConfigDir,
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path

$Marketplace = 'zavisha'
$Plugins = @('zavisha', 'analyst', 'architect', 'publish', 'privacy')

function Quote-Arg([string]$Value) {
    if ($Value -match '\s') { return '"' + $Value + '"' }
    return $Value
}

function Invoke-Claude([string[]]$CliArgs) {
    Write-Host ("claude " + (($CliArgs | ForEach-Object { Quote-Arg $_ }) -join ' '))
    if (-not $DryRun) {
        & claude @CliArgs
        if ($LASTEXITCODE -ne 0) { throw "claude $($CliArgs -join ' ') failed (exit $LASTEXITCODE)" }
    }
}

# Runs `claude <args> --json` (stdout only) and returns the parsed array.
# Assumed shape (verified with the installed CLI): `plugin marketplace list --json`
# is an array of objects with "name"; `plugin list --json` is an array of objects with "id" (plugin@marketplace).
function Get-ClaudeJsonList([string[]]$CliArgs) {
    $raw = (& claude @CliArgs --json | Out-String)
    if ($LASTEXITCODE -ne 0) { throw "claude $($CliArgs -join ' ') --json failed (exit $LASTEXITCODE)" }
    try { return ,@($raw | ConvertFrom-Json) }
    catch { throw "cannot parse output of claude $($CliArgs -join ' ') --json: $($_.Exception.Message)" }
}

function Initialize-Claude {
    if ($ConfigDir) {
        if (-not (Test-Path -LiteralPath $ConfigDir -PathType Container)) {
            throw "ConfigDir '$ConfigDir' does not exist or is not a directory."
        }
        Write-Host "CLAUDE_CONFIG_DIR=$ConfigDir (this process only)"
        if (-not $DryRun) { $env:CLAUDE_CONFIG_DIR = $ConfigDir }
    }
    if (-not $DryRun -and -not (Get-Command claude -ErrorAction SilentlyContinue)) {
        throw 'claude is not on PATH. Install Claude Code first: https://docs.claude.com/claude-code'
    }
}

$savedConfigDir = $env:CLAUDE_CONFIG_DIR
try {
    Initialize-Claude

    $hasMarketplace = $false
    $installedIds = @()
    if (-not $DryRun) {
        $hasMarketplace = [bool](Get-ClaudeJsonList @('plugin', 'marketplace', 'list') | Where-Object { $_.name -eq $Marketplace })
        $installedIds = @(Get-ClaudeJsonList @('plugin', 'list') | ForEach-Object { $_.id })
    }

    if ($hasMarketplace) {
        Write-Host "OK marketplace '$Marketplace' already added; skipping"
    } else {
        Invoke-Claude @('plugin', 'marketplace', 'add', $RepoRoot)
    }

    foreach ($p in $Plugins) {
        if ($installedIds -contains "$p@$Marketplace") {
            Write-Host "OK $p@$Marketplace already installed; skipping"
        } else {
            Invoke-Claude @('plugin', 'install', "$p@$Marketplace")
        }
    }
    Write-Host 'Done. Restart Claude Code and check /plugin.'
}
finally {
    $env:CLAUDE_CONFIG_DIR = $savedConfigDir
}
