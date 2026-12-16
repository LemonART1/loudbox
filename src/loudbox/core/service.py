# -*- coding: utf-8 -*-
"""Сервис файлов, фоновой обработки, превью и демо звуков."""
from __future__ import annotations

import hashlib
import json
import os
import threading
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import soundfile as sf

from .audio import (
    SUPPORTED_EXTENSIONS,
    ProcessOptions,
    analyze_file,
    analyze_samples,
    apply_operations,
    process_file,
    read_audio,
    waveform_peaks,
    waveform_peaks_file,
    write_audio,
)


def default_data_dir() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    return base / "loudbox"


@dataclass
class Job:
    id: str
    kind: str
    phase: str = "running"
    current: int = 0
    total: int = 0
    path: str = ""
    error: str = ""
    result: dict = field(default_factory=dict)
    thread: threading.Thread | None = None


class LoudboxService:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.files: dict[str, dict] = {}
        self.media: dict[str, Path] = {}
        self.jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._counter = 0
        self._sample_cache: dict[str, tuple] = {}
        self._preview_by_file: dict[str, str] = {}
        self.last_report: list[dict] = []

    def _next_id(self, prefix: str) -> str:
        self._counter += 1
        return f"{prefix}{self._counter}"

    def collect_paths(self, paths: list[str]) -> list[Path]:
        result: list[Path] = []
        seen: set[str] = set()
        for raw in paths or []:
            path = Path(str(raw))
            candidates: list[Path] = []
            if path.is_dir():
                candidates = [
                    item for item in sorted(path.rglob("*"))
                    if item.is_file() and item.suffix.lower() in SUPPORTED_EXTENSIONS and not item.is_symlink()
                ]
            elif path.is_file():
                candidates = [path]
            else:
                candidates = [path]
            for candidate in candidates:
                key = str(candidate).lower()
                if key not in seen:
                    seen.add(key)
                    result.append(candidate)
        return result

    def register_paths(self, paths: list[str]) -> list[dict]:
        rows = []
        existing_by_path = {str(row["path"]).lower(): row for row in self.files.values()}
        for path in self.collect_paths(paths):
            key = str(path).lower()
            if key in existing_by_path:
                rows.append(existing_by_path[key])
                continue
            file_id = self._next_id("f")
            row = {
                "id": file_id,
                "path": str(path),
                "name": path.name,
                "extension": path.suffix.lower().lstrip("."),
                "status": "pending",
                "analysis": None,
                "error": "",
            }
            self.files[file_id] = row
            self.media[file_id] = path
            rows.append(row)
        return [deepcopy(row) for row in rows]

    def _new_job(self, kind: str) -> Job:
        job = Job(id=hashlib.sha256(f"{kind}-{threading.get_ident()}-{len(self.jobs)}".encode()).hexdigest()[:16], kind=kind)
        with self._lock:
            self.jobs[job.id] = job
        return job

    def job_status(self, job_id: str) -> dict:
        with self._lock:
            job = self.jobs.get(str(job_id))
        if job is None:
            raise ValueError("job_not_found")
        return {
            "id": job.id,
            "kind": job.kind,
            "phase": job.phase,
            "current": job.current,
            "total": job.total,
            "path": job.path,
            "error": job.error,
            "result": job.result,
        }

    def analyze_files(self, file_ids: list[str]) -> dict:
        job = self._new_job("analyze")
        ids = [str(item) for item in file_ids]
        job.total = len(ids)

        def work() -> None:
            for index, file_id in enumerate(ids, start=1):
                row = self.files.get(file_id)
                if row is None:
                    continue
                job.current = index
                job.path = row["name"]
                try:
                    row["analysis"] = analyze_file(row["path"])
                    row["status"] = "ok"
                    row["error"] = ""
                except ValueError as error:
                    row["status"] = "error"
                    row["error"] = str(error) or "unreadable_audio"
                    row["analysis"] = None
                except Exception:
                    row["status"] = "error"
                    row["error"] = "unreadable_audio"
                    row["analysis"] = None
            job.phase = "done"
            job.result = {"files": self.list_files()}

        job.thread = threading.Thread(target=work, daemon=True)
        job.thread.start()
        return self.job_status(job.id)

    def add_paths_and_analyze(self, paths: list[str]) -> dict:
        rows = self.register_paths(paths)
        job = self.analyze_files([str(row["id"]) for row in rows])
        return {"job": job, "files": self.list_files()}

    def list_files(self) -> list[dict]:
        return [deepcopy(row) for row in self.files.values()]

    def get_file(self, file_id: str) -> dict:
        row = self.files.get(str(file_id))
        if row is None:
            raise ValueError("unknown_file")
        return row

    def state(self, file_id: str | None = None) -> dict:
        files = self.list_files()
        selected = None
        for row in files:
            if str(row["id"]) == str(file_id):
                selected = row
                break
        if selected is None and files:
            selected = files[0]
        return {"files": files, "selected": selected, "report": deepcopy(self.last_report)}

    def waveform(self, file_id: str, buckets: int = 900) -> dict:
        row = self.get_file(file_id)
        try:
            result = waveform_peaks_file(row["path"], buckets=int(buckets))
        except Exception as error:
            raise ValueError("unreadable_audio") from error
        return {"file_id": str(file_id), **result}

    def _samples_for(self, file_id: str):
        row = self.get_file(file_id)
        path = Path(row["path"])
        stat = path.stat()
        key = (str(path), stat.st_mtime_ns, stat.st_size)
        cached = self._sample_cache.get(str(file_id))
        if cached is not None and cached[0] == key:
            return cached[1], cached[2]
        samples, samplerate = read_audio(path)
        self._sample_cache[str(file_id)] = (key, samples, samplerate)
        return samples, samplerate

    def preview(self, file_id: str, options_data: dict) -> dict:
        row = self.get_file(file_id)
        options = ProcessOptions.from_dict(options_data or {})
        samples, samplerate = self._samples_for(str(file_id))
        transformed = apply_operations(samples, samplerate, options)
        before = row.get("analysis") or analyze_samples(samples, samplerate)
        after = analyze_samples(transformed, samplerate)
        previews_dir = self.data_dir / "previews"
        previews_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(json.dumps(options_data or {}, sort_keys=True).encode()).hexdigest()[:12]
        preview_path = previews_dir / f"{file_id}-{digest}.wav"
        write_audio(preview_path, transformed, samplerate, "wav")
        old_token = self._preview_by_file.get(str(file_id))
        if old_token:
            old_path = self.media.pop(old_token, None)
            if old_path is not None and old_path != preview_path:
                try:
                    old_path.unlink(missing_ok=True)
                except OSError:
                    pass
        token = f"p-{file_id}-{digest}"
        self._preview_by_file[str(file_id)] = token
        self.media[token] = preview_path
        return {
            "file_id": str(file_id),
            "before": before,
            "after": after,
            "before_wave": waveform_peaks(samples, 900),
            "after_wave": waveform_peaks(transformed, 900),
            "media_id": token,
            "preview_path": str(preview_path),
        }

    def resolve_media(self, media_id: str) -> Path:
        path = self.media.get(str(media_id))
        if path is None or not Path(path).is_file():
            raise ValueError("media_not_found")
        return Path(path)

    def process_files(self, file_ids: list[str], options_data: dict, output_format: str, output_dir: str = "") -> dict:
        options = ProcessOptions.from_dict(options_data or {})
        if output_format not in ("wav", "ogg"):
            raise ValueError("unsupported_output_format")
        ids = [str(item) for item in file_ids]
        job = self._new_job("process")
        job.total = len(ids)

        def work() -> None:
            rows: list[dict] = []
            reserved: set[Path] = set()
            for index, file_id in enumerate(ids, start=1):
                row = self.files.get(file_id)
                if row is None:
                    rows.append({"name": file_id, "status": "error", "error": "unknown_file"})
                    job.current = index
                    continue
                job.current = index
                job.path = row["name"]
                try:
                    result = process_file(
                        row["path"],
                        options,
                        output_format=output_format,
                        output_dir=output_dir or None,
                        reserved=reserved,
                    )
                    result["file_id"] = file_id
                    rows.append(result)
                except ValueError as error:
                    rows.append({"file_id": file_id, "name": row["name"], "path": row["path"], "status": "error", "error": str(error) or "process_failed"})
                except Exception:
                    rows.append({"file_id": file_id, "name": row["name"], "path": row["path"], "status": "error", "error": "process_failed"})
            self.last_report = rows
            job.phase = "done"
            job.result = {"rows": rows}

        job.thread = threading.Thread(target=work, daemon=True)
        job.thread.start()
        return self.job_status(job.id)


def _tone(freq: float, seconds: float, sr: int, amp: float = 0.5, phase: float = 0.0) -> np.ndarray:
    t = np.arange(int(seconds * sr)) / sr
    return amp * np.sin(2 * np.pi * freq * t + phase)


def create_demo_service(data_dir: Path) -> LoudboxService:
    data_dir = Path(data_dir)
    service = LoudboxService(data_dir)
    demo_dir = data_dir / "demo-sounds"
    demo_dir.mkdir(parents=True, exist_ok=True)

    tone = _tone(1000, 2.0, 48000, 0.5)
    sf.write(str(demo_dir / "tone_loud.wav"), tone[:, None], 48000, format="WAV", subtype="PCM_16")

    sr = 44100
    melody = np.zeros((int(3.0 * sr), 2))
    notes = [523.25, 659.25, 783.99, 659.25]
    cursor = int(0.4 * sr)
    for freq in notes:
        segment = _tone(freq, 0.45, sr, 0.07)
        melody[cursor : cursor + len(segment), 0] = segment
        melody[cursor : cursor + len(segment), 1] = segment * 0.8
        cursor += int(0.55 * sr)
    sf.write(str(demo_dir / "quiet_melody.wav"), melody, sr, format="WAV", subtype="PCM_16")

    clipping = np.concatenate([np.zeros(sr // 4), _tone(220, 0.5, sr, 1.0), np.zeros(sr // 4)])
    sf.write(str(demo_dir / "clipping_hit.wav"), clipping[:, None], sr, format="WAV", subtype="PCM_16")

    sweep_t = np.arange(int(4.0 * sr)) / sr
    sweep = 0.35 * np.sin(2 * np.pi * (440 + 110 * sweep_t) * sweep_t)
    stereo = np.column_stack([sweep, 0.8 * np.sin(2 * np.pi * (330 + 80 * sweep_t) * sweep_t)])
    sf.write(str(demo_dir / "loop_music.wav"), stereo, sr, format="WAV", subtype="PCM_16")

    voice = np.zeros(int(2.8 * 48000))
    for start, freq in [(0.3, 180), (1.1, 150), (1.9, 210)]:
        segment = _tone(freq, 0.35, 48000, 0.1)
        offset = int(start * 48000)
        voice[offset : offset + len(segment)] = segment
    sf.write(str(demo_dir / "voice_soft.wav"), voice[:, None], 48000, format="WAV", subtype="PCM_16")

    rng = np.random.default_rng(7)
    street = 0.18 * np.sin(2 * np.pi * 330 * np.arange(int(1.5 * 48000)) / 48000) + 0.05 * rng.standard_normal(int(1.5 * 48000))
    sf.write(str(demo_dir / "street.ogg"), np.clip(street, -1, 1)[:, None], 48000, format="OGG", subtype="VORBIS")

    ordered = ["tone_loud.wav", "quiet_melody.wav", "loop_music.wav", "voice_soft.wav", "clipping_hit.wav", "street.ogg"]
    paths = [str(demo_dir / name) for name in ordered if (demo_dir / name).is_file()]
    paths += [str(path) for path in sorted(demo_dir.iterdir()) if path.is_file() and path.name not in ordered]
    service.register_paths(paths)
    for stored in service.files.values():
        try:
            stored["analysis"] = analyze_file(stored["path"])
            stored["status"] = "ok"
        except Exception:
            stored["status"] = "error"
            stored["error"] = "unreadable_audio"
    return service
