"""Tests. MIDI sending is checked two ways:
 - FakePort (records messages): used for timing / light / error tests;
 - the real virtual CoreMIDI port, read back through a mido input in the same test
   (test_virtual_port_roundtrip); it is skipped with a clear reason if the port cannot be read back.
MIDI receiving (handle_in + the input listener) is checked with direct message calls and
fake input objects — no test opens a real input port.
No test opens the real Mix Ultra (the only port opened is "DJControl Mix Ultra (emulator)")."""
import json
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import mido

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import core  # noqa: E402
import emulator  # noqa: E402
import midimap  # noqa: E402


class FakePort:
    def __init__(self):
        self.sent = []
        self.closed = False

    def send(self, msg):
        self.sent.append(msg)

    def close(self):
        self.closed = True


def http(base, method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


class Base(unittest.TestCase):
    def setUp(self):
        self.port = FakePort()
        self.emu = core.build(self.port)

    def tearDown(self):
        self.emu.close()


class TestLayout(Base):
    def test_layout_loads(self):
        self.assertGreater(len(self.emu.controls), 50)
        self.assertIn("button 1", self.emu.by_id)
        self.assertEqual(self.emu.layout["name"], "Hercules DJControl Mix Ultra")

    def test_known_numbers_and_unknowns(self):
        m = self.emu.midi
        self.assertEqual((m["button 1"]["channel"], m["button 1"]["note"]), (1, 13))   # 91 0D
        self.assertEqual((m["A volume"]["cc"], m["A volume"]["lsb"]), (0, 32))
        self.assertEqual(sorted(self.emu.unknown_ids()), ["A deck", "B deck", "battery"])

    def test_unknown_midi_is_not_sent(self):
        with self.assertRaises(core.Unsendable):
            self.emu.press("battery")
        self.assertEqual(self.port.sent, [])

    def test_no_real_port_opened(self):
        with self.assertRaises(ValueError):
            core.open_virtual_port("DJControl Mix Ultra")


class TestPress(Base):
    def test_unknown_id_refused(self):
        with self.assertRaises(core.NotFound):
            self.emu.press("no such button")
        with self.assertRaises(core.NotFound):
            self.emu.light("no such button", True)
        self.assertEqual(self.port.sent, [])

    def test_press_sends_note_on_then_note_off(self):
        self.emu.press("button 1", hold_ms=60)
        self.assertEqual([(m.type, m.channel, m.note, m.velocity) for m in self.port.sent],
                         [("note_on", 1, 13, 127)])
        time.sleep(0.2)
        self.assertEqual([(m.type, m.channel, m.note) for m in self.port.sent],
                         [("note_on", 1, 13), ("note_off", 1, 13)])

    def test_release_note_on0_option(self):
        emu = core.build(self.port, release="note_on0")
        emu.press("A play", hold_ms=20)
        time.sleep(0.15)
        self.assertEqual([(m.type, m.velocity) for m in self.port.sent], [("note_on", 127), ("note_on", 0)])
        emu.close()

    def test_knob_sends_control_change(self):
        self.emu.press("A volume", value=100)
        m = self.port.sent[0]
        self.assertEqual((m.type, m.channel, m.control, m.value), ("control_change", 1, 0, 100))
        with self.assertRaises(core.BadRequest):
            self.emu.press("A volume")            # a fader needs a value
        with self.assertRaises(core.BadRequest):
            self.emu.press("A volume", value=128)

    def test_light_follows_press_and_clears(self):
        self.assertFalse(self.emu.is_lit("A cue"))
        self.emu.press("A cue", hold_ms=150)
        self.assertTrue(self.emu.is_lit("A cue"))
        self.assertIn("A cue", self.emu.state()["lit"])
        time.sleep(0.3)
        self.assertFalse(self.emu.is_lit("A cue"))
        self.assertNotIn("A cue", self.emu.state()["lit"])

    def test_manual_light(self):
        self.emu.light("A sync", True)
        self.assertTrue(self.emu.is_lit("A sync"))
        self.emu.light("A sync", False)
        self.assertFalse(self.emu.is_lit("A sync"))
        self.assertEqual(self.port.sent, [])       # /light sends no MIDI

    def test_close_sends_note_off_for_held_note(self):
        self.emu.press("A play", hold_ms=5000)
        self.emu.close()
        self.assertEqual(self.port.sent[-1].type, "note_off")
        self.assertTrue(self.port.closed)


class TestInput(Base):
    """The other direction: presses arriving from outside light the panel."""

    def test_inbound_note_lights_and_logs_then_clears(self):
        self.emu.handle_in(mido.Message("note_on", channel=1, note=7, velocity=127), "test")
        st = self.emu.state()
        self.assertIn("A play", st["lit"])                 # ch2 note 7 = A play
        self.assertEqual(st["messages"][-1]["id"], "A play")
        self.assertEqual(st["messages"][-1]["port"], "test")
        self.emu.handle_in(mido.Message("note_off", channel=1, note=7, velocity=0), "test")
        self.assertNotIn("A play", self.emu.state()["lit"])

    def test_held_note_stays_lit_until_note_off(self):
        self.emu.handle_in(mido.Message("note_on", channel=1, note=7, velocity=127))
        time.sleep(0.1)
        self.assertIn("A play", self.emu.state()["lit"])   # beyond a short flash, while held
        self.emu.handle_in(mido.Message("note_on", channel=1, note=7, velocity=0))
        self.assertNotIn("A play", self.emu.state()["lit"])

    def test_inbound_cc_flashes_the_knob(self):
        self.emu.handle_in(mido.Message("control_change", channel=1, control=0, value=90), "test")
        st = self.emu.state()
        self.assertIn("A volume", st["lit"])
        self.assertEqual(st["messages"][-1]["id"], "A volume")
        time.sleep(core.IN_LIGHT_S + 0.1)
        self.assertNotIn("A volume", self.emu.state()["lit"])

    def test_echo_of_own_send_is_dropped(self):
        def ons():
            return [m["id"] for m in self.emu.state()["messages"]
                    if m["type"] == "note_on" and m["id"] == "A play"]
        self.emu.press("A play", hold_ms=30)               # note_on recorded in sent_recent
        self.emu.handle_in(mido.Message("note_on", channel=1, note=7, velocity=127), "echo")
        self.assertEqual(len(ons()), 1)                    # the echo added nothing
        time.sleep(core.ECHO_WINDOW + 0.2)
        self.emu.handle_in(mido.Message("note_on", channel=1, note=7, velocity=127), "test")
        self.assertEqual(len(ons()), 2)                    # outside the window it counts again

    def test_unmapped_event_is_logged_but_never_lights(self):
        self.emu.handle_in(mido.Message("note_on", channel=8, note=100, velocity=127), "hw")
        st = self.emu.state()
        self.assertTrue(st["messages"][-1]["id"].startswith("(unmapped"))
        self.assertEqual(st["lit"], [])

    def test_other_message_types_are_ignored(self):
        self.emu.handle_in(mido.Message("pitchwheel", channel=1, pitch=0), "test")
        self.assertEqual(self.emu.state()["messages"], [])


class TestListener(Base):
    def test_fake_input_feeds_the_emulator(self):
        class FakeIn:
            name = "fake"

            def __init__(self):
                self.callback = None
                self.closed = False

            def fire(self, msg):
                self.callback(msg)

            def close(self):
                self.closed = True

        fi = FakeIn()
        listener = core.attach_input(self.emu, inputs=[fi])
        fi.fire(mido.Message("note_on", channel=1, note=7, velocity=127))
        self.assertIn("A play", self.emu.state()["lit"])
        self.assertEqual(listener.names, ["fake"])
        listener.close()
        self.assertTrue(fi.closed)
        self.assertIsNone(fi.callback)

    def test_bad_message_does_not_kill_the_callback(self):
        class BadIn:
            name = "bad"

            def __init__(self):
                self.callback = None

            def close(self):
                pass

        bi = BadIn()
        listener = core.attach_input(self.emu, inputs=[bi])
        bi.callback(object())               # not a MIDI message at all
        self.assertEqual(self.emu.state()["messages"], [])   # swallowed, nothing logged
        listener.close()


class TestHttp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.port = FakePort()
        cls.emu = core.build(cls.port)
        cls.srv = emulator.make_server(cls.emu, 0)
        cls.base = "http://127.0.0.1:%d" % cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.emu.close()

    def test_routes(self):
        s, b = http(self.base, "GET", "/controls")
        self.assertEqual(s, 200)
        self.assertTrue(any(c["id"] == "button 1" and c["note"] == 13 for c in json.loads(b)))
        s, b = http(self.base, "GET", "/")
        self.assertEqual(s, 200)
        self.assertIn(b"DJControl Mix Ultra", b)

    def test_unknown_id_404(self):
        s, b = http(self.base, "POST", "/press", {"id": "nope"})
        self.assertEqual(s, 404)
        self.assertIn("unknown control id", json.loads(b)["error"])
        s, _ = http(self.base, "POST", "/light", {"id": "nope", "on": True})
        self.assertEqual(s, 404)

    def test_press_and_state(self):
        s, _ = http(self.base, "POST", "/press", {"id": "B cue", "hold_ms": 80})
        self.assertEqual(s, 200)
        st = json.loads(http(self.base, "GET", "/state")[1])
        self.assertIn("B cue", st["lit"])
        self.assertEqual(st["messages"][-1]["type"], "note_on")
        time.sleep(0.25)
        st = json.loads(http(self.base, "GET", "/state")[1])
        self.assertNotIn("B cue", st["lit"])
        self.assertEqual([m["type"] for m in st["messages"] if m["id"] == "B cue"], ["note_on", "note_off"])

    def test_faces(self):
        s, b = http(self.base, "GET", "/face/01.jpeg")
        self.assertEqual(s, 200)
        self.assertTrue(b.startswith(b"\xff\xd8"))          # JPEG magic bytes
        self.assertEqual(http(self.base, "GET", "/face/03.jpeg")[0], 200)
        self.assertEqual(http(self.base, "GET", "/face/02.jpeg")[0], 404)
        self.assertEqual(http(self.base, "GET", "/face/emulator.py")[0], 404)

    def test_bad_requests(self):
        self.assertEqual(http(self.base, "POST", "/press", {"id": "battery"})[0], 409)
        self.assertEqual(http(self.base, "POST", "/light", {"id": "A cue"})[0], 400)
        self.assertEqual(http(self.base, "GET", "/nothing")[0], 404)


class TestVirtualPort(unittest.TestCase):
    def test_virtual_port_roundtrip(self):
        import mido
        try:
            out = core.open_virtual_port()
        except Exception as e:
            self.skipTest("cannot create the virtual port: %s" % e)
        emu = core.build(out)
        try:
            names = [n for n in mido.get_input_names() if n == core.PORT_NAME or n.endswith(core.PORT_NAME)]
            if not names:
                self.skipTest("virtual port not visible as an input here; FakePort tests cover sending")
            # a running emulator holds an endpoint with the same name; try every
            # candidate and keep the one that actually receives our own port's output
            got = []
            for nm in names:
                inp = mido.open_input(nm)          # our own port only, never the real unit
                try:
                    emu.press("button 1", hold_ms=50)
                    end = time.time() + 1.5
                    while len(got) < 2 and time.time() < end:
                        m = inp.poll()
                        if m:
                            got.append(m)
                        else:
                            time.sleep(0.01)
                    if got:
                        break
                    got = []
                finally:
                    inp.close()
            if not got:
                self.skipTest("the virtual port name is held by another process (a running "
                              "emulator); its endpoint shadows ours, so our own output cannot be "
                              "read back — sending is covered by the FakePort tests above")
            self.assertEqual([(m.type, m.channel, m.note) for m in got],
                             [("note_on", 1, 13), ("note_off", 1, 13)])
        finally:
            emu.close()


if __name__ == "__main__":
    unittest.main()
