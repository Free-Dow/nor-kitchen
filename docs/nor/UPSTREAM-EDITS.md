# Upstream edits

| File | Reason |
| --- | --- |
| `.gitignore` | Track `recipes/plugins/nor_kitchen/` while keeping sibling plugin directories ignored. |

The plugin reuses Tandoor 2.7.9 discovery in `recipes/settings.py` and URL
mounting in `recipes/urls.py`. Its app label is `nor_kitchen`, with its own
migration package and URL namespace. The stock REST routes remain in Tandoor.

The Dockerfile's existing `COPY . ./` includes the tracked plugin. The NOR startup
and recovery drill uses the pinned Tandoor image and overlays the plugin from
`git archive HEAD` in each fresh instance. It checks registration, migrations
discovery and the `/nor/` route before serving requests, then runs authenticated
stock REST API checks through startup, restart and restore.

## Recipe chat entry point (NORA-12)

- `.gitignore`: also tracks `vue3/src/plugins/nor_kitchen/` (the other plugin directories stay ignored).
- `vue3/src/plugins/nor_kitchen/` is a stock Tandoor frontend plugin that adds a "Recipe chat" item to
  the navigation drawer and the bottom navigation. It links to `/nor/` and changes no upstream Vue file.
  It takes effect when the frontend is rebuilt (the Dockerfile and `plugin.py` already run `yarn build`).
- The chat page itself is a Django template in the NOR plugin (`recipes/plugins/nor_kitchen/templates/`),
  served at `/nor/` with the signed-in session, so it uses the active Tandoor space and needs no frontend build.
