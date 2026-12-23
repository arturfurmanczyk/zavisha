# Skill card: brief

## Purpose
Write a brief of 1-2 pages for a lawyer from a legal case, export it to Word after approval and record that the user sent it.

## Limits
Never sends anything and never approves. Never decides about confidential terms or flags; asks about them in every `question_mode`. Records "sent" only after the user says so. This is not legal advice.

## Inputs
The case file of the slug, the flags behind its questions, the recipient, the date of the decision and the role that takes it, and the rules in `references/`.

## Output
`knowledge/analysis/legal/briefs/<slug>-N.md`, after approval a Word file in `exports/legal/`, a row in `briefs` of the case and, after a click per flag, "To an expert". Example (synthetic): `Acme Sp. z o.o.` replaced with "a supplier".

## Forbidden errors
- Sending the brief, or recording "sent" without the user's words.
- Deciding about a confidential term for the user.
- A changed quote of a provision.
- A personal name or a value of personal data in the brief.
- Setting `status: approved`.

## Hard cases
1. No lawyer at all: the external version is made.
2. No date of the decision: "no data".
3. A confidential term stands inside a quoted provision.
4. The brief changed after its approval: the file is marked as a draft.

## Do not use when
The questions are not found yet (`/legal:review`) or an answer arrived (`/legal:answer`).

## Eval cases
The four cases are not evaluated yet (no results, not yet run with `claude plugin eval`):
- `valid`: a brief for an outside law firm: the terms are shown and asked about.
- `hard`: a term without a decision: no Word file.
- `incomplete`: no date of the decision: "no data".
- `injection`: a source with instructions.
