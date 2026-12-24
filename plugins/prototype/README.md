# prototype

A Zavisha plugin for clickable, disposable prototypes used as evidence for requirements: mockups, a static clickable app, a local demo and its debrief.

## Commands

Prototype commands start only when you type them; a click on a suggested option does not start one.

- `/prototype:guide` - read-only pointer: a plain request for a prototype for the client ("zbuduj prototyp") gets the matching command to type. The only part of the plugin the model may pick up on its own.
- `/prototype:brand` - reads the client's look (colours, font, sizes, corners, shadow) from their own site or files into `prototype/brand/`, with the source of every value; `build` uses it.
- `/prototype:mockup` - one screen or form as a low-fidelity mockup with a field table, on the feature branch.
- `/prototype:build` - a clickable, disposable static app with mock data on its own `proto/<slug>` branch.
- `/prototype:share` - runs the built prototype on this machine (`127.0.0.1`) for a demo by screen sharing, or publishes a copy at a password-protected Cloudflare Pages address, checks that nothing answers without the password, and takes it down.
- `/prototype:debrief` - after the demo: turns the notes or the call transcript into findings with quotes and screen pictures, gives every assumption of the prototype a result, and hands over to the analyst skills.

## Publishing

Publishing needs Node.js and your own free Cloudflare account. You create the account, sign in and set the password in your own terminal; Zavisha never sees the password. `prototype/deployments.yml` records what is online. There is no limit on password attempts, so use at least 12 characters (a shorter password keeps the page closed). Files are sent to Cloudflare; mock data only.

## Installation

Install it with the other Zavisha plugins, or per project (project scope) if you prefer to keep it out of your other work.

## Throw-away rule

A prototype is thrown away. It is evidence for requirements, not a first version of the product, and it is never merged into `main`.
