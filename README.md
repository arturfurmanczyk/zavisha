# Atelier

A spec-driven development workshop for Claude Code: analysis, specification, gates and human approval.

## Status: early preview (0.x, not yet evaluated)

"Atelier" is a working name and may change.

## Quick start (local install)

```powershell
git clone <repo-url> atelier-sdd   # <repo-url> is your clone URL
cd atelier-sdd
pwsh -File scripts/install.ps1
```

If PowerShell's execution policy blocks the script, run it this way (as above with `pwsh -File`) or use `powershell -ExecutionPolicy Bypass -File scripts/install.ps1`.

Then open a project in Claude Code and run `/atelier:...` commands. Only `/atelier:approve` and `/atelier:skill-card` exist today; more arrive with later releases.

See [docs/development.md](docs/development.md) for development, tests and checks. Polish version: [README.pl.md](README.pl.md).
