<#
.SYNOPSIS
  Installs the Zavisha marketplace and its plugins into Claude Code (idempotent).
  The `legal` and `release` plugins are not part of it: add them with `claude plugin install legal@zavisha`
  and `claude plugin install release@zavisha`.
.PARAMETER ConfigDir
  Existing Claude config dir of another account (sets CLAUDE_CONFIG_DIR for this process only; restored on exit).
.PARAMETER Scope
  user (default, all your projects), project (this project, shared with the team via .claude/settings.json)
  or local (this project, only you). project and local need -ProjectDir.
.PARAMETER ProjectDir
  Project directory in which `claude plugin install --scope project|local` runs. Required for those scopes.
.PARAMETER DryRun
  Print the commands without running them (does not call claude at all).
#>
param(
    [string]$ConfigDir,
    [ValidateSet('user', 'project', 'local')]
    [string]$Scope = 'user',
    [string]$ProjectDir,
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path

$Marketplace = 'zavisha'
$Plugins = @('zavisha', 'analyst', 'architect', 'publish', 'privacy', 'diagram', 'prototype', 'estimate')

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
    if ($Scope -ne 'user') {
        if (-not $ProjectDir) { throw "-ProjectDir is required with -Scope $Scope." }
        if (-not (Test-Path -LiteralPath $ProjectDir -PathType Container)) {
            throw "ProjectDir '$ProjectDir' does not exist or is not a directory."
        }
    }
    if (-not $DryRun -and -not (Get-Command claude -ErrorAction SilentlyContinue)) {
        throw 'claude is not on PATH. Install Claude Code first: https://docs.claude.com/claude-code'
    }
}

$savedConfigDir = $env:CLAUDE_CONFIG_DIR
try {
    Initialize-Claude

    $hasMarketplace = $false
    $installed = @()
    if (-not $DryRun) {
        $hasMarketplace = [bool](Get-ClaudeJsonList @('plugin', 'marketplace', 'list') | Where-Object { $_.name -eq $Marketplace })
        if ($Scope -ne 'user') { Push-Location -LiteralPath $ProjectDir }
        try { $installed = @(Get-ClaudeJsonList @('plugin', 'list')) }
        finally { if ($Scope -ne 'user') { Pop-Location } }
    }

    if ($hasMarketplace) {
        Write-Host "OK marketplace '$Marketplace' already added; skipping"
    } else {
        Invoke-Claude @('plugin', 'marketplace', 'add', $RepoRoot)
    }

    if ($Scope -ne 'user') {
        Write-Host "(plugin install runs in $ProjectDir, scope $Scope)"
        if (-not $DryRun) { Push-Location -LiteralPath $ProjectDir }
    }
    try {
        foreach ($p in $Plugins) {
            # Skip only an install that is already present in the requested scope. Without a scope field,
            # trust the id for user scope and never skip for project/local (install is idempotent).
            $already = @($installed | Where-Object {
                $_.id -eq "$p@$Marketplace" -and
                ($(if ($_.PSObject.Properties['scope']) { $_.scope -eq $Scope } else { $Scope -eq 'user' }))
            }).Count -gt 0
            if ($already) {
                Write-Host "OK $p@$Marketplace already installed; skipping"
            } elseif ($Scope -eq 'user') {
                Invoke-Claude @('plugin', 'install', "$p@$Marketplace")
            } else {
                Invoke-Claude @('plugin', 'install', "$p@$Marketplace", '--scope', $Scope)
            }
        }
    }
    finally {
        if ($Scope -ne 'user' -and -not $DryRun) { Pop-Location }
    }
    Write-Host 'The legal and release plugins are installed on request only: claude plugin install legal@zavisha, claude plugin install release@zavisha'
    Write-Host 'Done. Restart Claude Code and check /plugin.'
}
finally {
    $env:CLAUDE_CONFIG_DIR = $savedConfigDir
}
