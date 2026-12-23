from astromapper.data import group_audio_splits


def test_audio_split_priority(tmp_path):
    paths = {}
    charts = []
    for sid, (audio, split) in enumerate([(b'a', 'test'), (b'a', 'train'), (b'b', 'test'),
                                           (b'c', 'test'), (b'c', 'val')]):
        paths[sid] = tmp_path / str(sid)
        paths[sid].write_bytes(audio)
        charts.append(dict(sid=sid, split=split))
    charts.append(charts[0].copy())
    group_audio_splits(charts, paths)
    assert [c['split'] for c in charts] == ['train', 'train', 'test', 'val', 'val', 'train']
