# Atelier

Warsztat spec-driven development dla Claude Code: analiza, specyfikacja, bramki jakości i zatwierdzenie przez człowieka.

## Status: wczesna wersja podglądowa (0.x, jeszcze nieprzetestowana ewaluacją)

„Atelier” to nazwa robocza i może się zmienić.

## Szybki start (instalacja lokalna)

```powershell
git clone <repo-url> atelier-sdd   # <repo-url> to adres Twojego klona
cd atelier-sdd
pwsh -File scripts/install.ps1
```

Jeśli polityka wykonywania PowerShella blokuje skrypt, uruchom go tak jak wyżej (`pwsh -File`) albo użyj `powershell -ExecutionPolicy Bypass -File scripts/install.ps1`.

Następnie otwórz projekt w Claude Code i uruchom polecenia `/atelier:...`. Na razie istnieją tylko `/atelier:approve` i `/atelier:skill-card`; kolejne pojawią się w następnych wersjach.

Szczegóły dla deweloperów, testy i kontrole: [docs/development.md](docs/development.md) (po angielsku). Wersja angielska: [README.md](README.md).
