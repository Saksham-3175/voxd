# voxd

Local, private, system-wide speech-to-text dictation for Linux. Built for tiling WM setups (i3/sway) — no GUI, no cloud, no fluff.

Press a hotkey → speak → text appears in your focused window.

## How It Works

```
[Hotkey] → trigger.sh → Unix socket → daemon → mic recording
                                                    ↓
                                              VAD (silence detection)
                                                    ↓
                                       faster-whisper (CPU or CUDA)
                                                    ↓
                                         logprob filtering
                                                    ↓
                                       xdotool → paste into focused window
```

A persistent daemon holds the Whisper model in memory. A trigger script (bound to a hotkey) sends a command via Unix socket. The daemon records audio, detects when you stop speaking using WebRTC VAD, transcribes via faster-whisper, and types the result into whatever window is focused.

## Features

- **Voice Activity Detection** — speak naturally, stop when done. No fixed recording duration.
- **Dynamic CPU/CUDA switching** — switch devices mid-session; daemon reloads automatically.
- **CUDA fallback** — if GPU allocation fails (e.g. VRAM occupied by a training run), auto-drops to CPU without crashing.
- **Cancel interrupt** — `$mod+Shift+x` stops recording/transcription mid-flight, no paste.
- **Hallucination guardrails** — `no_speech_threshold`, disabled previous-text conditioning, and per-segment logprob filtering suppress ghost transcriptions.
- **Lazy model loading** — model loads on first dictation, not at boot.
- **Idle timeout** — model unloads after 5 minutes of inactivity to free RAM.
- **Zero cloud dependency** — all processing is local.
- **Desktop notifications** — stacked replace-id notifications (no dunst spam).

## Requirements

- **OS:** Linux (tested on EndeavourOS/Arch; Ubuntu/Debian supported)
- **Python:** 3.10–3.12 (faster-whisper/ctranslate2 doesn't support 3.13+)
- **System packages:** `socat`, `xdotool`, `dunst`
- **Audio:** Working microphone with PulseAudio or PipeWire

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
5. Set mic gain to 30% (prevents VAD clipping from maxed-out mic gain)
6. Detect NVIDIA GPU and report VRAM

## Usage

### Start the daemon
```bash
dictation-daemon.py
```

### Trigger dictation
```bash
dictate-trigger.sh           # CPU (default)
dictate-trigger.sh cpu       # explicit CPU
dictate-trigger.sh cuda      # GPU-boosted
dictate-trigger.sh cancel    # interrupt current dictation
```

### Check daemon status
```bash
echo "status" | socat - UNIX-CONNECT:/tmp/dictation.sock
# Returns: idle | loaded:cpu | loaded:cuda | recording
```

### i3 integration

Add to `~/.config/i3/config`:

```
# Auto-start dictation daemon
exec --no-startup-id ~/.local/bin/dictation-daemon.py &

# CPU dictation
bindsym $mod+Shift+v exec --no-startup-id ~/.local/bin/dictate-trigger.sh cpu

# GPU-boosted dictation (CUDA)
bindsym $mod+Shift+g exec --no-startup-id ~/.local/bin/dictate-trigger.sh cuda

# Emergency cancel
bindsym $mod+Shift+x exec --no-startup-id ~/.local/bin/dictate-trigger.sh cancel
```

Then reload i3: `$mod+Shift+r`

## Configuration

Edit the constants at the top of `dictation-daemon.py`:

| Variable | Default | Description |
|---|---|---|
| `MODEL_NAME` | `"medium"` | Whisper model size: `tiny`, `base`, `small`, `medium`, `large-v3` |
| `SILENCE_THRESHOLD` | `1.5` | Seconds of silence before recording stops |
| `MAX_RECORDING` | `60` | Max recording duration in seconds |
| `IDLE_TIMEOUT` | `300` | Seconds before model unloads from RAM |
| `NO_SPEECH_THRESHOLD` | `0.6` | Suppress segments with high no-speech probability |
| `LOGPROB_THRESHOLD` | `-1.0` | Drop segments below this average log probability |
| `INITIAL_PROMPT` | *(tech terms)* | Vocabulary hints for the decoder |

### Model Selection Guide

| Model | RAM Usage | Accuracy | Best For |
|---|---|---|---|
| `tiny` | ~1GB | Low | Testing only |
| `base` | ~1.5GB | Fair | Native English, casual use |
| `small` | ~2.5GB | Good | Native speakers, general dictation |
| `medium` | ~5.7GB | Great | Non-native accents, technical vocab |
| `large-v3` | ~10GB | Best | Maximum accuracy, if RAM allows |

### GPU Usage Note

When using `cuda` mode, the daemon loads the model with `float16` compute type for maximum throughput. If VRAM is occupied (e.g. a training run is active), the daemon catches the allocation error and falls back to CPU automatically — no manual intervention needed.

### Mic Gain

If VAD never stops recording, your mic gain is too high (signal clipping at max amplitude):

```bash
pactl set-source-volume @DEFAULT_SOURCE@ 30%
```

Persist across reboots by adding to `~/.xprofile` or your WM startup.

## Troubleshooting

**"Daemon not running" notification**
→ Start the daemon: `dictation-daemon.py`

**Recording never stops**
→ Mic gain too high. Run `pactl set-source-volume @DEFAULT_SOURCE@ 30%`

**Hallucinations / ghost phrases ("subscribe to my channel")**
→ Increase `NO_SPEECH_THRESHOLD` (try `0.7`). Decrease `LOGPROB_THRESHOLD` (try `-0.8`).

**Poor accuracy with accents**
→ Switch from `small` to `medium`. Add domain vocabulary to `INITIAL_PROMPT`.

**`pkg_resources` error**
→ Pin setuptools: `pip install "setuptools<81"` (already in requirements.txt)

**`ModuleNotFoundError: faster_whisper`**
→ Wrong Python version. Ensure venv uses Python 3.10–3.12, not 3.13+.

**CUDA model loads but `cancel` doesn't respond instantly**
→ Cancel fires before the *next segment* finishes decoding — beam search on a given segment runs to completion. This is expected behavior for CTranslate2's streaming API.

**`Library libcublas.so.12 not found` on CUDA 13.x**
→ ctranslate2 expects .so.12 but CUDA 13 ships .so.13. Fix:
  ```bash
  sudo ln -s /opt/cuda/lib64/libcublas.so.13 /opt/cuda/lib64/libcublas.so.12
  sudo ln -s /opt/cuda/lib64/libcublasLt.so.13 /opt/cuda/lib64/libcublasLt.so.12
  sudo ldconfig
```
## Architecture

```
dictation-daemon.py        Persistent daemon process
├── Unix socket            /tmp/dictation.sock (IPC)
├── Model manager          Lazy load, device switching, idle timeout, CUDA fallback
├── VAD recorder           webrtcvad-based silence detection with cancel check
├── Transcriber            faster-whisper + no_speech_threshold + logprob filter
└── Output                 xdotool synthetic keystrokes

dictate-trigger.sh         Stateless hotkey script
└── socat                  Sends "dictate [cpu|cuda]" or "cancel" to daemon
```

## Tech Stack

- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) — CTranslate2-optimized Whisper inference
- [webrtcvad](https://github.com/wiseman/py-webrtcvad) — Google's WebRTC Voice Activity Detection
- [sounddevice](https://python-sounddevice.readthedocs.io/) — PortAudio bindings for Python
- [xdotool](https://github.com/jordansissel/xdotool) — X11 keyboard/mouse automation
- [socat](http://www.dest-unreach.org/socat/) — Unix socket communication

## Changelog

### v0.2.0
- Dynamic CPU/CUDA switching with automatic model reload on device change
- CUDA fallback to CPU if GPU allocation fails
- Cancel interrupt (`$mod+Shift+x`) stops recording/transcription mid-flight
- Hallucination guardrails: `no_speech_threshold=0.6`, `condition_on_previous_text=False`
- Per-segment logprob filtering drops low-confidence output
- Cancel check inside transcription loop (interrupts between segments)
- Notification replace-id — no dunst stacking
- `status` now returns `loaded:cpu` or `loaded:cuda` instead of just `loaded`

### v0.1.0
- Initial release: VAD, lazy loading, idle timeout, Unix socket IPC

## License

MIT
