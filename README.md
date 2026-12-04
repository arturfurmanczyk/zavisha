# Zavisha

A spec-driven development workshop for Claude Code: analysis, specification, gates and human approval.

## Status: early preview (0.x, not yet evaluated)

Named after Zawisza the Black (Zawisza Czarny), a Polish knight whose name is a byword for reliability: "to rely on someone like on Zawisza". In Claude Code you can refer to the workshop as Zavisha or Zawisza; slash commands use `/zavisha:…`.

## Quick start (local install)

```powershell
git clone https://github.com/furmanczyk/zavisha.git zavisha
cd zavisha
pwsh -File scripts/install.ps1
```

If PowerShell's execution policy blocks the script, run it this way (as above with `pwsh -File`) or use `powershell -ExecutionPolicy Bypass -File scripts/install.ps1`.

Then open a project in Claude Code and run `/zavisha:...` commands. Only `/zavisha:approve` and `/zavisha:skill-card` exist today; more arrive with later releases.

See [docs/development.md](docs/development.md) for development, tests and checks. Polish version: [README.pl.md](README.pl.md).
