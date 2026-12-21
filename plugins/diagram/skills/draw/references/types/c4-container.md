# Type `c4-container`

The containers inside one system (applications, databases) and who or what talks to them, with the technology of
each. Tables `nodes`, `edges`, `groups`, with a `Technology` column; node kinds `person`, `container`, `database`,
`external`; group kinds `boundary`, `group`.

`Technology` is what a container is built with (language, framework, product) in `nodes` and the protocol or
channel (HTTPS, SQL, a queue) in `edges`. Technology is shown only in the technical view, as `[Technology]` under a
box name and at the end of an arrow label; take it from a source like any other fact. The technical view reads a
trailing `[...]` back as the technology, so do not end a `Name` or a `Label` with square brackets. A `boundary`
group is the system boundary; an edge that crosses it needs `Data` and `Personal`: `Data` says what flows (order,
invoice), `Personal` is exactly `personal`, `pseudonymised` or `none`, and every edge that crosses a boundary (its
two ends sit in different boundaries) must have both filled, because the business view keeps these labels on
crossings and `diagram.boundary-crossing` fails without them.

The columns, in this order:

- `nodes`: `Id | Kind | Name | Group | Technology | Audience | Source`. Kind `person`, `container`, `database` or
  `external`.
- `edges`: `From | To | Label | Data | Personal | Technology | Audience | Source`.
- `groups`: `Id | Name | Kind | Parent | Source`. `Kind` is `boundary` (a trust or system boundary, drawn dashed)
  or `group`. `Parent` nests a group in another. Delete the sample row when there are no groups.

Readability limit: 10 nodes. Above it, propose a split into smaller diagrams with the same names; never remove an
element that has a source to make it fit. The user may keep one large diagram.
