# Skill card: skill-eval

## Purpose
Drive an evaluation series of workshop skills with `skill_eval.py`: plan and estimate, the owner's approval of an amount, runs, grading, report and summary.

## Limits
Spends money only through `run`, `grade --judge claude-batch` and `native`, always with `--max-usd` set to an amount the owner approved. Never handles the API key and never approves a release.

## Inputs
Which plugins or skills to evaluate, runs per case, the series folder (outside any repository) and the approved amount in USD.

## Output
A series folder with run records, grades and `report.md` / `report.json`, plus a short summary for the owner.

## Forbidden errors
- Starting a paid command without `--max-usd` or without the owner's approval of the amount.
- Raising `--max-usd` on its own after a budget stop.
- Typing, asking for or printing an API key.

## Hard cases
1. The run stops at the budget halfway through the series.
2. The key variable `ZAVISHA` is not set.
3. The owner asks to "just run everything" without naming an amount.

## Do not use when
The owner wants to write eval cases (use `/zavisha:skill-card`) or to approve a skill release.
