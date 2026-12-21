# Type `domain-model`

The concepts of the domain and how they relate. Tables `concepts`, `relations`; one kind, `concept`.

- `concepts`: `Id | Term | Name | Audience | Source`. Concepts come from the glossary: `Term` is the `TERM-` id
  of the concept's entry in `knowledge/domain.md#glossary` (`TERM-004`), `Name` is what the box shows. A concept
  that is not in the glossary yet gets a glossary entry first (`/analyst:domain-glossary`) or an open question.
  `Id` has letters, digits and `_` only. The kind is always `concept` (no column).
- `relations`: `From | To | Verb | Multiplicity | Audience | Source`. `Verb` is what the From concept does to or
  has of the To concept (`places`, `contains`). `Multiplicity` is empty or `<from side> : <to side>` (`1 : 0..*`);
  it is shown only in the technical view. A relation the sources do not state but you infer is an `ASSUMPTION`;
  say so to the user.

Readability limit: 10 concepts. Above it, propose a split into smaller diagrams with the same names; never remove
an element that has a source to make it fit. The user may keep one large diagram.
