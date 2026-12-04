<#
.SYNOPSIS
  Installs the Atelier marketplace and its plugins into Claude Code (idempotent).
.PARAMETER ConfigDir
  Claude config dir of another account (sets CLAUDE_CONFIG_DIR for this process only).
.PARAMETER DryRun
  Print the commands without running them (does not call claude at all).
#>
param(
    [string]$ConfigDir,
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Marketplace = 'atelier'
$Plugins = @('atelier', 'analyst', 'architect', 'publish', 'privacy')

if ($ConfigDir) {
    Write-Host "CLAUDE_CONFIG_DIR=$ConfigDir (this process only)"
    if (-not $DryRun) { $env:CLAUDE_CONFIG_DIR = $ConfigDir }
}

function Invoke-Claude([string[]]$CliArgs) {
    Write-Host ("claude " + ($CliArgs -join ' '))
    if (-not $DryRun) {
        & claude @CliArgs
        if ($LASTEXITCODE -ne 0) { throw "claude $($CliArgs -join ' ') failed (exit $LASTEXITCODE)" }
    }
}

if (-not $DryRun -and -not (Get-Command claude -ErrorAction SilentlyContinue)) {
    Write-Error 'claude is not on PATH. Install Claude Code first: https://docs.claude.com/claude-code'
    exit 1
}

$knownMarketplaces = ''
$installed = ''
if (-not $DryRun) {
    $knownMarketplaces = (& claude plugin marketplace list 2>&1 | Out-String)
    $installed = (& claude plugin list 2>&1 | Out-String)
}

if ($knownMarketplaces -match "(?m)\b$Marketplace\b") {
    Write-Host "OK marketplace '$Marketplace' already added; skipping"
} else {
    Invoke-Claude @('plugin', 'marketplace', 'add', $RepoRoot)
}

foreach ($p in $Plugins) {
    if ($installed -match "(?m)\b$p@$Marketplace\b") {
        Write-Host "OK $p@$Marketplace already installed; skipping"
    } else {
        Invoke-Claude @('plugin', 'install', "$p@$Marketplace")
    }
}
Write-Host 'Done. Restart Claude Code and check /plugin.'
