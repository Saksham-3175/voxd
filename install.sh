#!/bin/bash
set -e

VENV_PATH="${HOME}/.venvs/dictation"
BIN_PATH="${HOME}/.local/bin"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "=== Whisper Dictation Installer ==="

# --- Check Python version ---
PYTHON_BIN=""
for p in python3.12 python3.11 python3.10; do
    if command -v "$p" &>/dev/null; then
        PYTHON_BIN="$p"
        break
    fi
done

if [ -z "$PYTHON_BIN" ]; then
    echo "ERROR: Python 3.10-3.12 required (faster-whisper doesn't support 3.13+)"
    echo "Install via: yay -S python312  (Arch/EndeavourOS)"
    exit 1
fi

echo "Using: $PYTHON_BIN ($($PYTHON_BIN --version))"

# --- System dependencies ---
echo "Installing system dependencies..."
if command -v pacman &>/dev/null; then
    sudo pacman -S --needed --noconfirm socat xdotool dunst
elif command -v apt &>/dev/null; then
    sudo apt install -y socat xdotool dunst
else
    echo "WARNING: Install socat, xdotool, and dunst manually"
fi

# --- Create venv ---
echo "Creating virtual environment at ${VENV_PATH}..."
$PYTHON_BIN -m venv "$VENV_PATH"

# --- Install Python deps ---
echo "Installing Python dependencies..."
"${VENV_PATH}/bin/pip" install --upgrade pip
"${VENV_PATH}/bin/pip" install -r "${SCRIPT_DIR}/requirements.txt"

# --- Verify ---
echo "Verifying installation..."
"${VENV_PATH}/bin/python3" -c "from faster_whisper import WhisperModel; print('faster-whisper OK')"
"${VENV_PATH}/bin/python3" -c "import sounddevice; print('sounddevice OK')"
"${VENV_PATH}/bin/python3" -c "import webrtcvad; print('webrtcvad OK')"

# --- Install scripts ---
echo "Installing scripts to ${BIN_PATH}..."
mkdir -p "$BIN_PATH"

# Update shebang to point to the venv
sed "1s|.*|#!${VENV_PATH}/bin/python3|" "${SCRIPT_DIR}/dictation-daemon.py" > "${BIN_PATH}/dictation-daemon.py"
chmod +x "${BIN_PATH}/dictation-daemon.py"

cp "${SCRIPT_DIR}/dictate-trigger.sh" "${BIN_PATH}/dictate-trigger.sh"
chmod +x "${BIN_PATH}/dictate-trigger.sh"

# --- Mic gain ---
echo ""
echo "Setting mic gain to 30% (prevents VAD clipping)..."
pactl set-source-volume @DEFAULT_SOURCE@ 30% 2>/dev/null || echo "WARNING: Could not set mic volume. Set manually."

# --- Done ---
echo ""
echo "=== Installation complete ==="
echo ""
echo "Quick start:"
echo "  1. Start daemon:  dictation-daemon.py"
echo "  2. Trigger:       dictate-trigger.sh"
echo ""
echo "i3 config (add to ~/.config/i3/config):"
echo "  exec --no-startup-id ~/.local/bin/dictation-daemon.py &"
echo "  bindsym \$mod+Shift+v exec --no-startup-id ~/.local/bin/dictate-trigger.sh"
echo ""
echo "First run will download the Whisper model (~1.5GB). Be patient."
