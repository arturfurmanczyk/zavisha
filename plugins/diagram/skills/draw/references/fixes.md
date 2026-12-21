# What each failed check means and how to fix it

Fix the tables, never the generated files. Each section answers one check id.

## diagram.empty

The type's node table has no rows; the message names it ("diagram has no states": `nodes`, `states`, `concepts` or
`participants`). Fill that table.

## diagram.id

An id is empty, duplicated or starts with a digit; in `state-machine` and `domain-model` it may hold only letters,
digits and `_`. Nodes and groups share one id space.

## diagram.kind

A node kind not allowed in this type, or an `Audience` or `Personal` value outside the list.

## diagram.group-ref

A `Group` or `Parent` points to a group that does not exist, or parents form a cycle.

## diagram.edge-endpoints

An edge (a transition, a relation, a message) points to an id that is not in the table (often a typo).

## diagram.boundary-crossing

An edge crosses a boundary without `Data` or `Personal`. Take them from the source; if no source says, add an open
question and leave the edge out until it is answered.

## diagram.state-initial

No state, or more than one, has kind `initial`. Mark exactly one, the state the lifecycle starts in.

The three state checks also run on the business view: a message that ends with "in the business view" means the
problem appears only once the `tech` rows are dropped; fix it by not making the initial state, the only way into a
state or the only way out of it `tech`.

## diagram.state-reachable

A state cannot be reached from the initial state. Add the transition into it from the source, or leave the state out
and ask in `open-questions`.

The three state checks also run on the business view: a message that ends with "in the business view" means the
problem appears only once the `tech` rows are dropped; fix it by not making the initial state, the only way into a
state or the only way out of it `tech`.

## diagram.state-exit

A state that is not final has no transition to another state (this includes a state whose only transitions loop
back to itself), or a final state has a transition out. Add the way out from a source, or make it `final` only when
a source says the lifecycle ends there. When no source says, keep the state and put an open question (status
`open`) that names it: `diagram.state-exit` is then `unverified`, a warning, and `render` passes. A final state with
a transition out always fails.

The three state checks also run on the business view: a message that ends with "in the business view" means the
problem appears only once the `tech` rows are dropped; fix it by not making the initial state, the only way into a
state or the only way out of it `tech`.

## diagram.multiplicity

A relation's `Multiplicity` is not empty and not `<from side> : <to side>` (one `:` with a value on each side,
`1 : 0..*`). Write both sides from the source, or leave it empty.

## diagram.message-order

`#` is not 1, 2, 3 … in table order. Put the rows in order and renumber them.

## diagram.source

A row has no `Source`. Write the reference or `ASSUMPTION`.

## diagram.orphan-node

(`unverified`) A node is in no edge. Add the edge from the source or remove the node.

## diagram.picture

`skipped` means pictures are off or no renderer is installed (offer `/diagram:setup`); `unverified` means the
picture program failed, the `.mmd` and `.drawio` files are still written.

## diagram.glossary-term

For a `domain-model`, only `check` (not `render`) reports `diagram.glossary-term` (`unverified`): a concept's `Term`
is empty or is not a `TERM-` id of the glossary in `knowledge/domain.md`. Without that file every concept with a
`Term` gets it, and the message says `knowledge/domain.md` was not found under the project root. Write the id, or
add the term to the glossary first; it is a warning.
