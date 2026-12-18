"""Emulator core: control table, panel lights, MIDI sending (to a port object only)."""
import threading
import time
from collections import deque

import midimap

PORT_NAME = "DJControl Mix Ultra (emulator)"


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
                    "messages": list(self.log)[-30:], "port": PORT_NAME}

    # ---- sending
    def _send(self, cid, typ, ch, num, val):
        import mido
        msg = mido.Message(typ, channel=ch, **({"control": num, "value": val} if typ == "control_change"
                                               else {"note": num, "velocity": val}))
        if typ == "note_off" or (typ == "note_on" and val == 0):
            self.held.pop((ch, num), None)
        elif typ == "note_on":
            self.held[(ch, num)] = 1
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
