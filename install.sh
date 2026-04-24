#!/bin/bash
set -e

VENV_PATH="${HOME}/.venvs/dictation"
BIN_PATH="${HOME}/.local/bin"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "=== voxd Installer (v0.2) ==="

# --- Check Python version ---
PYTHON_BIN=""
for p in python3.12 python3.11 python3.10; do
    if command -v "$p" &>/dev/null; then
        PYTHON_BIN="$p"
        break
    fi
done

if [ -z "$PYTHON_BIN" ]; then
    echo "ERROR: Python 3.10–3.12 required (faster-whisper/ctranslate2 doesn't support 3.13+)"
    echo "  Arch/EndeavourOS: yay -S python312"
    echo "  Ubuntu/Debian:    sudo apt install python3.12"
    exit 1
fi

echo "Using: $PYTHON_BIN ($($PYTHON_BIN --version))"

# --- System dependencies ---
echo ""
echo "Installing system dependencies..."
if command -v pacman &>/dev/null; then
    sudo pacman -S --needed --noconfirm socat xdotool dunst
elif command -v apt &>/dev/null; then
    sudo apt install -y socat xdotool dunst
else
    echo "WARNING: Install socat, xdotool, and dunst manually for your distro."
fi

# --- Create venv ---
echo ""
echo "Creating virtual environment at ${VENV_PATH}..."
$PYTHON_BIN -m venv "$VENV_PATH"

# --- Install Python deps ---
echo "Installing Python dependencies..."
"${VENV_PATH}/bin/pip" install --upgrade pip
"${VENV_PATH}/bin/pip" install -r "${SCRIPT_DIR}/requirements.txt"

# --- Verify ---
echo ""
echo "Verifying installation..."
"${VENV_PATH}/bin/python3" -c "from faster_whisper import WhisperModel; print('  faster-whisper OK')"
"${VENV_PATH}/bin/python3" -c "import sounddevice; print('  sounddevice OK')"
"${VENV_PATH}/bin/python3" -c "import webrtcvad; print('  webrtcvad OK')"
"${VENV_PATH}/bin/python3" -c "import scipy; print('  scipy OK')"
"${VENV_PATH}/bin/python3" -c "import numpy; print('  numpy OK')"

# --- Detect CUDA ---
echo ""
if command -v nvidia-smi &>/dev/null; then
    echo "NVIDIA GPU detected:"
    nvidia-smi --query-gpu=name,memory.total --format=csv,noheader 2>/dev/null || true
    echo "  → GPU dictation available via \$mod+Shift+g"
else
    echo "No NVIDIA GPU detected. CPU-only mode."
    echo "  → GPU keybinding will fall back to CPU automatically if used."
fi

# --- Install scripts ---
echo ""
echo "Installing scripts to ${BIN_PATH}..."
mkdir -p "$BIN_PATH"

# Rewrite shebang to point to the venv Python
sed "1s|.*|#!${VENV_PATH}/bin/python3|" "${SCRIPT_DIR}/dictation-daemon.py" > "${BIN_PATH}/dictation-daemon.py"
chmod +x "${BIN_PATH}/dictation-daemon.py"

cp "${SCRIPT_DIR}/dictate-trigger.sh" "${BIN_PATH}/dictate-trigger.sh"
chmod +x "${BIN_PATH}/dictate-trigger.sh"

# --- Mic gain ---
echo ""
echo "Setting mic gain to 30% (prevents VAD clipping at max gain)..."
pactl set-source-volume @DEFAULT_SOURCE@ 30% 2>/dev/null \
    || echo "WARNING: Could not set mic volume. Set manually: pactl set-source-volume @DEFAULT_SOURCE@ 30%"

# --- Done ---
echo ""
echo "=== Installation complete ==="
echo ""
echo "Quick start:"
echo "  dictation-daemon.py          # start the daemon"
echo "  dictate-trigger.sh cpu       # dictate (CPU)"
echo "  dictate-trigger.sh cuda      # dictate (GPU)"
echo "  dictate-trigger.sh cancel    # cancel current dictation"
echo ""
echo "Add to ~/.config/i3/config:"
echo "  exec --no-startup-id ~/.local/bin/dictation-daemon.py &"
echo "  bindsym \$mod+Shift+v exec --no-startup-id ~/.local/bin/dictate-trigger.sh cpu"
echo "  bindsym \$mod+Shift+g exec --no-startup-id ~/.local/bin/dictate-trigger.sh cuda"
echo "  bindsym \$mod+Shift+x exec --no-startup-id ~/.local/bin/dictate-trigger.sh cancel"
echo ""
echo "First run downloads the Whisper model (~1.5GB for 'small', ~5.7GB for 'medium'). Be patient."
