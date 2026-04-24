#!/usr/bin/env python3
"""
Dictation Daemon v0.2 — Local, private, system-wide speech-to-text for Linux

Changes in v0.2:
  - Dynamic CPU/CUDA switching: reloads model on device change
  - CUDA fallback: auto-drops to CPU if GPU allocation fails
  - Cancel interrupt: $mod+Shift+x stops recording/transcription immediately
  - Hallucination guardrails: no_speech_threshold, condition_on_previous_text=False
  - Logprob filtering: drops low-confidence segments (avg_logprob < -1.0)
  - Stacking notifications replaced with replace-id (no dunst spam)
"""

import os
import sys
import gc
import socket
import signal
import threading
import time
import tempfile
import subprocess
import numpy as np
import sounddevice as sd
import scipy.io.wavfile as wav

# --- Version ---
VERSION = "0.2.1"

# --- Configuration ---
SOCKET_PATH = "/tmp/dictation.sock"
SAMPLE_RATE = 16000
FRAME_DURATION_MS = 30          # 30ms frames for VAD
FRAME_SIZE = int(SAMPLE_RATE * FRAME_DURATION_MS / 1000)  # 480 samples
SILENCE_THRESHOLD = 1.5         # seconds of silence before stop
MAX_RECORDING = 60              # hard cap in seconds
IDLE_TIMEOUT = 300              # seconds before model unloads from RAM
MODEL_NAME = "medium"           # tiny | base | small | medium | large-v3
NO_SPEECH_THRESHOLD = 0.6       # suppress segments with high no-speech probability
LOGPROB_THRESHOLD = -1.0        # drop segments below this avg log probability
INITIAL_PROMPT = (
    "Technical dictation: programming, AI, machine learning, "
    "Python, LLM, deep learning, Hugging Face, Whisper."
)

# Dunst replace-id — same ID = replace instead of stack
NOTIF_ID = 9731

# --- Global state ---
model = None
model_lock = threading.Lock()
last_used = 0.0
recording = False
cancel_event = threading.Event()
current_device = None           # tracks which device model is loaded on


# ---------------------------------------------------------------------------
# Notifications
# ---------------------------------------------------------------------------

def notify(msg, urgency="low"):
    """Send desktop notification. Uses replace-id to avoid dunst spam."""
    subprocess.Popen(
        [
            "dunstify",
            "-u", urgency,
            "-t", "3000",
            "-r", str(NOTIF_ID),
            "Dictation",
            msg,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


# ---------------------------------------------------------------------------
# Model management
# ---------------------------------------------------------------------------

def load_model(device="cpu"):
    """
    Load Whisper model on the requested device.
    If device changed since last load, unloads existing model first.
    Falls back to CPU if CUDA allocation fails.
    """
    global model, last_used, current_device

    with model_lock:
        # Device switch requested — unload existing model
        if model is not None and current_device != device:
            notify(f"Switching to {device.upper()} — reloading...", "normal")
            del model
            model = None
            gc.collect()

        # Load if not in memory
        if model is None:
            from faster_whisper import WhisperModel

            if device == "cuda":
                try:
                    notify("Loading model (CUDA)...", "normal")
                    model = WhisperModel(MODEL_NAME, device="cuda", compute_type="float16")
                    current_device = "cuda"
                except Exception as e:
                    print(f"[voxd] CUDA failed ({e}), falling back to CPU", file=sys.stderr)
                    notify("CUDA failed — falling back to CPU", "normal")
                    model = WhisperModel(MODEL_NAME, device="cpu", compute_type="int8")
                    current_device = "cpu"
            else:
                notify("Loading model (CPU)...", "normal")
                model = WhisperModel(MODEL_NAME, device="cpu", compute_type="int8")
                current_device = "cpu"

            notify(f"Model ready [{current_device.upper()}]")

        last_used = time.time()
        return model


def unload_model():
    """Unload model from RAM/VRAM to free memory."""
    global model, current_device
    with model_lock:
        if model is not None:
            del model
            model = None
            current_device = None
            gc.collect()
            notify("Model unloaded (idle timeout)")


def idle_watcher():
    """Background thread: unloads model after IDLE_TIMEOUT seconds of inactivity."""
    while True:
        time.sleep(30)
        with model_lock:
            loaded = model is not None
        if loaded and (time.time() - last_used) > IDLE_TIMEOUT:
            unload_model()


# ---------------------------------------------------------------------------
# Recording
# ---------------------------------------------------------------------------

def record_with_vad():
    """
    Record audio until VAD detects sustained silence, or cancel_event fires.
    Returns numpy int16 array, or None if cancelled.
    """
    import webrtcvad

    vad = webrtcvad.Vad(2)  # aggressiveness: 0 (lenient) – 3 (aggressive)

    notify("Recording...")

    audio_buffer = []
    silent_frames = 0
    voiced_frames = 0
    silence_limit = int(SILENCE_THRESHOLD * 1000 / FRAME_DURATION_MS)
    max_frames = int(MAX_RECORDING * 1000 / FRAME_DURATION_MS)

    stream = sd.InputStream(
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype="int16",
        blocksize=FRAME_SIZE,
    )

    with stream:
        for _ in range(max_frames):
            # Check cancel before each frame
            if cancel_event.is_set():
                notify("Dictation cancelled", "low")
                return None

            frame, _ = stream.read(FRAME_SIZE)
            audio_buffer.append(frame.copy())

            is_speech = vad.is_speech(frame.tobytes(), SAMPLE_RATE)

            if is_speech:
                voiced_frames += 1
                silent_frames = 0
            else:
                silent_frames += 1

            if voiced_frames > 10 and silent_frames >= silence_limit:
                break

    return np.concatenate(audio_buffer, axis=0)


# ---------------------------------------------------------------------------
# Transcription
# ---------------------------------------------------------------------------

def transcribe(audio, device="cpu"):
    """
    Transcribe audio array using faster-whisper.
    Applies no_speech_threshold and logprob filtering to suppress hallucinations.
    Checks cancel_event between segments.
    """
    global last_used

    if cancel_event.is_set():
        return ""

    m = load_model(device=device)
    notify("Processing...")

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        tmp_path = f.name
        wav.write(tmp_path, SAMPLE_RATE, audio)

    try:
        try:
            segments, info = m.transcribe(
                tmp_path,
                beam_size=5,
                language="en",
                initial_prompt=INITIAL_PROMPT,
                no_speech_threshold=NO_SPEECH_THRESHOLD,       # v0.2: hallucination guard
                condition_on_previous_text=False,              # v0.2: prevent repetition loops
            )

            text_parts = []
            for segment in segments:
                if cancel_event.is_set():
                    break
            # v0.2: drop low-confidence segments
                if segment.avg_logprob >= LOGPROB_THRESHOLD:
                    text_parts.append(segment.text)
                else:
                    print(
                        f"[voxd] Dropped segment (logprob={segment.avg_logprob:.2f}): {segment.text!r}",
                        file=sys.stderr,
                    )

            text = " ".join(text_parts).strip()
        
        except Exception as e:
            if "libcublas" in str(e) or "CUDA" in str(e) or "cublas" in str(e).lower():
                print(f"[voxd] CUDA inference failed ({e}), falling back to CPU", file=sys.stderr)
                notify("CUDA failed — retrying on CPU", "normal")
                # Force unload the broken CUDA model
                with model_lock:
                    del model
                    model = None
                    current_device = None
                import gc; gc.collect()
                # Reload on CPU and retry once
                m = load_model(device="cpu")
                segments, info = m.transcribe(
                    tmp_path,
                    beam_size=5,
                    language="en",
                    initial_prompt=INITIAL_PROMPT,
                    no_speech_threshold=NO_SPEECH_THRESHOLD,
                    condition_on_previous_text=False,
                )
                text = " ".join(
                    s.text for s in segments
                    if s.avg_logprob >= LOGPROB_THRESHOLD
                ).strip()
            else:
                raise
            
    finally:
        os.unlink(tmp_path)

    last_used = time.time()
    return text


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

def paste_text(text):
    """Type transcribed text into the focused window via xdotool."""
    if text:
        subprocess.run(["xdotool", "type", "--clearmodifiers", "--", text])
        preview = text[:60] + ("..." if len(text) > 60 else "")
        notify(f"✓ {preview}")
    else:
        notify("No speech detected", "normal")


# ---------------------------------------------------------------------------
# Dictation pipeline
# ---------------------------------------------------------------------------

def handle_dictation(device="cpu"):
    """Full dictation pipeline: record → transcribe → paste."""
    global recording

    if recording:
        notify("Already recording", "normal")
        return

    recording = True
    cancel_event.clear()  # Reset cancel flag for this session

    try:
        audio = record_with_vad()

        if audio is None or cancel_event.is_set():
            return

        text = transcribe(audio, device=device)

        if cancel_event.is_set():
            notify("Dictation cancelled", "low")
            return

        paste_text(text)

    except Exception as e:
        notify(f"Error: {e}", "critical")
        print(f"[voxd] Error: {e}", file=sys.stderr)
    finally:
        recording = False


# ---------------------------------------------------------------------------
# Socket server
# ---------------------------------------------------------------------------

def run_server():
    """
    Unix socket server — listens for commands from dictate-trigger.sh.

    Commands:
        dictate [cpu|cuda]  — start dictation on specified device (default: cpu)
        cancel              — interrupt current recording/transcription
        status              — return current state: idle | loaded | recording
    """
    if os.path.exists(SOCKET_PATH):
        os.unlink(SOCKET_PATH)

    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(SOCKET_PATH)
    server.listen(5)
    os.chmod(SOCKET_PATH, 0o700)

    print(f"[voxd] v{VERSION} daemon listening on {SOCKET_PATH}")

    # Start idle watcher thread
    watcher = threading.Thread(target=idle_watcher, daemon=True)
    watcher.start()

    def shutdown(signum, frame):
        print("\n[voxd] Shutting down...")
        server.close()
        if os.path.exists(SOCKET_PATH):
            os.unlink(SOCKET_PATH)
        sys.exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    while True:
        try:
            conn, _ = server.accept()
            raw = conn.recv(32).decode().strip()
            parts = raw.split()
            command = parts[0] if parts else ""

            if command == "dictate":
                device = parts[1] if len(parts) > 1 else "cpu"
                if device not in ("cpu", "cuda"):
                    device = "cpu"
                t = threading.Thread(target=handle_dictation, args=(device,), daemon=True)
                t.start()
                conn.sendall(b"ok")

            elif command == "cancel":
                cancel_event.set()
                conn.sendall(b"cancelled")

            elif command == "status":
                if recording:
                    status = "recording"
                elif model is not None:
                    status = f"loaded:{current_device}"
                else:
                    status = "idle"
                conn.sendall(status.encode())

            else:
                conn.sendall(b"unknown command")

            conn.close()

        except Exception as e:
            print(f"[voxd] Socket error: {e}", file=sys.stderr)


if __name__ == "__main__":
    run_server()
