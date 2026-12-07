"""Two parts per feeder stroke (0402 paper tape: 2 mm pockets, the lever moves one 4 mm hole) and
the bare-tip check (each tip's empty face reads differently over the up camera; an empty N08 tip,
~0.85 x 0.8 mm, can pass the size check for an 0402)."""
import os
import sys

import numpy as np

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from pnpvision.feeders import Feeder, FeederBank, SimFeederBus
from pnpvision.rotation import Rotator
from pnpvision.runner import looks_empty, run_job
from test_runner import BIN, OFF, POSE, TIPS, TRUE_DIR, UP_XY, World, _job

P1, P2 = [60.0, 20.0], [62.0, 20.0]


def _two_pocket(bus=None):
    return Feeder({"id": "F1", "kind": "servo", "servo": 1, "xy": P1, "pockets": [P1, P2],
                   "part_top_z": 37.6, "teach_tip": "N08", "package": "R_0402_1005Metric"}, bus)


def test_two_pockets_feed_every_other_pick():
    bus = SimFeederBus()
    fd = _two_pocket(bus)
    seen = []
    for _ in range(4):
        fd.ready()
        seen.append(fd.pick_xy().tolist())
        fd.after_pick()
    assert seen == [P1, P2, P1, P2], seen
    assert bus.strokes == [1, 1], bus.strokes           # one stroke per two parts


def test_learning_is_per_pocket():
    fd = _two_pocket(SimFeederBus())
    fd.after_pick()                  # picked pocket 1
    fd.learn([0.2, 0.0])
    fd.after_pick()                  # picked pocket 2
    fd.learn([0.0, -0.2])
    assert np.allclose(fd.pick_xy(), [60.1, 20.0]), fd.pick_xy()
    fd.after_pick()
    assert np.allclose(fd.pick_xy(), [62.0, 19.9]), fd.pick_xy()


def test_single_pocket_unchanged():
    bus = SimFeederBus()
    fd = Feeder({"id": "F2", "kind": "servo", "servo": 2, "xy": P1, "part_top_z": 37.6,
                 "package": "R_0603_1608Metric"}, bus)
    for _ in range(3):
        fd.after_pick()
    fd.learn([0.2, 0.0])
    assert bus.strokes == [2, 2, 2] and fd.d["learned_xy"] == [0.1, 0.0]


def test_bare_tip_match_means_empty():
    body = (1.0, 0.5)
    bare = {"ok": False, "reason": "size", "offset_mm": [0, 0], "size_mm": [0.85, 0.8]}
    # the same bare face again (frame noise): empty, even though 0.85 > 0.75 x 1.0
    assert looks_empty({"ok": False, "offset_mm": [0, 0], "size_mm": [0.9, 0.75]}, body, bare)
    assert not looks_empty({"ok": False, "offset_mm": [0, 0], "size_mm": [0.9, 0.75]}, body)
    # something clearly different (two parts stuck together): not empty -> reject bin
    assert not looks_empty({"ok": False, "offset_mm": [0, 0], "size_mm": [1.9, 0.5]}, body, bare)
    # no rectangle: the bare tip's rings at a similar fill are the bare tip
    ring = {"ok": False, "fill": 0.62}
    assert looks_empty({"ok": False, "fill": 0.66}, body, ring)
    assert not looks_empty({"ok": False, "fill": 0.66}, body)        # old rule: >= 0.55 = something
    assert not looks_empty({"ok": True, "offset_mm": [0, 0], "size_mm": [1.0, 0.5]}, body, bare)


class PocketWorld(World):
    """Every stroke fills all of a feeder's pockets."""

    def __init__(self, feeders):
        self.empty_bare_passes = False
        super().__init__(feeders)
        self.empty_next, self.bad_next = set(), set()

    def refill(self, fid):
        fd = next(f for f in self.feeders if f.id == fid)
        self.counts[fid] = self.counts.get(fid, 0) + 1
        for k, xy in enumerate(fd.d.get("pockets") or [fd.d["xy"]]):
            self.pockets[(fid, k)] = dict(xy=np.asarray(xy, float) + [0.05, -0.03], phi=90.0,
                                          pkg=fd.package, bad=False)

    def up_inspect(self, body, flip_check=False):
        if self.held is None and self.empty_bare_passes:
            self.t += 0.6
            return {"ok": True, "reason": "", "offset_mm": [0.0, 0.0], "angle_deg": 0.0,
                    "size_mm": [0.85, 0.8]}
        return super().up_inspect(body, flip_check)


def _run(bare_passes=False, answer=""):
    holder = {}
    bus = SimFeederBus(on_feed=lambda s: holder["w"].refill("F1"))
    asks = []
    bank = FeederBank([_two_pocket(bus)])
    w = holder["w"] = PocketWorld(bank.feeders)
    w.empty_bare_passes = bare_passes
    ms = {"down_cam_offset_mm": OFF.tolist(), "up_cam_xy_mm": UP_XY.tolist()}
    res = run_job(_job(), POSE, ms, w, w.up_inspect, Rotator(w.gcode, direction=TRUE_DIR), bank, TIPS,
                  only={"R0402_1", "R0402_5"}, current_tip="N08", reject_xy=BIN,
                  ask=lambda p: asks.append(p) or answer, say=lambda *a: None, clock=lambda: w.t)
    return res, w, bus, asks, bank


def test_job_takes_both_pockets_per_stroke():
    res, w, bus, asks, bank = _run()
    assert [r["status"] for r in res] == ["placed", "placed"], res
    assert len(w.landed) == 2 and bus.strokes == [1], bus.strokes
    assert bank.get("F1").pocket == 0                        # next job starts on a fresh stroke


def test_bare_tip_passing_as_part_stops_before_picking():
    res, w, bus, asks, bank = _run(bare_passes=True, answer="q")
    assert any("passes as a R_0402" in a for a in asks), asks
    assert res[0]["status"].startswith("stopped") and not w.landed and bus.strokes == [], res


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f(); print("PASS", n)
