# miixkey-linux

Inoffizielles Linux-Werkzeug für den **MiixPro MiixKey v2**, entwickelt auf Fedora KDE.
Es ersetzt die Windows- und macOS-App, für die es keine Linux-Version gibt.

> Eigene Implementierung. Der veröffentlichte macOS-Quellcode (0.9.4) diente nur
> als Referenz für Dateiformate und Firmware-Grenzwerte. Es wurde kein Code übernommen.

## Wie der MiixKey mit dem Rechner spricht

| Funktion | Kanal | Linux |
|---|---|---|
| Datenbank, Konfiguration, Wallpaper, Skripte | USB-Speicher (FAT): `*.kdbx`, `MiixKeyConfig.txt`, `wallpaper.bin`, `Ducky/` | automatisch eingehängt (udisks) |
| Uhrzeit | UDP `timestamp=<unix>` an `172.16.8.1:22` über USB-NCM | `cdc_ncm` + NetworkManager |
| FIDO2 / Passkeys | CTAP-HID | libfido2, python-fido2 |
| PIV / OpenPGP | PC/SC-Smartcard | pcsc-lite, OpenSC, GnuPG |

USB-ID: `303a:837e` / `303a:0031`, Hersteller `MiixPro`, Produkt `MiixKey`.

## Firmware-Vorgaben für die Datenbank

- **KDBX 4.0**, ChaCha20, **ohne Kompression**, innerer Stream ChaCha20, AES-KDF
  (Profil v2; das ältere Profil v1 mit AES-256/GZip/Salsa20 wird erkannt)
- AES-KDF 10'000 bis 100'000 Runden (Standard 100'000)
- höchstens 3000 Einträge, 1024 Einträge und 128 Unterordner pro Ordner, 32 Werte pro Eintrag
- Datei höchstens 4 MiB, keine Anhänge, nur **eine** Datenbank auf dem Laufwerk
- Titel und Benutzername höchstens 95, URL und Passwort höchstens 127 **UTF-8-Bytes**
- Masterpasswort 1 bis 127 Bytes, ohne Leerzeichen am Anfang oder Ende, keine Schlüsseldatei

Damit das Gerät eine neue Datenbank importieren kann, steht das Masterpasswort
vorübergehend in der ersten Zeile von `MiixKeyConfig.txt`. Die Firmware löscht es nach dem Einlesen.

## Installation

```sh
./install.sh            # baut das RPM im Container und installiert es mit dnf
./install.sh --remove   # deinstallieren
```

`dnf` zieht alle Abhängigkeiten nach: PySide6, pykeepass, python-fido2, pyscard, pcsc-lite,
CCID, OpenSC, libfido2, GnuPG und udisks2. Das Paket:

- startet die automatische Zeitsync, sobald der MiixKey eingesteckt wird (`journalctl -u miixkey-timesync`)
- trägt den MiixKey in die Leserliste des CCID-Treibers ein, auch wieder nach Treiber-Updates
  (Smartcard, PIV, OpenPGP)
- legt **MiixKey** im Startmenü an. Beim ersten Start wird der Autostart in den Systembereich eingerichtet.

## Oberfläche

`miixkey gui` startet die Oberfläche, `miixkey gui --tray` nur das Symbol im Systembereich.

| Seite | Funktion |
|---|---|
| Einrichtung | Assistent/Checkliste nach Neu- oder Zurücksetzen, springt zur jeweiligen Seite |
| Selbsttest | prüft alle Funktionen, Diagnosebericht ohne Geheimnisse |
| Karten-Inventar | was liegt auf welcher der 5 Karten; Passkeys, die nur auf einem Gerät existieren |
| Sicherung & Umzug | verschlüsselte Komplett-Sicherung mit Erinnerung, Wiederherstellung, Checkliste, Notfallblatt (PDF) |
| Übersicht | Zustandsampel mit „Beheben“-Sprung; Status, Modus, Uhrzeit senden, Laufwerk ein-/aushängen, Zeitzonen-Hinweis (+0100/+0200) |
| Einträge | Datenbank (Gerät oder KeePassXC) bearbeiten, Live-Gerätegrenzen, Generator, Import, TOTP per QR-Code |
| Passwort-Check | schwache, doppelte, alte, zu lange Passwörter; optional Datenlecks (HIBP, k-Anonymität) |
| 2FA-Empfehlungen | wo Passkey, Sicherheitsschlüssel oder TOTP möglich, aber noch nicht genutzt ist (2fa.directory) |
| Datenbank prüfen | prüfen, Titel kürzen, Datei aufs Gerät, neue Datenbank direkt auf dem Gerät |
| KeePassXC-Abgleich | mit dem Gerät abgleichen; Zusammenführen mit Vorschau beider Richtungen |
| Passkeys | FIDO-Info, PIN-Zähler, Passkeys anzeigen/einzeln löschen, PIN ändern – kein Reset |
| OpenPGP & PIV | Schlüssel, PIN-Zähler, Zertifikate anzeigen; PINs ändern, Karte bearbeiten, Schlüssel exportieren (über GnuPG/yubico-piv-tool) |
| Notfall- & Zwangsmodus | emg.kdbx / drs.kdbx erklären, aufspielen, entfernen |
| Wallet (Jade) | Anleitung, Blockstream Green / Electrum per Flatpak |
| TOTP | aktuelle Codes aus Geräte- oder KeePassXC-Datenbank, Doppelklick kopiert |
| SSH | FIDO2-Schlüssel erzeugen/übernehmen/installieren; OpenPGP-Schlüssel per gpg-agent für gewählte Server |
| Chameleon | 8 Slots (HF/LF, Name, aktiv) lesen, ChameleonUltraGUI installieren/starten, NRF-Firmware |
| Linux-Integration | Bildschirm sperren beim Abziehen; Git-Commits signieren; sudo (optional mit PIN) und Anmeldung per MiixKey – Passwort bleibt gültig |
| Tastatur-Test | prüft, ob das Gerät alle Zeichen richtig tippt; Problemzeichen werden künftig vermieden |
| Skripte | Ducky-Skripte im Ordner `Ducky/`: Editor mit Hervorhebung, Prüfung, Import/Export, Vorlagen für Windows/macOS/Linux |
| Wallpaper | Bild zuschneiden/drehen, Vorschau in RGB565, `wallpaper.bin` (480×640) aufs Gerät; Finderlohn-Vorlage mit QR-Code |
| Backups | versionierte Sicherungen der Gerätedatenbank (nur bei Änderung), zurückspielen |
| Firmware | neue Hauptfirmware von GitHub (Miixpro), Download mit SHA-256-Prüfung, aufs Gerät kopieren |
| Einstellungen | automatisches Einhängen, Backup, Zeitsync, Firmware-Prüfung, Autostart, Passwort merken |

Masterpasswörter merkt sich die Oberfläche je nach Einstellung nie, nur für die Sitzung (Standard,
im Arbeitsspeicher, nach 15 min Inaktivität vergessen) oder dauerhaft im KDE-Wallet.
FIDO-PINs werden nie gespeichert.

## Kommandozeile

```sh
miixkey status                         # Gerät, Netzwerk, Laufwerk, Datenbank
miixkey timesync                       # Uhrzeit sofort setzen (UTC; Zeitzone am Gerät einstellen)
miixkey check [DATEI]                  # Kompatibilität prüfen (Standard: DB auf dem Gerät)
miixkey repair-titles [DATEI] [-y]     # zu lange Titel kürzen (mit Backup)
miixkey repair-db [DATEI]              # Einträge gerätesicher machen (nach Absturz am Gerät)
miixkey import-temp [DATEI]            # am Gerät angelegte Einträge (temp.csv) übernehmen
miixkey convert DATEI [-o NEU]         # beliebige KDBX ins Firmware-Profil umwandeln
miixkey create --on-device             # neue DB direkt auf dem Gerät anlegen
miixkey deploy DATEI [--replace] [--mode emergency|duress]       # prüfen, Backup, aufs Gerät kopieren, Passwort hinterlegen
miixkey set-password [--reset-config]  # nur Import-Passwort in MiixKeyConfig.txt schreiben
miixkey backup [--list]                # Gerätedatenbank sichern / Backups anzeigen
miixkey firmware [check|download|copy] [--installed 1.5.2] [--nrf]
miixkey fido [info|list|change-pin]   # FIDO2 – kein Reset, PIN nie automatisch
miixkey script [list|show|check|export] [NAME]
miixkey totp [DATEI]                  # aktuelle TOTP-Codes
miixkey chameleon [--port /dev/ttyACM0] # Chameleon-Slots, nur lesend
miixkey card [--release-gpg]          # Smartcard-Übersicht (OpenPGP/PIV), nur lesend
```

Backups liegen in `~/.local/share/miixkey/backups/<Seriennummer>/`.

## Erkenntnisse aus Hardware-Tests

- Das Gerät hat einen Normalmodus (Tastatur, FIDO-HID, CCID, USB-NCM) und einen USB-Modus
  (Tastatur und Speicher). An die Dateien kommt man nur im USB-Modus.
- `MiixKeyConfig.txt` muss mit `Kdbx文件密码(Kdbx file password):` beginnen, sonst meldet das Gerät „wrong password“.
- Die Firmware liest das XML zeilenweise. Eine XML-Zeile ohne Umbrüche führt zu „xml extract error“.
- Unveränderte KeePassXC-Dateien (mit Header-Feld 12) werden geladen.
- Einträge müssen den vollständigen Aufbau wie bei KeePassXC haben (IconID, Farben, OverrideURL, Tags, Times,
  alle fünf Standardfelder sortiert, AutoType, History). Sonst stürzt das Gerät in der Passwortliste ab.
  Das Tool normalisiert deshalb vor jedem Speichern; `miixkey repair-db` repariert betroffene Dateien.
- Der MiixKey hat 5 umschaltbare Karten, jede mit eigenem FIDO, OpenPGP und PIV.
- GnuPGs scdaemon belegt den Kartenleser exklusiv; `miixkey card --release-gpg` gibt ihn frei.
- Chameleon: Erst *NRF Mode → Chameleon* und *Switch USB to NRF* zusammen schalten den USB-Anschluss auf
  den NRF52840. Er meldet sich dann als ChameleonUltra `6868:8686` mit seriellem Port. Die Firmware-Kennung
  enthält die MiixKey-NRF-Version (z.B. `…-MiixKey_v1.4.2`).
- Wallpaper: LVGL-v9-BIN, hochkant 480×640, RGB565 little-endian mit 12-Byte-Kopf.
- Am Gerät neu angelegte Einträge landen in `temp.csv` (Klartext) und müssen am PC importiert werden
  (`miixkey import-temp` bzw. „Einträge → Vom Gerät übernehmen“).
- `emg.kdbx` (Notfallmodus) und `drs.kdbx` (Zwangsmodus) sind eigene Datenbanken und werden nie angefasst.
- Die Uhr empfängt UTC. Die Anzeige hängt von der Zeitzone am Gerät ab (ab Werk +0800).

## Entwicklung

```sh
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -e '.[dev,fido]'
.venv/bin/pytest
```

## Stand und Plan

- [x] Geräteerkennung, Laufwerkserkennung, automatisches Einhängen
- [x] Zeitsync manuell und automatisch, Erinnerung bei Sommer-/Winterzeit
- [x] KDBX: Prüfung, Titel-Reparatur, Konvertierung, Neuanlage, Übertragen
- [x] KDE-Oberfläche mit Systembereich
- [x] Versionierte Backups
- [x] KeePassXC-Abgleich
- [x] Firmware-Updates (halbautomatisch, mit SHA-256)
- [x] Smartcard-Leser (CCID-Registrierung)
- [x] FIDO2: Passkeys auflisten/einzeln löschen, PIN ändern (bewusst ohne Reset)
- [x] Smartcard-Übersicht: OpenPGP-Schlüssel, PIN-Zähler, PIV-Zertifikate (nur lesend)
- [x] TOTP-Anzeige (RFC 6238; Zwischenablage wird nach 30 s geleert, Auto-Sperre)
- [x] Ducky-Skripte: Editor mit Prüfung, Import/Export
- [x] Masterpasswort merken (Sitzung oder KDE-Wallet)
- [x] Wallpaper: zuschneiden, Vorschau in Gerätefarben, aufs Gerät übertragen
- [x] Chameleon: Slots anzeigen, ChameleonUltraGUI einbinden, NRF-Firmware
- [x] SSH: FIDO2 (ed25519-sk) und OpenPGP über gpg-agent
- [x] Eintragseditor, Import (Bitwarden/Chrome/Firefox/CSV), Passwort-Check inkl. HIBP
- [x] Abgleich in beide Richtungen mit Zusammenführen
- [x] Linux-Integration: Sperre beim Abziehen, Git-Signatur, sudo/Anmeldung per MiixKey
- [x] Selbsttest, Karten-Inventar, verschlüsselte Komplett-Sicherung und Umzug, mehrere Geräte
