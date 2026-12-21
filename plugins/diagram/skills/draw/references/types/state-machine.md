# Type `state-machine`

The states one object goes through and the events that move it. Tables `states`, `transitions`; state kinds
`initial`, `state`, `final`.

- `states`: `Id | Kind | Name | Audience | Source`. `Id` has letters, digits and `_` only, no `-`
  (`order_placed`). Kind: exactly one `initial` (the real, named state the lifecycle starts in), `state`, or
  `final` (a state the lifecycle ends in, only when a source says it ends there).
- `transitions`: `From | To | Event | Guard | Audience | Source`. `Event` is what makes the object move; `Guard`
  is the condition that must hold, or empty. Every state that is not final needs a transition to another state;
  a final state has none.
- A state whose way out no source gives gets no invented transition and is not made `final` by guess: keep the
  known path (the state and the transitions into it), and put an open question that names the state (its `Id`
  or `Name`) and asks how the lifecycle goes on from there; `diagram.state-exit` is then a warning. Do not make the
  initial state, the only way into a state or the only way out of it `tech`: the business view would show a dead
  end.

Readability limit: 12 states. Above it, propose a split into smaller diagrams with the same names; never remove an
element that has a source to make it fit. The user may keep one large diagram.
