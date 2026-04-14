# Voxd

Local, private, system-wide speech-to-text dictation for Linux. Built for tiling WM setups (i3/sway) — no GUI, no cloud, no fluff.

Press a hotkey → speak → text appears in your focused window.

## How It Works

```
[Hotkey] → trigger.sh → Unix socket → daemon → mic recording
                                                    ↓
                                              VAD (silence detection)
                                                    ↓
                                              faster-whisper (CPU)
                                                    ↓
                                              xdotool → paste into focused window
```

A persistent daemon holds the Whisper model in memory. A trigger script (bound to a hotkey) sends a command via Unix socket. The daemon records audio, detects when you stop speaking using WebRTC VAD, transcribes via faster-whisper, and types the result into whatever window is focused.

## Features

- **Voice Activity Detection** — speak naturally, stop when done. No fixed recording duration.
- **Lazy model loading** — model loads on first dictation, not at boot.
- **Idle timeout** — model unloads after 5 minutes of inactivity to free RAM (~5.7GB for `medium`).
- **Zero cloud dependency** — all processing happens locally on CPU.
- **GPU-free** — keeps your GPU available for ML workloads.
- **Desktop notifications** — status feedback via `dunstify` (recording → processing → done).

## Requirements

- **OS:** Linux (tested on EndeavourOS/Arch, should work on Ubuntu/Debian)
- **Python:** 3.10–3.12 (faster-whisper/ctranslate2 doesn't support 3.13+)
- **System packages:** `socat`, `xdotool`, `dunst` (or any dunstify-compatible notification daemon)
- **Audio:** Working microphone with PulseAudio/PipeWire

## Installation

```bash
git clone https://github.com/Saksham-3175/voxd.git
cd voxd
chmod +x install.sh
./install.sh
```

The installer will:
1. Find a compatible Python version (3.10–3.12)
2. Create a virtual environment at `~/.venvs/dictation`
3. Install all Python dependencies
4. Copy scripts to `~/.local/bin/`
5. Set mic gain to 30% (prevents VAD clipping from maxed-out gain)

## Usage

### Start the daemon
```bash
dictation-daemon.py
```

### Trigger dictation
```bash
dictate-trigger.sh
```

### i3 integration

Add to `~/.config/i3/config`:

```
# Auto-start dictation daemon
exec --no-startup-id ~/.local/bin/dictation-daemon.py &

# Hotkey: Mod+Shift+V to dictate
bindsym $mod+Shift+v exec --no-startup-id ~/.local/bin/dictate-trigger.sh
```

Then reload i3: `$mod+Shift+r`

### Check daemon status
```bash
echo "status" | socat - UNIX-CONNECT:/tmp/dictation.sock
# Returns: idle | loaded | recording
```

## Configuration

Edit the constants at the top of `dictation-daemon.py`:

| Variable | Default | Description |
|---|---|---|
| `MODEL_NAME` | `"medium"` | Whisper model size. Options: `tiny`, `base`, `small`, `medium`, `large-v3` |
| `SILENCE_THRESHOLD` | `1.5` | Seconds of silence before recording stops |
| `MAX_RECORDING` | `60` | Max recording duration in seconds |
| `IDLE_TIMEOUT` | `300` | Seconds before model unloads from RAM |
| `INITIAL_PROMPT` | *(tech terms)* | Vocabulary hints for the decoder — customize for your domain |

### Model Selection Guide

| Model | RAM Usage | Accuracy | Best For |
|---|---|---|---|
| `tiny` | ~1GB | Low | Testing only |
| `base` | ~1.5GB | Fair | Native English speakers, casual use |
| `small` | ~2.5GB | Good | Native speakers, general dictation |
| `medium` | ~5.7GB | Great | Non-native accents, technical vocab |
| `large-v3` | ~10GB | Best | Maximum accuracy, if RAM allows |

### Mic Gain

If VAD never stops recording, your mic gain is likely too high (clipping at max amplitude). Fix:

```bash
pactl set-source-volume @DEFAULT_SOURCE@ 30%
```

Persist across reboots by adding to `~/.xprofile` or your WM startup.

## Troubleshooting

**"Daemon not running" notification**
→ Start the daemon first: `dictation-daemon.py`

**Recording never stops**
→ Mic gain too high. Run `pactl set-source-volume @DEFAULT_SOURCE@ 30%`

**`pkg_resources` error**
→ Pin setuptools: `pip install "setuptools<81"` (already handled in requirements.txt)

**`ModuleNotFoundError: faster_whisper`**
→ Wrong Python version. Ensure venv uses Python 3.10–3.12, not 3.13+.

**Poor accuracy with accents**
→ Switch from `small` to `medium` model. Customize `INITIAL_PROMPT` with domain-specific vocabulary.

## Architecture

```
dictation-daemon.py    Persistent daemon process
├── Unix socket        /tmp/dictation.sock (IPC)
├── Model manager      Lazy load + idle timeout
├── VAD recorder       webrtcvad-based silence detection
├── Transcriber        faster-whisper (CTranslate2 backend)
└── Output             xdotool synthetic keystrokes

dictate-trigger.sh     Stateless hotkey script
└── socat              Sends "dictate" command to daemon
```

## Tech Stack

- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) — CTranslate2-optimized Whisper inference
- [webrtcvad](https://github.com/wiseman/py-webrtcvad) — Google's WebRTC Voice Activity Detection
- [sounddevice](https://python-sounddevice.readthedocs.io/) — PortAudio bindings for Python
- [xdotool](https://github.com/jordansissel/xdotool) — X11 keyboard/mouse automation
- [socat](http://www.dest-unreach.org/socat/) — Unix socket communication

## License

MIT
