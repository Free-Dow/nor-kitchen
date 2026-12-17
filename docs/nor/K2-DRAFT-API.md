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

Every success returns a complete snapshot.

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
  "questions": []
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
Recipe creation is a separate explicit action.
