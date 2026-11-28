Name:           miixkey
Version:        0.25.0
Release:        1%{?dist}
Summary:        Unofficial Linux companion app for the MiixPro MiixKey v2
License:        MIT
URL:            https://github.com/norphois/miixkey-linux
Source0:        %{name}-%{version}.tar.gz
BuildArch:      noarch

BuildRequires:  python3-devel
BuildRequires:  pyproject-rpm-macros
BuildRequires:  systemd-rpm-macros
BuildRequires:  python3-pytest
BuildRequires:  python3-lxml
BuildRequires:  python3-setuptools
BuildRequires:  python3-wheel
BuildRequires:  python3-pip
BuildRequires:  python3-pykeepass
BuildRequires:  python3-pyside6
BuildRequires:  python3-cryptography
BuildRequires:  python3-secretstorage
BuildRequires:  desktop-file-utils
BuildRequires:  git-core
BuildRequires:  python3-qrcode

# Everything the tool and the device features need at runtime.
Requires:       python3-pykeepass
Requires:       python3-lxml
Requires:       python3-pyside6
Requires:       python3-fido2
Requires:       python3-pyscard
Requires:       python3-cryptography
Requires:       python3-pyudev
Requires:       python3-secretstorage
Requires:       pcsc-lite
Requires:       pcsc-lite-ccid
Requires:       opensc
Requires:       libfido2
Requires:       gnupg2
Requires:       openssh-clients
Requires:       pam-u2f
Requires:       pamu2fcfg
Requires:       polkit
# Desktop-specific helpers: only pulled in on the matching desktop (rich dependencies).
Recommends:     (ksshaskpass if plasma-workspace)
Recommends:     (openssh-askpass if gnome-shell)
Recommends:     (gnome-shell-extension-appindicator if gnome-shell)
Requires:       NetworkManager
Requires:       systemd-udev
Requires:       udisks2
Requires:       dosfstools
Requires:       hicolor-icon-theme
# gdbus: desktop notifications when there is no tray (plain GNOME)
Requires:       glib2
Recommends:     keepassxc
Recommends:     flatpak
Recommends:     git-core
Recommends:     python3-qrcode
Recommends:     zbar

%description
Unofficial Linux replacement for the Windows/macOS companion app of the MiixPro
MiixKey v2 hardware password manager. Qt/KDE interface with a tray icon plus a
command line tool: device detection, automatic time sync on plug-in, checking,
converting and uploading KeePass databases in the firmware format, passkey and
smart card overview, Ducky scripts, wallpapers, backups and firmware updates.

%prep
%autosetup -n %{name}-%{version}

%build
%pyproject_wheel

%install
%pyproject_install
%pyproject_save_files miixkey
install -Dpm 0644 packaging/udev/70-miixkey.rules %{buildroot}%{_udevrulesdir}/70-miixkey.rules
install -Dpm 0644 packaging/systemd/miixkey-timesync.service %{buildroot}%{_unitdir}/miixkey-timesync.service
install -Dpm 0644 packaging/miixkey.desktop %{buildroot}%{_datadir}/applications/miixkey.desktop
install -Dpm 0644 src/miixkey/gui/icon.svg %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/miixkey.svg
install -Dpm 0755 packaging/miixkey-pam-helper %{buildroot}%{_libexecdir}/miixkey/pam-helper
install -Dpm 0755 packaging/miixkey-ccid-register %{buildroot}%{_libexecdir}/miixkey/ccid-register

%check
desktop-file-validate %{buildroot}%{_datadir}/applications/miixkey.desktop
QT_QPA_PLATFORM=offscreen %pytest -q

%post
%udev_rules_update
systemctl daemon-reload >/dev/null 2>&1 || :
%{_libexecdir}/miixkey/ccid-register || :
systemctl enable --now pcscd.socket >/dev/null 2>&1 || :
systemctl try-restart pcscd.service >/dev/null 2>&1 || :

# Re-add the MiixKey to the CCID reader list after every CCID driver update.
%triggerin -- pcsc-lite-ccid
%{_libexecdir}/miixkey/ccid-register || :
systemctl try-restart pcscd.service >/dev/null 2>&1 || :

%preun
if [ $1 -eq 0 ]; then
  %{_libexecdir}/miixkey/ccid-register --remove || :
  systemctl try-restart pcscd.service >/dev/null 2>&1 || :
fi

%postun
%udev_rules_update
systemctl daemon-reload >/dev/null 2>&1 || :

%files -f %{pyproject_files}
%license LICENSE
%doc README.md CHANGELOG.md docs/MANUAL.md
%{_bindir}/miixkey
%{_udevrulesdir}/70-miixkey.rules
%{_unitdir}/miixkey-timesync.service
%{_libexecdir}/miixkey/
%{_datadir}/applications/miixkey.desktop
%{_datadir}/icons/hicolor/scalable/apps/miixkey.svg

%changelog
* Sat Nov 28 2026 miixkey-linux - 0.25.0-1
- GNOME: ohne Systembereich öffnet sich das Fenster, Schliessen beendet die App,
  Hinweise kommen als Desktop-Benachrichtigung
- Terminal-Aktionen auch mit Ptyxis, GNOME Console und xdg-terminal-exec;
  Fenster bleibt nach dem Befehl offen
- Empfehlungen je nach Desktop (ksshaskpass / openssh-askpass, AppIndicator-Erweiterung)
- Texte desktop-neutral (Schlüsselbund statt KDE-Wallet, Anmeldebildschirm statt SDDM)
- Sicherheit: abgelehntes Gerät wurde über Backup-Ordner später still vertrauenswürdig;
  Übernahme alter Geräte nur noch einmal, Auto-Backup nur für bestätigte Geräte
- Komplett-Sicherung von Anfang an nur für den Besitzer lesbar
- Linux-Integration: Hinweis, dass Entsperren per Berührung den beim Sperren eingesteckten
  MiixKey braucht und das Wallet nach einer Anmeldung nur per MiixKey gesperrt bleibt

* Fri Nov 27 2026 miixkey-linux - 0.24.2-1
- Einrichtung: Absturz beim manuellen Abhaken eines Schritts behoben

* Fri Nov 27 2026 miixkey-linux - 0.24.1-1
- Passkeys: „PIN setzen…“ wenn keine FIDO-PIN gesetzt ist (z.B. nach Reset)

* Fri Nov 27 2026 miixkey-linux - 0.24.0-1
- Zwangsmodus: glaubwürdige Täusch-Datenbank auf Knopfdruck erzeugen (GUI und „miixkey decoy“)

* Fri Nov 27 2026 miixkey-linux - 0.23.3-1
- „KeePassXC-Datei öffnen“ zeigt immer die Dateiauswahl; neue Datei kann für den Abgleich übernommen werden

* Fri Nov 27 2026 miixkey-linux - 0.23.2-1
- KeePassXC-Dateien im Format KDBX 4.1 werden beim Übertragen automatisch als 4.0-Kopie aufs Gerät geschrieben
- Prüfmeldung nennt das genaue Problem; neuer Befehl „miixkey header DATEI“ (ohne Passwort)

* Fri Nov 27 2026 miixkey-linux - 0.23.1-1
- Wallpaper-Vorlagen auf 960 × 1280 verkleinert (Paket ~2 MB statt 18 MB)

* Fri Nov 27 2026 miixkey-linux - 0.23.0-1
- Französisch und Italienisch
- Skript-Vorlagen und Tastaturtest englisch benannt; JPEG-Vorlagen in der Wallpaper-Galerie
- GUI: Wallpaper-Seite ohne Überlappung, Mindestgrösse, umbrechender Status

* Fri Nov 27 2026 miixkey-linux - 0.22.0-1
- Mehrsprachigkeit: Englisch als Ausgangssprache, Deutsch als Übersetzung, Sprache folgt dem System
- Einstellungen: Sprache wählbar; Qt-Standardknöpfe übersetzt

* Fri Nov 27 2026 miixkey-linux - 0.21.0-1
- Sicherheit: Master-Passwort nur noch auf bestätigten, echten MiixKey (FAT, Seriennummer bestätigt)
- Sicherheit: sichere Temp-Dateien auf dem Laufwerk, gefälschte Seriennummern abgewiesen
- Sicherheit: sudo-Schlüsseldatei root-eigen (/etc/miixkey/u2f_mappings), TOTP nicht im Klipper-Verlauf
- Sicherheit: private Dateirechte (umask 077), nur https-Links, Einzelinstanz-Socket privat

* Fri Nov 27 2026 miixkey-linux - 0.20.2-1
- Ducky: STRINGLN wird beim Speichern durch STRING + ENTER ersetzt (Firmware tippt sonst „N “ und kein Enter)

* Fri Nov 27 2026 miixkey-linux - 0.20.1-1
- Skript-Anpassung: Zeilenumbruch nach toter Taste am Zeilenende ging verloren
- Vorlagen: Befehl in PowerShell / cmd / Terminal (macOS, Linux), PowerShell als Administrator

* Fri Nov 27 2026 miixkey-linux - 0.20.0-1
- Ducky: beim Speichern nativ (US) oder fürs erkannte Rechner-Layout umschreiben
- Wallpaper: 3 mitgelieferte Vorlagen, eigener Ordner (~/Bilder/MiixKey-Hintergründe)
- Finderlohn-Vorlage: Hintergrund frei wählbar, Abdunkeln einstellbar

* Thu Nov 26 2026 miixkey-linux - 0.19.0-1
- Tastatur: Layout für Passwörter und Skripte getrennt; Ducky-Editor warnt vor Problemzeichen
- Version nur noch in der Seitenleiste

* Thu Nov 26 2026 miixkey-linux - 0.18.8-1
- Backups: Hinweise (USB-Modus / schreibgeschützt), „Laufwerk reparieren…“ (fsck.fat via pkexec)
- Beschädigte Gerätedatei lässt die Oberfläche nicht mehr hängen

* Thu Nov 26 2026 miixkey-linux - 0.18.7-1
- Speichern aufs Gerät: fsync + sync + Rücklese-Prüfung; Meldung erst nach dem Schreiben
- Tastatur-Test: Laufwerk nach dem Speichern automatisch auswerfen

* Thu Nov 26 2026 miixkey-linux - 0.18.6-1
- Tastatur-Test-Eintrag ohne Fehlwarnung „unvollständiger Aufbau“

* Thu Nov 26 2026 miixkey-linux - 0.18.5-1
- Tastatur-Test über einen Passwort-Eintrag (prüft das Tippen von Passwörtern), Skript als Alternative
- Abgeleitetes Gerätelayout („Gerät tippt wie Englisch (US)“) auf Testseite und in der Übersicht
- Hinweise bei unwirksamer Layout-Einstellung (Neustart, Skript vs. Passwort); Anzeige-Korrekturen

* Thu Nov 26 2026 miixkey-linux - 0.18.4-1
- Übersicht: Kachel „Tastatur“ (nicht getestet / korrekt / Zeichen falsch / Rechner-Layout geändert);
  doppelte Kachel „Gerät“ entfernt

* Thu Nov 26 2026 miixkey-linux - 0.18.3-1
- Weniger Speicher: KeePass-/Kryptografie-Bibliotheken erst bei Bedarf laden (Start 44 statt 58 MB),
  freigegebenen Speicher beim Sperren/Schliessen und stündlich zurückgeben
- 13 weitere Skript-Vorlagen: Task-Manager/Systemmonitor, Bildschirmfoto, Schreibtisch,
  Mikrofon stumm (Teams/Zoom), Präsentation starten, SSH-Schlüssel auf Server eintragen

* Thu Nov 26 2026 miixkey-linux - 0.18.2-1
- Tastatur-Test: Zeichen durch doppelte Leerzeichen getrennt (tote Tasten schlucken nichts mehr),
  tokenweiser Vergleich, Erkennung „US-Gerät an Schweizer Rechner“ mit Empfehlung
- Knopfreihen umbrechen automatisch (FlowLayout); alle Seiten passen ins Standardfenster,
  auch bei 125 % Schrift

* Thu Nov 26 2026 miixkey-linux - 0.18.1-1
- Skripte werden nach dem Schreiben geprüft (Verzeichnis-fsync, Rücklesen); Tastatur-Test bietet
  sofortiges sicheres Auswerfen an (leere Datei, wenn der USB-Modus ohne Auswerfen verlassen wurde)
- Skript-Vorlagen für Windows, macOS und Linux: Bildschirm sperren, Terminal öffnen, Uhrzeit des
  MiixKey stellen, Webseite/Programm öffnen, Textbaustein, öffentlichen SSH-Schlüssel eintippen

* Thu Nov 26 2026 miixkey-linux - 0.18.0-1
- Neues Erscheinungsbild: Seitenköpfe mit Erklärung, Kartenoptik, Dashboard-Übersicht mit
  Gerätekarte, Einrichtungsbanner und Zustandskacheln; Seitenleiste mit App-Kopf und Gerätestatus;
  Hauptaktionen hervorgehoben; technische Details einklappbar; hell/dunkel nach KDE-Palette

* Thu Nov 26 2026 miixkey-linux - 0.17.2-1
- SSH: Vorab-Prüfung der gewählten Karte; irreführendes „invalid format“ von ssh-keygen
  wird als „falsche Karte / keine Schlüssel“ erklärt
- miixkey fido inspect-ssh: Aufbau gespeicherter SSH-Anmeldedaten (ohne Schlüssel) anzeigen

* Thu Nov 26 2026 miixkey-linux - 0.17.1-1
- Code-Review: 10 Funde behoben (u.a. Löschen der neuen Datei bei Gross-/Kleinschreibung auf FAT,
  Wiederherstellen von Modus-Datenbanken, Verlust von Verlaufseinträgen beim Zusammenführen,
  SSH-Konfigurationsbereich, aktives Vergessen des Sitzungspassworts, KDBX 3, Symlinks,
  atomares Schreiben in den Root-Helfern)

* Thu Nov 26 2026 miixkey-linux - 0.17.0-1
- Einrichtungs-Assistent: Checkliste mit automatischer Erkennung und Sprung zur Seite
- Übersicht mit Zustandsampel (Gerät, Zeitzone, Datenbank, Backup, Komplett-Sicherung, Firmware)

* Thu Nov 26 2026 miixkey-linux - 0.16.0-1
- Vorschau beim Zusammenführen (beide Richtungen, geänderte Felder), Schreiben erst nach Bestätigung
- Tastatur-Test: Gerät tippt alle ASCII-Zeichen, Auswertung mit Layout-Hinweisen; Problemzeichen
  werden im Generator vermieden und im Passwort-Check markiert
- 2FA-/Passkey-Empfehlungen aus 2fa.directory und passkeys.directory (lokaler Abgleich)
- TOTP aus QR-Code (Datei oder Zwischenablage, zbar)

* Thu Nov 26 2026 miixkey-linux - 0.15.0-1
- Notfall- und Zwangsmodus: emg.kdbx/drs.kdbx erklären, aufspielen (mit Bestätigung), entfernen
- Wallet (Jade): Anleitung, Blockstream Green/Electrum per Flatpak installieren und starten
- OpenPGP & PIV: PINs ändern, Karte bearbeiten, öffentlichen Schlüssel exportieren, PIV-PIN

* Thu Nov 26 2026 miixkey-linux - 0.14.0-1
- Notfallblatt (PDF/Druck, ohne Geheimnisse) und Erinnerung an die Komplett-Sicherung
- Am Gerät angelegte Einträge (temp.csv, Klartext) übernehmen und temp.csv danach leeren
- Notfall-/Zwangsmodus-Datenbanken (emg.kdbx/drs.kdbx) erkennen und nie anfassen
  (vorher hätte das Aufspielen sie gelöscht)

* Thu Nov 26 2026 miixkey-linux - 0.13.0-1
- Finderlohn-Wallpaper mit Kontaktdaten und optionalem QR-Code (vCard)
- Firmware: „Was ist neu“ seit der installierten Version
- Zeitzone wie am Gerät eingeben (0100 → +0100)

* Thu Nov 26 2026 miixkey-linux - 0.12.1-2
- Ausgeworfenes Laufwerk wird nicht sofort wieder automatisch eingehängt

* Thu Nov 26 2026 miixkey-linux - 0.12.1-1
- Version sichtbar im Fenstertitel und unten in der Seitenleiste
- Backups von Dateien auf dem MiixKey-Laufwerk landen immer im lokalen Backup-Ordner

* Thu Nov 26 2026 miixkey-linux - 0.12.0-2
- KRITISCH: Einträge vor jedem Speichern in den Aufbau von KeePassXC bringen
  (fehlende IconID/URL/Notes und falsche Reihenfolge liessen die Firmware abstürzen)
- Kompatibilitätsprüfung erkennt solche Einträge; neuer Befehl miixkey repair-db

* Thu Nov 26 2026 miixkey-linux - 0.12.0-1
- Linux-Integration: Bildschirm sperren beim Abziehen (Moduswechsel ausgenommen),
  Git-Signatur mit SSH-FIDO- oder OpenPGP-Kartenschlüssel inkl. Testsignatur,
  sudo per MiixKey (pam_u2f, optional mit PIN) und optional Anmeldung/Sperre (authselect)

* Thu Nov 26 2026 miixkey-linux - 0.11.0-1
- Abgleich in beide Richtungen: Zusammenführen ohne Datenverlust (UUID, Verlauf, Löschungen)
- Eintragseditor mit Live-Gerätegrenzen und Passwortgenerator
- Import aus Bitwarden (CSV/JSON), Chrome/Edge, Firefox, KeePassXC-CSV, allgemeinem CSV
- Passwort-Check: schwach, doppelt, leer, alt, zu lang, optional Have I Been Pwned

* Thu Nov 26 2026 miixkey-linux - 0.10.0-1
- Selbsttest mit Diagnosebericht (anonymisierbar)
- Karten-Inventar für die 5 Karten, Erkennung der aktiven Karte, Passkeys nur auf einem Gerät
- Verschlüsselte Komplett-Sicherung (AES-256-GCM/scrypt), Wiederherstellung, Umzugs-Checkliste
- Gerätenamen für mehrere MiixKeys

* Thu Nov 26 2026 miixkey-linux - 0.9.0-1
- SSH: FIDO2-Schlüssel (ed25519-sk, resident) erzeugen, kopieren, auf Server installieren,
  vom Gerät übernehmen; OpenPGP-Authentifizierungsschlüssel über gpg-agent für gewählte Server

* Thu Nov 26 2026 miixkey-linux - 0.8.0-3
- Chameleon: deutliche Schritt-für-Schritt-Anleitung, automatische Erkennung und
  Einlesen beim Umschalten, Übersicht zeigt „Chameleon-Modus“

* Thu Nov 26 2026 miixkey-linux - 0.8.0-2
- NRF-Firmwareversion automatisch aus dem Chameleon auslesen (am Gerät getestet)

* Thu Nov 26 2026 miixkey-linux - 0.8.0-1
- Chameleon: Slot-Übersicht (nur lesend, ChameleonUltra-Protokoll), ChameleonUltraGUI
  per Flatpak installieren/starten, NRF-Firmware laden und prüfen
- udev: ModemManager vom Chameleon-Port fernhalten, Zugriff für angemeldeten Benutzer

* Thu Nov 26 2026 miixkey-linux - 0.7.0-1
- Wallpaper: Bild wählen/ziehen, Füllen/Einpassen, Drehen, Zoom, Position, Dithering,
  Vorschau in Gerätefarben, Übertragen mit Backup
- Navigation als gruppierte Seitenleiste statt Tabs

* Thu Nov 26 2026 miixkey-linux - 0.6.0-1
- Ducky-Skripte: Liste, Editor mit Hervorhebung und Prüfung, Neu/Speichern/Löschen, Import/Export
- Masterpasswort merken: nie / Sitzung (Standard, Auto-Vergessen) / KDE-Wallet
- Firmware-Info sofort aus dem Zwischenspeicher, Aktualisierung im Hintergrund

* Thu Nov 26 2026 miixkey-linux - 0.5.0-1
- TOTP-Codes aus Geräte- oder KeePassXC-Datenbank (RFC 6238, Steam, KeePass-2-Felder)
- Geräteüberwachung ereignisgesteuert (udev, mountinfo, Netlink): ~0 % CPU im Leerlauf

* Thu Nov 26 2026 miixkey-linux - 0.4.0-1
- Smartcard-Übersicht (nur lesend): OpenPGP-Schlüssel, PIN-Zähler, PIV-Zertifikate
- Hinweis auf die 5 Karten bei Passkeys

* Thu Nov 26 2026 miixkey-linux - 0.3.0-1
- FIDO2: Geräteinfo, PIN-Zähler, Passkeys anzeigen/einzeln löschen, PIN ändern
  (kein Reset, PIN nie automatisch, Sperre ab 3 Restversuchen)

* Thu Nov 26 2026 miixkey-linux - 0.2.0-3
- udev: Zeitsync auch beim move-Ereignis (systemd ignoriert add während der Umbenennung)
- Autostart beim ersten GUI-Start zuverlässig einrichten
- Backup-Liste legt keine leeren Ordner mehr an

* Wed Nov 25 2026 miixkey-linux - 0.2.0-2
- Alte MiixKeyConfig.txt beim Zurücksetzen nicht mehr sichern (konnte Klartext-Passwort enthalten)

* Wed Nov 25 2026 miixkey-linux - 0.2.0-1
- KDE-Oberfläche mit Systembereich, automatische Backups, KeePassXC-Abgleich,
  Firmware-Updates von GitHub mit SHA-256-Prüfung, Zeitzonen-Hinweis
- Zeitsync-Dienst findet die Schnittstelle selbst (Umbenennung nach udev-Event)

* Wed Nov 25 2026 miixkey-linux - 0.1.0-2
- MiixKey beim CCID-Treiber registrieren (Smartcard/PIV/OpenPGP)

* Wed Nov 25 2026 miixkey-linux - 0.1.0-1
- Erste Version
