# Contributing

Thanks for helping out! Bug reports, ideas, translations and pull requests are all welcome.

## Adding or improving a translation

The integration and the card each have their own translation file. Use the two-letter
language code (`de`, `fr`, `es`, ...), or a regional code such as `pt-BR` where needed.

1. **Integration** (setup dialog, options, entity names, services)
   - Copy `custom_components/surveillance_station/translations/en.json`
     to `custom_components/surveillance_station/translations/<code>.json`.
   - Translate the **values** only; keep all keys and placeholders such as `{camera}` unchanged.

2. **Card** (buttons and messages on the dashboard)
   - Copy `custom_components/surveillance_station/frontend/translations/en.json`
     to `custom_components/surveillance_station/frontend/translations/<code>.json`.
   - Translate the values, keep `{entity}` as it is, and translate the short day names in `days`
     (they start with **Sunday**).
   - Keys you leave out fall back to English.

3. Open a pull request. The card picks the language of the user's Home Assistant profile;
   the integration follows the Home Assistant language setting.

You can do all of this in the GitHub web interface: open the English file, choose **⋯ → Copy**,
create a new file with the new name, paste, translate and propose the change.

Do not edit `strings.json` for a translation: it is the English source used by Home Assistant's
tooling and must stay identical to `translations/en.json`.

## Code changes

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements_test.txt
pytest -q tests
```

- Keep `strings.json` and `translations/en.json` in sync when you add or change texts,
  and add the new keys to the other translation files if you can.
- New card texts go into `SS_EN` in `surveillance-station-card.js` **and** into
  `frontend/translations/en.json`.
- Bump the `version` in `manifest.json` (and `VERSION` in `const.py` / `SS_CARD_VERSION` in the card)
  for a release; the workflow creates the GitHub release once the validation passes.

## Reporting bugs

Please include the integration, Home Assistant and Surveillance Station versions, a debug log of
`custom_components.surveillance_station` and, if possible, the diagnostics download of the integration.

## Changelog

Every change that users notice gets a line in [CHANGELOG.md](CHANGELOG.md), under `## [Unreleased]` while it is in progress. When you bump the version in `manifest.json`, rename that heading to the new version with the date. The Tests workflow fails when the manifest version has no changelog entry, and the release workflow uses that section as the release notes.

When a release only changes the card (files under `frontend/`), start its section with the line `**No restart needed**: refresh the page or reset the frontend cache in the Companion app.` Home Assistant only loads new Python code at start-up, so every other release needs a restart.
