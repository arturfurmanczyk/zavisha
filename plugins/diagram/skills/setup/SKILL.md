---
name: setup
description: Zavisha workshop (the user may write Zawisza). Set up pictures of diagrams for this project - PNG and SVG for slides, documents and email - by finding draw.io Desktop or mermaid-cli on this computer, asking one question and writing only diagrams.pictures into .zavisha/config.yml after the click (obrazki diagramów, PNG, SVG, draw.io). Use when the user runs /diagram:setup, when /zavisha:init or /zavisha:upgrade offers it, or when /zavisha:doctor reports doctor.diagram.pictures. Do not use to install software (the skill never installs anything; the user runs the install command), to change any other configuration key, or to draw or render a diagram.
---

# Pictures of diagrams

Diagrams are always written as Mermaid (`.mmd`) and draw.io (`.drawio`) files. Pictures (`.png`, `.svg`) are
extra: they go into slides, documents and email. They are made on this computer by **draw.io Desktop** (free,
offline; the same program opens the `.drawio` files for hand editing) or, as a fallback, by **mermaid-cli**
(`mmdc`, needs Node.js and a downloaded headless browser of about 300 MB). A sketch has no `.drawio`, so its
picture needs `mmdc`. Nothing leaves the computer.

The setting is `diagrams.pictures` in `.zavisha/config.yml`: `auto` (draw.io Desktop if found, else `mmdc`,
else no pictures) or `off`. A missing key behaves as `auto`.

Talk to the user in the language they write in. Commands, file names, config keys and values stay in English.
Guided steps: say in one or two plain sentences what happened and why it matters, offer the options with the
question tool, the recommended one first, each with a one-line consequence, and after the click do it yourself.

All commands use the resolved plugin path (`${CLAUDE_PLUGIN_ROOT}`; print the real path, never the
unresolved variable) and run from the project root.

## Steps

1. **Find the renderers** (read-only):

   ```
   uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/diagram.py" renderers
   ```

   It prints one row for draw.io Desktop, one for mermaid-cli and one for the current setting. If there is
   no `.zavisha/config.yml`, say the project is not set up yet, offer `/zavisha:init` and stop.
2. **Ask one question** with the question tool. Say what pictures are for (PNG and SVG for slides, documents
   and email) and what they need (draw.io Desktop, or mermaid-cli for sketches).
   - draw.io Desktop found: "Turn pictures on (Recommended)" (every rendered diagram also gets PNG and SVG
     through draw.io Desktop) or "No pictures" (only the `.mmd` and `.drawio` files).
   - Only mermaid-cli found: "Turn pictures on (Recommended)" (pictures through mermaid-cli; draw.io Desktop
     can be added later) or "No pictures".
   - Nothing found: "Install draw.io Desktop (Recommended)" (you show the install command; pictures start
     working once it is installed), "Pictures later" (writes nothing; the question comes back from
     `/zavisha:doctor`) or "No pictures".
3. **After the click**, run exactly one command, and only for these options:
   - "Turn pictures on" or "Install draw.io Desktop":

     ```
     uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/diagram.py" setup --pictures auto
     ```

   - "No pictures":

     ```
     uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/diagram.py" setup --pictures off
     ```

   - "Pictures later": run nothing; this option writes nothing.

   The command changes only the `diagrams.pictures` line and checks the result against the config schema; a
   failed row (for example a `diagrams:` block it cannot edit safely) means nothing was written: say why in
   plain words.
4. **Install draw.io Desktop** (only after that click). This skill never installs anything itself: show the
   command for the user's system in a code block; the user runs it in their own terminal:

   ```
   winget install JGraph.Draw
   ```

   on Windows, or on macOS:

   ```
   brew install --cask drawio
   ```

   On Linux, or without winget or Homebrew, point to the official download page
   (https://www.drawio.com/). When the user says it is installed, run `renderers` again and say whether
   draw.io Desktop is now found.

## Next steps

End with "What next": one line on where the work stands, the recommended next command and at most two alternatives, asked with the question tool (options to click). Ask it directly in every `question_mode`, not through `chain.py`; it does not count toward any question limit. When another Zavisha skill called this one, skip it and return to the caller. Approval is a click too: offer `/zavisha:approve` as an option, and inside it the user approves each file by clicking "Approve <file>", after which you run the approval; the guard lets it through only after that click. Call a commit "commit" (in Polish "zapisz w git", never "zatwierdź"), never "approve": approving is only `/zavisha:approve`.

- Pictures on or off: commit `.zavisha/config.yml` (recommended); `/zavisha:doctor` to see the
  `doctor.diagram.pictures` row.
- Pictures later or waiting for the install: `/diagram:setup` again once draw.io Desktop is installed.

## Hard rules

- Never install, download or update software yourself; the user runs the install command.
- Never write `.zavisha/config.yml` by hand and never change any key other than `diagrams.pictures`; write it
  only through `setup --pictures`, and only after the user's click.
- Never call a web renderer or send a diagram anywhere: pictures are made on this computer.
