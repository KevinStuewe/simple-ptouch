#!/usr/bin/env python3
"""
Grafischer Etiketten-Editor für den PT-2430PC.

Startet einen kleinen lokalen Webserver (nur Python-Standardbibliothek) und
öffnet den Editor im Browser. Gedruckt wird über ptouch.py.

    python3 editor.py            # öffnet http://127.0.0.1:8765
    python3 editor.py --port 9000 --no-browser
"""

import argparse
import base64
import json
import os
import subprocess
import tempfile
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import ptouch

HERE = os.path.dirname(os.path.abspath(__file__))
PRINT_LOCK = threading.Lock()


def list_queues():
    """Namen der eingerichteten CUPS-Drucker (für die Auswahl im Editor)."""
    try:
        out = subprocess.run(["lpstat", "-e"], capture_output=True, text=True, timeout=5).stdout
        return [line.strip() for line in out.splitlines() if line.strip()]
    except Exception:
        return []


def png_to_bitmap(png_bytes, tape_px):
    """PNG aus dem Browser -> 0/1-Bitmap mit genau tape_px Zeilen (ohne Skalierung)."""
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
        f.write(png_bytes)
        path = f.name
    try:
        w, h, gray = ptouch.read_png_gray(path)
    finally:
        os.unlink(path)
    bitmap = [[1 if v < 128 else 0 for v in row] for row in gray]
    if h > tape_px:                      # sollte nicht passieren – mittig beschneiden
        top = (h - tape_px) // 2
        bitmap = bitmap[top:top + tape_px]
    elif h < tape_px:                    # mittig auffüllen
        top = (tape_px - h) // 2
        blank = [0] * w
        bitmap = [blank[:] for _ in range(top)] + bitmap + \
                 [blank[:] for _ in range(tape_px - h - top)]
    return bitmap


def do_print(req):
    tape = int(req["tape"])
    if tape not in ptouch.TAPE_PX:
        raise ValueError("Unbekannte Bandbreite: %s" % tape)
    pngs = req.get("pngs") or [req["png"]]
    labels = [png_to_bitmap(base64.b64decode(p), ptouch.TAPE_PX[tape]) for p in pngs]
    labels = [b for b in labels if any(any(row) for row in b)]
    if not labels:
        raise ValueError("Das Etikett ist leer.")
    copies = max(1, min(50, int(req.get("copies", 1))))
    pages = [b for b in labels for _ in range(copies)]
    if len(pages) > 200:
        raise ValueError("Zu viele Etiketten auf einmal (max. 200).")

    # Alle Etiketten in EINEM Auftrag → der Vorlauf fällt nur einmal an
    job = ptouch.build_job(pages, margin_px=0, packbits=bool(req.get("packbits")),
                           chain=bool(req.get("chain")), autocut=bool(req.get("autocut")))

    with PRINT_LOCK:
        try:
            if req.get("mode") == "device":
                uri = (req.get("device") or "").strip()
                if not uri.startswith("usb://"):
                    raise ValueError("Bitte eine gültige usb://-Adresse angeben.")
                print("→ Drucke direkt über USB (ggf. Passwort hier im Terminal eingeben) …")
                ptouch.send_direct(job, uri)
            else:
                printer = (req.get("printer") or "PTouch").strip()
                ptouch.send_to_printer(job, printer)
        except SystemExit as e:          # ptouch.py meldet Fehler per sys.exit
            raise RuntimeError(str(e))
    length_mm = sum(len(b[0]) for b in pages) / ptouch.DPI * 25.4
    msg = "%d Etikett%s gedruckt (%.0f mm Band)" % (len(pages), "" if len(pages) == 1 else "en", length_mm)
    if req.get("chain"):
        msg += " – zum Herausholen Vorschubtaste am Drucker drücken"
    return msg


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            with open(os.path.join(HERE, "editor.html"), "rb") as f:
                self._send(200, f.read(), "text/html; charset=utf-8")
        elif self.path == "/api/info":
            self._send(200, {"tapes": ptouch.TAPE_PX, "dpi": ptouch.DPI, "queues": list_queues()})
        else:
            self._send(404, {"error": "nicht gefunden"})

    def do_POST(self):
        if self.path != "/api/print":
            return self._send(404, {"error": "nicht gefunden"})
        # Nur Anfragen von der eigenen Seite annehmen
        origin = self.headers.get("Origin")
        if origin and origin != "http://%s" % self.headers.get("Host"):
            return self._send(403, {"ok": False, "message": "Fremde Herkunft abgelehnt"})
        try:
            length = int(self.headers.get("Content-Length", 0))
            req = json.loads(self.rfile.read(length))
            self._send(200, {"ok": True, "message": do_print(req)})
        except Exception as e:
            self._send(200, {"ok": False, "message": str(e)})

    def log_message(self, fmt, *args):
        pass  # Terminal ruhig halten


def main():
    ap = argparse.ArgumentParser(description="Etiketten-Editor für den PT-2430PC")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    url = "http://127.0.0.1:%d" % args.port
    print("P-touch Editor läuft auf %s  (Beenden mit Ctrl+C)" % url)
    if not args.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nBeendet.")


if __name__ == "__main__":
    main()
