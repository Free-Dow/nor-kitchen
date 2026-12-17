# K2 recipe draft API

Picasso can use these same-origin endpoints with the signed-in Tandoor session.
Send `Content-Type: application/json` and Django's `X-CSRFToken` header on
POST. GET `/nor/` sets the CSRF cookie. Use Tandoor's active space and `user` or `admin` membership. Anonymous
requests follow Tandoor's login redirect. Private draft IDs return 404 from
another account or active space, including when the owner switches spaces.

| Method and path | JSON request | Success |
| --- | --- | --- |
| POST `/nor/drafts/` | `{"message":"…","provider_id":42}` | 201 |
| GET `/nor/drafts/<id>/` | — | 200 |
| POST `/nor/drafts/<id>/` | `{"message":"…","provider_id":42,"revision":1}` | 200 |

Use the provider ID from Tandoor's existing AI provider list. The draft
endpoint uses the space's AI enablement and credit settings. Providers are
managed in Tandoor and must belong to the active space or be available
globally. Each turn sends the latest message and, for an existing draft,
its previous preview and unanswered questions to the selected provider.
Limit each message to 8,000 characters.

Every draft read or conversation turn returns a complete snapshot.

```json
{
  "id": "3e030ba1-7529-4346-93eb-75771bdf0a59",
  "revision": 2,
  "preview": {
    "title": "Kraft",
    "yield_amount": "2.500000",
    "yield_unit": "liter",
    "ingredients": [
      { "name": "bein", "amount": null, "unit": "kg", "amount_text": "1–2", "note": "" },
      { "name": "salt", "amount": null, "unit": "", "amount_text": "etter smak", "note": "Smak til på slutten." }
    ],
    "instructions": ["Brun beina.", "La småkoke i 2 timer."],
    "notes": "Start med 4 liter vann."
  },
  "questions": [],
  "saved_recipe_id": null
}
```

Numeric amounts are decimal strings or `null`. Render `amount_text` for
ranges and unmeasured seasoning, along with the ingredient unit and note.
A null yield can be displayed as unknown. Render instructions in array
order and treat all generated strings as plain text. Show the questions
with the preview and send answers as subsequent messages to the same ID.
Yield refers to the original final quantity made, such as litres of
finished stock or portions.

JSON errors contain an `error` code. Invalid input returns 400, missing space
permissions 403, an unknown or private draft 404, and oversized input 413.
An unsupported content type returns 415. On 409 `draft_changed`, reload the
draft and let the user decide whether to resubmit their message. On
502 `provider_failed` or 503 `provider_unavailable`, keep the displayed
draft and message so the user can retry. Standard Django login and CSRF
responses can be HTML. A retry of the initial POST can create a second
draft if the original request succeeded and its response was lost.
## Save the reviewed draft

Send `POST /nor/drafts/<id>/save/` with the same session, content type and CSRF
header. Send `{"revision":2}` using the revision displayed when the user presses
Save. The server uses that stored preview and performs the save without a model call.

- The first save returns 201 with `{"recipe_id":123}`. A retry with the same
  revision returns 200 with the same ID, including when two requests arrive together.
  Open the recipe using Tandoor's existing recipe route. Its details are available at
  `GET /api/recipe/123/`.
- If the preview changed, 409 `draft_changed` means the client should load the new
  preview and get a fresh Save action. A successful save sets `saved_recipe_id`
  on the draft. Later conversation turns on that draft return 409 `draft_saved`.
  A retry after the native recipe was deleted returns 410 `saved_recipe_missing`.
- On 400 `invalid_draft`, show the messages in `details` and let the user refine
  the same draft. Saving requires a title, ingredients, instructions, a whole
  positive yield and its label, and resolved questions. Tandoor's validation also
  limits the yield label to 32 characters, recipe notes to 512, and each
  ingredient note, including any range text, to 256. For a fractional yield, offer an exact
  whole-unit equivalent and have the user confirm it in a draft turn, for example
  `2,5 liter` as `2500 ml`. Decimal ingredient amounts can be saved directly.

The native recipe stores instructions in preview order. Its recipe-wide
ingredient list is attached to the first step, in preview order. Ranges and
seasoning quantities appear in ingredient notes and are unscaled. Existing
foods and units are matched by name or plural name in the active space.

## Paperclip Shef

GET `/nor/providers/` returns `{"shef":true}` when Shef is available for the
signed-in user and active space. Offer the existing Tandoor AI provider list
alongside Shef. Provider selection is pinned when the draft is created. An
older direct draft pins its provider on its first successful follow-up.

| Action | Existing endpoint | Shef JSON |
| --- | --- | --- |
| Start | POST `/nor/drafts/` | `{"provider":"shef","request_id":"<uuid>","message":"…"}` |
| Continue | POST `/nor/drafts/<id>/` | `{"provider":"shef","request_id":"<uuid>","revision":1,"message":"…"}` |
| Abandon timed-out chat | POST `/nor/drafts/<id>/` | `{"provider":"shef","action":"abandon","request_id":"<current operation UUID>","revision":2}` |
| Poll | GET `/nor/drafts/<id>/` | No body |
| Save | POST `/nor/drafts/<id>/save/` | `{"revision":2,"reply_id":"<uuid>","command":"save"}` (or `"command":"archive"`) |

Generate a fresh UUID for each chat submission. Hold on to the UUID and the
original body until the request is acknowledged. On a lost response, retry the
same body and UUID. Starting returns 201, or 200 on replay. The start UUID is
also the draft ID, so the client can recover it by polling. A new turn increments
the revision immediately, and that revision remains stable while processing.
Wait for the current turn to finish before submitting a new one. On 409
`turn_pending` or `draft_changed`, refresh the snapshot. Reusing an operation
UUID with different input returns 409 `request_id_conflict`. An attempt to
change the pinned provider returns 409 `provider_changed`.

Shef returns the complete draft snapshot on every successful HTTP request.
It includes these additional fields.

| Field | Interpretation |
| --- | --- |
| `provider` | `shef` |
| `operation` | `chat` or `save` |
| `request_id` | UUID of the current operation |
| `state` | `pending`, `reply`, `error`, or `saved` |
| `reply_id`, `reply` | Accepted comment UUID or null, and plain-text reply or empty string |
| `reviewed_reply_id` | Original chat reply UUID on a save snapshot, otherwise null |
| `error` | Stable code or null |
| `can_abandon` | Whether the current timed-out chat can be abandoned |
| `recipe_url` | Same-origin Tandoor path or null |

Render only newly observed `reply_id` values in the transcript. During
`pending`, continue to display the last preview. A blank initial preview
has the usual structure, and questions and ingredient ranges use the same
fields as direct drafts. Poll with a delay between requests, such as two
seconds, and stop when leaving the draft. A transient `paperclip_unavailable`
can be retried with backoff. When issue creation failed, retry the original
start POST with its UUID. When the comment write is uncertain, polling can
reconcile the original comment even after `delivery_uncertain` or
`reply_timeout`. Show that status and retain the draft. Never automatically
send the same intent with a fresh UUID after an uncertain write.

After two minutes without a reply, a chat snapshot exposes
`can_abandon: true`. Offer an explicit **Abandon turn** action and tell the
user that Shef may already have received the message. On success, the
snapshot shows `error: "chat_abandoned"` and retains the revision, preview
and questions. Stop polling that operation. Tandoor ignores any late reply
for the abandoned turn. The user can send a new chat turn against the
returned revision. Enable save again only after a new valid chat reply.
Repeat the abandon POST with the same body after a lost response. On 409
`draft_changed` or `turn_not_abandonable`, refresh the snapshot. Save and
archive operations cannot be abandoned and still require reconciliation.

Only a fresh user action against the displayed revision and chat reply UUID
should invoke save or archive. Keep those same values if retrying after a
lost response. On reconnect, a save snapshot carries the original chat reply
UUID as `reviewed_reply_id`. The command applies to the saved preview for that revision and
pauses new turns until the save completes. Repeated requests for the same
command return its current snapshot. After a terminal error, the user may
correct the draft. A fresh save can proceed on a new revision only if Shef
confirmed that no recipe was written (`save_failed`). An uncertain write
or invalid receipt blocks further saves on the draft with `save_unresolved`. A
deleted recipe shows `saved_recipe_missing` and clears `recipe_url`. The direct
provider continues to use the synchronous save response above.

See [the Shef integration contract](K2-SHEF.md) for the relay and agent protocol.
