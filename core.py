"""Emulator core: control table, panel lights, MIDI out (our own virtual port) and
MIDI in (the virtual port + every connected port, inputs only)."""
import threading
import time
from collections import deque

import midimap

PORT_NAME = "DJControl Mix Ultra (emulator)"
ECHO_WINDOW = 0.25          # s: an inbound identical to our own send inside this window is our echo
IN_LIGHT_S = 0.4            # s a knob/fader CC flashes on the panel
IN_HOLD_S = 5.0             # s cap for a held inbound note (cleared by its note_off)


class NotFound(Exception):
    pass


class BadRequest(Exception):
    pass


class Unsendable(Exception):
    pass


def open_virtual_port(name=PORT_NAME):
    """Create our own virtual output. Never opens a real device: only virtual=True, fixed name."""
    import mido
    mido.set_backend("mido.backends.rtmidi")
    if name != PORT_NAME:
        raise ValueError("refusing to open any port but " + PORT_NAME)
    return mido.open_output(name, virtual=True)


class Emulator:
    def __init__(self, port, layout, midi, release="note_off", clock=time.monotonic):
        self.port, self.layout, self.midi = port, layout, midi
        self.release = release          # "note_off" (default) or "note_on0" (what the real unit sends)
        self.clock = clock
        self.lock = threading.RLock()
        self.controls = [c for c in layout["controls"] if c["shape"] != "body"]
        self.by_id = {c["id"]: c for c in self.controls}
        self.manual = {}                # id -> bool (set by /light)
        self.until = {}                 # id -> monotonic time the press light ends
        self.log = deque(maxlen=60)
        self.timers = set()
        self.held = {}                  # (channel, note) -> count, for a clean close
        self.closed = False
        self.sent_recent = {}           # (type, ch, number, value) -> clock of our own send (echo dedup)
        self.in_map = {}                # (0-based channel, number) -> control id, for inbound events
        self.listen = []                # input port names we listen on (shown by /state)
        self._build_in_map()

    def _build_in_map(self):
        """(channel, note|cc) -> control id from the known MIDI table; first id wins a clash."""
        m = {}
        for c in self.controls:
            mm = self.midi.get(c["id"], {})
            if not mm.get("known"):
                continue
            ch = mm.get("note_channel", mm.get("channel"))
            if mm.get("note") is not None and ch is not None:
                m.setdefault((ch, mm["note"]), c["id"])
            if mm.get("channel") is not None:
                for k in ("cc", "lsb"):
                    if mm.get(k) is not None:
                        m.setdefault((mm["channel"], mm[k]), c["id"])
        self.in_map = m

    # ---- descriptions
    def describe(self, c):
        m = self.midi.get(c["id"], {})
        d = {"id": c["id"], "label": c["label"], "shape": c["shape"],
             "x": c["x"], "y": c["y"], "w": c["w"], "h": c["h"],
             "known": bool(m.get("known")), "lit": self.is_lit(c["id"])}
        if m.get("known"):
            d["channel"] = m["channel"] + 1          # 1-16
            for k in ("note", "cc", "lsb", "cc_ring"):
                if m.get(k) is not None:
                    d[k] = m[k]
            d["source"] = m["source"]
        return d

    def controls_list(self):
        with self.lock:
            return [self.describe(c) for c in self.controls]

    def unknown_ids(self):
        return [c["id"] for c in self.controls if not self.midi.get(c["id"], {}).get("known")]

    def is_lit(self, cid):
        return bool(self.manual.get(cid)) or self.clock() < self.until.get(cid, 0)

    def state(self):
        with self.lock:
            return {"lit": [c["id"] for c in self.controls if self.is_lit(c["id"])],
                    "messages": list(self.log)[-30:], "port": PORT_NAME,
                    "listen": list(self.listen)}

    # ---- sending
    def _send(self, cid, typ, ch, num, val):
        import mido
        msg = mido.Message(typ, channel=ch, **({"control": num, "value": val} if typ == "control_change"
                                               else {"note": num, "velocity": val}))
        if typ == "note_off" or (typ == "note_on" and val == 0):
            self.held.pop((ch, num), None)
        elif typ == "note_on":
            self.held[(ch, num)] = 1
        self.sent_recent[(typ, ch, num, val)] = self.clock()
        self.port.send(msg)
        self.log.append({"time": time.strftime("%H:%M:%S") + ("%.3f" % (time.time() % 1))[1:],
                         "id": cid, "type": typ, "channel": ch + 1, "number": num, "value": val})

    def _get(self, cid):
        c = self.by_id.get(cid) if isinstance(cid, str) else None
        if c is None:
            raise NotFound("unknown control id %r; GET /controls lists the valid ids" % (cid,))
        return c

    def light(self, cid, on):
        with self.lock:
            self._get(cid)
            if not isinstance(on, bool):
                raise BadRequest('"on" must be true or false')
            self.manual[cid] = on
            if not on:
                self.until[cid] = 0

    def press(self, cid, hold_ms=120, value=None, ring=False):
        with self.lock:
            self._get(cid)
            if self.closed:
                raise Unsendable("emulator is closed")
            if isinstance(hold_ms, bool) or not isinstance(hold_ms, (int, float)) or not 0 <= hold_ms <= 10000:
                raise BadRequest('"hold_ms" must be a number from 0 to 10000')
            m = self.midi.get(cid, {})
            if not m.get("known"):
                raise Unsendable("control %r has no known MIDI number in the layout/capture; nothing sent" % cid)
            if value is not None:
                if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 127:
                    raise BadRequest('"value" must be an integer 0-127')
                num = m.get("cc_ring") if ring else m.get("cc")
                if num is None:
                    raise Unsendable("control %r has no CC number; press it without \"value\"" % cid)
                self._send(cid, "control_change", m["channel"], num, value)
                self._lit_for(cid, hold_ms)
                return {"sent": "control_change", "channel": m["channel"] + 1, "number": num, "value": value}
            if m.get("note") is None:
                raise BadRequest('control %r is a knob/fader/wheel: send "value" 0-127 (CC %s)' % (cid, m.get("cc")))
            ch = m.get("note_channel", m["channel"])
            self._send(cid, "note_on", ch, m["note"], 127)
            self._lit_for(cid, hold_ms)
            t = threading.Timer(hold_ms / 1000.0, self._release, (cid, ch, m["note"]))
            t.daemon = True
            self.timers.add(t)
            t.start()
            return {"sent": "note_on", "channel": ch + 1, "number": m["note"], "value": 127}

    def _lit_for(self, cid, hold_ms):
        self.until[cid] = max(self.until.get(cid, 0), self.clock() + hold_ms / 1000.0)

    def _release(self, cid, ch, note):
        with self.lock:
            self.timers.discard(threading.current_thread())
            if self.closed:
                return
            if self.release == "note_on0":
                self._send(cid, "note_on", ch, note, 0)
            else:
                self._send(cid, "note_off", ch, note, 0)

    # ---- receiving (the other direction: presses that arrive from outside)
    def handle_in(self, msg, port="?"):
        """One inbound MIDI message: drop echoes of our own sends, then log and light
        the matching control. Called from the input reader threads."""
        if msg.type not in ("note_on", "note_off", "control_change"):
            return
        is_cc = msg.type == "control_change"
        num = msg.control if is_cc else msg.note
        val = msg.value if is_cc else msg.velocity     # mido: notes carry velocity, CCs carry value
        key = (msg.type, msg.channel, num, val)
        now = self.clock()
        sent_at = self.sent_recent.get(key)
        if sent_at is not None and now - sent_at < ECHO_WINDOW:
            return                      # a virtual port echoes its own sender: not a new press
        cid = self.in_map.get((msg.channel, num))
        with self.lock:
            self.log.append({"time": time.strftime("%H:%M:%S") + ("%.3f" % (time.time() % 1))[1:],
                             "id": cid if cid is not None else "(unmapped ch%d #%s)" % (msg.channel + 1, num),
                             "type": msg.type, "channel": msg.channel + 1,
                             "number": num, "value": val, "port": port})
            if cid is None:
                return
            if msg.type == "control_change":
                self._lit_for(cid, IN_LIGHT_S * 1000)
            elif msg.type == "note_on" and val > 0:
                self.until[cid] = max(self.until.get(cid, 0), self.clock() + IN_HOLD_S)
            else:                       # note_off (or note_on velocity 0): the auto light ends now
                self.until[cid] = 0

    def close(self):
        with self.lock:
            for t in list(self.timers):
                t.cancel()
            for (ch, note) in list(self.held):       # never leave a note hanging
                try:
                    self._send("(close)", "note_off", ch, note, 0)
                except Exception:
                    pass
            self.closed = True
            try:
                self.port.close()
            except Exception:
                pass


def build(port, layout_path=midimap.LAYOUT_PATH, capture_path=midimap.CAPTURE_PATH, release="note_off"):
    layout, midi = midimap.load(layout_path, capture_path)
    return Emulator(port, layout, midi, release=release)


class MidiInListener:
    """Watches inbound MIDI: the virtual port plus every connected port (the real unit
    when attached). Inputs only — it never opens an output on anyone's port."""

    def __init__(self, emu, inputs):
        self.emu, self.inputs = emu, list(inputs)

    @property
    def names(self):
        return [i.name for i in self.inputs]

    def close(self):
        for i in self.inputs:
            try:
                i.callback = None
                i.close()
            except Exception:
                pass


def _in_callback(emu, port_name):
    def cb(msg, *a):
        try:
            emu.handle_in(msg, port_name)
        except Exception as e:          # never let one bad message kill the reader thread
            print("input error on %r: %s" % (port_name, e))
    return cb


def attach_input(emu, names=None, inputs=None):
    """Open the inputs: `names` when given, else the virtual port + every visible input
    port. `inputs` lets tests inject fake input objects. Returns a MidiInListener."""
    if inputs is not None:
        for inp in inputs:
            inp.callback = _in_callback(emu, inp.name)
        return MidiInListener(emu, inputs)
    import mido
    mido.set_backend("mido.backends.rtmidi")
    if names is None:
        names = [PORT_NAME] + list(mido.get_input_names())
    opened, seen = [], set()
    for nm in names:
        if nm in seen:
            continue
        seen.add(nm)
        try:
            inp = mido.open_input(nm)
        except Exception as e:
            print("cannot listen on %r: %s" % (nm, e))
            continue
        inp.callback = _in_callback(emu, nm)
        opened.append(inp)
    listener = MidiInListener(emu, opened)
    emu.listen = listener.names
    return listener
