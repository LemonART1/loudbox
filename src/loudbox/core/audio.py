# -*- coding: utf-8 -*-
"""Чтение, анализ BS.1770, операции и запись звука. Только numpy и soundfile."""
from __future__ import annotations

import math
import hashlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf

SUPPORTED_EXTENSIONS = {".wav", ".ogg", ".flac", ".mp3"}
OUTPUT_FORMATS = {"wav": ".wav", "ogg": ".ogg"}


@dataclass(frozen=True)
class ProcessOptions:
    target_lufs: float | None = None
    ceiling_db: float = -1.0
    trim: bool = False
    trim_threshold_db: float = -50.0
    trim_keep_ms: float = 50.0
    fade_in_ms: float = 0.0
    fade_out_ms: float = 0.0
    mono: bool = False
    loop: bool = False
    loop_crossfade_ms: float = 1000.0

    @classmethod
    def from_dict(cls, data: dict | None) -> "ProcessOptions":
        data = data or {}
        options = cls(
            target_lufs=data.get("target_lufs"),
            ceiling_db=float(data.get("ceiling_db", -1.0)),
            trim=bool(data.get("trim", False)),
            trim_threshold_db=float(data.get("trim_threshold_db", -50.0)),
            trim_keep_ms=float(data.get("trim_keep_ms", 50.0)),
            fade_in_ms=float(data.get("fade_in_ms", 0.0)),
            fade_out_ms=float(data.get("fade_out_ms", 0.0)),
            mono=bool(data.get("mono", False)),
            loop=bool(data.get("loop", False)),
            loop_crossfade_ms=float(data.get("loop_crossfade_ms", 1000.0)),
        )
        if options.target_lufs is not None:
            options = ProcessOptions(**{**options.__dict__, "target_lufs": float(options.target_lufs)})
        options.validate()
        return options

    def validate(self) -> None:
        if not (-30.0 <= self.ceiling_db <= 0.0):
            raise ValueError("invalid_option")
        if self.target_lufs is not None and not (-60.0 <= float(self.target_lufs) <= 0.0):
            raise ValueError("invalid_option")
        if not (-80.0 <= self.trim_threshold_db <= 0.0):
            raise ValueError("invalid_option")
        for value in (self.trim_keep_ms, self.fade_in_ms, self.fade_out_ms, self.loop_crossfade_ms):
            if value < 0 or value > 60000:
                raise ValueError("invalid_option")


def read_audio(path: str | Path) -> tuple[np.ndarray, int]:
    source = Path(path)
    if source.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise ValueError("unsupported_format")
    if not source.is_file():
        raise ValueError("file_not_found")
    try:
        samples, samplerate = sf.read(str(source), dtype="float64", always_2d=True)
    except Exception as error:
        raise ValueError("unreadable_audio") from error
    if samples.size == 0 or len(samples) == 0:
        raise ValueError("empty_audio")
    return np.asarray(samples, dtype=np.float64), int(samplerate)


def _biquad_coefficients(samplerate: int) -> list[tuple[list[float], list[float]]]:
    fs = float(samplerate)
    # Stage 1: pre-filter shelf. The middle term uses the BS.1770 shelf
    # coefficient form that reproduces the standard 48 kHz table.
    f0 = 1681.974450955533
    gain_db = 3.999843853973347
    q = 0.7071752369554193
    k = math.tan(math.pi * f0 / fs)
    vh = 10 ** (gain_db / 20.0)
    vb = (vh ** 0.4996667741545416) * q
    a0 = 1.0 + k / q + k * k
    shelf_b = [
        (vh + vb * 2.0 * k + k * k) / a0,
        2.0 * (k * k - vh) / a0,
        (vh - vb * 2.0 * k + k * k) / a0,
    ]
    shelf_a = [1.0, 2.0 * (k * k - 1.0) / a0, (1.0 - k / q + k * k) / a0]

    # Stage 2: RLB high-pass.
    f0 = 38.135275713084294
    q = 0.4996667741545416
    k = math.tan(math.pi * f0 / fs)
    a0 = 1.0 + k / q + k * k
    hp_b = [1.0, -2.0, 1.0]
    hp_a = [1.0, 2.0 * (k * k - 1.0) / a0, (1.0 - k / q + k * k) / a0]
    return [(shelf_b, shelf_a), (hp_b, hp_a)]


def _impulse_response(b: list[float], a: list[float], taps: int) -> np.ndarray:
    y = np.zeros(taps, dtype=np.float64)
    for n in range(taps):
        value = 0.0
        if n < len(b):
            value += b[n]
        if n >= 1:
            value -= a[1] * y[n - 1]
        if n >= 2:
            value -= a[2] * y[n - 2]
        y[n] = value
    return y


def _filter_channel(samples: np.ndarray, coefficients: list[tuple[list[float], list[float]]]) -> np.ndarray:
    result = np.asarray(samples, dtype=np.float64)
    if len(result) == 0:
        return result
    for b, a in coefficients:
        taps = min(len(result), 8192)
        impulse = _impulse_response(b, a, taps)
        size = 1 << int(math.ceil(math.log2(len(result) + taps)))
        spectrum = np.fft.rfft(result, size) * np.fft.rfft(impulse, size)
        result = np.fft.irfft(spectrum, size)[: len(result)]
    return result


def integrated_loudness(samples: np.ndarray, samplerate: int) -> float | None:
    data = np.asarray(samples, dtype=np.float64)
    if data.ndim == 1:
        data = data[:, None]
    if data.size == 0 or not np.any(data):
        return None
    coefficients = _biquad_coefficients(int(samplerate))
    weights = [1.0, 1.0, 1.0, 1.41, 1.41]
    weighted_square = np.zeros(len(data), dtype=np.float64)
    for channel in range(data.shape[1]):
        filtered = _filter_channel(data[:, channel], coefficients)
        weight = weights[channel] if channel < len(weights) else 1.0
        weighted_square += weight * filtered * filtered
    block = max(1, int(round(0.4 * samplerate)))
    if len(data) <= block:
        block_means = np.array([float(np.mean(weighted_square))])
    else:
        hop = max(1, int(round(0.1 * samplerate)))
        cumulative = np.concatenate(([0.0], np.cumsum(weighted_square)))
        starts = np.arange(0, len(data) - block + 1, hop)
        block_means = (cumulative[starts + block] - cumulative[starts]) / block
    positive = block_means[block_means > 0]
    if positive.size == 0:
        return None
    block_loudness = -0.691 + 10.0 * np.log10(positive)
    absolute_gated = positive[block_loudness > -70.0]
    if absolute_gated.size == 0:
        return None
    integrated_absolute = -0.691 + 10.0 * np.log10(float(np.mean(absolute_gated)))
    relative_threshold = max(-70.0, integrated_absolute - 10.0)
    final_mask = block_loudness > relative_threshold
    final_means = positive[final_mask]
    if final_means.size == 0:
        return None
    return float(-0.691 + 10.0 * np.log10(float(np.mean(final_means))))


def _dbfs(linear: float) -> float | None:
    if linear <= 0:
        return None
    return float(20.0 * math.log10(linear))


def find_above_threshold(samples: np.ndarray, threshold_db: float) -> tuple[int, int] | None:
    data = np.asarray(samples)
    if data.size == 0:
        return None
    threshold = 10 ** (float(threshold_db) / 20.0)
    mono_peak = np.max(np.abs(data), axis=1) if data.ndim == 2 else np.abs(data)
    indexes = np.flatnonzero(mono_peak >= threshold)
    if indexes.size == 0:
        return None
    return int(indexes[0]), int(indexes[-1])


def analyze_samples(samples: np.ndarray, samplerate: int, trim_threshold_db: float = -50.0) -> dict:
    data = np.asarray(samples, dtype=np.float64)
    if data.ndim == 1:
        data = data[:, None]
    frames = int(len(data))
    duration = frames / float(samplerate) if samplerate else 0.0
    peak = float(np.max(np.abs(data))) if data.size else 0.0
    peak_db = _dbfs(peak)
    loudness = integrated_loudness(data, int(samplerate))
    found = find_above_threshold(data, trim_threshold_db)
    if found is None:
        silence_start = duration
        silence_end = duration
    else:
        first, last = found
        silence_start = first / float(samplerate)
        silence_end = max(0.0, (frames - 1 - last) / float(samplerate))
    warnings: list[str] = []
    if peak >= 0.9995:
        warnings.append("clipping")
    if (loudness is not None and loudness < -50.0) or (peak_db is not None and peak_db < -40.0) or peak == 0.0:
        warnings.append("too_quiet")
    return {
        "duration": float(duration),
        "frames": frames,
        "sample_rate": int(samplerate),
        "channels": int(data.shape[1]) if data.ndim == 2 else 1,
        "loudness_lufs": loudness,
        "peak_dbfs": peak_db,
        "peak_linear": peak,
        "silence_start": float(silence_start),
        "silence_end": float(silence_end),
        "warnings": warnings,
    }


def analyze_file(path: str | Path) -> dict:
    samples, samplerate = read_audio(path)
    result = analyze_samples(samples, samplerate)
    result["path"] = str(Path(path))
    result["name"] = Path(path).name
    return result


def waveform_peaks(samples: np.ndarray, buckets: int = 900) -> dict:
    data = np.asarray(samples, dtype=np.float64)
    if data.ndim == 1:
        mono = data
    else:
        mono = np.mean(data, axis=1) if data.shape[1] else np.zeros(len(data))
    frames = len(mono)
    count = max(1, min(int(buckets), frames)) if frames else 1
    if frames == 0:
        return {"min": [0.0], "max": [0.0], "buckets": 1}
    edges = np.linspace(0, frames, count + 1).astype(int)
    mins: list[float] = []
    maxs: list[float] = []
    for index in range(count):
        start, end = int(edges[index]), int(edges[index + 1])
        if end <= start:
            value = float(mono[min(start, frames - 1)])
            mins.append(value)
            maxs.append(value)
        else:
            chunk = mono[start:end]
            mins.append(float(np.min(chunk)))
            maxs.append(float(np.max(chunk)))
    return {"min": mins, "max": maxs, "buckets": count}


def waveform_peaks_file(path: str | Path, buckets: int = 900) -> dict:
    source = Path(path)
    info = sf.info(str(source))
    frames = int(info.frames)
    count = max(1, min(int(buckets), frames)) if frames else 1
    if frames == 0:
        return {"min": [0.0], "max": [0.0], "buckets": 1, "duration": 0.0, "frames": 0, "sample_rate": info.samplerate}
    mins: list[float] = []
    maxs: list[float] = []
    bucket_size = math.ceil(frames / count)
    current_min = math.inf
    current_max = -math.inf
    current_count = 0
    with sf.SoundFile(str(source)) as handle:
        for block in handle.blocks(blocksize=65536, dtype="float64", always_2d=True):
            mono = np.mean(block, axis=1) if block.shape[1] else np.zeros(len(block))
            offset = 0
            while offset < len(mono):
                take = min(bucket_size - current_count, len(mono) - offset)
                chunk = mono[offset : offset + take]
                if len(chunk):
                    current_min = min(current_min, float(np.min(chunk)))
                    current_max = max(current_max, float(np.max(chunk)))
                    current_count += len(chunk)
                offset += take
                if current_count >= bucket_size and len(maxs) < count:
                    mins.append(current_min)
                    maxs.append(current_max)
                    current_min = math.inf
                    current_max = -math.inf
                    current_count = 0
    if current_count and len(maxs) < count:
        mins.append(current_min)
        maxs.append(current_max)
    while len(mins) < count:
        value = mins[-1] if mins else 0.0
        mins.append(value)
        maxs.append(maxs[-1] if maxs else value)
    return {"min": mins, "max": maxs, "buckets": count, "duration": frames / float(info.samplerate), "frames": frames, "sample_rate": int(info.samplerate)}


def _apply_trim(samples: np.ndarray, sr: int, options: ProcessOptions) -> np.ndarray:
    found = find_above_threshold(samples, options.trim_threshold_db)
    if found is None:
        return np.zeros((0, samples.shape[1]), dtype=np.float64)
    first, last = found
    margin = int(round(options.trim_keep_ms * sr / 1000.0))
    start = max(0, first - margin)
    end = min(len(samples), last + 1 + margin)
    return samples[start:end]


def _apply_fades(samples: np.ndarray, sr: int, options: ProcessOptions) -> np.ndarray:
    result = np.array(samples, dtype=np.float64, copy=True)
    frames = len(result)
    for ms, is_start in ((options.fade_in_ms, True), (options.fade_out_ms, False)):
        count = int(round(ms * sr / 1000.0))
        count = min(max(count, 0), frames)
        if count <= 1:
            continue
        ramp = 0.5 - 0.5 * np.cos(np.pi * np.arange(count) / (count - 1))
        if is_start:
            result[:count] *= ramp[:, None]
        else:
            result[frames - count :] *= ramp[::-1][:, None]
    return result


def _apply_loop(samples: np.ndarray, sr: int, crossfade_ms: float) -> np.ndarray:
    frames = len(samples)
    fade = int(round(crossfade_ms * sr / 1000.0))
    if fade < 2 or frames < fade * 2 + 1:
        return samples
    fade = min(fade, frames // 2)
    head = samples[:fade]
    tail = samples[-fade:]
    weights = np.linspace(0.0, 1.0, fade)[:, None]
    blend = tail * (1.0 - weights) + head * weights
    middle = samples[fade : frames - fade]
    return np.vstack([middle, blend])


def apply_operations(samples: np.ndarray, samplerate: int, options: ProcessOptions) -> np.ndarray:
    options.validate()
    data = np.asarray(samples, dtype=np.float64)
    if data.ndim == 1:
        data = data[:, None]
    result = np.array(data, dtype=np.float64, copy=True)
    if options.trim:
        result = _apply_trim(result, samplerate, options)
        if len(result) == 0:
            raise ValueError("empty_result")
    if options.mono and result.shape[1] > 1:
        result = np.mean(result, axis=1, keepdims=True)
    result = _apply_fades(result, samplerate, options)
    if options.loop:
        result = _apply_loop(result, samplerate, options.loop_crossfade_ms)
    if options.target_lufs is not None and len(result):
        current = integrated_loudness(result, samplerate)
        if current is not None:
            gain_db = float(options.target_lufs) - current
            ceiling = 10 ** (options.ceiling_db / 20.0)
            peak = float(np.max(np.abs(result))) if result.size else 0.0
            if peak > 0:
                predicted_peak = peak * (10 ** (gain_db / 20.0))
                if predicted_peak > ceiling:
                    gain_db = 20.0 * math.log10(ceiling / peak)
            result = result * (10 ** (gain_db / 20.0))
            result = np.clip(result, -ceiling, ceiling)
    return result


def unique_output_path(dest: Path, reserved: set[Path] | None = None) -> Path:
    reserved = reserved if reserved is not None else set()
    candidate = dest
    counter = 2
    while candidate.exists() or candidate in reserved:
        candidate = dest.with_name(f"{dest.stem}_{counter}{dest.suffix}")
        counter += 1
    reserved.add(candidate)
    return candidate


def write_audio(path: str | Path, samples: np.ndarray, samplerate: int, output_format: str) -> Path:
    if output_format not in OUTPUT_FORMATS:
        raise ValueError("unsupported_output_format")
    dest = Path(path)
    if len(samples) == 0:
        raise ValueError("empty_result")
    dest.parent.mkdir(parents=True, exist_ok=True)
    clipped = np.clip(np.asarray(samples, dtype=np.float64), -1.0, 1.0)
    if output_format == "wav":
        sf.write(str(dest), clipped, int(samplerate), format="WAV", subtype="PCM_16")
    else:
        sf.write(str(dest), clipped, int(samplerate), format="OGG", subtype="VORBIS")
    return dest


def process_file(
    source: str | Path,
    options: ProcessOptions,
    output_format: str = "wav",
    output_dir: str | Path | None = None,
    reserved: set[Path] | None = None,
) -> dict:
    if output_format not in OUTPUT_FORMATS:
        raise ValueError("unsupported_output_format")
    options.validate()
    source_path = Path(source)
    before = analyze_file(source_path)
    samples, samplerate = read_audio(source_path)
    transformed = apply_operations(samples, samplerate, options)
    after = analyze_samples(transformed, samplerate)
    out_base = Path(output_dir) if output_dir else source_path.parent / "loudbox-output"
    out_base.mkdir(parents=True, exist_ok=True)
    dest = unique_output_path(out_base / f"{source_path.stem}{OUTPUT_FORMATS[output_format]}", reserved)
    if dest.resolve() == source_path.resolve():
        dest = unique_output_path(out_base / f"{source_path.stem}_2{OUTPUT_FORMATS[output_format]}", reserved)
    write_audio(dest, transformed, samplerate, output_format)
    return {
        "path": str(source_path),
        "name": source_path.name,
        "status": "ok",
        "output_path": str(dest),
        "output_format": output_format,
        "before": before,
        "after": after,
        "error": "",
    }
