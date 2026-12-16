"""3D render of the final perfboard (as built, user photo 2026-12-15 23:10 KST; fw 2.11 pinout) with the 12 wires
modelled as AWG26 soft (silicone) wire. Geometry (grid, parts, pins, wire routes) comes from gen_final.py.

    python3 render3d_final.py <out_dir> [--quick] [--only=1_top_three_quarter,...]
    (pip install bpy; Blender 5.3 as a Python module, Cycles CPU)

Wire: AWG26 conductor 0.405 mm (AWG table, ASTM B258); insulated OD 1.4 mm = Adafruit "Silicone Cover Stranded-Core
Wire 26AWG" (product 1881, Technical Details: 1.4 mm +-0.1; its description says 1.5 mm). The user's wire brand is
not known, so the OD is that product's. Stripped length 1.5 mm (assumed).
Wire drape: each wire lies on the underside and is lifted only where it has to pass over a wire laid before it
(wire number order) or a pin stub; the lift is limited to a slope of 0.6 (assumed, soft wire), so it climbs smoothly.
Corners are rounded (radius up to 1.6 mm, assumed).
Heights ASSUMED (not measured): perfboard 1.6, header plastic 2.5, pin stubs 1.0 below the board, Teensy PCB 1.57
(PJRC), XIAO PCB 1.2, 5961 PCB 1.6 flush on its pins, JST SH 6.0 x 4.25 x 2.95. Board colour and pad finish assumed.
Writes wire_check.txt (clearances, set before rendering).
"""
import sys, os, math, importlib.util, io, contextlib
import numpy as np
import bpy
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location('gf', os.path.join(HERE, 'gen_final.py'))
gf = importlib.util.module_from_spec(spec)
with contextlib.redirect_stdout(io.StringIO()):
    spec.loader.exec_module(gf)          # also re-runs its checks and rewrites the 2D drawing (same output)
OUT = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith('--') else os.path.join(HERE, 'render')
QUICK = '--quick' in sys.argv
os.makedirs(OUT, exist_ok=True)

BT, HP, STUB = 1.6, 2.5, 1.0                      # board, header plastic, pin stub below the board
R = 0.70                                          # insulation radius (OD 1.4)
RC = 0.405 / 2                                    # conductor radius
STRIP = 1.5
X = lambda c: gf.x(c)
Y = lambda r: gf.y(r)

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
mats = {}


def mat(name, rgb, metal=0.0, rough=0.5, coat=0.0):
    if name in mats: return mats[name]
    m = bpy.data.materials.new(name); m.use_nodes = True
    b = m.node_tree.nodes['Principled BSDF']
    b.inputs['Base Color'].default_value = (*rgb, 1)
    b.inputs['Metallic'].default_value = metal; b.inputs['Roughness'].default_value = rough
    if coat and 'Coat Weight' in b.inputs: b.inputs['Coat Weight'].default_value = coat
    mats[name] = m; return m


def box(name, x0, y0, x1, y1, z0, z1, m):
    bpy.ops.mesh.primitive_cube_add(size=1, location=((x0 + x1) / 2, -(y0 + y1) / 2, (z0 + z1) / 2))
    o = bpy.context.object; o.name = name
    o.scale = (abs(x1 - x0), abs(y1 - y0), abs(z1 - z0)); o.data.materials.append(m); return o


def cyl(name, x, y, z0, z1, r, m, v=16):
    bpy.ops.mesh.primitive_cylinder_add(vertices=v, radius=r, depth=z1 - z0, location=(x, -y, (z0 + z1) / 2))
    o = bpy.context.object; o.name = name; o.data.materials.append(m); return o


def tube(name, pts, r, m, res=4):
    cu = bpy.data.curves.new(name, 'CURVE'); cu.dimensions = '3D'; cu.bevel_depth = r; cu.bevel_resolution = res
    cu.use_fill_caps = True
    sp = cu.splines.new('POLY'); sp.points.add(len(pts) - 1)
    for i, (x, y, z) in enumerate(pts): sp.points[i].co = (x, -y, z, 1)
    o = bpy.data.objects.new(name, cu); sc.collection.objects.link(o); o.data.materials.append(m); return o


M = dict(board=mat('fr4', (0.10, 0.32, 0.16), rough=0.55, coat=0.3), pad=mat('pad', (0.78, 0.78, 0.76), metal=1, rough=0.3),
         hole=mat('hole', (0.02, 0.02, 0.02)), teensy=mat('teensy', (0.04, 0.26, 0.10), rough=0.4),
         xiao=mat('xiao', (0.03, 0.03, 0.035), rough=0.4), ada=mat('ada', (0.05, 0.05, 0.06), rough=0.45),
         plastic=mat('plastic', (0.02, 0.02, 0.02), rough=0.6), metal=mat('metal', (0.8, 0.8, 0.82), metal=1, rough=0.25),
         pin=mat('pin', (0.85, 0.72, 0.35), metal=1, rough=0.3), jst=mat('jst', (0.92, 0.9, 0.82), rough=0.6),
         chip=mat('chip', (0.03, 0.03, 0.03), rough=0.4), led=mat('led', (0.1, 0.9, 0.2)),
         solder=mat('solder', (0.82, 0.82, 0.84), metal=1, rough=0.18), copper=mat('cu', (0.75, 0.75, 0.77), metal=1, rough=0.25),
         silk=mat('silk', (0.95, 0.95, 0.95), rough=0.6))

# ---------------- part pins (all stubs under the board)
TPINS = [(X(c), Y(r)) for c in (1, 7) for r in range(1, 25)]
QPINS = [(X(c), Y(r)) for d in gf.Q.values() for (c, r) in d.values()]
XPINS = [(X(c), Y(r)) for (c, r) in gf.XI.values()]
ALLPINS = TPINS + QPINS + XPINS

# ---------------- perfboard
box('perfboard', 0, 0, gf.BW, gf.BH, 0, BT, M['board'])
pinset = {(round(a, 2), round(b, 2)) for a, b in ALLPINS}
for c in range(1, gf.NC + 1):
    for r in range(1, gf.NR + 1):
        x, y = X(c), Y(r)
        cyl('pad', x, y, BT, BT + 0.04, 0.85, M['pad'], 14); cyl('padb', x, y, -0.04, 0, 0.85, M['pad'], 14)
        if (round(x, 2), round(y, 2)) not in pinset:
            cyl('hole', x, y, -0.05, BT + 0.05, 0.5, M['hole'], 10)
# column letters along the top edge (as printed on the user's board): small white marks
for c in range(1, gf.NC + 1):
    box('silk', X(c) - 0.35, 1.0, X(c) + 0.35, 1.7, BT, BT + 0.02, M['silk'])


def header(pins, z0, z1):
    for (x, y) in pins: box('hdr', x - 1.27, y - 1.27, x + 1.27, y + 1.27, z0, z1, M['plastic'])


def stubs(pins, top):
    for (x, y) in pins:
        box('pin', x - 0.32, y - 0.32, x + 0.32, y + 0.32, -STUB, top, M['pin'])
        bpy.ops.mesh.primitive_cone_add(vertices=16, radius1=0.85, radius2=0.36, depth=0.55, location=(x, -y, -0.3))
        o = bpy.context.object; o.rotation_euler = (math.pi, 0, 0); o.data.materials.append(M['solder'])

ZT = BT + HP
# ---- Teensy 4.1: pins in columns A and G, USB at the top (row 1)
tx0, tx1 = X(1) - 1.27, X(7) + 1.27; ty0, ty1 = Y(1) - 1.27, Y(24) + 1.27
header(TPINS, BT, ZT); stubs(TPINS, ZT + 1.57 + 0.8)
box('Teensy PCB', tx0, ty0, tx1, ty1, ZT, ZT + 1.57, M['teensy'])
tc = (tx0 + tx1) / 2; zt = ZT + 1.57
box('Teensy micro USB', tc - 3.75, ty0 - 0.7, tc + 3.75, ty0 + 5.0, zt, zt + 2.5, M['metal'])
box('Teensy SD', tc - 6.5, ty1 - 13.0, tc + 6.5, ty1, zt, zt + 1.8, M['metal'])
box('iMXRT1062', tc - 5, (ty0 + ty1) / 2 - 8, tc + 5, (ty0 + ty1) / 2 + 2, zt, zt + 1.2, M['chip'])
box('flash', tc - 3, ty0 + 9, tc + 3, ty0 + 14, zt, zt + 0.9, M['chip'])
box('button', tc + 3.5, ty1 - 18, tc + 6.5, ty1 - 15, zt, zt + 1.2, M['jst'])

# ---- 5961 x 2 (17.78 tall x 12.7 wide), flush on their 4 pins, STEMMA QT socket at the right edge
for b, d in gf.Q.items():
    r0 = d['VIN'][1]
    x0 = X(15) - 2.54; y0 = Y(r0) - 5.08; x1 = x0 + 12.7; y1 = y0 + 17.78
    zq = BT + 0.1
    stubs(list((X(c), Y(r)) for c, r in d.values()), zq + 1.6 + 0.5)
    box(f'5961 {b}', x0, y0, x1, y1, zq, zq + 1.6, M['ada'])
    ym = (y0 + y1) / 2
    box(f'5961 {b} JST SH', x1 - 4.25, ym - 3.0, x1 + 0.2, ym + 3.0, zq + 1.6, zq + 1.6 + 2.95, M['jst'])
    box(f'5961 {b} LED', x0 + 4.0, y0 + 1.5, x0 + 4.8, y0 + 2.3, zq + 1.6, zq + 1.6 + 0.5, M['led'])
    for (hx, hy) in ((x0 + 2.54, y0 + 2.54), (x0 + 2.54, y1 - 2.54), (x1 - 2.54, y0 + 2.54), (x1 - 2.54, y1 - 2.54)):
        if abs(hx - X(15)) > 1.5: cyl('M2.5 hole', hx, hy, zq + 1.6, zq + 1.62, 1.25, M['hole'])
    # Qwiic / STEMMA QT cable to mux (short stub, off the board's right edge)
    for i, col in enumerate(((0.05, 0.05, 0.05), (0.8, 0.1, 0.1), (0.1, 0.3, 0.9), (0.95, 0.8, 0.1))):
        yo = ym - 1.5 + i * 1.0
        tube('qwiic lead', [(x1 + 0.2, yo, zq + 3.0), (x1 + 5, yo, zq + 3.0), (x1 + 13, ym + (i - 1.5) * 1.15, zq + 2.2)], 0.45, mat(f'q{i}', col))

# ---- XIAO ESP32-C3 on headers, USB-C at the bottom edge
xx0, xx1 = X(12) - 1.27, X(18) + 1.27
xc_ = (xx0 + xx1) / 2; xm = Y(21); xy0, xy1 = xm - 10.5, xm + 10.5
header(XPINS, BT, ZT); stubs(XPINS, ZT + 1.2 + 0.6)
box('XIAO PCB', xx0, xy0, xx1, xy1, ZT, ZT + 1.2, M['xiao'])
zx = ZT + 1.2
box('XIAO shield', xc_ - 6.0, xy0 + 2.0, xc_ + 6.0, xy1 - 8.0, zx, zx + 2.4, M['metal'])
box('XIAO USB-C', xc_ - 4.5, xy1 - 7.4, xc_ + 4.5, xy1 + 0.8, zx, zx + 3.2, M['metal'])
cyl('XIAO U.FL', xx0 + 2.5, xy0 + 2.5, zx, zx + 1.25, 1.0, M['metal'])
# pigtail to the FPC antenna (antenna position on the module not known: drawn leaving at the right edge, between the
# lower 5961 and the XIAO)
tube('antenna pigtail', [(xx0 + 2.5, xy0 + 2.5, zx + 1.4), (xx0 + 2.5, xy0 - 0.6, zx + 2.2), (xx0 + 5, xy0 - 2.4, zx + 2.6),
                         (gf.BW + 6, xy0 - 2.4, zx + 2.6)], 0.55, M['plastic'])

# ---------------- wires
def fillet_path(pts):
    """polyline (mm) with rounded corners, resampled every 0.15 mm."""
    P = [np.array(p, float) for p in pts]
    out = [P[0]]
    for i in range(1, len(P) - 1):
        a, b, c = P[i - 1], P[i], P[i + 1]
        la, lb = np.linalg.norm(b - a), np.linalg.norm(c - b)
        u, v = (b - a) / la, (c - b) / lb
        rf = min(1.6, 0.45 * la, 0.45 * lb)
        cosang = float(np.clip(np.dot(u, v), -1, 1))
        if cosang > 0.999: out.append(b); continue
        t = rf                                        # tangent length (90 deg corners in this layout)
        p0, p1 = b - u * t, b + v * t
        for s in np.linspace(0, 1, 9):                # quadratic Bezier between the tangent points
            out.append((1 - s) ** 2 * p0 + 2 * (1 - s) * s * b + s ** 2 * p1)
    out.append(P[-1])
    res = [out[0]]
    for p in out[1:]:
        q = res[-1]; L = np.linalg.norm(p - q)
        n = max(1, int(L / 0.15))
        for k in range(1, n + 1): res.append(q + (p - q) * k / n)
    return np.array(res)

Z0 = -(R + 0.06)          # resting on the underside
SLOPE = 0.45
placed = []                # (no, xy, z)
wire_objs = []
for no, net, colr, a, b, rt in gf.W:
    xy = fillet_path([(X(c), Y(r)) for c, r in rt])
    s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(xy, axis=0), axis=1))])
    zreq = np.full(len(xy), Z0)
    ends = [xy[0], xy[-1]]
    # pin stubs (not this wire's own end pins): stub reaches -STUB, square 0.64 -> treat as r 0.45
    for (px, py) in ALLPINS:
        if min(np.hypot(px - e[0], py - e[1]) for e in ends) < 0.1: continue
        d = np.hypot(xy[:, 0] - px, xy[:, 1] - py)
        m = d < R + 0.45
        zreq[m] = np.minimum(zreq[m], -STUB - R - 0.05)
    # wires laid before
    for no2, xy2, z2 in placed:
        for k in range(len(xy)):
            d = np.hypot(xy2[:, 0] - xy[k, 0], xy2[:, 1] - xy[k, 1])
            m = d < 2 * R
            if m.any():
                zreq[k] = min(zreq[k], float(np.min(z2[m] - np.sqrt((2 * R) ** 2 - d[m] ** 2))) - 0.02)
    # a wire laid over others spans short gaps instead of dipping between them: morphological closing of the lift
    # over a 6 mm window (assumed stiffness of soft AWG26), so dips shorter than ~6 mm are bridged
    from numpy.lib.stride_tricks import sliding_window_view as swv
    lift = Z0 - zreq; hw = 20
    dil = swv(np.pad(lift, hw, mode='edge'), 2 * hw + 1).max(axis=1)
    lift = swv(np.pad(dil, hw, mode='edge'), 2 * hw + 1).min(axis=1)
    z = np.minimum(zreq, Z0 - lift)
    for k in range(1, len(z)): z[k] = min(z[k], z[k - 1] + SLOPE * (s[k] - s[k - 1]))
    for k in range(len(z) - 2, -1, -1): z[k] = min(z[k], z[k + 1] + SLOPE * (s[k + 1] - s[k]))
    # soft wire: smooth the climb (Gaussian, sigma 0.8 mm), never below what the clearance needs
    g = np.exp(-0.5 * (np.arange(-16, 17) * 0.15 / 0.8) ** 2); g /= g.sum()
    for _ in range(3):
        zs = np.convolve(np.pad(z, 16, mode='edge'), g, mode='valid')
        z = np.minimum(zreq, zs)
    placed.append((no, xy, z))
    rgb = tuple(int(colr[i:i + 2], 16) / 255 for i in (1, 3, 5))
    m = mat('w' + colr, rgb, rough=0.55)
    i0 = int(np.searchsorted(s, STRIP)); i1 = int(np.searchsorted(s, s[-1] - STRIP))
    ins = [(xy[k, 0], xy[k, 1], z[k]) for k in range(i0, i1 + 1)]
    wire_objs.append(tube(f'wire {no} {net}', ins, R, m))
    for (k_ins, e, sgn) in ((i0, xy[0], 1), (i1, xy[-1], -1)):
        p_ins = (xy[k_ins, 0], xy[k_ins, 1], z[k_ins])
        # bare tinned conductor from the insulation to the pin stub, laid against it inside the solder joint
        tube(f'wire {no} conductor', [p_ins, ((p_ins[0] + e[0]) / 2, (p_ins[1] + e[1]) / 2, max(z[k_ins], -0.75)),
                                      (e[0], e[1], -0.45)], RC, M['copper'], res=2)
    for e in ends:
        bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=10, radius=1.0, location=(e[0], -e[1], -0.45))
        o = bpy.context.object; o.scale = (1.0, 1.0, 0.55); o.data.materials.append(M['solder'])

# ---------------- clearance check (criteria set before rendering)
lines = []
okall = True
def res_(name, good, det=''):
    global okall; okall &= good; lines.append(f"{'PASS' if good else 'FAIL'}  {name}{(': ' + det) if det else ''}")
bad = []
for i in range(len(placed)):
    for j in range(i + 1, len(placed)):
        n1, a1, z1 = placed[i]; n2, a2, z2 = placed[j]
        shared = [e for e in (a1[0], a1[-1]) for f in (a2[0], a2[-1]) if np.hypot(*(e - f)) < 0.1]
        for k in range(0, len(a1), 2):
            if shared and min(np.hypot(*(a1[k] - e)) for e in shared) < 3.0: continue
            d = np.sqrt((a2[:, 0] - a1[k, 0]) ** 2 + (a2[:, 1] - a1[k, 1]) ** 2 + (z2 - z1[k]) ** 2)
            if d.min() < 2 * R - 0.03: bad.append(f'{n1}/{n2} {d.min():.2f} mm'); break
res_('A insulation of two wires never intersects (centre distance >= 1.4 mm, 3 mm around a shared pin excluded)', not bad, '; '.join(bad))
badp = []
for no, xy, z in placed:
    for (px, py) in ALLPINS:
        if min(np.hypot(px - xy[0][0], py - xy[0][1]), np.hypot(px - xy[-1][0], py - xy[-1][1])) < 0.1: continue
        d = np.hypot(xy[:, 0] - px, xy[:, 1] - py); m = d < R + 0.45
        if m.any() and z[m].max() > -STUB - R: badp.append(f'{no} at pin ({px:.1f},{py:.1f})')
res_('B no wire passes through another pin stub', not badp, '; '.join(badp))
ende = []
for (no, net, colr, a, b, rt), (_, xy, z) in zip(gf.W, placed):
    for e, g in ((xy[0], rt[0]), (xy[-1], rt[-1])):
        if np.hypot(e[0] - X(g[0]), e[1] - Y(g[1])) > 0.01: ende.append(str(no))
res_('C each wire ends on the hole gen_final.py names (12 wires)', not ende and len(placed) == 12, ','.join(ende))
lift = max(-z.min() - (R + 0.06) for _, _, z in placed)
res_('D wires stay close to the board (largest lift <= 3 x OD)', lift <= 4.2, f'max lift {lift:.2f} mm')
lines.append('lengths (insulated + 2 x strip, mm): ' + ', '.join(
    f"{no}: {np.sum(np.linalg.norm(np.diff(np.c_[xy, z], axis=0), axis=1)):.0f}" for no, xy, z in placed))
open(os.path.join(HERE, 'wire_check.txt'), 'w').write('\n'.join(lines) + '\n')
print('\n'.join(lines)); print('ALL PASS' if okall else 'SOME FAIL')
if '--check-only' in sys.argv: sys.exit(0)

# ---------------- light, world, render
w = bpy.data.worlds.new('w'); sc.world = w; w.use_nodes = True
w.node_tree.nodes['Background'].inputs['Color'].default_value = (0.92, 0.93, 0.95, 1)
w.node_tree.nodes['Background'].inputs['Strength'].default_value = 0.5
C = Vector((gf.BW / 2, -gf.BH / 2, 0))
for loc, e in (((80, 40, 140), 9000), ((-60, -90, 90), 3500), ((70, -40, -130), 4200), ((-40, -20, -100), 1600)):
    L = bpy.data.lights.new('l', 'AREA'); L.energy = e; L.size = 80
    o = bpy.data.objects.new('l', L); sc.collection.objects.link(o); o.location = loc
    o.rotation_euler = (C - Vector(loc)).to_track_quat('-Z', 'Y').to_euler()
sc.view_settings.view_transform = 'Standard'
sc.render.engine = 'CYCLES'; sc.cycles.device = 'CPU'
sc.cycles.samples = 12 if QUICK else 24; sc.cycles.use_denoising = True
sc.render.resolution_x, sc.render.resolution_y = (700, 900) if QUICK else (1100, 1400)
cam = bpy.data.objects.new('cam', bpy.data.cameras.new('cam')); sc.collection.objects.link(cam); sc.camera = cam
cam.data.lens = 60
VIEWS = {'1_top_three_quarter': ((25 + 80, -35 - 120, 150), (25, -35, 1), 68, False),
         '2_underside_wires': ((25, -35, -205), (25, -35, 0), 70, True),
         '3_underside_three_quarter': ((25 + 90, -35 - 110, -125), (25, -35, -1), 74, False),
         '4_top_down': ((25, -35, 215), (25, -35, 0), 70, False)}
only = [a.split('=')[1] for a in sys.argv if a.startswith('--only=')]
for name, (loc, tgt, lens, flip) in VIEWS.items():
    if only and name not in only[0].split(','): continue
    cam.location = loc; cam.data.lens = lens
    up = 'Y'
    cam.rotation_euler = (Vector(tgt) - Vector(loc)).to_track_quat('-Z', up).to_euler()
    if flip:   # looking up from below, board turned over left-right turned over about its long axis: USB still at the top, left and right swapped
        cam.rotation_euler = (0, math.pi, 0)
    sc.render.filepath = os.path.join(OUT, name + '.png')
    bpy.ops.render.render(write_still=True)
    print('wrote', sc.render.filepath)
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, 'perfboard_final.blend'))
