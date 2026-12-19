"""M3 API door tests: down/up, set, jog, deck, release_all over real HTTP on a FakePort emulator."""
import json
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import emulator  # noqa: E402
from test_emulator import FakePort, http  # noqa: E402


class TestDoor(unittest.TestCase):
    def setUp(self):
        self.port = FakePort()
        self.emu = core.build(self.port)
        self.srv = emulator.make_server(self.emu, 0)
        self.base = "http://127.0.0.1:%d" % self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.emu.close()

    def post(self, path, body):
        c, b = http(self.base, "POST", path, body)
        return c, json.loads(b)

    def test_down_holds_until_up(self):
        c, r = self.post("/down", {"id": "A play"})
        self.assertEqual((c, r["sent"], r["value"]), (200, "note_on", 127))
        self.assertIn("A play", self.emu.state()["lit"])
        self.assertEqual([m.type for m in self.port.sent], ["note_on"])
        c, r = self.post("/up", {"id": "A play"})
        self.assertEqual(c, 200)
        self.assertEqual([m.type for m in self.port.sent], ["note_on", "note_off"])
        self.assertNotIn("A play", self.emu.state()["lit"])

    def test_set_value_and_bounds(self):
        c, r = self.post("/set", {"id": "A volume", "value": 100})
        self.assertEqual((c, r["sent"], r["value"]), (200, "control_change", 100))
        self.assertEqual(self.post("/set", {"id": "A volume", "value": 128})[0], 400)
        self.assertEqual(self.post("/set", {"id": "nope", "value": 1})[0], 404)

    def test_jog_two_complement(self):
        self.assertEqual(self.post("/jog", {"id": "A jog", "delta": 3})[1]["value"], 3)
        self.assertEqual(self.post("/jog", {"id": "A jog", "delta": -1})[1]["value"], 127)
        self.assertEqual(self.post("/jog", {"id": "A jog", "delta": 0})[0], 400)
        self.assertEqual(self.post("/jog", {"id": "A play", "delta": 1})[0], 400)

    def test_deck_actions(self):
        for a in ("play", "cue", "sync", "neuralmix", "pad3", "load"):
            self.assertEqual(self.post("/deck", {"deck": "B", "action": a})[0], 200, a)
        self.assertEqual(self.post("/deck", {"deck": "A", "action": "volume", "value": 64})[1]["value"], 64)
        self.assertEqual(self.post("/deck", {"deck": "A", "action": "jog", "value": -2})[1]["value"], 126)
        self.assertEqual(self.post("/deck", {"deck": "C", "action": "play"})[0], 400)
        self.assertEqual(self.post("/deck", {"deck": "A", "action": "dance"})[0], 400)

    def test_release_all(self):
        self.post("/down", {"id": "A play"})
        self.post("/down", {"id": "B cue"})
        c, r = self.post("/release_all", {})
        self.assertEqual((c, r["released"]), (200, 2))
        self.assertEqual(self.emu.held, {})


if __name__ == "__main__":
    unittest.main()
