#!/usr/bin/env python3
"""face_gen.py: writes face/face.svg, the vector face of the DJControl Mix Ultra emulator (M2b, 19.12.2026).

One 1337x736 SVG on the coordinates of picture 01.jpeg. Every control is its own <g class="ctl" data-id="...">
with the API id from GET /controls. Moving parts carry a class the page drives:
  knob   -> <g class="rot"> rotated -135..+135 deg (value 0..127)
  fader  -> <g class="cap"> translated along its slot (data-travel = "x0 y0 x1 y1": the cap centre at 0 and at 127)
  jog    -> <g class="rot"> turned by drag
Measured from 01.jpeg at 2x (PLAN_PANEL_SLICES.md boxes, re-read 19.12.2026). Run: python3 face_gen.py
"""
from pathlib import Path

W, H = 1337, 736
CU, CU2, INK, BODY, PANEL, EDGE = "#bea387", "#d9b48c", "#cfc6bc", "#1d1c1b", "#262523", "#3a3836"
HERE = Path(__file__).resolve().parent

NM_PATH = ("M 26.5625 17.546875 L 26.925781 17.886719 L 67.199219 58.144531 L 67.199219 22.410156 C 67.199219 19.039062 "
           "69.8125 16.273438 73.121094 16.03125 L 73.601562 16.011719 C 76.972656 16.011719 79.738281 18.621094 79.984375 "
           "21.933594 L 80 22.410156 L 80 73.589844 C 80 79.121094 73.503906 81.972656 69.4375 78.453125 L 69.074219 78.113281 "
           "L 28.800781 37.855469 L 28.800781 73.589844 C 28.800781 76.960938 26.1875 79.726562 22.878906 79.96875 L 22.398438 "
           "79.988281 C 19.027344 79.988281 16.261719 77.378906 16.015625 74.066406 L 16 73.589844 L 16 22.410156 C 16 16.878906 "
           "22.496094 14.027344 26.5625 17.546875 Z M 34 50.402344 L 44.398438 59.996094 L 34 69.589844 Z M 62 26.410156 L 62 "
           "45.597656 L 51.601562 36.003906 Z")  # djay Pro's own 'neuralMix' asset (NEURAL_MIX_MARK.md)

# M2c lights, colours sampled from 03.jpeg (19.12.2026): pads = brightest quarter at the centre / along the edge,
# outlines and rings = most saturated tenth of the border. Every light is a <g class="light"> inside its control,
# on the same geometry as the button face, so it is centred on it by construction; hidden until the control is .lit.
PAD_LIT = {  # (centre, edge)
    "A pad1": ("#fdb45f", "#9d542e"), "A pad2": ("#fdc065", "#a45d31"), "A pad3": ("#fd8f66", "#a44736"),
    "A pad4": ("#fad17c", "#a07538"), "A pad5": ("#f3cb6e", "#89652c"), "A pad6": ("#fdbb5c", "#9f5b2d"),
    "A pad7": ("#fc8e60", "#9e4230"), "A pad8": ("#fdbc60", "#a85d2d"),
    "B pad1": ("#fcb664", "#9b5532"), "B pad2": ("#fdc261", "#a76233"), "B pad3": ("#fd9167", "#a74936"),
    "B pad4": ("#f6cc79", "#9d7338"), "B pad5": ("#f4cd74", "#8f6a32"), "B pad6": ("#fdbd5f", "#a45d2c"),
    "B pad7": ("#fb8f60", "#a14430"), "B pad8": ("#fbb75b", "#9e582a"),
}
OUTLINE_LIT = {"A sync": "#f5bd6d", "A cue": "#ec6a61", "A play": "#71d182",
               "B sync": "#f2bc6f", "B cue": "#e96862", "B play": "#6ac67e",
               "phones 1": "#6892ac", "phones 2": "#537a93", "battery": "#fdb45f"}
COPPER_LIT = "#f0c890"   # controls 03 does not show lit (shift, mode buttons, knobs, jogs, Neural Mix): a copper glow

out = []
a = out.append


def light_rect(cid, x, y, w, h, rx=4):
    """The light of a rectangular button: pads glow filled, the rest glow on their outline."""
    if cid in PAD_LIT:
        c, e = PAD_LIT[cid]
        gid = "lit-" + cid.replace(" ", "-")
        a(f'<g class="light"><defs><radialGradient id="{gid}" r="62%"><stop offset="0" stop-color="{c}"/>'
          f'<stop offset=".55" stop-color="{c}" stop-opacity=".85"/><stop offset="1" stop-color="{e}"/></radialGradient></defs>'
          f'<rect x="{x - 3}" y="{y - 3}" width="{w + 6}" height="{h + 6}" rx="{rx + 3}" fill="{c}" opacity=".55" filter="url(#glowBig)"/>'
          f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="url(#{gid})" stroke="{e}" stroke-width="1.5"/></g>')
    else:
        c = OUTLINE_LIT.get(cid, COPPER_LIT)
        a(f'<g class="light"><rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="none" stroke="{c}" stroke-width="6" opacity=".7" filter="url(#glow)"/>'
          f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="none" stroke="{c}" stroke-width="3"/></g>')


def light_ring(cid, cx, cy, r, width=3):
    c = OUTLINE_LIT.get(cid, COPPER_LIT)
    a(f'<g class="light"><circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{c}" stroke-width="{width * 2.5}" opacity=".7" filter="url(#glow)"/>'
      f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{c}" stroke-width="{width}"/></g>')


def text(x, y, s, size=11, fill=INK, anchor="middle", weight=400, cls="lbl"):
    a(f'<text class="{cls}" x="{x}" y="{y}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" font-weight="{weight}">{s}</text>')


def knob(cid, cx, cy, r, label=None, ly=None, ticks=11, dot_r=None, silver=False):
    dot_r = dot_r or r + 9
    a(f'<g class="ctl knob" data-id="{cid}" transform="translate({cx} {cy})">')
    a(f'<circle r="{dot_r + 6}" fill="transparent"/>')                       # hit area
    import math
    for i in range(ticks):
        ang = math.radians(-135 + 270 * i / (ticks - 1) - 90)
        a(f'<circle cx="{dot_r * math.cos(ang):.1f}" cy="{dot_r * math.sin(ang):.1f}" r="1.8" fill="{CU}"/>')
    ring = "#d8d8d8" if silver else CU
    a(f'<circle class="ring" r="{r}" fill="url(#knobBody)" stroke="{ring}" stroke-width="3"/>')
    light_ring(cid, 0, 0, r)
    a(f'<circle r="{r * 0.72:.1f}" fill="url(#knobCap)"/>')
    a(f'<g class="rot"><line x1="0" y1="{-r * 0.15:.1f}" x2="0" y2="{-r + 3}" stroke="{ring if silver else CU2}" stroke-width="3" stroke-linecap="round"/></g>')
    a('</g>')
    if label:
        text(cx, ly or cy + r + 22, label, 11)


def fader_v(cid, x, y0, y1, capw, caph, tick_ys, long_ticks=(), start=0.5):
    a(f'<g class="ctl fader" data-id="{cid}" data-travel="{x} {y1} {x} {y0}" data-start="{start}">')
    a(f'<rect x="{x - capw / 2 - 8}" y="{y0 - caph / 2}" width="{capw + 16}" height="{y1 - y0 + caph}" fill="transparent"/>')
    for ty in tick_ys:
        ln = 26 if ty in long_ticks else 18
        a(f'<line x1="{x - 12 - ln}" y1="{ty}" x2="{x - 12}" y2="{ty}" stroke="{CU}" stroke-width="1.6"/>')
        a(f'<line x1="{x + 12}" y1="{ty}" x2="{x + 12 + ln}" y2="{ty}" stroke="{CU}" stroke-width="1.6"/>')
    a(f'<rect x="{x - 5}" y="{y0}" width="10" height="{y1 - y0}" rx="5" fill="#0c0c0c" stroke="#000"/>')
    ys = y1 + (y0 - y1) * start
    a(f'<g class="cap" transform="translate({x} {ys:.1f})"><rect x="{-capw / 2}" y="{-caph / 2}" width="{capw}" height="{caph}" rx="4" fill="url(#capBody)" stroke="#000"/>'
      f'<line x1="{-capw / 2 - 4}" y1="1" x2="{capw / 2 + 4}" y2="1" stroke="{CU2}" stroke-width="2.4"/></g>')
    a('</g>')


def button(cid, x, y, w, h, label=None, cls="btn", fs=12, num=None, stroke=EDGE, sub=None):
    a(f'<g class="ctl {cls}" data-id="{cid}">')
    a(f'<rect class="face" x="{x}" y="{y}" width="{w}" height="{h}" rx="4" fill="url(#btnBody)" stroke="{stroke}" stroke-width="1.5"/>')
    light_rect(cid, x, y, w, h)
    if label:
        text(x + w / 2, y + h / 2 + fs * 0.36, label, fs)
    if num:
        text(x + w - 7, y + h - 6, num, 11, anchor="end")
    a('</g>')
    if sub:
        text(x + w / 2, y + h + 13, sub, 9.5)


def round_btn(cid, cx, cy, r, label):
    a(f'<g class="ctl round" data-id="{cid}"><circle class="face" cx="{cx}" cy="{cy}" r="{r}" fill="url(#btnBody)" stroke="#000" stroke-width="2"/>'
      f'<circle cx="{cx}" cy="{cy}" r="{r - 2}" fill="none" stroke="{EDGE}" stroke-width="1"/>')
    light_ring(cid, cx, cy, r - 1, 2.5)
    text(cx, cy + 5, label, 14, weight=600)
    a('</g>')


def jog(cid, cx, cy):
    a(f'<g class="ctl jog" data-id="{cid}" transform="translate({cx} {cy})">')
    a(f'<circle r="171" fill="#141414" stroke="{CU}" stroke-width="3"/>')
    a(f'<circle r="160" fill="url(#platter)"/>')
    light_ring(cid, 0, 0, 136, 2.5)
    a('<g class="rot">')
    for i in range(0, 360, 6):
        a(f'<line x1="0" y1="-146" x2="0" y2="-158" stroke="#2b2a29" stroke-width="2" transform="rotate({i})"/>')
    a(f'<circle r="136" fill="#1a1a1a" stroke="{CU}" stroke-width="1.6"/>')
    a('<circle r="120" fill="none" stroke="#222" stroke-width="1"/><circle r="100" fill="none" stroke="#222" stroke-width="1"/>')
    for i in range(0, 360, 5):
        a(f'<line x1="0" y1="-38" x2="0" y2="-58" stroke="{CU}" stroke-width="1.6" transform="rotate({i})"/>')
    a(f'<circle r="28" fill="#111" stroke="{CU}" stroke-width="4"/><circle r="17" fill="#1b1b1b"/>')
    a(f'<line x1="0" y1="-30" x2="0" y2="-36" stroke="{CU2}" stroke-width="3"/>')
    a('</g></g>')


def deck(side, ox):
    """side 'A' or 'B'; ox = x offset of the deck's lower section (0 for A, 853 for B)."""
    for i, (nm, lab, sub) in enumerate([("hot cue", "hot-cue", "pitch play"), ("loop", "loop", "bounce loop"),
                                         ("fx", "fx", "slicer"), ("neural mix", "Neural Mix", "sampler")]):
        x = [130, 216, 301, 386][i] + ox
        button(f"{side} {nm}", x, 503, 73, 24, lab, fs=12, sub=sub)
    button(f"{side} shift", 36 + ox, 503, 73, 24, "shift")
    button(f"{side} sync", 37 + ox, 548, 73, 23, "sync", cls="btn sync", stroke=CU)
    button(f"{side} cue", 37 + ox, 585, 73, 52, "cue", cls="btn cue", stroke="#9a9a9a", fs=13)
    button(f"{side} play", 37 + ox, 652, 73, 52, "&#9654;/&#10074;&#10074;", cls="btn play", stroke=CU, fs=15)
    for n in range(8):
        x = [130, 216, 301, 387][n % 4] + ox
        y = 548 if n < 4 else 633
        button(f"{side} pad{n + 1}", x, y, 73, 72, None, cls="pad", num=str(n + 1))


a(f'<svg xmlns="http://www.w3.org/2000/svg" id="face" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
  f'font-family="Helvetica Neue, Helvetica, Arial, sans-serif">')
a(f'''<defs>
<radialGradient id="knobBody" cx="50%" cy="40%" r="60%"><stop offset="0" stop-color="#3a3a3a"/><stop offset="1" stop-color="#0d0d0d"/></radialGradient>
<radialGradient id="knobCap" cx="45%" cy="35%" r="70%"><stop offset="0" stop-color="#2e2e2e"/><stop offset="1" stop-color="#121212"/></radialGradient>
<linearGradient id="capBody" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#3b3b3b"/><stop offset="1" stop-color="#121212"/></linearGradient>
<linearGradient id="btnBody" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#2a2928"/><stop offset="1" stop-color="#161616"/></linearGradient>
<radialGradient id="platter" r="50%"><stop offset="0" stop-color="#1e1e1e"/><stop offset="1" stop-color="#0f0f0f"/></radialGradient>
<filter id="glow" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="4"/></filter>
<filter id="glowBig" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="9"/></filter>
</defs>''')
# body: two decks, the mixer column, the lower strip
a(f'<rect width="{W}" height="{H}" rx="14" fill="{BODY}"/>')
a(f'<rect x="8" y="6" width="474" height="428" rx="8" fill="{PANEL}" stroke="#111"/>')
a(f'<rect x="855" y="6" width="474" height="428" rx="8" fill="{PANEL}" stroke="#111"/>')
a(f'<rect x="486" y="6" width="365" height="326" rx="4" fill="#232221" stroke="#111"/>')
a(f'<rect x="486" y="334" width="365" height="100" rx="4" fill="#1f1e1d" stroke="#111"/>')
a(f'<rect x="8" y="438" width="474" height="292" rx="8" fill="#202020" stroke="#111"/>')
a(f'<rect x="855" y="438" width="474" height="292" rx="8" fill="#202020" stroke="#111"/>')
a(f'<rect x="8" y="438" width="474" height="34" fill="#181818"/><rect x="855" y="438" width="474" height="34" fill="#181818"/>')
a('<g class="ctl led" data-id="A deck">'); text(72, 463, "deck 1", 18, fill=CU2, weight=600, cls="lbl deck"); a('</g>')
a('<g class="ctl led" data-id="B deck">'); text(921, 463, "deck 2", 18, fill=CU2, weight=600, cls="lbl deck"); a('</g>')
text(72, 62, "djay", 26, fill=CU2, weight=700)
text(1210, 52, "DJCONTROL MIX ULTRA", 15, fill=CU2, weight=600)
text(414, 72, "battery", 10)
text(920, 72, "bluetooth", 10)
a(f'<g class="ctl led" data-id="battery"><circle cx="417" cy="49" r="4" fill="#7a5a2a"/>'
  f'<g class="light"><circle cx="417" cy="49" r="9" fill="{OUTLINE_LIT["battery"]}" opacity=".8" filter="url(#glow)"/>'
  f'<circle cx="417" cy="49" r="4" fill="#fdf9ca"/></g></g>')
a('<circle cx="927" cy="49" r="4" fill="#cfd8ff"/>')
text(671, 562, "Hercules", 34, fill=CU, weight=300)
a(f'<path d="M628 575 h20 M694 575 h20 M652 579 l8 -10 l8 10 z M664 579 l8 -10 l8 10 z M676 579 l8 -10 l8 10 z" stroke="{CU}" fill="{CU}" stroke-width="1.5"/>')

# jogs, tempo faders
jog("A jog", 290, 230)
jog("B jog", 1055, 230)
TT = [114, 137, 160, 183, 206, 252, 275, 298, 321, 344]
fader_v("A tempo", 72, 102, 357, 70, 50, TT, long_ticks=(114, 344))
fader_v("B tempo", 1271, 102, 357, 70, 50, TT, long_ticks=(114, 344))
text(72, 92, "&#8211;", 14); text(72, 375, "+", 15); text(72, 391, "tempo", 12)
text(1271, 92, "&#8211;", 14); text(1271, 375, "+", 15); text(1271, 391, "tempo", 12)

# mixer
for side, x in (("A", 545), ("B", 800)):
    knob(f"{side} high", x, 59, 27, "high / gain", 110)
    knob(f"{side} mid", x, 166, 27, "mid", 216)
    knob(f"{side} low", x, 272, 27, "low", 320)
    knob(f"{side} filter", x, 378, 31, "filter", 428, dot_r=44, silver=True)
knob("browser", 672, 103, 30, "Browser", 153, ticks=0)
knob("master", 672, 276, 27, "master", 320)
round_btn("button 1", 626, 48, 14, "1")
round_btn("button 2", 718, 48, 14, "2")
round_btn("phones 1", 626, 381, 14, "1"); text(626, 412, "1", 10)
round_btn("phones 2", 718, 381, 14, "2"); text(718, 412, "2", 10)
# the stem diagram and the Neural Mix button (N from djay's asset)
a(f'<g stroke="{CU}" stroke-width="2.2" fill="none" stroke-linecap="round">'
  '<path d="M636 182 h14 q8 0 14 10"/><path d="M636 199 h16"/><path d="M636 216 h14 q8 0 14 -10"/>'
  '<path d="M709 182 h-14 q-8 0 -14 10"/><path d="M709 199 h-16"/><path d="M709 216 h-14 q-8 0 -14 -10"/></g>')
for lx, mirror in ((624, 1), (721, -1)):
    a(f'<g fill="{CU}" font-size="13" text-anchor="middle"><text x="{lx}" y="186">&#127908;</text><text x="{lx}" y="204">&#9835;</text><text x="{lx}" y="222">&#9673;</text></g>')
a(f'<g class="ctl round nm" data-id="neural logo"><circle class="face" cx="672.5" cy="199.5" r="18" fill="#3c3b3a" stroke="{CU}" stroke-width="2.6"/>'
  f'<g class="light"><circle cx="672.5" cy="199.5" r="18" fill="none" stroke="{COPPER_LIT}" stroke-width="6" opacity=".7" filter="url(#glow)"/></g>'
  f'<path fill="{CU}" fill-rule="evenodd" transform="translate(664 191) scale({17 / 64:.4f}) translate(-16 -16)" d="{NM_PATH}"/></g>')

# volume faders, crossfader
VT = [499, 515, 531, 547, 563, 579, 595, 611]
fader_v("A volume", 545, 484, 612, 65, 35, VT, long_ticks=(611,), start=1)
fader_v("B volume", 800, 484, 612, 65, 35, VT, long_ticks=(611,), start=1)
a('<g class="ctl fader h" data-id="crossfader" data-travel="612 676 730 676" data-start="0.5">')
a('<rect x="596" y="636" width="150" height="82" fill="transparent"/>')
for i, tx in enumerate([640, 655, 671, 686, 702, 718]):
    ln = 20 if i in (0, 5, 2, 3) else 14
    a(f'<line x1="{tx}" y1="{662 - ln}" x2="{tx}" y2="662" stroke="{CU}" stroke-width="1.6"/>'
      f'<line x1="{tx}" y1="690" x2="{tx}" y2="{690 + ln}" stroke="{CU}" stroke-width="1.6"/>')
a('<rect x="597" y="671" width="145" height="10" rx="5" fill="#0c0c0c" stroke="#000"/>')
a(f'<g class="cap" transform="translate(671 676)"><rect x="-15" y="-35" width="30" height="70" rx="4" fill="url(#capBody)" stroke="#000"/>'
  f'<line x1="-2" y1="-39" x2="-2" y2="39" stroke="{CU2}" stroke-width="2.4"/></g></g>')

deck("A", 0)
deck("B", 849.5)
a('</svg>')

(HERE / "face").mkdir(exist_ok=True)
(HERE / "face" / "face.svg").write_text("\n".join(out) + "\n")
print("face/face.svg written,", sum(1 for s in out if 'class="ctl' in s), "controls")
