import unittest

from ios_slim import core


class Scheduling(unittest.TestCase):
    def setUp(self):
        self.s = core.new_state()

    def schedule(self, now, room=True, cap=4):
        return core.schedule(self.s, now, room, ["1", "2", "3", "4"], cap)

    def test_shorter_device_list(self):
        old = core.join(self.s, 0, "old")
        core.schedule(self.s, 0, True, ["2"])
        core.opened(self.s, "2")
        core.leave(self.s, 1, old)
        new = core.join(self.s, 2, "new")
        self.assertEqual(core.schedule(self.s, 2, False, ["1"]), [])
        self.assertNotIn("2", self.s["lanes"])   # it is no lane of ours any more
        self.assertEqual(core.schedule(self.s, 3, True, ["1"]), [(new, "1")])

    def test_open_as_many_as_fit_and_reuse_without_room(self):
        job = core.join(self.s, 0, "busy", 4)
        self.assertEqual(self.schedule(0, room=0), [])
        self.assertEqual(self.schedule(1, room=1), [(job, "1")])
        self.assertEqual(self.schedule(2, room=5), [(job, "2")])   # two at a time
        core.opened(self.s, "1")
        self.assertEqual(self.schedule(3, room=5, cap=3), [(job, "3")])
        for n in "123":
            core.opened(self.s, n)
        core.leave(self.s, 4, job)
        other = core.join(self.s, 5, "other", 4)
        self.assertEqual(self.schedule(5, room=0), [(other, "1"), (other, "2"), (other, "3")])
        core.give_back(self.s, 6, "1", broken=True)
        self.assertEqual(self.schedule(6, room=0), [])

    def test_first_lane_before_second_even_for_heavy_user(self):
        core.join(self.s, 0, "new", 2)
        self.schedule(0)
        core.opened(self.s, "1")
        core.charge(self.s, "heavy", 900, 1)
        other = core.join(self.s, 1, "heavy")
        self.assertEqual(self.schedule(1), [(other, "2")])

    def test_current_and_past_usage_count_for_the_whole_session(self):
        first = core.join(self.s, 0, "busy")
        self.schedule(0)
        core.opened(self.s, "1")
        core.join(self.s, 1, "busy")
        quiet = core.join(self.s, 2, "quiet")
        self.assertEqual(self.schedule(10), [(quiet, "2")])
        core.leave(self.s, 20, first)
        self.assertAlmostEqual(core.used(self.s, "busy", 3620), 10)

    def test_simultaneous_arrivals_use_numeric_fifo(self):
        self.s["next"] = 9
        first = core.join(self.s, 0, "a")
        core.join(self.s, 0, "b")
        self.assertEqual(self.schedule(1, cap=1), [(first, "1")])

    def test_prefer_last_projects_lane(self):
        for n, tag in enumerate(["other", "same"], 1):
            core.join(self.s, n, tag, tag=tag)
            self.schedule(n)
            core.opened(self.s, str(n))
        for job in list(self.s["jobs"]):
            core.leave(self.s, 3, job)
        new = core.join(self.s, 4, "new", tag="same")
        self.assertEqual(self.schedule(4), [(new, "2")])

    def fill(self):
        job = core.join(self.s, 0, "suite", 4)
        for n in "1234":
            self.schedule(0)
            core.opened(self.s, n)
        return job

    def yielding(self):
        return [n for n, lane in self.s["lanes"].items() if lane["yielding"]]

    def test_a_request_can_be_cancelled_or_met_by_another_lane(self):
        self.fill()
        waiting = core.join(self.s, 1, "other")
        self.schedule(1)
        self.assertEqual(len(self.yielding()), 1)
        core.leave(self.s, 2, waiting)
        self.schedule(2)
        self.assertFalse(self.yielding())
        next_job = core.join(self.s, 3, "other")
        self.schedule(3)
        free = next(n for n in "1234" if n not in self.yielding())
        core.give_back(self.s, 4, free)
        self.assertEqual(self.schedule(4), [(next_job, free)])
        self.assertFalse(self.yielding())

    def test_as_many_are_asked_for_as_still_wait(self):
        self.fill()
        first, second = core.join(self.s, 1, "other"), core.join(self.s, 1, "third")
        self.schedule(1)
        self.assertEqual(len(self.yielding()), 2)
        core.leave(self.s, 2, first)
        self.schedule(2)
        self.assertEqual(len(self.yielding()), 1)
        core.leave(self.s, 3, second)
        self.schedule(3)
        self.assertFalse(self.yielding())

    def test_cap_drops_one_at_a_time_never_the_last_lane(self):
        job = self.fill()
        for now in (1, 2, 3):
            self.assertEqual(self.schedule(now, cap=1), [])
            lane, = self.yielding()
            core.give_back(self.s, now, lane)
        other = core.join(self.s, 4, "other")
        self.assertEqual(self.schedule(4, cap=1), [])
        self.assertFalse(self.yielding())
        core.leave(self.s, 5, job)
        self.assertEqual(self.schedule(5, cap=1)[0][0], other)

    def test_split_session_still_gives_way_first(self):
        lanes = list("1234567")
        for session, count in [("split", 2), ("split", 1), ("split", 1), ("other", 3)]:
            core.join(self.s, 0, session, count)
            for _ in range(count):
                (_, n), = core.schedule(self.s, 0, True, lanes)
                core.opened(self.s, n)
        core.join(self.s, 1, "waiting")
        core.schedule(self.s, 1, True, lanes)
        lane, = self.yielding()
        self.assertIn(lane, ["1", "2"])
