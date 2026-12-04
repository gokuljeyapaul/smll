# Try it on your own Drive for desktop folder (one page)

This build of folderchat reads your Google Drive through Google's own
"Drive for desktop" app — the folder it already mirrors onto your disk.
No sign-in, no setup, nothing leaves your machine.

1. Install and sign in to **Google Drive for desktop** on your computer
   (https://www.google.com/drive/download/). Give it a minute to mirror.
2. In Drive for desktop settings, make sure **"Mirror all files"** (or at
   least the folders you want) is enabled.
3. Find the mirrored folder on your disk:
   - macOS: `~/Library/CloudStorage/GoogleDrive-<your account>/`
   - Windows: the Drive for desktop drive letter (e.g. `G:\My Drive`)
4. Run:
   - `folderchat drive detect` — folderchat should find it by itself; if it
     prints nothing, pass the path by hand in step 5.
   - `folderchat drive add` — or `folderchat drive add <path>`.
   - Google Docs / Sheets / Slides appear in the mirror only as
     `.gdoc`/`.gsheet`/`.gslides` placeholders: they are LISTED with the
     reason "Google-native file: connect Drive directly to index its text"
     and never indexed empty. Their account email is never read.
5. Or use the web UI: `folderchat serve`, open http://127.0.0.1:8321/sources,
   and use the quiet "Add folder" button on the Google Drive card.
6. Ask something about your files:
   - `folderchat ask "your question"` or in the web UI.
   - Citations of synced Drive files show a readable location like
     "Google Drive › My Drive › Policies › travel.pdf, p. 3" — the mirrored
     folder does not expose per-file Drive links.
7. Test that sharing is respected: remove a shared file's access in Drive
   (or delete it there). Drive for desktop removes it from the mirror the
   next time it syncs; then in folderchat click **Sync now** (or
   `folderchat drive sync`). The file leaves the index and is never cited
   again — the demo screenshots `unshare-*.png` show exactly this.
8. Optional direct connection: without the owner's OAuth client config
   (`FOLDERCHAT_GOOGLE_CLIENT_SECRETS`) the "sign in directly" option stays
   hidden and the synced folder remains the way in. The adapter itself is
   proven against recorded Drive API fixtures (see docs/evidence/S2).

Checklist for the owner (O03): adding the synced Drive folder is clear, it
works on your real Drive for desktop folder, and sharing is respected.
