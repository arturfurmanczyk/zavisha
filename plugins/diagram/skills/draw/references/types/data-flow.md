# Type `data-flow`

Who or what sends which data where, and which trust boundaries the data crosses. Node kinds `actor`, `process`,
`store`, `external`.

Tables:

- `nodes`: `Id | Kind | Name | Group | Audience | Source`.
- `edges`: `From | To | Label | Data | Personal | Audience | Source`. `Data` says what flows (order, invoice).
  `Personal` is exactly `personal`, `pseudonymised` or `none`. Every edge that crosses a boundary (its two ends
  sit in different boundaries) must have `Data` and `Personal` filled: the business view keeps these labels on
  crossings, and `diagram.boundary-crossing` fails without them.
- `groups`: `Id | Name | Kind | Parent | Source`. `Kind` is `boundary` (a trust or system boundary, drawn dashed)
  or `group`. `Parent` nests a group in another. Delete the sample row when there are no groups.

Readability limit: 10 nodes. Above it, propose a split into smaller diagrams with the same names; never remove an
element that has a source to make it fit. The user may keep one large diagram.
