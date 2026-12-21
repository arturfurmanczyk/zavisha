# Type `sequence`

Who asks whom for what, in order, in one scenario. Tables `participants`, `messages`; participant kinds `actor` (a
role), `system`.

- `participants`: `Id | Kind | Name | Audience | Source`, one row per lifeline, left to right in row order. Kind
  `actor` (a role) or `system`.
- `messages`: `# | From | To | Message | Data | Audience | Source`, top to bottom in the order they happen. `#`
  is 1, 2, 3 … in table order, without gaps or repeats; to move a message, move its row and renumber. `Data` is
  what the message carries; it is shown only in the technical view, as `message (data)`. A message to a `tech`
  participant is left out of the business view.
- The order is what a sequence diagram says, so it lives in the `messages` table: dragging a message above
  another in draw.io is a content change that `render` refuses. Moving a lifeline sideways is only layout.

Readability limit: 8 participants and 30 messages. Above it, propose a split into smaller diagrams with the same
names; never remove an element that has a source to make it fit. The user may keep one large diagram.
