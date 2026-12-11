# Fields: {{SCREEN_NAME}} (`{{SCREEN_ID}}`)

PROTOTYP – ilustracja, nie gotowy system. A draft for discussion with the client; nothing here is approved.

- Sketch: `{{SCREEN_ID}}.html`
- Purpose: {{PURPOSE}}
- Starting pattern: {{PATTERN}} (the existing pattern the user named, or "none named")
- Sources: {{SOURCES}} (references such as `S-002#page-4` or `US-003`, or "verbal description from the user, {{DATE}}")

## Fields

Type is one of: text, email, password, number, date, select, radio, checkbox, textarea, file.
Required is `yes`, `no` or `open`. A limit (length, range, count, format detail, date window) comes only from
a source; with no source it is `open`, never a number. An error message with no source is a proposal and
says so. A field no source names has `assumption` as its Source.

| Field | Label | Type | Required | Validation | Dependencies | Default | Error message | Source |
|---|---|---|---|---|---|---|---|---|
| Example: email | Example: E-mail | email | yes | e-mail format; max length `open` | none | empty | proposal: "Enter a valid e-mail address" | Example: verbal description |

## Actions

| Action | Result | Source |
|---|---|---|
| Example: Log in | Example: the start screen opens | Example: verbal description |

## Open questions

One line per `open` value and per `assumption` above, naming the field:

- Example: email: what is the maximum length?
