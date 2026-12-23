import json
import zipfile

import pytest

from astromapper import project
from astromapper.generate import parse_blend

MASTER = "(120){4}1/5b,2-6[4:1],3h[4:2],C,\n7,"
EXPERT = "(120){8}1,,\n  2,,E"
MAIDATA = f"&title=曲\n&artist=x\n&first=0.5\n&odd key=kept\n&lv_4=11\n&inote_4={EXPERT}\n&lv_5=13+\n&des_5=me\n&inote_5={MASTER}\n"


@pytest.fixture
def adx(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    p = tmp_path / "Song [C movement].adx"
    with zipfile.ZipFile(p, "w") as z:
        for name, data in {"maidata.txt": MAIDATA.encode(), "track.mp3": b"x", "bg.jpg": b"j", "pv.mp4": b"v"}.items():
            z.writestr(f"Song [C movement]/{name}", data)
    return p


def edited(song, slot):
    """The chart as the editor sends it back: whole groups, one note moved from button 7 to 8."""
    c = json.loads(json.dumps(song["charts"][slot]))
    c["groups"][-1]["notes"][0]["pos"] = "8"
    return {k: c[k] for k in ("bpms", "end", "groups")}


def test_edit_and_export_keeps_everything_else(adx, tmp_path):
    before = adx.read_bytes()
    song = project.open_song(str(adx))
    assert song["takes"][0]["name"] == "Original · C · Movement" and song["takes"][0]["recipe"]["models"][0]["path"] == project.C
    assert project.open_song(str(adx))["folder"] == song["folder"]   # reopening continues the same project
    project.save(song["folder"], "曲 2", "x", 0.5, {"4": {"level": "11", "des": "", "chart": None},
                 "5": {"level": "13", "des": "me", "chart": edited(song, "5")}}, song["takes"], [])
    project.pack(song["folder"], str(tmp_path / "o.adx"))
    again = project.open_song(str(tmp_path / "o.adx"))
    assert again["title"] == "曲 2" and again["charts"]["5"]["level"] == "13"
    assert again["charts"]["4"]["text"] == EXPERT
    assert [n["pos"] for g in again["charts"]["5"]["groups"] for n in g["notes"]] == ["1", "5", "2", "3", "C", "8"]
    names = {n.split("/")[-1] for n in zipfile.ZipFile(tmp_path / "o.adx").namelist()}
    assert names == {"maidata.txt", "track.mp3", "bg.jpg", "pv.mp4"}
    assert "&odd key=kept" in (project.OUT / again["folder"] / "maidata.txt").read_text(encoding="utf-8")
    assert adx.read_bytes() == before


def test_clips_reopen_until_the_chart_changes_elsewhere(adx):
    song = project.open_song(str(adx))
    clips = {"base": [], "clips": [{"range": [0, 4], "name": "Take", "recipe": None, "notes": []}]}
    project.save(song["folder"], "曲", "x", 0.5, {"5": {"level": "13", "des": "me", "chart": edited(song, "5")}}, [], [], {"5": clips})
    again = project.read(song["folder"])
    assert again["layers"]["5"]["clips"] == clips["clips"] and not again["detached"]
    data = project.OUT / song["folder"] / "maidata.txt"
    data.write_text(data.read_text(encoding="utf-8").replace("(120)", "(121)"), encoding="utf-8")
    assert project.read(song["folder"])["layers"] == {} and project.read(song["folder"])["detached"]


def test_note_added_after_the_end_marker_survives(adx):
    song = project.open_song(str(adx))
    c = song["charts"]["4"]
    late = json.loads(json.dumps(c["groups"][0]))
    late.update(time=30.0, beat=60.0)
    text = project.chart_text({"bpms": c["bpms"], "end": c["end"], "groups": c["groups"] + [late]})
    assert len(project.parse_chart(text).groups) == 3


def test_blank_chart_and_shift_jis(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "a.mp3").write_bytes(b"x")
    song = project.blank("a.mp3", "T", "", [[0, 0, 128]], 0.25, 5, "12")
    assert song["project"] and song["charts"]["5"]["groups"] == [] and song["first"] == 0.25
    d = tmp_path / "old"
    d.mkdir()
    (d / "maidata.txt").write_bytes(MAIDATA.encode("cp932"))
    assert project.open_song(str(d))["title"] == "曲"
    assert (d / "maidata.txt").read_bytes() == MAIDATA.encode("cp932")


def test_several_songs_ask_which(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with zipfile.ZipFile("two.adx", "w") as z:
        z.writestr("a/x/maidata.txt", MAIDATA)
        z.writestr("a/y/maidata.txt", MAIDATA)
    assert project.open_song("two.adx") == {"choices": ["x", "y"]}
    assert project.open_song("two.adx", "y")["title"] == "曲"


def test_blend_weights():
    assert parse_blend("a.pt") == [("a.pt", None)]
    assert parse_blend("a.pt@35,b.pt@65") == [("a.pt", 35), ("b.pt", 65)]
    with pytest.raises(ValueError):
        parse_blend("a.pt@35,b.pt")
