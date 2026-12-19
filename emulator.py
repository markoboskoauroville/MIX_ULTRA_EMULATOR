#!/usr/bin/env python3
"""Hercules DJControl Mix Ultra emulator: virtual MIDI port + HTTP API + browser panel.

python3 emulator.py [--port 8851] [--release note_off|note_on0] [--no-in]
Sends only to its own virtual port "DJControl Mix Ultra (emulator)" (--name web: "DJControl Mix Ultra (web)"); listens (inputs only)
on that port plus every connected MIDI port, so external presses light the panel.
"""
import argparse
import json
import signal
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import core
import midimap

HERE = Path(__file__).resolve().parent
HOST = "127.0.0.1"


def make_handler(emu, port_ref):
    layout = emu.layout

    class H(BaseHTTPRequestHandler):
        server_version = "MixUltraEmu/1"

        def log_message(self, *a):
            pass

        def _reply(self, code, obj, ctype="application/json; charset=utf-8"):
            body = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _host_ok(self):
            # localhost only: also blocks DNS-rebinding names
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
            if host not in ("127.0.0.1", "localhost"):
                self._reply(403, {"error": "forbidden: use 127.0.0.1 or localhost"})
                return False
            return True

        def do_GET(self):
            if not self._host_ok():
                return
            p = self.path.split("?")[0]
            if p == "/":
                self._reply(200, (HERE / "panel.html").read_bytes(), "text/html; charset=utf-8")
            elif p in ("/favicon.png", "/favicon.ico"):
                self._reply(200, (HERE / "favicon.png").read_bytes(), "image/png")
            elif p.startswith("/face/"):
                name = p[len("/face/"):]
                kinds = {"01.jpeg": "image/jpeg", "03.jpeg": "image/jpeg", "face.svg": "image/svg+xml"}
                if name in kinds:                        # whitelist: the two photographs and the vector face
                    self._reply(200, (HERE / "face" / name).read_bytes(), kinds[name])
                else:
                    self._reply(404, {"error": "no such face %r" % name})
            elif p == "/controls":
                self._reply(200, emu.controls_list())
            elif p == "/state":
                self._reply(200, emu.state())
            elif p == "/layout":
                body = next(c for c in layout["controls"] if c["shape"] == "body")
                self._reply(200, {"name": layout["name"], "w": layout["w"], "h": layout["h"], "body": body,
                                  "unknown": emu.unknown_ids(), "port": core.PORT_NAME})
            else:
                self._reply(404, {"error": "no such route %s" % p})

        def do_POST(self):
            if not self._host_ok():
                return
            p = self.path.split("?")[0]
            if p not in ("/press", "/light", "/down", "/up", "/set", "/jog", "/deck", "/release_all"):
                return self._reply(404, {"error": "no such route %s" % p})
            if "application/json" not in (self.headers.get("Content-Type") or ""):
                return self._reply(415, {"error": "send Content-Type: application/json"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if not 0 < n <= 4096:
                    raise ValueError
                data = json.loads(self.rfile.read(n))
                if not isinstance(data, dict):
                    raise ValueError
            except ValueError:
                return self._reply(400, {"error": "body must be a JSON object (max 4 KB)"})
            try:
                cid = data.get("id")
                if p == "/down":
                    self._reply(200, {"ok": True, "id": cid, **emu.down(cid)})
                elif p == "/up":
                    self._reply(200, {"ok": True, "id": cid, **emu.up(cid)})
                elif p == "/set":
                    self._reply(200, {"ok": True, "id": cid, **emu.set_value(cid, data.get("value"), bool(data.get("ring")))})
                elif p == "/jog":
                    self._reply(200, {"ok": True, "id": cid, **emu.jog(cid, data.get("delta"), bool(data.get("ring")))})
                elif p == "/deck":
                    self._reply(200, {"ok": True, **emu.deck(data.get("deck"), data.get("action"), data.get("value"), data.get("hold_ms", 120))})
                elif p == "/release_all":
                    self._reply(200, {"ok": True, **emu.release_all()})
                elif p == "/press":
                    r = emu.press(cid, data.get("hold_ms", 120), data.get("value"), bool(data.get("ring")))
                    self._reply(200, {"ok": True, "id": cid, **r})
                else:
                    if "on" not in data:
                        raise core.BadRequest('"on" is required (true or false)')
                    emu.light(cid, data["on"])
                    self._reply(200, {"ok": True, "id": cid, "on": data["on"]})
            except core.NotFound as e:
                self._reply(404, {"error": str(e)})
            except core.BadRequest as e:
                self._reply(400, {"error": str(e)})
            except core.Unsendable as e:
                self._reply(409, {"error": str(e)})

    return H


def make_server(emu, port=8851):
    return ThreadingHTTPServer((HOST, port), make_handler(emu, None))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8851)
    ap.add_argument("--release", choices=("note_off", "note_on0"), default="note_off",
                    help="note_on0 = release as note_on velocity 0, like the real unit")
    ap.add_argument("--no-in", action="store_true",
                    help="do not listen on MIDI inputs (send only)")
    ap.add_argument("--name", choices=sorted(core.PORT_NAMES), default="emulator",
                    help="MIDI device name: emulator = 'DJControl Mix Ultra (emulator)' (default), web = 'DJControl Mix Ultra (web)'")
    a = ap.parse_args()
    core.use_name(a.name)
    sys.stdout.reconfigure(line_buffering=True)
    signal.signal(signal.SIGTERM, signal.default_int_handler)   # kill/launchd stop = same clean exit as Ctrl-C
    try:
        midi_port = core.open_virtual_port()
    except Exception as e:
        sys.exit("cannot open the virtual MIDI port (is mido + python-rtmidi installed? see README): %s" % e)
    emu = core.build(midi_port, release=a.release)
    try:
        srv = make_server(emu, a.port)
    except OSError as e:
        emu.close()
        sys.exit("cannot listen on %s:%d: %s" % (HOST, a.port, e))
    listener = None
    if not a.no_in:
        try:
            listener = core.attach_input(emu)
        except Exception as e:
            print("MIDI input listener not attached: %s" % e)
    unknown = emu.unknown_ids()
    print("Virtual MIDI port : %s" % core.PORT_NAME)
    print("MIDI in           : %s" % (", ".join(listener.names) if listener else "off (--no-in)"))
    print("Panel             : http://%s:%d/" % (HOST, a.port))
    print("API               : http://%s:%d/controls  /state  (POST /press /down /up /set /jog /deck /light /release_all)" % (HOST, a.port))
    print("Controls          : %d, no known MIDI number (never sent): %s" % (len(emu.controls), ", ".join(unknown) or "none"))
    print("Ctrl-C to stop.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nstopping...")
    finally:
        srv.server_close()
        if listener:
            listener.close()
        emu.close()
        print("port closed.")


if __name__ == "__main__":
    main()
