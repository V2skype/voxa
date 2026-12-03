<p align="center">
  <img src="docs/banner.png" alt="Voxa – hold a key, speak, release" width="100%">
</p>

<p align="center">
  <a href="../../releases/latest"><img alt="Download" src="https://img.shields.io/github/v/release/V2skype/voxa?label=download&style=for-the-badge&color=8b5cf6"></a>
  <img alt="Windows 10/11" src="https://img.shields.io/badge/Windows-10%20%7C%2011-3b82f6?style=for-the-badge">
  <img alt="Runs offline" src="https://img.shields.io/badge/runs-100%25%20offline-10b981?style=for-the-badge">
  <img alt="MIT license" src="https://img.shields.io/badge/license-MIT-f472b6?style=for-the-badge">
</p>

**Voxa turns your voice into text in any app.** Hold a shortcut, talk, let go – your words appear wherever your
cursor is: Discord, Word, your browser, a game chat. Speech recognition runs on your own PC with OpenAI's Whisper
model, so nothing you say ever leaves your computer, and there's no account, subscription or word limit.

<p align="center">
  <img src="docs/demo.webp" alt="Holding the key: the screen edge glows while you speak, then the text is typed into Notes as a numbered list" width="80%">
</p>

## Download

Download **`VoxaSetup.exe`** from the **[latest release](../../releases/latest)** and run it. It's under 1 MB.
While installing, you pick a speech model, and the installer downloads only that one and the libraries your PC
needs.

<p align="center"><img src="docs/installer.png" alt="The installer with four speech models to choose from" width="60%"></p>

| Speech model | Download with an NVIDIA GPU | Without | Good for |
|---|---|---|---|
| **Best quality** (large-v3) | ≈ 3.8 GB | ≈ 3.2 GB | The most accurate, especially for names and rare words. |
| **Turbo** (large-v3-turbo) | ≈ 2.3 GB | ≈ 1.8 GB | Nearly as accurate, noticeably faster. |
| **Turbo compact** (large-v3-turbo, int8) – *default* | **≈ 1.5 GB** | ≈ 1.0 GB | Turbo stored in 8 bits: half the download, a touch less precise. |
| **Small** (small, int8) | ≈ 1.0 GB | **≈ 0.4 GB** | Fastest and smallest; the default without an NVIDIA card. |

- **With an NVIDIA graphics card** Voxa uses the GPU and transcribes a long sentence in well under a second.
- **Without one** Voxa runs on the processor. *Small* is quick there; the large models work but are slow.
- Want a different model later? Run the installer again and pick another – the old one is removed once the new one is in place.
- Windows shows a **SmartScreen** warning because the installer isn't code-signed: click
  **More info → Run anyway**.
- Interrupted download? Run the installer again – it continues where it stopped.

## Updates

Voxa checks this repository every few hours. When there's a new version it downloads just the app file (about
120 KB), never the speech model, and asks you to restart. Running a newer installer also updates without
downloading anything big. Turn it off in **Settings → Update automatically**.

## How to use it

1. Hold **Ctrl + Win** (you can change the shortcut).
2. Speak – the screen edge glows and the pill shows your voice.
3. Let go – the text is typed where your cursor is.

Click the pill (or the tray icon) to open the Voxa window.

**Lists and rankings come out formatted.** Say *"My ranking of food: first place, pizza. Second place, pasta.
Third place, doner kebab."* and you get

```
My ranking of food
1. Pizza
2. Pasta
3. Doner kebab
```

It also works with *"first … then … after that …"*, *"one dot … two dot …"*, *"number one … number two …"* and the
German versions (*"erstens …"*, *"Platz eins …"*).

<p align="center">
  <img src="docs/home.png" alt="Voxa home page with greeting, voice wave, the last dictation and weekly stats" width="80%">
</p>

## Everything you can set

### Appearance

<p align="center"><img src="docs/appearance.png" alt="Appearance page with colour themes, accent colours, display choice and pill styles" width="80%"></p>

| Setting | What it does |
|---|---|
| **Colour theme** | Six looks for the app and pill: Aurora, Ocean, Sunset, Forest, Mono and the light Paper theme. |
| **Accent colour** | Overrides the theme's colours with one of eight accents – or **A** to follow the theme. |
| **What you see** | While you speak: the **pill only**, the glowing **edge only**, or **both**. Without the pill, open Voxa from the tray icon. |
| **Pill style** | Wave, Line, Orb, Neon or Recorder (with a timer). Each preview is live. |
| **Pill position** | Bottom or top of the screen. |
| **Pill size** | Small, Normal or Large. |
| **Pill opacity** | 50 %, 75 % or 100 %. |
| **Always show pill** | Off: the pill only appears while you record. |
| **Edge glow colour** | 15 palettes: theme colours, Rainbow, Sunset, Fire, Gold, Cotton candy, Pink, Galaxy, Neon, Aurora, Ocean, Ice, Mint, Red and White. |
| **Strength** | How wide the edge glows: Subtle, Normal or Strong. It also breathes with your voice. |
| **Light wave** | When you press the shortcut, light washes out of the pill across the screen before settling into the edge. |
| **App language** | English or German interface. On first start Voxa follows your Windows language. |
| **Your name** | Used for the greeting on the home page. |

### Settings

<p align="center"><img src="docs/settings.png" alt="Settings page with shortcut, mode, languages, microphone and text options" width="80%"></p>

| Setting | What it does |
|---|---|
| **Shortcut** | Any key or combination, e.g. F9 or Ctrl + Win. Click **Change** and press the keys. |
| **Mode** | **Hold** records while the keys are down. **Toggle** starts with one press and stops with the next. |
| **Language** | **Automatic** picks from *My languages* – even when you switch language mid-sentence – or force one language. |
| **My languages** | The languages you actually speak (16 to choose from). Limiting detection to these makes it far more accurate. |
| **Microphone** | Which input device to record from, or the Windows default. |
| **Remove filler words** | Drops "uh", "um", "erm" (and German "äh", "ähm"). |
| **Insert text** | **Paste** works everywhere; **Type** sends real keystrokes for games and apps that block Ctrl + V. |
| **Writing style** | Normal, **Casual** (no full stop at the end) or **lowercase**. |
| **Detect lists** | Turns spoken lists and rankings into numbered lines (see above). |
| **Translate to English** | **Off** writes what you say. **With Shift** translates only when you also hold Shift while dictating. **Always** writes English whatever you speak. Works best with the *Best quality* model. |
| **Sounds** | A short tone when recording starts and stops. |
| **Start with Windows** | Starts Voxa quietly in the background when you sign in. |
| **Update automatically** | Installs new versions from this repository (see *Updates*). |

### Dictionary and history

- **Words** – names, slang or jargon Voxa should prefer (e.g. your friends' names or game terms).
- **Snippets** – say a trigger like *"my email"* and Voxa writes the full text you saved for it.
- **History** – your last 200 dictations, grouped by day. Click one to copy it. Stored only on your PC.

## Privacy

- Audio is processed on your PC and never uploaded. The only network traffic is the one-time download during
  installation and the update check against this repository.
- Settings, history and the last recording live in `%LOCALAPPDATA%\diktat`.
- When Voxa is idle it hands its memory back to Windows (a few MB in Task Manager).

## Uninstall

**Windows Settings → Apps → Installed apps → Voxa → Uninstall.** This removes the app, the speech model, your
settings and history.

## Build it yourself

| File | Purpose |
|---|---|
| `diktat.py` | The whole app: hotkey, recording, Whisper, text clean-up, pill, edge glow and window (Python + PySide6). |
| `installer/VoxaSetup.cs` | The small installer/updater, compiled with the C# compiler that ships with Windows. |
| `installer/build_installer.ps1` | Builds `VoxaSetup.exe`. |
| `release.ps1` | Bump `APP_VERSION` in `diktat.py`, then `.\release.ps1 "What's new"` builds, pushes and publishes a release. |
| `docs/` | Images for this page. |

To run from source: Python 3.13, then
`pip install faster-whisper PySide6-Essentials sounddevice nvidia-cublas-cu12` and `pythonw diktat.py`.
The app expects the model in `%LOCALAPPDATA%\diktat\model-large-v3` (or `model-large-v3-turbo-fp16`,
`model-large-v3-turbo`, `model-small`); the installer puts it there.

## Credits

Built on [faster-whisper](https://github.com/SYSTRAN/faster-whisper) and [CTranslate2](https://github.com/OpenNMT/CTranslate2),
OpenAI's [Whisper](https://github.com/openai/whisper) models, [Silero VAD](https://github.com/snakers4/silero-vad)
and [Qt for Python](https://doc.qt.io/qtforpython/). Compact models by
[mobiuslabs](https://huggingface.co/mobiuslabsgmbh/faster-whisper-large-v3-turbo),
[Zoont](https://huggingface.co/Zoont/faster-whisper-large-v3-turbo-int8-ct2) and
[rhasspy](https://huggingface.co/rhasspy/faster-whisper-small-int8).

## License

[MIT](LICENSE): use, change and share Voxa freely, just keep the copyright notice. The speech models keep
their own licenses (Whisper and the converted models are MIT).
