"""Inspect aligned, post-FEC METEOR LRPT CADUs without loading the stream into RAM."""

from pathlib import Path

SYNC = bytes.fromhex("1acffc1d")
CADU_BYTES = 1024
COUNTER_MASK = (1 << 24) - 1


def inspect_cadu(path: Path) -> dict:
    """Count sync markers and counter gaps by spacecraft and virtual channel.

    Counts are observations, not BER estimates. Reordered or reset counters
    cannot tell us the number of missing frames.
    """
    channels = {}
    previous = {}
    bad = aligned = 0
    with path.open("rb") as stream:
        while len(frame := stream.read(CADU_BYTES)) == CADU_BYTES:
            if not frame.startswith(SYNC):
                bad += 1
                continue
            aligned += 1
            scid = ((frame[4] & 63) << 2) | (frame[5] >> 6)
            vcid = frame[5] & 63
            key = (scid, vcid)
            counter = int.from_bytes(frame[6:9], "big")
            stats = channels.setdefault(
                key,
                {
                    "spacecraft": scid,
                    "vcid": vcid,
                    "frames": 0,
                    "duplicates": 0,
                    "discontinuities": 0,
                },
            )
            stats["frames"] += 1
            if key in previous:
                delta = (counter - previous[key]) & COUNTER_MASK
                if delta == 0:
                    stats["duplicates"] += 1
                elif delta != 1:
                    stats["discontinuities"] += 1
            previous[key] = counter
    return {
        "aligned": aligned,
        "bad_sync": bad,
        "trailing_bytes": len(frame),
        "channels": list(channels.values()),
    }
