# NOR Kitchen | Tandoor-first delivery plan

**First release goal** — On a phone, Thomas can create a recipe through conversation, check the result, save it to Tandoor, reopen it later and scale it without AI. Start with stock measured in litres and a dinner measured in portions.

## Where to work

This document lives in nor-hub for coordination. The existing architecture and milestones describe the previous application. For new Kitchen work, use Tandoor as the application, database model and web interface. Leave the old deployment, data and code intact. No migration, deletion or production cutover is part of this plan.

The starting point is [Tandoor 2.7.9](https://github.com/TandoorRecipes/recipes/releases/tag/2.7.9). A local NOR Kitchen prototype exists. Its Django plugin skeleton has not been tested at runtime or published here. Do not assume agents have access to it. Record the implementation repository, branch, upstream tag and test URL here once available. Until then, a disposable checkout of the tag is sufficient for the baseline test. Keep the upstream license and notices.

## First sprint, in order

### K1 — Get a real recipe working before building chat

**Owner:** platform and kitchen developer. **Depends on:** nothing.

- Start the pinned release in an isolated environment with a fresh database and media storage. Keep it private. Document startup, restart, backup and restore. Use a test account and verify access from a phone.
- Enter two ordinary Tandoor recipes manually. Set a numeric base yield and a custom label such as litres or portions. Exercise the existing scaling dialog in the recipe view. Record actual behaviour for fractional yields, decimals, unmeasured ingredients and quantities embedded in prose.
- Verify save, reload, scale and reset using the examples below. Repeat after a restart. Confirm the original recipe remains unchanged. Check that the unmodified kitshn client can sign in and read the recipes.
- **Deliver first:** a working phone-accessible recipe and a short test report. Manual entry remains usable while chat is being built. Report any failed cases separately. Avoid replacing the scaler before reproducing a gap.

### K2 — Add one conversation-to-recipe workflow

**Owner:** Django developer and web UI developer. **Depends on:** K1 for integration.

- Verify the plugin loader in recipes/settings.py and recipes/urls.py. Prefer a NOR Django app under recipes/plugins/nor_kitchen with separate migrations and routes under /nor/. Verify the plugin is tracked, packaged and registered after a clean build. Upstream ignores the plugin directory by default. Add a startup test that fails if registration is missing.
- Add a mobile chat entry point in Tandoor. Reuse authentication, permissions and the active Tandoor space. Keep model calls server-side. Confirm the provider and credentials available in the deployment. Never place keys in the browser, Git or logs.
- Let Thomas describe a recipe and refine the same draft in follow-up messages. Preview title, original yield, unit, structured ingredients, instructions and notes. Ask about missing quantities or ambiguous yields. Keep ranges and seasoning notes visible. Never silently turn a range into one number.
- Require an explicit save. Validate the draft and use Tandoor's native recipe creation logic. Match existing foods and units within the current space. Preserve step order and ingredient links. Protect retries and double taps from creating duplicate recipes. A failed save leaves the draft available for correction.
- **Done when:** two rounds of edits produce one ordinary recipe that opens after a fresh login in Tandoor and is readable in stock kitshn. Test with a mocked model in CI and a real configured provider in staging. Verify another user cannot access private drafts.

### K3 — Prove the complete cooking flow

**Owner:** reviewer. **Depends on:** K1 and K2.

| Fixture | Action | Expected result |
| --- | --- | --- |
| Stock, 2 litres, 1 kg bones | Select 3 litres | 1.5 kg bones. The saved yield remains 2 litres. |
| Dinner, 20 portions, 5 kg meat | Select 16 portions | 4 kg meat. Reset restores 5 kg. |
| Salt to taste and a timed step | Double the yield | No invented quantity or automatic doubling of time. |
| Draft with a quantity range | Review and save | Preserve the range in a note or request a precise amount before scaling. |
| AI service unavailable | Reopen and resize a saved recipe | Reading and scaling still work without an AI call. |
| Interrupted save | Retry the same draft | One saved recipe, no duplicate. |

Use the original quantities for each calculation. Keep final liquid yield distinct from starting water. Check Norwegian decimal input and readable units on a phone. Capture results, known limitations and a rollback procedure in the implementation PR. A standalone calculator does not complete this milestone.

## Later releases

1. **Food diary.** Turn “I cooked four portions and ate one” into a one-portion preview for confirmation. Snapshot nutrients and quantities at log time. Distinguish unknown values from zero. Later recipe edits must leave historical totals unchanged.
2. **Today page.** Bring together meals, daily totals, calendar, homelab shortcuts and general chat. Keep individual cards usable when another integration is offline.
3. **Training and Fitbit Air.** Plan workouts and import completed activity through the [Google Health API](https://developers.google.com/health/about) with user authorization. Verify available metrics and prevent duplicate imports or double-counted expenditure.

## Working agreements

Keep each task in a focused PR with tests and a short handoff. Follow the target repository's review rules. Preserve Tandoor's standard API for kitshn. Keep AI controls in the web app initially. Record unavoidable upstream edits and repeat the cooking and compatibility tests on upgrades. Defer a mobile fork, dashboard work and unrelated services until the recipe flow passes.

## K2 staging provider check

On 2026-12-17, the Tandoor database on kitchen (CT 3041) had zero
`AiProvider` rows. The running service exposed no model provider credential
variable names. Paperclip connection metadata showed catalog setup options
for AI accounts and no installed staging inference connection. The run's
visible secret bindings contained no staging model credential. Company-wide
secret metadata was outside this run's access.

Tandoor's existing credential path is the server-side `AiProvider.api_key`
field, with `model_name` selecting the model and `AI_ALLOWED_URLS` governing
custom endpoints. Staging has no confirmed provider and credential binding
for real model calls. The plugin startup check uses no model calls.
