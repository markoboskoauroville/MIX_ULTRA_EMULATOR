"""Find each control's MIDI message from the layout steps + the capture file.

The layout's `steps` carry no MIDI numbers: each step has a label, and the capture file
holds a `summary` per label (keys like "91 0D" = status, number). We read those summaries.
A control with no usable capture is reported as unknown (known=False) and is never sent.
"""
import json
from pathlib import Path

LAYOUT_PATH = Path("~/Developer/MIX_ULTRA_MAPPER/layouts/hercules-djcontrol-mix-ultra.json").expanduser()
CAPTURE_PATH = Path("~/Developer/djmantra_app/testing/results/mix-ultra-capture.json").expanduser()


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _entries(cap):
    out = []
    for s in (cap or {}).get("summary", []):
        try:
            st, num = (int(p, 16) for p in s["control"].split())
        except (KeyError, ValueError):
            continue
        out.append({"status": st, "num": num, "count": s.get("count", 0),
                    "kind": s.get("kind"), "key": (st, num)})
    return out


def _newest(captures):
    new = {}
    for c in sorted(captures, key=lambda c: c.get("at", "")):   # stable: later wins
        new[c.get("label")] = c
    return new


def _best(entries, pred):
    c = [e for e in entries if pred(e)]
    return max(c, key=lambda e: e["count"]) if c else None


def resolve(layout, capture):
    """-> {id: {"known": bool, "source": str, "channel", "note", "cc", "lsb", "cc_ring"}}"""
    caps = _newest((capture or {}).get("captures", []))
    shift = {tuple(s) for s in layout.get("shift", [])}
    pad_ch = set(layout.get("pad_channels", []))
    steps = {}
    for s in layout.get("steps", []):
        steps.setdefault(s["control"], []).append(s)

    def step_entries(control, want, shift_ok=False):
        for s in steps.get(control, []):
            if "SHIFT" in s["label"] and not shift_ok:
                continue
            if want(s):
                es = [e for e in _entries(caps.get(s["label"])) if e["key"] not in shift]
                if es:
                    return s, es
        return None, []

    res = {}
    for c in layout["controls"]:
        cid, shape = c["id"], c["shape"]
        r = {"known": False, "source": "", "channel": None, "note": None, "cc": None,
             "lsb": None, "cc_ring": None}
        if shape == "body":
            continue
        if cid.endswith(" shift") and len(layout.get("shift", [])) == 2:
            st, num = layout["shift"][0 if cid.startswith("A") else 1]
            r.update(known=True, source="layout.shift", channel=st & 15, note=num)
        elif shape == "pad":
            deck, n = cid[0], int(cid[-1])
            s, es = step_entries(deck + " pads", lambda s: "HOT CUE" in s["label"])
            notes = sorted((e for e in es if e["kind"] == "note" and e["status"] in pad_ch),
                           key=lambda e: e["num"])
            if len(notes) == 8:
                e = notes[n - 1]
                r.update(known=True, source=s["label"] + " (HOT CUE mode)",
                         channel=e["status"] & 15, note=e["num"])
        elif shape == "jog":
            t, te = step_entries(cid, lambda s: s.get("part") == "top" and s["kind"] == "button")
            top_s, tt = step_entries(cid, lambda s: s.get("part") == "top" and s["kind"] == "jog")
            touch = _best(te, lambda e: e["kind"] == "note")
            top = _best(tt, lambda e: e["kind"] == "cc")
            if touch:
                r.update(known=True, source=t["label"], channel=touch["status"] & 15, note=touch["num"])
            if top:
                r.update(known=True, source=(r["source"] + " + " if r["source"] else "") + top_s["label"],
                         channel=top["status"] & 15, cc=top["num"])
                ring = {}
                for s in steps.get(cid, []):
                    if s.get("part") == "ring":
                        for e in _entries(caps.get(s["label"])):
                            if e["kind"] == "cc" and e["status"] == top["status"] and e["num"] != top["num"]:
                                ring[e["num"]] = ring.get(e["num"], 0) + e["count"]
                if ring:
                    r["cc_ring"] = max(ring, key=ring.get)
        elif cid in steps:
            kind = steps[cid][0]["kind"]
            if kind == "button":
                s, es = step_entries(cid, lambda s: s["kind"] == "button")
                e = _best(es, lambda e: e["kind"] == "note")
                if e:
                    r.update(known=True, source=s["label"], channel=e["status"] & 15, note=e["num"])
            else:   # continuous / encoder: MSB with an LSB partner wins, else most messages
                s, es = step_entries(cid, lambda s: s["kind"] == "continuous")
                keys = {e["key"] for e in es}
                e = (_best(es, lambda e: e["kind"] == "cc" and e["num"] < 0x20
                           and (e["status"], e["num"] + 0x20) in keys)
                     or _best(es, lambda e: e["kind"] == "cc"))
                if e:
                    r.update(known=True, source=s["label"], channel=e["status"] & 15, cc=e["num"])
                    if (e["status"], e["num"] + 0x20) in keys:
                        r["lsb"] = e["num"] + 0x20
                    # an encoder (browser) also has a press note
                    s2, es2 = step_entries(cid, lambda s: s["kind"] == "button")
                    n = _best(es2, lambda x: x["kind"] == "note")
                    if n:
                        r["note"] = n["num"]
                        r["note_channel"] = n["status"] & 15
        res[cid] = r
    return res


def load(layout_path=LAYOUT_PATH, capture_path=CAPTURE_PATH):
    layout = load_json(layout_path)
    capture = load_json(capture_path) if Path(capture_path).exists() else None
    return layout, resolve(layout, capture)
