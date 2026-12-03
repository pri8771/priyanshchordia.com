# priyanshchordia.com

A dependency-free, generated portfolio for six private-beta iOS apps: Mala,
Anjali, Svara, Roam, Hindsight, and AuraFit. The public site is live at
[priyanshchordia.com](https://priyanshchordia.com) and deploys free through
GitHub Pages from `main`.

## Sources of truth

- `data/registry.public.json` — sanitized public product catalogue.
- `data/apps.json` — explicit publication state, support contact, App Store ID,
  and app-specific privacy copy.
- `data/landing_pages.json` — reviewed public marketing copy and app-specific
  landing-page content.
- `content/posts/*.md` — journal entries with front matter.
- `scripts/themes/*.css` — shared base, 11 selectable designs, and the finishing
  layer for accessibility and narrow-screen behavior.
- `scripts/experiences/*.js` — four interactive homepage experiences.
- `scripts/themes/landing-system.css` and `scripts/waitlist.js` — the shared
  five-app landing system, screenshot slots, and waitlist fallback.
- `scripts/generate_site.py` — static generator.

Only projects intentionally selected for public release belong in the public
registry (`data/registry.public.json`). All other projects remain private and receive
no generated page, directory entry, sitemap URL, or browser-side data.

## Validate and generate

```sh
python3 -m unittest discover -s tests -v
python3 scripts/generate_site.py
python3 scripts/check_site.py
node --check site/experiences.js
node --check site/app-themes.js
python3 -m http.server --directory site 8000
```

Hindsight now has a public private-beta landing page while its App Store privacy/support
routes remain withheld pending build and legal sign-off.

The generated `site/` directory is an inspectable snapshot. Do not hand-edit
it: source changes belong in data, content, themes, experiences, or the generator.
CI regenerates the complete site from those sources on every deployment, then
runs the tests, route/markup validation, and JavaScript syntax checks before
publishing the generated artifact. The checked-in snapshot may lag the deployed
artifact between explicit snapshot refreshes.

## App Store URL contract

Published apps receive two stable App Store Connect destinations:

```text
https://priyanshchordia.com/apps/<slug>/privacy/
https://priyanshchordia.com/apps/<slug>/support/
```

Route generation and legal approval are separate. An enabled route must map to a
public product and have a real support email plus app-specific privacy copy. Copy
without explicit owner/legal approval is served `noindex` and omitted from the
sitemap. Approval also requires a per-app `policy_effective_date` in ISO
`YYYY-MM-DD` form. No generic legal policy is generated. `app_store_id` remains
`null` until a numeric Apple App ID is verified; only then does the site emit an
`apps.apple.com/app/id…` download link.

The public directory is
[priyanshchordia.com/apps/](https://priyanshchordia.com/apps/).

## Deployment

`.github/workflows/pages.yml` regenerates and validates the site on every push to
`main`, then publishes the exact `site/` artifact to GitHub Pages. The custom
domain and HTTPS are already configured.
