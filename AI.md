# AI assistance

Inkfont was developed with substantial help from an AI assistant. The human
author set the task, provided the handwriting samples, the plotter workflow and
the `handwriting-plotter` skill, tested builds and made the product decisions.
The assistant wrote the code, ran the tests and prepared the documentation.

The code is reviewed and used by a human on real fonts before release. The
author is responsible for the project and its builds.

## What the assistant did

- Implemented the font model (`fontcore.py`), the local API (`server.py`),
  storage and revisions (`store.py`) and the scan pipeline wrappers
  (`pipeline.py`).
- Built the interface (`web/`) and the browser-side glyph editor.
- Adapted and vendored the scripts from the `handwriting-plotter` skill.
- Wrote the unit and API tests, ran the end-to-end repair/specimen/TTF checks
  and took the screenshots.

## What the human did

- Defined the scenarios, the plotter constraints and the quality bar.
- Supplied real scans and fonts (Zahar, Nikita, Dima) that drove validation.
- Tested the app, reported issues and chose the final behaviour.
