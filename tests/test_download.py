import hashlib

import pytest

from astromapper.download import CATALOG, fetch


def model(data=b"weights"):
    return {"name": "M", "asset": "m.pt", "path": "runs/m/best.pt", "sha256": hashlib.sha256(data).hexdigest()}


def test_only_a_verified_file_is_installed(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "m.pt").write_bytes(b"weights")
    dest = tmp_path / "runs/m/best.pt"
    with pytest.raises(ValueError, match="damaged"):
        fetch(model(b"other"), base=tmp_path.as_uri())
    assert list(dest.parent.iterdir()) == []
    fetch(model(), base=tmp_path.as_uri())
    assert dest.read_bytes() == b"weights"
    dest.write_bytes(b"my own checkpoint")
    fetch(model(), base=tmp_path.as_uri())
    assert dest.read_bytes() == b"my own checkpoint"


def test_catalogue_paths_stay_inside_the_project():
    for m in CATALOG["models"]:
        assert m["path"].startswith(("checkpoints/", "runs/")) and ".." not in m["path"] and len(m["sha256"]) == 64
