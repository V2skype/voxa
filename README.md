# Voxa

Taste halten, sprechen, loslassen – der Text landet dort, wo dein Cursor ist. Voxa läuft komplett auf deinem PC
(Whisper large-v3 über faster-whisper), nichts geht ins Internet.

*Hold a key, speak, release – your words appear wherever your cursor is. Runs fully offline on your PC.*

## Installieren

Lade unter [Releases](../../releases/latest) einen der beiden Installer und starte ihn:

| Datei | Modell | Download mit NVIDIA-Karte |
|---|---|---|
| `VoxaSetup.exe` | large-v3, am genauesten | ca. 3,8 GB |
| `VoxaSetup-Lite.exe` | large-v3-turbo, fast genauso gut, schneller | ca. 2,3 GB |

Ohne NVIDIA-Karte laden beide ein kleineres Modell, das auf dem Prozessor flott läuft (ca. 0,6 GB).

Windows zeigt beim ersten Start eine SmartScreen-Warnung, weil der Installer nicht signiert ist:
**Weitere Informationen → Trotzdem ausführen**.

## Updates

Voxa schaut alle paar Stunden hier nach einer neuen Version und spielt sie selbst ein – ohne das Sprachmodell neu
zu laden. Ausschalten: Einstellungen → *Automatisch aktualisieren*. Einen Installer nochmal zu starten
aktualisiert ebenfalls, ohne etwas Großes herunterzuladen.

## Bedienung

- **Strg + Win** halten, sprechen, loslassen (Taste änderbar)
- Klick auf die Pille öffnet das Fenster: Farben, Pille oder Leuchtrand, Wörterbuch, Textbausteine, Verlauf
- „Erstens …, dann …“ oder „first place …, second place …“ wird zur nummerierten Liste

## Selbst bauen

- `installer\build_installer.ps1` – baut beide Installer mit dem in Windows eingebauten C#-Compiler
- `release.ps1 "Was neu ist"` – nach dem Hochzählen von `APP_VERSION` in `diktat.py`: baut, lädt hoch, erstellt das Release
