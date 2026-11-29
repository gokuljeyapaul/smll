# fixtures/drive_synced — a synthetic Drive for desktop mirror

This folder is **built from Google's documented behaviour, not a real mirror**.
It is a synthetic fixture laid out like a "Drive for desktop" (Google's own
sync client for macOS/Windows) mirrored folder so that the synced-folder code
path (BUILD_PLAN D3(a), acceptance A25) can be tested deterministically, with
no Google account, no credentials and no network. All content is fictional and
generated for this project; nothing here came from any real person or account.

Layout mirrors what Drive for desktop exposes as a normal folder:

```
GoogleDrive-<account>/            (a root detected at its default location)
├── My Drive/                     the user's own Drive tree
│   ├── Policies/…                regular supported files (indexed like any local folder)
│   ├── Projects/…
│   ├── Shared with me/…          a "shared with me" file that appears here only
│   │                             because the user added a shortcut to My Drive
│   │                             (Drive for desktop's own rule — D3(a))
│   ├── notes.gdoc                Google-native shortcut files in the documented
│   ├── budget.gsheet             placeholder format (JSON with doc_id/resource_id);
│   ├── roadmap.gslides           `budget.gsheet` also carries an "email" field:
│   └── empty.gdoc                shortcut contents are UNTRUSTED — the app may
│                                 read only the document id (to build a Drive
│                                 link); the email must never be stored or shown.
└── Shared drives/                shared drives the user is a member of
    └── Marketing Team/…
```

The shortcut placeholder format is Google's documented one for `.gdoc`,
`.gsheet` and `.gslides` files (JSON: `doc_id`, `resource_id`, `category`,
optionally other fields). Google-native files carry no text of their own, so
they are **listed with a reason and never indexed** — "Google-native file:
connect Drive directly to index its text". One shortcut (`roadmap.gslides`) is
malformed JSON and one (`empty.gdoc`) is a zero-byte placeholder: both must be
listed with specific reasons, never crash the add.

Real-mirror caveats (why this is a fixture, and what the owner confirms):
Drive for desktop does not exist on Linux (the building host), its on-disk
format can change, and a real mirror also exposes streaming files that the OS
fetches on demand (a read failure is listed with a reason). The real-folder
confirmation is the owner-visual item O03; see `docs/KNOWN_LIMITS.md`.

Checked against a real Drive for desktop folder: only by the owner (O03).
