# prototype

A Zavisha plugin for clickable, disposable prototypes used as evidence for requirements: mockups, a static clickable app and a local demo.

## Commands

Prototype commands start only when you type them; a click on a suggested option does not start one.

- `/prototype:guide` - read-only pointer: a plain request for a prototype for the client ("zbuduj prototyp") gets the matching command to type. The only part of the plugin the model may pick up on its own.
- `/prototype:mockup` - one screen or form as a low-fidelity mockup with a field table, on the feature branch.
- `/prototype:build` - a clickable, disposable static app with mock data on its own `proto/<slug>` branch.
- `/prototype:share` - runs the built prototype on this machine (`127.0.0.1`) for a demo by screen sharing.

The client's look from a URL or files (`brand`), a password-protected public address and the demo debrief (`debrief`) come in a later version.

## Installation

Install it with the other Zavisha plugins, or per project (project scope) if you prefer to keep it out of your other work.

## Throw-away rule

A prototype is thrown away. It is evidence for requirements, not a first version of the product, and it is never merged into `main`.
