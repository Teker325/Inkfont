# Inkfont

**A studio for single-line SVG fonts for a pen plotter.** Build a font from
filled-in handwriting specimens, repair broken SVG fonts, edit every glyph node
by node, generate letter variants and export SVG/TTF — locally, in one window.

![Inkfont library](docs/screenshot-library.png)

The app grew out of the `/handwriting-plotter` skill and real fonts (Zahar,
Nikita 4, Dima): the same metrics, the same checks, the same focus on what the
pen actually needs.

## Features

- **Library** — import SVG fonts, live previews, readiness score, TTF and
  variants in one click.
- **Repair** — turn a broken ribbon-outline SVG into a clean single-line font;
  before/after preview, fixed advances, quotes, dashes and NBSP.
- **From TTF** — load a TTF/OTF font, rasterise its outlines, extract the
  Zhang–Suen skeleton into single-line strokes with a visual overlay (`qa.png`)
  and `report.json`.
- **Specimen → font** — a 13-page A4 specimen with a cell map and calibration
  crosses, scan upload, extraction, metrics, TTF and variants. No OCR: the app
  knows which character belongs in which cell.
- **Glyph editor** — drag nodes, add/remove points, shift, scale, snap to
  baseline, normalize to x-height/cap-height, simplify, undo/redo and autosave
  with revision history. Select several nodes with `Shift+click`, `Shift+drag`
  (marquee) or `Ctrl+A`; dragging any selected node moves the whole group.
  Join separate strokes: `Shift+click` a second endpoint, then **линией** /
  **сварить**, or press `J` / `Shift+J`; **авто ≤32** merges nearby ends,
  **замкнуть** closes a contour. Press `K` to split a stroke at the selected
  node; a closed contour opens at that node.
- **Save and export** — **Сохранить** keeps the current font, **как новый…**
  creates an independent library copy. Every export (SVG, TTF, variants,
  alphabet, ZIP, proof) opens a Save-As dialog and asks for a destination.
- **Checks** — missing and empty glyphs, capitals out of scale, floating
  lowercase, oversized advances, fragmented strokes, ring-shaped dots, node
  bloat, with one-click fixes.
- **Notebook proof** — A4, 8 mm lines, 4 mm x-height, Bezier joins and letter
  variants. See how the page will look before producing G-code.
- **Export** — SVG for Inkscape Hershey Text, TTF for Word, variants JSON,
  alphabet sheets and a ZIP bundle.

## Screenshots

| Glyph editor | Repair |
| --- | --- |
| ![Editor](docs/screenshot-editor.png) | ![Repair](docs/screenshot-repair.png) |

## Quick start

Windows 10/11, Python 3.10+.

```powershell
pip install -r requirements.txt
.\Inkfont.vbs      # native window, no console
# or
.\start.bat
# or
.\run.ps1
```

Browser fallback: `http://127.0.0.1:8770/` (bound to localhost only).

On this machine the Python dependencies are already in `..\.pylibs`, and
`run.ps1` finds the DeepSeek Harness Python automatically.

### Linux

Ubuntu / Debian / Fedora / Arch, Python 3.10+.

```bash
chmod +x run.sh install-desktop.sh
./run.sh                 # creates .venv and installs dependencies on first run
./run.sh --browser       # open directly in the default browser
./install-desktop.sh     # (optional) install a desktop menu entry
```

For a native `pywebview` window on Debian/Ubuntu, install GTK/WebKit bindings:

```bash
sudo apt install python3-venv python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1 fonts-dejavu-core
```

Without them, Inkfont automatically falls back to your default browser (`http://127.0.0.1:8770/`).

To build native Linux packages (`.tar.gz`, `.deb`, `.AppImage`) on Linux:

```bash
./build-linux.sh               # public release (Czizh Pen 2 + Hershey Sans 1-stroke)
./build-personal-linux.sh      # personal edition (adds samples/personal)
```

## Portable EXE

`dist\Inkfont\Inkfont.exe` is a windowed application with a bundled Python
runtime (PyMuPDF, fontTools, NumPy, Pillow, lxml). `dist\Inkfont-1.0.2-win64.zip`
is the same folder as one archive. No internet or installed Python is required;
data lives next to the exe.

The native window uses Microsoft Edge WebView2 Runtime (included in Windows 11)
and .NET Framework 4.8. Without WebView2 the app falls back to the browser, but
the server and all features keep working.

```powershell
.\build_exe.ps1                 # public release (dist\Inkfont-1.0.2-win64.zip, no personal fonts)
.\build_exe.ps1 -SkipRuntime    # rebuild public UI/app only
.\build_personal.ps1            # personal edition (dist\Inkfont-personal-1.0.2-win64.zip with samples/)
```

## How it works

1. **Specimen.** Generate the PDF and its cell map. Print at 100 %, fill in by
   hand, scan at 300–600 dpi or photograph flat.
2. **Extraction.** The scan is rectified by the registration crosses; rows are
   found by ink, cells by the map; strokes are traced into a single-line font.
3. **Build.** Metrics are normalized, nodes thinned, TTF and five variants per
   letter are generated.
4. **Edit and export.** Fix any letter in the node editor, proof it on a
   notebook page, export SVG/TTF/ZIP.

See [README.ru.md](README.ru.md) for the full Russian manual, shortcuts,
validation rules and architecture.

## Data and privacy

Everything runs locally and is stored in `data/` next to the app. No network
requests, no telemetry. `INKFONT_DATA`, `INKFONT_PORT` and `INKFONT_LIBS`
override paths and port.

## Tests

```powershell
$env:PYTHONPATH = "..\.pylibs"
python -m unittest discover -s tests -v
```

20 tests cover parsing/round-tripping, curves, metrics, validation, proof,
alphabet sheets, font operations and the HTTP API.

## Credits

Method and scan/font scripts come from the `handwriting-plotter` skill, refined
on real handwriting. Public samples: `Czizh Pen 2` and `Hershey Sans 1-stroke`
(public domain). See [THIRD_PARTY.md](THIRD_PARTY.md) and [AI.md](AI.md).
