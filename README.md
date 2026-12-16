[Русская версия](README.ru.md)

# Loudbox

Batch tidy game sounds: measure loudness, trim silence, normalize to a target, and write clean output files.
Originals are never changed, results go to a separate folder, and existing results get a `_2` suffix instead of being overwritten.
Run it with `python -m loudbox`, or try `python -m loudbox --demo` with invented sounds.

![Loudbox main screen](docs/screenshot.png)

## What it does

Add WAV, OGG, FLAC or MP3 files, or a whole folder. The table shows duration, integrated loudness, peak, silence at the start and end, and warnings for clipping and too quiet files. A broken file gets an error row and the rest still process.

For the selected file you see before and after waveforms stacked vertically, each with a play button and a moving playhead cursor.

Batch operations apply to the whole list with a live preview on the selected file:

- Normalize loudness to a target with presets for effects, music and voice, or your own LUFS value. The peak ceiling is enforced, so loudness gives way when the ceiling would break.
- Trim silence by threshold with a safety margin at both edges.
- Smooth fade in and fade out.
- Convert to mono.
- Make a seamless loop with a crossfade between the end and the start, with a listen on loop button for the preview.

Output is WAV 16-bit or OGG Vorbis. MP3 is accepted on input only and is never written. The report after processing shows before and after loudness, peak and duration for every file.

## Loudness measurement

Loudness is integrated loudness per ITU-R BS.1770, implemented on numpy in `core/audio.py`: K-weighting filters (pre-filter shelf and RLB high-pass, coefficient generation for the current sample rate), 400 ms gating blocks with 75 percent overlap, absolute gate at -70 LUFS and relative gate 10 LU down. A 1 kHz mono sine at 0 dBFS peak measures about -3.01 LUFS, and the test pins that with a 0.1 tolerance. No ffmpeg is used anywhere.

## Run from source

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip install -e .
python -m loudbox
```

Demo mode generates invented sounds of different loudness in a temporary folder and opens them in the app:

```powershell
python -m loudbox --demo
```

Serve-only mode prints the local address and does not open a window, for screenshots:

```powershell
python -m loudbox --serve-only --demo
```

Audio reaches the page only for files you added, through internal media ids with the session token, never by a path taken from the request. Long operations run in the background, the window stays responsive, and waveforms are peaks per pixel.

## Build

```powershell
.\scripts\build.ps1
```

The script creates a clean `.venv`, installs dependencies, runs PyInstaller in onedir mode, copies `LICENSE` and `THIRD_PARTY.md` into the dist folder together with license texts of Python, numpy, soundfile and their small dependencies in `licenses\`, and packs `dist\Loudbox-v1.0-win64.zip`.

## Tests

```powershell
python -m pytest -q
```

## License

MIT, Copyright (c) 2026 LemonART1. See `LICENSE` and `THIRD_PARTY.md`.

More from the author: [ModVault](https://modvault.space) and [Vault 3D](https://vault3d.app), also shown in the app sidebar promo.
