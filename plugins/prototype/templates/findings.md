# Demo debrief {{source}}

Demo notes: {{source}} (see `sources/manifest.yml`)
Recorded: {{date}}
Prototype: `{{branch}}` (thrown away after the demo)
Commit: `{{commit}}`

The screen map as it was shown is `screens.yml` next to this file; the picture of a screen is `screens/<screen-id>.png`
and shows the screen as it opens. This file is a list of what happened in the demo. The prototype itself is not a
source of requirements.

<!-- section: findings -->
## Findings

Kind: `observed` (what the client did), `client-said` (what the client said) or `open-question`. Screen: an id from
`screens.yml`, or `-` for the whole prototype. Source: `{{source}}` with its page or time and a verbatim quote; an
open question may leave it empty.

| ID | Kind | Screen | Finding | Source |
|----|------|--------|---------|--------|

<!-- section: assumptions -->
## Assumptions of the prototype

Every screen the prototype only assumed. Result: `confirmed` or `rejected` with the finding from the demo that shows
it, or `open` with the open question. A screen that was not shown or not discussed is `open`.

| Screen | Result | Finding |
|--------|--------|---------|
{{assumptions}}
