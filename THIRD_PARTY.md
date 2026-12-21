# Third-party components

## handwriting-plotter skill

The scripts under `vendor/skill/` and the reference notes come from the user's
`/handwriting-plotter` skill. They are included so the app works without the
skill installed. The method — specimen pages, grid calibration, stroke
skeleton, metric normalization, plotter speed — is documented in
`vendor/skill/SKILL.md`.

## Hershey Sans

`assets/fonts/HersheySans.svg` is a single-line Hershey font derived from the
public-domain Hershey fonts. It is used as a public demo font.

## Czizh Pen 2

`assets/fonts/CzizhPen2.svg` (and `CzizhPen2.variants.json`) is a single-line
Russian+Latin font bundled as a public demo font alongside Hershey Sans.

## Python packages

Runtime dependencies (installed separately, not vendored):

- **fontTools** — MIT.
- **PyMuPDF** — AGPL-3.0 or commercial (Artifex).
- **NumPy** — BSD-3-Clause.
- **Pillow** — MIT-CMU.
- **lxml** — BSD-3-Clause.
- **pyphen** — GPL-2.0+/MPL-1.1/LGPL-2.1+.
- **pywebview** — BSD-3-Clause.

## Fonts in samples/

`Zahar.svg`, `Nikita4.svg`, `Dima.svg` and `Nikita2-SVG.svg` are personal
handwriting samples supplied by the author. They are excluded from version
control (`.gitignore`) and must not be redistributed without permission.
