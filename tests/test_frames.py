from meteor_auto.frames import SYNC, inspect_cadu


def test_interleaved_counter_rollover_duplicate_gap_and_partial(tmp_path):
    def frame(vc, counter):
        return (SYNC + bytes([0x41, vc]) + counter.to_bytes(3, "big")).ljust(1024, b"\x00")

    path = tmp_path / "sample.cadu"
    path.write_bytes(
        frame(5, 0xFFFFFF)
        + frame(2, 231)
        + frame(5, 0)
        + frame(5, 0)
        + frame(5, 2)
        + bytes(1024)
        + b"xyz"
    )
    stats = inspect_cadu(path)
    assert (stats["aligned"], stats["bad_sync"], stats["trailing_bytes"]) == (5, 1, 3)
    assert stats["channels"][0] == dict(
        spacecraft=4, vcid=5, frames=4, duplicates=1, discontinuities=1
    )
    assert stats["channels"][1]["discontinuities"] == 0
