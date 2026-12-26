"""Ride detection through Sauce, counting riders reached, and when the app presses Ride On."""
import http.server
import json
import socket
import socketserver
import threading
import time
import types
import unittest
from unittest import mock

from support import AppTestCase, AsyncAppTestCase, ar

START = 1000.0        # when the press began, in the measure() tests


class MeasureTest(AppTestCase):
    def measure(self, events, rate=0.0):
        """events: (seconds after the press, rider, gap)."""
        watcher = ar.RideOnWatcher(None)
        watcher.rate = rate
        watcher.events = [(START + t, rider, gap) for t, rider, gap in events]
        return watcher.measure(START)[0]

    def test_nothing_happened(self):
        self.assertEqual(self.measure([]), [])

    def test_burst_is_counted_closest_first(self):
        self.assertEqual(self.measure([(4.0, 1, 30), (4.5, 2, 10), (5.0, 3, 20)]), [2, 3, 1])

    def test_only_the_largest_burst_counts(self):
        self.assertEqual(self.measure([(2.6, 1, 1), (5.5, 2, 10), (6.0, 3, 20)]), [2, 3])

    def test_increases_outside_the_window_are_ignored(self):
        self.assertEqual(self.measure([(1.0, 1, 1), (4.0, 2, 1), (7.5, 3, 1)]), [2])

    def test_a_rider_counts_once(self):
        self.assertEqual(self.measure([(4.0, 1, 5), (4.5, 1, 5)]), [1])

    def test_expected_noise_is_subtracted(self):
        events = [(4.0, 1, 30), (4.2, 2, 10), (4.4, 3, 20)]
        self.assertEqual(self.measure(events, rate=0.4), [2, 3])     # 0.4/s x 2.5 s = 1 rider
        self.assertEqual(self.measure(events, rate=4.0), [])         # never below zero

    def test_capped_at_five(self):
        self.assertEqual(self.measure([(4.0, rider, rider) for rider in range(8, 0, -1)]), [1, 2, 3, 4, 5])

    def test_riders_already_counted_are_skipped(self):
        self.status.given.update({1, 3})
        self.assertEqual(self.measure([(4.0, 1, 1), (4.0, 2, 2), (4.0, 3, 3)]), [2])


class NoteRideStateTest(AppTestCase):
    def setUp(self):
        super().setUp()
        self.status.given.update({1, 2})

    def note(self, at, in_ride):
        with mock.patch.object(ar.time, "time", return_value=at):
            ar.note_ride_state(in_ride)
        self.assertIs(self.status.in_ride, in_ride)

    def test_new_ride_clears_the_list(self):
        self.note(1000, True)
        self.note(1010, False)
        self.note(1100, False)        # the clock runs from the first time out of a ride
        self.assertEqual(self.status.given, {1, 2})
        self.note(1130, True)
        self.assertEqual(self.status.given, set())

    def test_short_break_keeps_the_list(self):
        self.note(1000, False)
        self.note(1119, True)
        self.assertEqual(self.status.given, {1, 2})
        self.note(1200, False)        # a second short break doesn't add to the first
        self.note(1210, True)
        self.assertEqual(self.status.given, {1, 2})

    def test_sauce_unreachable_is_not_the_end_of_a_ride(self):
        self.note(1000, True)
        self.note(1010, None)
        self.note(2000, True)
        self.assertEqual(self.status.given, {1, 2})


class FakeSauceHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.paths.append(self.path)
        self.send_response(self.server.code)
        self.send_header("Content-Length", str(len(self.server.body)))
        self.end_headers()
        self.wfile.write(self.server.body)

    def log_message(self, *args):
        pass


class SauceTest(AppTestCase):
    def in_ride(self, reply, code=200):
        """Sauce.in_ride() against a local web server giving this reply."""
        with socketserver.TCPServer(("127.0.0.1", 0), FakeSauceHandler) as server:
            server.paths, server.code = [], code
            server.body = reply if isinstance(reply, bytes) else json.dumps(reply).encode()
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
            thread.start()
            try:
                result = ar.Sauce(f"http://127.0.0.1:{server.server_address[1]}").in_ride()
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(set(server.paths), {"/api/athlete/v1/self"})
        return result

    def test_live(self):
        self.assertIs(self.in_ride({"state": {"speed": 30}, "age": 800}), True)
        self.assertIs(self.in_ride({"state": {"speed": 0}, "age": 800}), True)      # stopped
        self.assertIs(self.in_ride({"state": {"speed": 30}, "updated": time.time() * 1000}), True)

    def test_stale(self):
        self.assertIs(self.in_ride({"state": {"speed": 30}, "age": 60000}), False)
        self.assertIs(self.in_ride({"state": {"speed": 30}, "updated": (time.time() - 60) * 1000}), False)

    def test_no_ride_data(self):
        self.assertIs(self.in_ride({"age": 800}), False)
        self.assertIs(self.in_ride({"state": {"speed": 30}}), False)

    def test_unusable_reply(self):
        self.assertIsNone(self.in_ride({"error": "x"}, code=500))
        self.assertIsNone(self.in_ride(b"not json"))

    def test_unreachable(self):
        with socket.socket() as s:        # bound but not listening, so connections are refused
            s.bind(("127.0.0.1", 0))
            self.assertIsNone(ar.Sauce(f"http://127.0.0.1:{s.getsockname()[1]}").in_ride())


class StopLoop(Exception):
    pass


class RideOnLoopTest(AsyncAppTestCase):
    async def presses(self, *, connected=True, in_ride=True, sauce=True, press=None):
        """Run ride_on_loop for three turns; returns how often it pressed."""
        ctl = types.SimpleNamespace(connected=connected, hold_seconds=3,
                                    press_ride_on=mock.AsyncMock(side_effect=press))
        self.sauce = mock.Mock()
        self.sauce.in_ride.side_effect = in_ride if callable(in_ride) else lambda: in_ride
        args = types.SimpleNamespace(min=8, max=10)
        with mock.patch.object(ar.random, "uniform", side_effect=[0, 0, 0, StopLoop]) as uniform:
            with self.assertRaises(StopLoop):
                await ar.ride_on_loop(ctl, args, self.sauce if sauce else None, None)
        uniform.assert_called_with(8, 10)
        self.assertFalse(self.status.pressing)
        return ctl.press_ride_on.await_count

    async def test_presses_in_a_ride(self):
        self.assertEqual(await self.presses(), 3)
        self.assertEqual(self.status.sent, 3)

    async def test_no_press_when_disabled(self):
        self.status.enabled = False
        self.assertEqual(await self.presses(), 0)
        self.assertEqual(await self.presses(sauce=False), 0)
        self.assertEqual(self.status.sent, 0)

    async def test_no_press_when_disabled_while_asking_sauce(self):
        def switched_off():
            self.status.enabled = False
            return True
        self.assertEqual(await self.presses(in_ride=switched_off), 0)

    async def test_no_press_out_of_a_ride(self):
        self.assertEqual(await self.presses(in_ride=False), 0)
        self.assertEqual(self.sauce.in_ride.call_count, 3)

    async def test_no_press_when_zwift_is_not_connected(self):
        self.assertEqual(await self.presses(connected=False), 0)

    async def test_presses_without_sauce(self):
        self.assertEqual(await self.presses(in_ride=None), 3)       # Sauce isn't running
        self.assertEqual(await self.presses(sauce=False), 3)        # --no-sauce

    async def test_failed_press_is_not_counted_and_the_loop_goes_on(self):
        self.assertEqual(await self.presses(press=ConnectionError("gone")), 3)
        self.assertEqual(self.status.sent, 0)


if __name__ == "__main__":
    unittest.main()
