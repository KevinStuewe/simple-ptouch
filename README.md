# simple-ptouch: PT-2430PC without third-party software

Print labels on the Brother P-touch **PT-2430PC** from a Mac: no Brother driver, no P-touch Editor, no `pip install`. It comes with a command-line tool and a graphical editor with live preview.

> **Note:** The user interface and CLI messages are currently in German.

![Editor demo](docs/images/editor-demo.gif)

`ptouch.py` speaks Brother's raster protocol directly. It only uses what ships with macOS:

- **Python 3** (standard library only)
- **osascript/JXA** to render text with the macOS system fonts
- **CUPS** (`lp`) to send the raw data over USB

## One-time setup

1. Find the printer's USB address:
   ```bash
   lpinfo -v | grep -i brother
   # e.g.: direct usb://Brother/PT-2430PC?serial=A1B2C3D4E5
   ```
   (If you get "Forbidden": `sudo lpinfo -v | grep -i brother`)

2. Create a print queue using the bundled `ptouch.ppd`. `-m raw` no longer works on macOS. The PPD file is a tiny "driver" that passes the data through unchanged:
   ```bash
   lpadmin -p PTouch -E -v 'usb://Brother/PT-2430PC?serial=A1B2C3D4E5' -P ptouch.ppd
   ```
   You can ignore the "Printer drivers are deprecated" warning.

   **Plan B without a queue:** send directly through the USB backend. This asks for your password on every print:
   ```bash
   python3 ptouch.py text "Hello" --device 'usb://Brother/PT-2430PC?serial=A1B2C3D4E5'
   ```

## Graphical editor

```bash
python3 editor.py
```

![Editor](docs/images/editor.png)

Opens the editor in your browser (http://127.0.0.1:8765) with a live preview. Set text, font, size, tape width, length, frame, inversion and an optional icon, then print directly. The editor remembers your settings. Stop it with Ctrl+C in the terminal.

## Command-line usage

```bash
# preview only (prints nothing)
python3 ptouch.py text "Hello World" --tape 12 --preview

# print
python3 ptouch.py text "Hello World" --tape 12
python3 ptouch.py text "Cable\nServer 3" --tape 18          # two lines
python3 ptouch.py text "Basement" --font "Futura-Bold"
python3 ptouch.py image logo.png --tape 24                  # your own PNG
```

![Example labels](docs/images/cli-beispiele.png)

*Top: `"Keller"` on 12 mm tape. Middle: two lines on 18 mm. Bottom: `Futura-Bold` on 24 mm. Tape colors are for illustration only.*

Options: `--tape 6|9|12|18|24`, `--margin <mm>`, `--save-png`, `--save-raw`, `--printer <name>`.

### Saving tape

The cutter sits about 2.4 cm from the print head, so every single job starts with that much blank tape. Print several labels in one job so the lead-in is only paid once:

```bash
# several labels in one job, cut between them
python3 ptouch.py text "Basement" "Garage" "Attic" --autocut
python3 ptouch.py text "Cable" --copies 5 --autocut

# chain printing: no feed at the end, the next label continues right after
# (feed out the last label with the feed button on the printer)
python3 ptouch.py text "First" --chain
```

## Troubleshooting

| Symptom | Try |
|---|---|
| Printer doesn't show up in `lpinfo -v` | Check cable and power; try a different USB port/adapter |
| Tape feeds through but stays blank | Add `--packbits` |
| Text is off-center or cut off | Pass the correct `--tape` width |
| Print job is stuck | `cancel -a PTouch`, then power-cycle the printer |

## Files

| File | Purpose |
|---|---|
| `ptouch.py` | Driver and CLI (rendering, raster protocol, sending) |
| `editor.py` / `editor.html` | Local web server and UI of the graphical editor |
| `ptouch.ppd` | Minimal PPD for the CUPS queue (passes data through unchanged) |
| `docs/images/` | Screenshots for this README |
