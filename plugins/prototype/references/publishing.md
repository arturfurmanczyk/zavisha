# Publish a prototype behind a password

The copy lives on Cloudflare Pages in the user's own account. All files of the prototype are inside one script that
asks for the password first; without it nobody gets anything but "Password required.". Every answer tells search
engines not to index it. Run every command as a single plain command from the project root, with
`${CLAUDE_PLUGIN_ROOT}` resolved to the real plugin path.

## 1. Before the first publication

1. **Branch and tree.** Work on `change/<slug>` with a clean tree (on `proto/<slug>`, switch to it): the record
   `prototype/deployments.yml` belongs there. The scripts read the prototype from the last commit of
   `proto/<slug>`, without a branch switch; what is not committed is not published.
2. **What the user needs**, said in one short list: a free Cloudflare account (they create it themselves at
   dash.cloudflare.com, nobody does it for them), Node.js, and a password of at least 12 characters, best from a
   password manager.
3. **Project name.** It becomes part of a public address (`https://<name>.pages.dev`), so propose a neutral one
   (`orders-demo-7k`) and never the client's name. Lowercase letters, digits and hyphens.
4. **Ask**, with the question tool: "Create the Cloudflare project `<name>` and publish the prototype
   `proto/<slug>` there behind a password?" Go on only after a yes.

## 2. Set up the project

```
uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/proto.py" publish-setup <name> --ref proto/<slug>
```

It runs the checks of `proto.py check` first and stops when one fails (then `/prototype:build`). Two answers need
the user:

- "is not on this computer yet": `wrangler`, Cloudflare's own tool, has to be downloaded from npm (about 200 MB with
  what it needs). Ask "Download `wrangler@<version>` from npm once?" and only after a clear yes run the command again
  with `--allow-wrangler-download`. Before that yes name the flag in words only.
- "not signed in": give the user the login command the script printed, to run in their own terminal. It opens the
  browser; they sign in themselves.

When it succeeds the project is empty and the script prints the command that sets the password. Give it to the user
word for word, to run in their own terminal, and wait until they say it is done. The password is typed at the hidden
prompt, never in the command and never here.

## 3. Publish

```
uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/proto.py" publish <name> --ref proto/<slug>
```

Show the table as it is. `prototype.publish.locked` was checked without a password, for the start page and every
file, on the address and on the separate address each deployment gets:

- `passed` for every address: the copy is ready.
- `unverified` "no password": the user sets it (section 2) and you publish again; a password counts only from the
  next deployment.
- `unverified` "no usable answer yet": wait a minute and run `proto.py verify <name>`. Do not give the client the
  address before it passes.
- `failed`: something answered without the password. Say so plainly, tell the user not to send the address, and
  propose taking the copy down at once (section 5).

Then commit the record on `change/<slug>`: `git add prototype/deployments.yml` and
`git commit -m "docs(prototype): published <slug>"`.

Tell the user, in their language: the address; that the client types any user name and the password; to send the
password by another channel than the link; that the marker stays on every screen; and that the copy stays online until
they take it down with `/prototype:share`.

## 4. A new version or a new password

A new version: `/prototype:build`, then `publish` again; the address stays. Older versions keep their own addresses
with the password they were published with. So when the password got out, a new password is not enough: take the
project down and publish it again under a new name.

## 5. Take it down

`proto.py published` lists the recorded projects. Ask, with the question tool: "Delete the Cloudflare project
`<name>` with all its versions? The address stops working and this cannot be undone; the prototype stays on
`proto/<slug>`." Only after a yes:

```
uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/proto.py" take-down <name> --confirmed
```

It deletes only a project from the record. `prototype.publish.gone` `unverified` means an address was not
seen to be gone: say so, never that it is down, and run the same command again in a few minutes (the record keeps the
project open as `deleting`). When it stays so, the user looks in the Cloudflare dashboard. A publication that was
interrupted stands in the record as `deploying`: publish again or take the project down. Commit the record (`docs(prototype): taken down <slug>`). A project that
is not in the record is not Zavisha's: the user deletes it in the Cloudflare dashboard.
