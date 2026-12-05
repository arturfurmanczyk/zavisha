# Profile: monorepo

What to check when one repository holds several packages. Read only files the inventory points to; never open a
file listed under `excluded`. The inventory skips `node_modules/`, `vendor/`, `.git/` and `generated/`.

- **Package boundaries.** The workspace definition (`workspaces` in `package.json`, `pnpm-workspace.yaml`,
  `nx.json`, `turbo.json`, several `pyproject.toml` files, a `go.work`) lists the packages. Each package directory
  with its own manifest is one module; record its path as `path/to/dir/`.
- **Dependencies between packages.** Internal references in manifests (`workspace:` ranges, `file:` or path
  dependencies, internal imports). Draw them as the `Depends on` column of the modules table. A cycle between
  packages, or a package that imports another package's internal files instead of its public entry, is a
  tech-debt candidate with the line that shows it.
- **Shared code.** A `common`, `shared` or `utils` package that many others depend on is a risk: a change to it
  touches every dependant. Count dependants only from the inventory, never estimate.
- **Build and release.** Root scripts and task pipelines, which packages build first, and whether each package is
  versioned and released independently. State only what the files show.
- **Ownership.** `CODEOWNERS` or a manifest `author` field, if present. Otherwise the owner is TBD.
- **Mixed technologies.** A monorepo usually matches more than one profile (for example `python` and `jsts`);
  apply each profile's reference page to the packages it matches.
