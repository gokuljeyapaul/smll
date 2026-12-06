# Vendored third-party files

## htmx.min.js

- Project: htmx (https://htmx.org)
- Version: 2.0.6 (minified build vendored from the folderchat project's identical
  vendored copy, the same version in CI use there)
- License: BSD 2-Clause (https://github.com/bigskysoftware/htmx/blob/master/LICENSE)
- Why vendored: the UI is HTMX (D2) with ZERO remote resources at runtime - no CDN
  fetch, fully offline (UC12). The license permits redistribution; the notice is
  retained here.
