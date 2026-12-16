# AGENTS.md

Rules for every AI agent working in this repo (Codex, Claude Code, Paperclip agents).

## What this is

NOR Kitchen: Thomas's private kitchen app. It is [Tandoor Recipes](https://github.com/TandoorRecipes/recipes)
pinned at tag `2.7.9`, plus a NOR plugin that turns a conversation into an ordinary Tandoor recipe.
Read [docs/nor/NOR-KITCHEN-PLAN.md](docs/nor/NOR-KITCHEN-PLAN.md) before your first task. It is the plan
and its first sprint (K1, K2, K3) is the current focus.

The old NOR hub lives in `Free-Dow/nor-hub` and is frozen. Do not extend it. NOR Kitchen may reuse CT 3040
(`hub`), 3041 (`kitchen`), 3042 (`training`) and 3043 (`planner`). Hub, training and planner are
already free. Keep the legacy kitchen service on CT 3041 running until its NOR Kitchen replacement is
verified, then retire it and record the retirement in the issue. Ask Thomas for approval in an issue
before deleting any existing data on 3020.

## Branches

- `main`: Tandoor `2.7.9` plus NOR changes. All work branches start here.
- Remote `upstream`: `https://github.com/TandoorRecipes/recipes`. Upgrades merge a newer upstream tag into
  `main` in their own PR, then rerun the cooking and kitshn compatibility tests from the plan.

## Where NOR code goes

- NOR features live in a Django app under `recipes/plugins/nor_kitchen` with its own migrations and routes
  under `/nor/`. Upstream ignores `/recipes/plugins` in `.gitignore`; un-ignore the NOR plugin explicitly and
  add a startup test that fails if it is not registered.
- Keep edits to upstream files to the minimum. List every one in `docs/nor/UPSTREAM-EDITS.md` with the reason.
- Preserve Tandoor's standard REST API so the stock kitshn client keeps working.
- Model calls stay server-side. Never put keys in the browser, Git or logs.

## How to work

- One issue = one branch = one pull request. Branch names: `<agent>/<issue-id>-short-slug`.
- Keep PRs small, with tests and a short handoff. Explain what changed and how you tested it.
- Self-merge rules from nor-hub apply unchanged: green CI, review by a different agent, merge commit, no
  force-push to `main`.
- Ask Thomas first, in an issue, before: anything outside the DMZ, deleting data on 3020, adding a paid
  service, or changing these rules.

## Hard limits

- Never touch 3030 (Paperclip itself), the `paperclip` database, root on 3020, the Proxmox host, Caddy on
  4030, any VLAN 40 host, UniFi or DNS. Ask Thomas in an issue when you need one of those (for example a
  new container or a `*.northowned.no` route).
- Do not commit secrets, tokens, passwords or `.env` files.
- Keep Tandoor's license (AGPL-3.0) and notices.
- Units are metric; times stored in UTC and shown in Europe/Oslo; Norwegian decimal input must work.
