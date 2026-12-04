<#
.SYNOPSIS
  Updates the Atelier marketplace and its plugins in Claude Code.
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

Invoke-Claude @('plugin', 'marketplace', 'update', $Marketplace)
foreach ($p in $Plugins) {
    Invoke-Claude @('plugin', 'update', "$p@$Marketplace")
}
Write-Host 'Done. Restart Claude Code to apply updates.'
