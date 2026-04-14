#!/usr/bin/env python3
"""
Dictation Daemon — Local, private, system-wide speech-to-text for Linux
- Unix socket for hotkey control
- VAD (Voice Activity Detection): talk until you stop
- Lazy model loading (loads on first use)
- Idle timeout: unloads model after configurable inactivity
- Pastes into focused window via xdotool
"""

import os
import sys
import socket
import signal
import threading
import time
import tempfile
import subprocess
import numpy as np
import sounddevice as sd
import scipy.io.wavfile as wav

# --- Configuration ---
SOCKET_PATH = "/tmp/dictation.sock"
SAMPLE_RATE = 16000
FRAME_DURATION_MS = 30  # 30ms frames for VAD
FRAME_SIZE = int(SAMPLE_RATE * FRAME_DURATION_MS / 1000)  # 480 samples
SILENCE_THRESHOLD = 1.5  # seconds of silence to stop recording
MAX_RECORDING = 60  # max seconds to prevent runaway recording
IDLE_TIMEOUT = 500  # 5 min — unload model after this
MODEL_NAME = "medium"  # Options: tiny, base, small, medium, large-v3
INITIAL_PROMPT = (
    "Technical dictation about programming, AI, machine learning, "
    "Hugging Face, Whisper model, Python, LLM models, deep learning."
)

# --- Global state ---
model = None
model_lock = threading.Lock()
last_used = 0
recording = False


def notify(msg, urgency="low"):
    """Send desktop notification via dunstify."""
    subprocess.Popen(
        ["dunstify", "-u", urgency, "-t", "2000", "Dictation", msg],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def load_model():
    """Lazy-load the Whisper model. Returns the model instance."""
    global model, last_used
    with model_lock:
        if model is None:
            notify("Loading model...", "normal")
            from faster_whisper import WhisperModel
            model = WhisperModel(MODEL_NAME, device="cpu", compute_type="int8")
            notify("Model ready")
        last_used = time.time()
        return model


def unload_model():
    """Unload model to free RAM."""
    global model
    with model_lock:
        if model is not None:
            del model
            model = None
            import gc
            gc.collect()
            notify("Model unloaded (idle)")


def idle_watcher():
    """Background thread: unloads model after IDLE_TIMEOUT seconds of inactivity."""
    while True:
        time.sleep(30)
        if model is not None and (time.time() - last_used) > IDLE_TIMEOUT:
            unload_model()


def record_with_vad():
    """Record audio until silence detected. Returns numpy array."""
    import webrtcvad
    vad = webrtcvad.Vad(2)  # aggressiveness 0-3 (2 = balanced)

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
            frame, _ = stream.read(FRAME_SIZE)
            audio_buffer.append(frame.copy())

            is_speech = vad.is_speech(frame.tobytes(), SAMPLE_RATE)

            if is_speech:
                voiced_frames += 1
                silent_frames = 0
            else:
                silent_frames += 1

            # Stop after hearing speech + enough silence
            if voiced_frames > 10 and silent_frames >= silence_limit:
                break

    notify("Processing...")
    return np.concatenate(audio_buffer, axis=0)


def transcribe(audio):
    """Transcribe audio array using faster-whisper."""
    global last_used
    m = load_model()

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        wav.write(f.name, SAMPLE_RATE, audio)
        segments, _ = m.transcribe(
            f.name,
            beam_size=5,
            language="en",
            initial_prompt=INITIAL_PROMPT,
        )
        text = " ".join(s.text for s in segments).strip()
        os.unlink(f.name)

    last_used = time.time()
    return text


def paste_text(text):
    """Type text into focused window via xdotool."""
    if text:
        subprocess.run(["xdotool", "type", "--clearmodifiers", "--", text])
        notify(f"Done: {text[:50]}...")
    else:
        notify("No speech detected", "normal")


def handle_dictation():
    """Full dictation pipeline: record → transcribe → paste."""
    global recording
    if recording:
        return
    recording = True
    try:
        audio = record_with_vad()
        text = transcribe(audio)
        paste_text(text)
    except Exception as e:
        notify(f"Error: {e}", "critical")
        print(f"Error: {e}", file=sys.stderr)
    finally:
        recording = False


def run_server():
    """Unix socket server — listens for hotkey trigger."""
    if os.path.exists(SOCKET_PATH):
        os.unlink(SOCKET_PATH)

    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(SOCKET_PATH)
    server.listen(1)
    os.chmod(SOCKET_PATH, 0o700)

    print(f"Dictation daemon listening on {SOCKET_PATH}")

    # Start idle watcher
    watcher = threading.Thread(target=idle_watcher, daemon=True)
    watcher.start()

    def shutdown(signum, frame):
        print("\nShutting down...")
        server.close()
        if os.path.exists(SOCKET_PATH):
            os.unlink(SOCKET_PATH)
        sys.exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    while True:
        try:
            conn, _ = server.accept()
            data = conn.recv(16).decode().strip()
            if data == "dictate":
                t = threading.Thread(target=handle_dictation)
                t.start()
                conn.sendall(b"ok")
            elif data == "status":
                status = "recording" if recording else ("loaded" if model else "idle")
                conn.sendall(status.encode())
            conn.close()
        except Exception as e:
            print(f"Socket error: {e}", file=sys.stderr)


if __name__ == "__main__":
    run_server()
