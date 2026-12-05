# Profile: JavaScript and TypeScript

What to check in a JS/TS codebase. Read only files the inventory points to; never open a file listed under
`excluded` (for example `.env*`, `*.pem`, `credentials*`). The inventory skips `node_modules/`.

- **Packages.** `package.json` gives the name, `scripts`, `dependencies`, `devDependencies`, `engines` and the
  `main`, `module`, `exports` and `bin` entries. Each package directory is a module; its internal imports show
  which modules depend on which.
- **Build.** The build tool and its configuration (`tsconfig.json`, bundler config, `scripts.build`). Note the
  compile target, strictness flags and the output directory. A build step that is not reproducible from the
  repository is an open question.
- **API.** Route definitions (Express, Fastify, Nest controllers, Next.js route files), an OpenAPI file, GraphQL
  schemas, and outbound clients (`fetch`, `axios`). Inbound routes are the module's interfaces; outbound calls
  are integrations.
- **State.** Client state (Redux, Zustand, a context provider), server state (a query cache) and persistence
  (a database client, an ORM such as Prisma or TypeORM with its schema or migrations, local storage). Stores that
  persist data are data stores.
- **Dependencies.** Declared versions and the lock file. Note packages that are pinned to a very old major version,
  deprecated, or declared but never imported, each with the `package.json` line that shows it. Do not state
  vulnerabilities unless a tool result or a source says so; a tool result is paired with a `package.json:LINE`
  or an `S-NNN` that shows the same dependency.
- **Configuration.** Environment variables read through `process.env` or an env schema; names only, never values.
- **Tests.** The test runner, the test directories and whether the `test` script exists.
