# Zavisha

Warsztat spec-driven development dla Claude Code: analiza, specyfikacja, bramki jakości i zatwierdzenie przez człowieka.

## Status: wczesna wersja podglądowa (0.x, jeszcze nieprzetestowana ewaluacją)

Nazwa pochodzi od Zawiszy Czarnego — „polegać jak na Zawiszy”. W Claude Code możesz mówić do warsztatu „Zawisza” albo „Zavisha”; polecenia z ukośnikiem to `/zavisha:…`.

## Szybki start (instalacja lokalna)

```powershell
git clone https://github.com/furmanczyk/zavisha.git zavisha
cd zavisha
pwsh -File scripts/install.ps1
```

Jeśli polityka wykonywania PowerShella blokuje skrypt, uruchom go tak jak wyżej (`pwsh -File`) albo użyj `powershell -ExecutionPolicy Bypass -File scripts/install.ps1`.

Następnie otwórz projekt w Claude Code i uruchom polecenia `/zavisha:...`. Na razie istnieją tylko `/zavisha:approve` i `/zavisha:skill-card`; kolejne pojawią się w następnych wersjach.

Szczegóły dla deweloperów, testy i kontrole: [docs/development.md](docs/development.md) (po angielsku). Wersja angielska: [README.md](README.md).
