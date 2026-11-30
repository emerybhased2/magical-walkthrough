#!/usr/bin/env python3
"""
make_sounds.py -- original replacement sounds for the six audio files no archive holds.

The 2025-12-10 client plays audio/bite.mp3, bloop.mp3, click.mp3, nom.mp3, tap.mp3 and the
music loop audio/music_game.mp3 (client.js), but neither Arquivo.pt nor Common Crawl captured
them. This script synthesizes short, original stand-ins (simple tones and noise bursts, nothing
sampled from the game) with numpy and encodes them to MP3 with ffmpeg, into
custom_assets/generated/audio/. The web gateway serves that folder as its last asset fallback
(config/local_stack.json -> web.asset_fallbacks), so archived files always win.

    python make_sounds.py            # writes the six files (needs numpy and ffmpeg with libmp3lame)
    python make_sounds.py --check    # only list what exists
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

PROJECT = Path(__file__).resolve().parent
OUT = PROJECT / "custom_assets" / "generated" / "audio"
RATE = 44100


def envelope(n, attack=0.005, release=0.08):
    import numpy as np
    t = np.arange(n) / RATE
    a = np.clip(t / attack, 0, 1)
    r = np.clip((t[-1] - t) / release, 0, 1)
    return a * r


def tone(freq_from, freq_to, seconds, kind="sine", noise=0.0, seed=1):
    import numpy as np
    n = int(RATE * seconds)
    freq = np.linspace(freq_from, freq_to, n)
    phase = 2 * np.pi * np.cumsum(freq) / RATE
    wave_ = np.sin(phase) if kind == "sine" else np.sign(np.sin(phase)) * 0.5
    if noise:
        wave_ = wave_ * (1 - noise) + np.random.default_rng(seed).uniform(-1, 1, n) * noise
    return wave_ * envelope(n, release=min(0.08, seconds / 2))


def sounds():
    import numpy as np
    silence = lambda s: np.zeros(int(RATE * s))  # noqa: E731
    bite = np.concatenate([tone(420, 180, 0.07, noise=0.55, seed=2), silence(0.02),
                           tone(360, 150, 0.06, noise=0.55, seed=3)]) * 0.8
    nom = np.concatenate([tone(300, 520, 0.06), silence(0.015), tone(340, 600, 0.07)]) * 0.6
    bloop = tone(260, 900, 0.16) * 0.6
    click = tone(1800, 1200, 0.025, noise=0.2) * 0.5
    tap = tone(900, 700, 0.04) * 0.5
    # music: a calm 16-bar loop of plucked notes in C major pentatonic, 96 bpm
    notes = [60, 64, 67, 69, 72, 69, 67, 64, 62, 64, 67, 72, 69, 67, 64, 62] * 4
    beat = 60 / 96 / 2
    parts = []
    for i, midi in enumerate(notes):
        f = 440 * 2 ** ((midi - 69) / 12)
        pluck = tone(f, f, beat * 0.95) * np.exp(-np.arange(int(RATE * beat * 0.95)) / (RATE * 0.18))
        bass_f = 440 * 2 ** ((notes[i - i % 8] - 12 - 69) / 12)
        bass = tone(bass_f, bass_f, beat * 0.95) * 0.35
        parts.append((pluck * 0.35 + bass * 0.25))
        parts.append(silence(beat * 0.05))
    music = np.concatenate(parts)
    return {"bite": bite, "nom": nom, "bloop": bloop, "click": click, "tap": tap, "music_game": music}


def write_wav(path: Path, samples) -> None:
    import numpy as np
    data = (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(data)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Write original stand-ins for the six missing client sounds.")
    parser.add_argument("--check", action="store_true", help="only report which files exist")
    args = parser.parse_args(argv)
    names = ["bite", "nom", "bloop", "click", "tap", "music_game"]
    if args.check:
        for name in names:
            path = OUT / f"{name}.mp3"
            print(f"{'ok     ' if path.is_file() else 'missing'} {path.relative_to(PROJECT)}")
        return 0
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        print("error: ffmpeg not found (needed to encode MP3)", file=sys.stderr)
        return 2
    try:
        import numpy  # noqa: F401
    except ImportError:
        print("error: pip install numpy", file=sys.stderr)
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        for name, samples in sounds().items():
            wav = Path(tmp) / f"{name}.wav"
            write_wav(wav, samples)
            mp3 = OUT / f"{name}.mp3"
            subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(wav), "-codec:a",
                            "libmp3lame", "-b:a", "96k", str(mp3)], check=True)
            print(f"wrote {mp3.relative_to(PROJECT)} ({mp3.stat().st_size} bytes, {len(samples) / RATE:.2f} s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
