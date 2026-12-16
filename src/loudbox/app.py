# -*- coding: utf-8 -*-
"""Точка входа Loudbox: handlers поверх shell-каркаса и запуск окна или serve-only."""
from __future__ import annotations

import argparse
import os
import secrets
import shutil
import tempfile
import threading
from pathlib import Path

from . import shell
from .core.service import LoudboxService, create_demo_service, default_data_dir


def pick_files(title: str, filter_label: str) -> list[str]:
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        selected = filedialog.askopenfilenames(
            title=title,
            parent=root,
            filetypes=[
                (filter_label, "*.wav *.ogg *.flac *.mp3"),
                ("Audio", "*.wav *.ogg *.flac *.mp3"),
                ("All files", "*.*"),
            ],
        )
        return list(selected)
    finally:
        root.destroy()


def build_handlers(service: LoudboxService) -> dict:
    def pick_files_handler(body: dict) -> dict:
        paths = pick_files(str(body.get("title") or "Select audio files"), str(body.get("filter_label") or "Audio"))
        if not paths:
            return {"path": "", "job": None, "state": service.state()}
        result = service.add_paths_and_analyze(paths)
        return {"path": paths[0], "job": result["job"], "state": service.state()}

    def pick_folder_handler(body: dict) -> dict:
        path = shell.pick_folder(str(body.get("title") or "Select a folder"))
        if not path:
            return {"path": "", "job": None, "state": service.state()}
        result = service.add_paths_and_analyze([path])
        return {"path": path, "job": result["job"], "state": service.state()}

    def open_folder(body: dict) -> dict:
        path = Path(str(body.get("path") or ""))
        if not path.is_dir():
            raise ValueError("folder_not_found")
        os.startfile(str(path))  # noqa: S606, локальная папка результата
        return {}

    def media(body: dict) -> dict:
        return {"path": str(service.resolve_media(str(body.get("id") or "")))}

    return {
        "state": lambda body: service.state(body.get("file_id")),
        "waveform": lambda body: service.waveform(str(body.get("file_id") or ""), int(body.get("buckets") or 900)),
        "preview": lambda body: service.preview(str(body.get("file_id") or ""), dict(body.get("options") or {})),
        "process_files": lambda body: service.process_files(
            list(body.get("file_ids") or []),
            dict(body.get("options") or {}),
            str(body.get("output_format") or "wav"),
            str(body.get("output_dir") or ""),
        ),
        "job_status": lambda body: service.job_status(str(body.get("job_id") or "")),
        "pick_files": pick_files_handler,
        "pick_folder": pick_folder_handler,
        "pick_output_folder": lambda body: {"path": shell.pick_folder(str(body.get("title") or "Select output folder"))},
        "open_folder": open_folder,
        "media": media,
    }


def run_app(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="loudbox")
    parser.add_argument("--demo", action="store_true", help="Open with invented demo sounds in a temporary folder")
    parser.add_argument("--serve-only", action="store_true", help="Print the local URL and do not open a window")
    args = parser.parse_args(argv)

    web_dir = Path(__file__).resolve().parent / "web"
    temp_root: Path | None = None
    try:
        if args.demo:
            temp_root = Path(tempfile.mkdtemp(prefix="loudbox-demo-"))
            service = create_demo_service(temp_root)
        else:
            service = LoudboxService(default_data_dir())
        handlers = build_handlers(service)

        if args.serve_only:
            title = "Loudbox"
            settings = Path(os.environ.get("LOCALAPPDATA", ".")) / title / "lang.txt"
            all_handlers = {"lang": shell.language_handler(settings), **handlers}
            token = secrets.token_urlsafe(24)
            server = shell.make_server(web_dir, all_handlers, token)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            print(f"http://127.0.0.1:{server.server_port}/?t={token}", flush=True)
            try:
                thread.join()
            except KeyboardInterrupt:
                pass
            finally:
                server.shutdown()
        else:
            shell.run(web_dir, handlers, title="Loudbox")
        return 0
    finally:
        if temp_root is not None:
            shutil.rmtree(temp_root, ignore_errors=True)


def main() -> int:
    return run_app()


if __name__ == "__main__":
    raise SystemExit(main())
