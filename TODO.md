# To do

Work that is agreed and not yet done. One entry per piece of work: what it is for, and what done looks like. Whoever lands the work deletes its entry in the same change; `CHANGELOG.md` holds what shipped.

- [ ] **A skill for opening and using websites.** Agents need one skill that opens a website and finds its way around it. The owner's core idea: move the cursor in wavy patterns, and do not identify and hit buttons by DOM. Today the browser driver lives inside `agent-revive` (`.claude/skills/agent-revive/signin_driver`). Its `cursor.mjs` already moves the pointer along curved paths with uneven timing, and its `share.mjs` gives a person a view of that one window behind a one-time password, but the driver still finds its targets through the page's elements. Done when:
  - the driver is a skill of its own, and `agent-revive` uses it instead of carrying a copy;
  - it can find a target in a screenshot and click it there;
  - the shared view for puzzles belongs to it, and a puzzle stays a person's job;
  - its rules say which sites and accounts it is for: the install's own accounts, and sites that allow it;
  - every start allows sharing. Today a driver started without `--app-window` has to be restarted before it can share, and the restart loses the page;
  - `fill` can type a one-time code made from a stored key, and prints neither the code nor the key;
  - what it prints of a page masks every string that looks like a code, letters-only ones too. Today `inspect` prints a backup code in clear.
- [ ] **The skills list shows on GitHub.** GitHub shows a folder's `README.md` on that folder's page. The list of skills is `.claude/skills/SKILLS.md`, so whoever opens the folder there sees only names. Done when the file is `.claude/skills/README.md`, every reference and test that names it follows, and there is still one list, with no second copy.
