# release

A Zavisha plugin that leads one release from finished code to production: what was checked, who accepted it, which steps to take and how to go back.

## Commands

- `/release:setup` - describes once how this project is deployed, in `.zavisha/release.yml`, from the project's own documents and your answers.
- `/release:prepare` - collects the changes, runs the full tests and the scans, and writes the release plan `knowledge/releases/REL-NNN.md`.
- `/release:accept` - goes through the acceptance criteria on the running application; you give each result.
- `/release:ship` - after the approval gives you the steps one by one, reads the health addresses of the profile, shows the way back when something fails and closes the release.

## Needs

This plugin needs `zavisha` (project setup, flags and approval), git, uv, and for the scans gitleaks and osv-scanner, or Docker with their pinned images already on the computer. It installs and pulls nothing; without them a scan is shown as not checked.

## A person runs production

The plugin never runs a deployment or rollback step, pushes code or clicks in a panel. It gives you one step at a time, a ready command or what to do by hand. On your computer it runs the test commands of the profile and the scans. It sends GET requests to the health addresses of the profile, and, when the dependency scan is on, names and versions of libraries to the public OSV database.
