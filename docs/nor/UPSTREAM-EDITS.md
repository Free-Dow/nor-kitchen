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
