# PT-2430PC ohne Fremdsoftware

Etiketten für den Brother P-touch **PT-2430PC** auf dem Mac drucken: ohne Brother-Treiber, ohne P-touch Editor, ohne `pip install`. Dabei sind ein Kommandozeilen-Tool und ein grafischer Editor mit Live-Vorschau.

![Editor-Demo](docs/images/editor-demo.gif)

`ptouch.py` spricht das Brother-Rasterprotokoll direkt. Es nutzt nur Dinge, die macOS mitbringt:

- **Python 3** (Standardbibliothek)
- **osascript/JXA** zum Rendern von Text mit den macOS-Schriften
- **CUPS** (`lp`) zum Senden der Rohdaten über USB

## Einmalige Einrichtung

1. Die USB-Adresse des Druckers herausfinden:
   ```bash
   lpinfo -v | grep -i brother
   # z. B.: direct usb://Brother/PT-2430PC?serial=A1B2C3D4E5
   ```
   (Falls „Forbidden“ erscheint: `sudo lpinfo -v | grep -i brother`)

2. Eine Warteschlange mit der mitgelieferten `ptouch.ppd` anlegen. `-m raw` funktioniert auf macOS nicht mehr. Die PPD-Datei ist ein Mini-„Treiber“, der die Daten unverändert durchreicht:
   ```bash
   lpadmin -p PTouch -E -v 'usb://Brother/PT-2430PC?serial=A1B2C3D4E5' -P ptouch.ppd
   ```
   Die Warnung „Printer drivers are deprecated“ kannst du ignorieren.

   **Plan B ohne Warteschlange:** direkt über das USB-Backend senden. Das fragt bei jedem Druck nach deinem Passwort:
   ```bash
   python3 ptouch.py text "Hallo" --device 'usb://Brother/PT-2430PC?serial=A1B2C3D4E5'
   ```

## Grafischer Editor

```bash
python3 editor.py
```

![Editor](docs/images/editor.png)

Öffnet den Editor im Browser (http://127.0.0.1:8765) mit Live-Vorschau. Dort stellst du Text, Schrift, Größe, Bandbreite, Länge, Rahmen, Invertierung und ein optionales Symbol ein und druckst direkt. Der Editor merkt sich deine Einstellungen. Beenden mit Ctrl+C im Terminal.

## Benutzung (Kommandozeile)

```bash
# erst mal nur anschauen (druckt nichts)
python3 ptouch.py text "Hallo Welt" --tape 12 --preview

# drucken
python3 ptouch.py text "Hallo Welt" --tape 12
python3 ptouch.py text "Kabel\nServer 3" --tape 18          # zweizeilig
python3 ptouch.py text "Keller" --font "Futura-Bold"
python3 ptouch.py image logo.png --tape 24                   # eigenes PNG
```

![Beispiel-Etiketten](docs/images/cli-beispiele.png)

*Oben: `"Keller"` auf 12 mm. Mitte: zweizeilig auf 18 mm. Unten: `Futura-Bold` auf 24 mm. Die Bandfarbe ist nur zur Illustration.*

Optionen: `--tape 6|9|12|18|24`, `--margin <mm>`, `--save-png`, `--save-raw`, `--printer <name>`.

### Band sparen

Messer und Druckkopf liegen ca. 2,4 cm auseinander. Deshalb hat jeder einzelne Auftrag vorne so viel weißes Band. So fällt der Vorlauf nur einmal an:

```bash
# mehrere Etiketten in einem Auftrag, mit Schnitt dazwischen
python3 ptouch.py text "Keller" "Garage" "Dachboden" --autocut
python3 ptouch.py text "Kabel" --copies 5 --autocut

# Kettendruck: kein Vorschub am Ende, das nächste Etikett schließt direkt an
# (letztes Etikett mit der Vorschubtaste am Drucker herausholen)
python3 ptouch.py text "Erstes" --chain
```

## Wenn's nicht klappt

| Symptom | Versuch |
|---|---|
| Drucker taucht bei `lpinfo -v` nicht auf | Kabel bzw. Strom prüfen; anderen USB-Port/Adapter testen |
| Band läuft durch, aber es ist leer | `--packbits` anhängen |
| Text sitzt nicht mittig / ist abgeschnitten | richtige `--tape`-Breite angeben |
| Druckauftrag hängt | `cancel -a PTouch`, Drucker aus- und wieder einschalten |

## Dateien

| Datei | Zweck |
|---|---|
| `ptouch.py` | Treiber und Kommandozeilen-Tool (Rendering, Rasterprotokoll, Versand) |
| `editor.py` / `editor.html` | Lokaler Webserver und Oberfläche des grafischen Editors |
| `ptouch.ppd` | Mini-PPD für die CUPS-Warteschlange (reicht die Daten unverändert durch) |
| `docs/images/` | Screenshots für diese README |
