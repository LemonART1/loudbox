import numpy as np
import soundfile as sf

from loudbox.core.service import LoudboxService


def test_previews_of_two_files_do_not_collide(tmp_path):
    service = LoudboxService(tmp_path / "data")
    paths = []
    for name, freq in (("a.wav", 440), ("b.wav", 880)):
        path = tmp_path / name
        sf.write(str(path), 0.3 * np.sin(2 * np.pi * freq * np.arange(48000) / 48000), 48000)
        paths.append(str(path))
    first, second = [row["id"] for row in service.register_paths(paths)]
    one = service.preview(first, {"target_lufs": -20})["media_id"]
    two = service.preview(second, {"target_lufs": -20})["media_id"]
    service.preview(first, {"target_lufs": -18})
    assert one != two
    assert service.resolve_media(two).is_file()
