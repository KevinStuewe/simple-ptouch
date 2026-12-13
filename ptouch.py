#!/usr/bin/env python3
"""
Minimaler Treiber für den Brother P-touch PT-2430PC – ohne Fremdsoftware.

- Nur Python-Standardbibliothek (läuft mit dem Python 3 von macOS).
- Text wird mit den macOS-eigenen Schriften gerendert (über osascript/JXA).
- Gesendet wird über CUPS (in macOS eingebaut): per Warteschlange mit ptouch.ppd,
  oder mit --device direkt über das USB-Backend.

Beispiele:
    python3 ptouch.py text "Hallo Welt" --tape 12
    python3 ptouch.py text "Zeile 1\\nZeile 2" --tape 18 --font "Helvetica"
    python3 ptouch.py image etikett.png --tape 24
    python3 ptouch.py text "Test" --preview --save-png vorschau.png   # nichts drucken
"""

import argparse
import os
import struct
import subprocess
import sys
import tempfile
import zlib

# ---------------------------------------------------------------------------
# Druckerparameter (PT-2430PC: 128-Punkt-Druckkopf, 180 dpi)
# ---------------------------------------------------------------------------
HEAD_PX = 128
BYTES_PER_LINE = HEAD_PX // 8
DPI = 180

# Bedruckbare Höhe in Pixeln je Bandbreite (mm)
TAPE_PX = {6: 32, 9: 52, 12: 76, 18: 120, 24: 128}

# Kürzeste Etikettlänge (kürzere Etiketten werden mit Weißraum aufgefüllt)
MIN_LABEL_MM = 24
MIN_LABEL_PX = round(MIN_LABEL_MM / 25.4 * DPI)


# ---------------------------------------------------------------------------
# PNG lesen/schreiben (reines Python)
# ---------------------------------------------------------------------------
def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def read_png_gray(path):
    """Liest ein PNG und liefert (breite, höhe, zeilen) mit Grauwerten 0..255
    (Transparenz wird auf Weiß gelegt)."""
    with open(path, "rb") as f:
        data = f.read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Keine PNG-Datei: %s" % path)
    pos, idat, palette, trns = 8, b"", None, None
    while pos < len(data):
        length, ctype = struct.unpack(">I4s", data[pos:pos + 8])
        chunk = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            w, h, depth, color, _, _, interlace = struct.unpack(">IIBBBBB", chunk)
        elif ctype == b"PLTE":
            palette = [tuple(chunk[i:i + 3]) for i in range(0, len(chunk), 3)]
        elif ctype == b"tRNS":
            trns = chunk
        elif ctype == b"IDAT":
            idat += chunk
        elif ctype == b"IEND":
            break
    if interlace:
        raise ValueError("Interlaced PNG wird nicht unterstützt")
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color]
    bpp_bits = channels * depth
    stride = (w * bpp_bits + 7) // 8
    bpp = max(1, bpp_bits // 8)
    raw = zlib.decompress(idat)

    rows, prev, i = [], bytearray(stride), 0
    for _ in range(h):
        ftype, line = raw[i], bytearray(raw[i + 1:i + 1 + stride])
        i += 1 + stride
        for x in range(stride):
            a = line[x - bpp] if x >= bpp else 0
            b = prev[x]
            c = prev[x - bpp] if x >= bpp else 0
            if ftype == 1:
                line[x] = (line[x] + a) & 0xFF
            elif ftype == 2:
                line[x] = (line[x] + b) & 0xFF
            elif ftype == 3:
                line[x] = (line[x] + ((a + b) >> 1)) & 0xFF
            elif ftype == 4:
                line[x] = (line[x] + _paeth(a, b, c)) & 0xFF
        rows.append(line)
        prev = line

    def samples(line):
        if depth == 8:
            return list(line)
        if depth == 16:
            return [line[k] for k in range(0, len(line), 2)]  # High-Byte genügt
        out, mask = [], (1 << depth) - 1
        for byte in line:
            for shift in range(8 - depth, -1, -depth):
                out.append((byte >> shift) & mask)
        return out

    result = []
    for line in rows:
        s = samples(line)
        gray_row = []
        for x in range(w):
            if color == 0:
                v = s[x]
                if depth < 8:
                    v = v * 255 // ((1 << depth) - 1)
                alpha = 255
            elif color == 2:
                r, g, b_ = s[3 * x:3 * x + 3]
                v, alpha = (r * 299 + g * 587 + b_ * 114) // 1000, 255
            elif color == 3:
                idx = s[x]
                r, g, b_ = palette[idx]
                v = (r * 299 + g * 587 + b_ * 114) // 1000
                alpha = trns[idx] if trns and idx < len(trns) else 255
            elif color == 4:
                v, alpha = s[2 * x], s[2 * x + 1]
            else:
                r, g, b_, alpha = s[4 * x:4 * x + 4]
                v = (r * 299 + g * 587 + b_ * 114) // 1000
            gray_row.append((v * alpha + 255 * (255 - alpha)) // 255)
        result.append(gray_row)
    return w, h, result


def write_png_bitmap(path, bitmap):
    """Schreibt eine 0/1-Bitmap (1 = schwarz) als PNG."""
    h, w = len(bitmap), len(bitmap[0]) if bitmap else 0
    raw = b"".join(b"\x00" + bytes(0 if px else 255 for px in row) for row in bitmap)

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 9))
           + chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)


# ---------------------------------------------------------------------------
# Bildverarbeitung
# ---------------------------------------------------------------------------
def resize_gray(gray, w, h, new_w, new_h):
    """Flächenmittelung (gut zum Verkleinern), nächster Nachbar beim Vergrößern."""
    out = []
    for oy in range(new_h):
        y0 = oy * h // new_h
        y1 = max(y0 + 1, (oy + 1) * h // new_h)
        row = []
        for ox in range(new_w):
            x0 = ox * w // new_w
            x1 = max(x0 + 1, (ox + 1) * w // new_w)
            total = 0
            for y in range(y0, y1):
                r = gray[y]
                for x in range(x0, x1):
                    total += r[x]
            row.append(total // ((y1 - y0) * (x1 - x0)))
        out.append(row)
    return out


def gray_to_label_bitmap(w, h, gray, tape_px, threshold=128, fit=True):
    """Schneidet leere Spalten links/rechts ab, skaliert auf Bandhöhe und
    liefert eine 0/1-Bitmap mit genau tape_px Zeilen."""
    cols = [x for x in range(w) if any(gray[y][x] < threshold for y in range(h))]
    if not cols:
        raise ValueError("Bild ist leer (keine dunklen Pixel)")
    x0, x1 = cols[0], cols[-1] + 1
    gray = [row[x0:x1] for row in gray]
    w = x1 - x0

    if fit or h > tape_px:
        new_w = max(1, round(w * tape_px / h))
        gray = resize_gray(gray, w, h, new_w, tape_px)
        w, h = new_w, tape_px

    bitmap = [[1 if v < threshold else 0 for v in row] for row in gray]
    pad_top = (tape_px - h) // 2
    blank = [0] * w
    return [blank[:] for _ in range(pad_top)] + bitmap + \
           [blank[:] for _ in range(tape_px - h - pad_top)]


JXA_RENDER = r"""
ObjC.import('AppKit');
function run(argv) {
  var text = argv[0], fontName = argv[1], out = argv[2];
  var size = 200;
  var font = $.NSFont.fontWithNameSize(fontName, size);
  if (!font || font.isNil()) font = $.NSFont.boldSystemFontOfSize(size);
  var para = $.NSMutableParagraphStyle.alloc.init;
  para.setAlignment(2); // zentriert
  var attrs = $.NSMutableDictionary.alloc.init;
  attrs.setObjectForKey(font, $.NSFontAttributeName);
  attrs.setObjectForKey($.NSColor.blackColor, $.NSForegroundColorAttributeName);
  attrs.setObjectForKey(para, $.NSParagraphStyleAttributeName);
  var str = $.NSString.alloc.initWithUTF8String(text);
  var sz = str.sizeWithAttributes(attrs);
  var w = Math.ceil(sz.width) + 8, h = Math.ceil(sz.height);
  var rep = $.NSBitmapImageRep.alloc.initWithBitmapDataPlanesPixelsWidePixelsHighBitsPerSampleSamplesPerPixelHasAlphaIsPlanarColorSpaceNameBytesPerRowBitsPerPixel(
      null, w, h, 8, 4, true, false, $.NSDeviceRGBColorSpace, 0, 0);
  var ctx = $.NSGraphicsContext.graphicsContextWithBitmapImageRep(rep);
  $.NSGraphicsContext.saveGraphicsState;
  $.NSGraphicsContext.setCurrentContext(ctx);
  $.NSColor.whiteColor.setFill;
  $.NSBezierPath.fillRect($.NSMakeRect(0, 0, w, h));
  str.drawInRectWithAttributes($.NSMakeRect(0, 0, w, h), attrs);
  ctx.flushGraphics;
  $.NSGraphicsContext.restoreGraphicsState;
  var png = rep.representationUsingTypeProperties(4 /* PNG */, $.NSDictionary.dictionary);
  png.writeToFileAtomically($(out), true);
  return w + 'x' + h;
}
"""


def render_text(text, font, tape_px):
    """Rendert Text mit einer macOS-Schrift (osascript/JXA) und liefert eine Bitmap."""
    with tempfile.TemporaryDirectory() as tmp:
        js, png = os.path.join(tmp, "render.js"), os.path.join(tmp, "text.png")
        with open(js, "w") as f:
            f.write(JXA_RENDER)
        try:
            subprocess.run(["osascript", "-l", "JavaScript", js, text, font, png],
                           check=True, capture_output=True, text=True)
        except FileNotFoundError:
            sys.exit("osascript nicht gefunden – Textdarstellung geht nur auf macOS. "
                     "Nutze stattdessen 'image' mit einem PNG.")
        except subprocess.CalledProcessError as e:
            sys.exit("Text-Rendering fehlgeschlagen:\n" + e.stderr)
        w, h, gray = read_png_gray(png)
    return gray_to_label_bitmap(w, h, gray, tape_px, fit=True)


# ---------------------------------------------------------------------------
# Brother-Rasterprotokoll
# ---------------------------------------------------------------------------
def build_job(pages, margin_px=18, packbits=False, chain=False, autocut=False):
    """Erzeugt den Rohdatenstrom für den Drucker.

    pages:   eine Bitmap oder eine Liste von Bitmaps (= mehrere Etiketten in
             einem Auftrag; der Vorlauf von ~2,4 cm fällt dann nur einmal an).
    chain:   Kettendruck – am Ende nicht vorschieben/schneiden; das nächste
             Etikett schließt direkt an. Herausholen per Taste am Drucker.
    autocut: Auto-Schnitt-Modus anfordern (ESC i M), damit zwischen den
             Etiketten geschnitten wird.

    Das Band läuft in Leserichtung durch den Drucker: jede *Spalte* des Bildes
    wird zu einer Rasterzeile quer über den 128-Punkt-Druckkopf.
    """
    if pages and pages[0] and isinstance(pages[0][0], int):
        pages = [pages]             # einzelne Bitmap übergeben

    job = bytearray()
    job += b"\x00" * 100            # Puffer leeren / Drucker "aufwecken"
    job += b"\x1b\x40"              # ESC @  – Initialisieren
    job += b"\x1b\x69\x52\x01"      # ESC i R 1 – Rastergrafik-Modus
    if autocut:
        job += b"\x1b\x69\x4d\x40"  # ESC i M – Bit 6: automatisch schneiden
    if packbits:
        job += b"\x4d\x02"          # M 2 – PackBits-Kompression an

    def raster_line(bits):
        data = bits.to_bytes(BYTES_PER_LINE, "big")
        if packbits:
            # ein einzelner unkomprimierter PackBits-Block
            return b"G" + struct.pack("<H", len(data) + 1) + bytes([len(data) - 1]) + data
        return b"G" + struct.pack("<H", len(data)) + data

    empty = raster_line(0)
    for i, bitmap in enumerate(pages):
        h, w = len(bitmap), len(bitmap[0])
        # auf Mindestlänge auffüllen (Inhalt bleibt mittig)
        missing = max(0, MIN_LABEL_PX - (w + 2 * margin_px))
        lead, trail = margin_px + missing // 2, margin_px + missing - missing // 2
        offset = HEAD_PX // 2 - h // 2  # Etikett mittig auf dem Druckkopf
        job += empty * lead
        for x in range(w):
            bits = 0
            for y in range(h):
                if bitmap[y][x]:
                    bits |= 1 << (offset + (h - 1 - y))
            job += raster_line(bits)
        job += empty * trail
        last = i == len(pages) - 1
        if last and not chain:
            job += b"\x1a"          # Drucken + Band vorschieben (+ schneiden)
        else:
            job += b"\x0c"          # Seite drucken, ohne Vorschub
    return bytes(job)


def preview(bitmap, max_cols=150):
    """Zeigt das Etikett im Terminal (Halbblock-Zeichen)."""
    h, w = len(bitmap), len(bitmap[0])
    step = max(1, -(-w // max_cols))
    for y in range(0, h, 2 * step):
        line = ""
        for x in range(0, w, step):
            top = bitmap[y][x]
            bot = bitmap[y + step][x] if y + step < h else 0
            line += "█" if top and bot else "▀" if top else "▄" if bot else " "
        print(line)
    print("(%d x %d px = %.1f mm lang)" % (w, h, w / DPI * 25.4))


def send_direct(job, device_uri):
    """Plan B ohne Warteschlange: ruft das USB-Backend von CUPS direkt auf (braucht sudo)."""
    backend = "/usr/libexec/cups/backend/usb"
    with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as f:
        f.write(job)
        path = f.name
    try:
        env = dict(os.environ, DEVICE_URI=device_uri)
        # Backend-Argumente: job-id user title copies options datei
        subprocess.run(["sudo", "--preserve-env=DEVICE_URI", backend,
                        "1", os.environ.get("USER", "user"), "ptouch", "1", "", path],
                       env=env, check=True)
    except subprocess.CalledProcessError:
        sys.exit("Senden über %s fehlgeschlagen." % backend)
    finally:
        os.unlink(path)


def send_to_printer(job, printer):
    try:
        subprocess.run(["lp", "-d", printer, "-o", "raw"], input=job, check=True)
    except FileNotFoundError:
        sys.exit("'lp' nicht gefunden (CUPS fehlt?).")
    except subprocess.CalledProcessError:
        sys.exit("Drucken fehlgeschlagen. Ist die Warteschlange '%s' eingerichtet? "
                 "Siehe README.md." % printer)


# ---------------------------------------------------------------------------
# Kommandozeile
# ---------------------------------------------------------------------------
def main():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--tape", type=int, default=12, choices=sorted(TAPE_PX),
                        help="Bandbreite in mm (Standard: 12)")
    common.add_argument("--printer", default="PTouch",
                        help="Name der CUPS-Warteschlange (Standard: PTouch)")
    common.add_argument("--device", metavar="URI",
                        help="Direkt an diese usb://-Adresse senden statt über die Warteschlange (sudo)")
    common.add_argument("--margin", type=float, default=2.5,
                        help="Leerraum vor/nach dem Inhalt in mm (Standard: 2.5)")
    common.add_argument("--preview", action="store_true",
                        help="Nur im Terminal anzeigen, nicht drucken")
    common.add_argument("--save-png", metavar="DATEI", help="Etikett zusätzlich als PNG speichern")
    common.add_argument("--save-raw", metavar="DATEI", help="Druckdaten als Datei speichern")
    common.add_argument("--packbits", action="store_true",
                        help="PackBits-Modus (falls der Drucker ohne nichts druckt)")
    common.add_argument("--copies", type=int, default=1,
                        help="Kopien je Etikett – alle in einem Auftrag (Standard: 1)")
    common.add_argument("--chain", action="store_true",
                        help="Kettendruck: am Ende nicht vorschieben/schneiden")
    common.add_argument("--autocut", action="store_true",
                        help="Zwischen den Etiketten automatisch schneiden")

    p = argparse.ArgumentParser(description="P-touch PT-2430PC ansteuern")
    sub = p.add_subparsers(dest="cmd", required=True)
    pt = sub.add_parser("text", parents=[common], help="Text drucken")
    pt.add_argument("text", nargs="+",
                    help="Ein oder mehrere Etiketten; '\\n' für Zeilenumbruch")
    pt.add_argument("--font", default="Helvetica-Bold",
                    help="macOS-Schriftname (Standard: Helvetica-Bold)")
    pi = sub.add_parser("image", parents=[common], help="PNG-Bild drucken")
    pi.add_argument("png", nargs="+")
    pi.add_argument("--no-fit", action="store_true",
                    help="Bild nicht auf Bandhöhe skalieren (nur verkleinern, wenn zu groß)")
    pi.add_argument("--threshold", type=int, default=128, help="Schwarz/Weiß-Schwelle 0..255")
    args = p.parse_args()

    tape_px = TAPE_PX[args.tape]
    labels = []
    if args.cmd == "text":
        for t in args.text:
            labels.append(render_text(t.replace("\\n", "\n"), args.font, tape_px))
    else:
        for path in args.png:
            w, h, gray = read_png_gray(path)
            labels.append(gray_to_label_bitmap(w, h, gray, tape_px, args.threshold,
                                               fit=not args.no_fit))
    pages = [b for b in labels for _ in range(max(1, args.copies))]

    if args.save_png:
        base, ext = os.path.splitext(args.save_png)
        for i, b in enumerate(labels):
            write_png_bitmap(args.save_png if len(labels) == 1 else "%s-%d%s" % (base, i + 1, ext), b)
    job = build_job(pages, margin_px=round(args.margin / 25.4 * DPI), packbits=args.packbits,
                    chain=args.chain, autocut=args.autocut)
    if args.save_raw:
        with open(args.save_raw, "wb") as f:
            f.write(job)

    if args.preview:
        for b in labels:
            preview(b)
    elif args.device:
        send_direct(job, args.device)
        print("%d Etikett(en) gesendet an %s (%d Bytes)." % (len(pages), args.device, len(job)))
    else:
        send_to_printer(job, args.printer)
        print("%d Etikett(en) gesendet an '%s' (%d Bytes)." % (len(pages), args.printer, len(job)))

if __name__ == "__main__":
    main()
