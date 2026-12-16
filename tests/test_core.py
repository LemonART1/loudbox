# -*- coding: utf-8 -*-
"""Tests for Loudbox core on synthetic sounds."""
from __future__ import annotations

import hashlib
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from loudbox import shell
from loudbox.core.audio import (
    ProcessOptions,
    analyze_samples,
    apply_operations,
    integrated_loudness,
    process_file,
    read_audio,
    waveform_peaks,
)


def sine(freq: float, seconds: float, sr: int, amp: float = 0.5) -> np.ndarray:
    t = np.arange(int(seconds * sr)) / sr
    return (amp * np.sin(2 * np.pi * freq * t))[:, None]


def write_wav(path: Path, samples: np.ndarray, sr: int = 48000) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), samples, sr, format="WAV", subtype="PCM_16")
    return path


def test_reference_sine_loudness_about_minus_3_lufs():
    sr = 48000
    samples = sine(1000, 1.0, sr, amp=1.0)
    loudness = integrated_loudness(samples, sr)
    assert loudness is not None
    assert loudness == pytest.approx(-3.01, abs=0.1)


def test_normalize_reaches_target_and_respects_ceiling(tmp_path):
    sr = 48000
    source = write_wav(tmp_path / "quiet.wav", sine(1000, 1.0, sr, amp=0.05), sr)
    quiet = integrated_loudness(*read_audio(source))
    options = ProcessOptions(target_lufs=-14.0, ceiling_db=-1.0)
    result = process_file(source, options, output_format="wav", output_dir=tmp_path / "out")
    samples, out_sr = read_audio(result["output_path"])
    after = integrated_loudness(samples, out_sr)
    assert quiet is not None and quiet < -20
    assert after == pytest.approx(-14.0, abs=0.5)
    assert float(np.max(np.abs(samples))) <= 10 ** (-1.0 / 20.0) + 1e-9

    loud = write_wav(tmp_path / "loud.wav", sine(1000, 1.0, sr, amp=0.9), sr)
    limited = process_file(loud, ProcessOptions(target_lufs=0.0, ceiling_db=-6.0), output_format="wav", output_dir=tmp_path / "out2")
    limited_samples, _ = read_audio(limited["output_path"])
    assert float(np.max(np.abs(limited_samples))) <= 10 ** (-6.0 / 20.0) + 1 / 32768


def test_trim_silence_duration():
    sr = 48000
    silence = np.zeros((int(0.5 * sr), 1))
    tone = sine(440, 1.0, sr, amp=0.4)
    samples = np.vstack([silence, tone, silence])
    result = apply_operations(samples, sr, ProcessOptions(trim=True, trim_threshold_db=-50, trim_keep_ms=100))
    assert len(result) == pytest.approx(1.2 * sr, rel=0.02)


def test_fades_and_mono():
    sr = 48000
    stereo = np.column_stack([np.full(sr, 0.4), np.full(sr, -0.2)])
    faded = apply_operations(stereo, sr, ProcessOptions(fade_in_ms=100, fade_out_ms=100, mono=True))
    assert faded.shape == (sr, 1)
    assert faded[0, 0] == pytest.approx(0.0, abs=1e-12)
    assert faded[-1, 0] == pytest.approx(0.0, abs=1e-12)
    middle = faded[int(0.05 * sr), 0]
    assert middle == pytest.approx(0.05, rel=0.05)


def test_loop_seam_has_no_jump():
    sr = 48000
    rng = np.random.default_rng(3)
    smooth = np.cumsum(rng.standard_normal(sr * 2)) * 0.002
    smooth = np.clip(smooth - np.mean(smooth), -0.8, 0.8)[:, None]
    result = apply_operations(smooth, sr, ProcessOptions(loop=True, loop_crossfade_ms=500))
    internal_jumps = np.abs(np.diff(result[:, 0]))
    seam_jump = abs(float(result[0, 0] - result[-1, 0]))
    assert seam_jump <= float(np.max(internal_jumps)) * 1.5 + 1e-9
    assert len(result) == len(smooth) - int(0.5 * sr)


def test_original_unchanged_and_suffix(tmp_path):
    sr = 48000
    source = write_wav(tmp_path / "clip.wav", sine(660, 0.5, sr, amp=0.2), sr)
    before_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    options = ProcessOptions(target_lufs=-20.0)
    first = process_file(source, options, output_format="ogg", output_dir=tmp_path / "out")
    second = process_file(source, options, output_format="ogg", output_dir=tmp_path / "out")
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before_hash
    assert Path(first["output_path"]).name == "clip.ogg"
    assert Path(second["output_path"]).name == "clip_2.ogg"


def test_mp3_is_input_only(tmp_path):
    sr = 48000
    source = tmp_path / "song.mp3"
    try:
        sf.write(str(source), sine(440, 0.5, sr, amp=0.3), sr, format="MP3")
    except Exception:
        pytest.skip("MP3 writing is not available in this libsndfile build")
    analysis = analyze_samples(*read_audio(source))
    assert analysis["duration"] == pytest.approx(0.5, abs=0.05)
    with pytest.raises(ValueError, match="unsupported_output_format"):
        process_file(source, ProcessOptions(), output_format="mp3", output_dir=tmp_path / "out")


def test_broken_file_error_row_and_cyrillic_path(tmp_path):
    bad = tmp_path / "битый файл.wav"
    bad.parent.mkdir(parents=True, exist_ok=True)
    bad.write_bytes(b"not audio at all" * 20)
    good = write_wav(tmp_path / "папка" / "хороший файл.wav", sine(440, 0.5, 48000, amp=0.3), 48000)
    with pytest.raises(ValueError):
        analyze_samples(*read_audio(bad))
    result = process_file(good, ProcessOptions(target_lufs=-20.0), output_format="wav", output_dir=tmp_path / "результат")
    assert result["status"] == "ok"
    assert Path(result["output_path"]).exists()


def test_waveform_peaks_and_silence_warnings():
    sr = 48000
    samples = np.vstack([np.zeros((sr // 2, 1)), sine(440, 0.5, sr, amp=0.008), np.zeros((sr // 2, 1))])
    peaks = waveform_peaks(samples, buckets=100)
    assert len(peaks["min"]) == 100
    analysis = analyze_samples(samples, sr)
    assert analysis["silence_start"] == pytest.approx(0.5, abs=0.01)
    assert analysis["silence_end"] == pytest.approx(0.5, abs=0.01)
    assert "too_quiet" in analysis["warnings"]


def test_server_without_token_answers_403(tmp_path):
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<html></html>", encoding="utf-8")
    server = shell.make_server(web, {"ping2": lambda body: {"ok": True}}, "secret-token")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_port
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/ping2",
            data=b"{}",
            headers={"Content-Type": "application/json", "Host": f"127.0.0.1:{port}"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(request, timeout=5)
        assert raised.value.code == 403
        media_request = urllib.request.Request(f"http://127.0.0.1:{port}/media/f1", headers={"Host": f"127.0.0.1:{port}"})
        with pytest.raises(urllib.error.HTTPError) as raised_media:
            urllib.request.urlopen(media_request, timeout=5)
        assert raised_media.value.code == 403
    finally:
        server.shutdown()
        server.server_close()


def test_strings_have_same_keys_in_both_languages():
    import re

    text = (Path(__file__).resolve().parents[1] / "src" / "loudbox" / "web" / "strings.js").read_text(encoding="utf-8")
    en_block = text.split("en: {", 1)[1].split("\n  },", 1)[0]
    ru_block = text.split("ru: {", 1)[1].rsplit("\n  },", 1)[0]
    en_keys = re.findall(r"^\s{4}(\w+):", en_block, flags=re.M)
    ru_keys = re.findall(r"^\s{4}(\w+):", ru_block, flags=re.M)
    assert en_keys == ru_keys
    assert len(en_keys) > 40
