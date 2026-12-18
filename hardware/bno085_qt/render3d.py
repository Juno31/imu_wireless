"""3D picture of the expected assembled board (rev 2), from the routed KiCad board.

    pip install bpy            # Blender as a Python module (5.3.1 used 2026-12-16), plus cairosvg and Pillow
    python3 render3d.py        # -> render/bno085_qt_3d_*.png and render/bno085_qt_3d.blend  (about 2 min, CPU)

The board top / bottom are textures made from the board's own layers (kicad-cli svg: copper, mask openings, silk,
vias), so traces, pads and labels are where the Gerbers put them. KiCad 7 here has no 3D part models (the
kicad-packages3d library is not installed), so each part is a box at its footprint's fab outline with the height
in BODY below. Only the BNO085 height is from a data sheet; the others are typical package heights, assumed.
Colours (green mask, white silk, gold ENIG pads) are a choice: the fab order sets them.
"""
import io, json, math, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PCB = os.path.join(HERE, 'bno085_qt.kicad_pcb')
OUT = os.path.join(HERE, 'render')
M = lambda v: v / 1e6               # KiCad internal units (nm) to mm
THICK = 1.6                       # board thickness, as ordered (README)
PXMM = 80                         # texture pixels per mm

# body height (mm) and look per footprint; [S] = source, [A] = assumed typical value, not from the part's drawing
BODY = {
    'CEVA_BNO08x_LGA-28_5.2x3.8mm_P0.5mm': (1.1, 'ic', '[S] CEVA 1000-3927 v1.17 sec. 1: LGA 3.8 x 5.2 x 1.1 mm'),
    'JST_SH_SM04B-SRSS-TB_1x04-1MP_P1.00mm_Horizontal': (2.95, 'jst', '[A] JST SH horizontal body'),
    'C_0402_1005Metric': (0.5, 'cap', '[A] 0402 capacitor'),
    'R_0402_1005Metric': (0.35, 'res', '[A] 0402 resistor'),
    'Crystal_SMD_3215-2Pin_3.2x1.5mm': (0.9, 'xtal', '[A] 3.2 x 1.5 mm tuning-fork crystal (FC-135 class)'),
    'SOT-353_SC-70-5': (1.0, 'ic', '[A] SC-70-5 (DCK)'),
    'WSON-6-1EP_2x2mm_P0.65mm_EP1x1.6mm': (0.8, 'ic', '[A] WSON-6 2 x 2 mm (DRV)'),
    'D_SOD-323': (1.0, 'diode', '[A] SOD-323'),
}


def layer_png(layers, w_px, mirror=False):
    import cairosvg
    from PIL import Image
    """One or more board layers as an RGBA image covering exactly the board outline (Edge.Cuts sets the page)."""
    with tempfile.TemporaryDirectory() as td:
        svg = os.path.join(td, 'l.svg')
        subprocess.run(['kicad-cli', 'pcb', 'export', 'svg', '--layers', layers + ',Edge.Cuts', '--page-size-mode', '2',
                        '--exclude-drawing-sheet', '--black-and-white', *(['--mirror'] if mirror else []), '-o', svg, PCB],
                       check=True, capture_output=True)
        return Image.open(io.BytesIO(cairosvg.svg2png(url=svg, output_width=w_px))).convert('RGBA')


def mask_of(im):
    """Alpha mask of what a layer draws (black on transparent)."""
    return im.split()[3]


def textures(board, x0, y0, w, h):
    from PIL import Image, ImageDraw
    W, H = int(w * PXMM), int(h * PXMM)
    vias = [(M(t.GetPosition().x) - x0, M(t.GetPosition().y) - y0, M(t.GetDrill()), M(t.GetWidth()))
            for t in board.GetTracks() if t.GetClass() == 'PCB_VIA']
    out = {}
    for side, (cu, mk, sk) in {'top': ('F.Cu', 'F.Mask', 'F.SilkS'), 'bottom': ('B.Cu', 'B.Mask', 'B.SilkS')}.items():
        cu_m, mk_m, sk_m = (mask_of(layer_png(l, W)).resize((W, H)) for l in (cu, mk, sk))
        base = Image.new('RGBA', (W, H), (18, 92, 52, 255))                    # solder mask over bare laminate
        base.paste((34, 128, 70, 255), mask=cu_m)                               # mask over copper looks lighter
        base.paste((214, 176, 92, 255), mask=mk_m)                              # mask openings: ENIG gold
        base.paste((236, 236, 230, 255), mask=sk_m)                             # silk
        d = ImageDraw.Draw(base)
        for (x, y, drill, dia) in vias:
            r = dia / 2 * PXMM
            r2 = drill / 2 * PXMM
            d.ellipse([x * PXMM - r2, y * PXMM - r2, x * PXMM + r2, y * PXMM + r2], fill=(20, 20, 18, 255))
        out[side] = base
    return out


def footprints(board, x0, y0):
    import pcbnew
    parts = []
    for f in board.GetFootprints():
        name = f.GetFPIDAsString().split(':')[-1]
        if name not in BODY:
            continue
        xs, ys = [], []
        for g in f.GraphicalItems():
            if g.GetLayer() == pcbnew.F_Fab and 'TEXT' not in g.GetClass():
                r = g.GetBoundingBox()
                xs += [M(r.GetLeft()), M(r.GetRight())]
                ys += [M(r.GetTop()), M(r.GetBottom())]
        pads = [(M(p.GetPosition().x) - x0, M(p.GetPosition().y) - y0, M(p.GetSize().x), M(p.GetSize().y),
                 p.GetNumber(), f.GetOrientationDegrees()) for p in f.Pads()]
        parts.append(dict(ref=f.GetReference(), name=name, rot=f.GetOrientationDegrees(),
                          bb=(min(xs) - x0, min(ys) - y0, max(xs) - x0, max(ys) - y0), pads=pads))
    return parts


def build_scene(tex_paths, parts, w, h):
    import bpy, bmesh
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene

    def mat(name, color, metal=0.0, rough=0.5, image=None):
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        bsdf = m.node_tree.nodes['Principled BSDF']
        bsdf.inputs['Base Color'].default_value = (*color, 1)
        bsdf.inputs['Metallic'].default_value = metal
        bsdf.inputs['Roughness'].default_value = rough
        if image:
            t = m.node_tree.nodes.new('ShaderNodeTexImage')
            t.image = bpy.data.images.load(image)
            m.node_tree.links.new(t.outputs['Color'], bsdf.inputs['Base Color'])
            bsdf.inputs['Roughness'].default_value = 0.35
        return m

    # board: rounded rectangle (corner radius from design.py) extruded to THICK; world X right, Y up (board y flipped)
    sys.path.insert(0, HERE)
    from design import CORNER_R   # design.py imports nothing from KiCad
    bm = bmesh.new()
    pts = []
    for cx, cy, a0 in [(w - CORNER_R, CORNER_R, -90), (w - CORNER_R, h - CORNER_R, 0), (CORNER_R, h - CORNER_R, 90), (CORNER_R, CORNER_R, 180)]:
        for k in range(9):
            a = math.radians(a0 + k * 90 / 8)
            pts.append((cx + CORNER_R * math.cos(a), cy + CORNER_R * math.sin(a)))
    bot = [bm.verts.new((x, -y, 0)) for x, y in pts]
    top = [bm.verts.new((x, -y, THICK)) for x, y in pts]
    ft = bm.faces.new(top[::-1]); fb = bm.faces.new(bot)
    sides = [bm.faces.new((bot[i], bot[(i + 1) % len(pts)], top[(i + 1) % len(pts)], top[i])) for i in range(len(pts))]
    bm.normal_update()
    me = bpy.data.meshes.new('board'); bm.to_mesh(me); bm.free()
    uv = me.uv_layers.new()
    for poly in me.polygons:
        for li in poly.loop_indices:
            v = me.vertices[me.loops[li].vertex_index].co
            uv.data[li].uv = (v.x / w, 1 + v.y / h)
    ob = bpy.data.objects.new('board', me); sc.collection.objects.link(ob)
    m_top = mat('top', (1, 1, 1), image=tex_paths['top'])
    m_bot = mat('bottom', (1, 1, 1), image=tex_paths['bottom'])
    m_fr4 = mat('fr4', (0.55, 0.50, 0.32), rough=0.8)
    for m in (m_top, m_bot, m_fr4):
        me.materials.append(m)
    for poly in me.polygons:
        poly.material_index = 0 if poly.normal.z > 0.5 else 1 if poly.normal.z < -0.5 else 2

    M_ = {'ic': mat('ic', (0.03, 0.03, 0.03), rough=0.45), 'res': mat('res', (0.02, 0.02, 0.02), rough=0.5),
          'cap': mat('cap', (0.55, 0.42, 0.28), rough=0.55), 'xtal': mat('xtal', (0.75, 0.75, 0.73), metal=1, rough=0.3),
          'jst': mat('jst', (0.92, 0.89, 0.80), rough=0.6), 'tin': mat('tin', (0.82, 0.82, 0.80), metal=1, rough=0.25),
          'hole': mat('hole', (0.05, 0.05, 0.05)), 'diode': mat('diode', (0.03, 0.03, 0.03), rough=0.45), 'band': mat('band', (0.7, 0.7, 0.7), rough=0.4)}

    def box(name, x0, y0, x1, y1, z0, z1, m):
        bpy.ops.mesh.primitive_cube_add(size=1, location=((x0 + x1) / 2, -(y0 + y1) / 2, THICK + (z0 + z1) / 2))
        o = bpy.context.active_object
        o.name = name
        o.scale = (abs(x1 - x0), abs(y1 - y0), z1 - z0)
        o.data.materials.append(m)
        bev = o.modifiers.new('bev', 'BEVEL'); bev.width = min(0.04, (z1 - z0) / 4); bev.segments = 2
        return o

    for p in parts:
        hgt, kind, _ = BODY[p['name']]
        x0, y0, x1, y1 = p['bb']
        vert = abs(p['rot']) % 180 == 90
        if kind in ('res', 'cap'):
            # 0402 body 1.0 x 0.5 mm with 0.25 mm tinned ends (along the pad axis)
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            L, Wd = 1.0, 0.5
            hx, hy = (Wd / 2, L / 2) if vert else (L / 2, Wd / 2)
            box(p['ref'], cx - hx, cy - hy, cx + hx, cy + hy, 0.02, hgt, M_[kind])
            for s in (-1, 1):
                if vert:
                    box(p['ref'] + 'e', cx - hx - 0.005, cy + s * (L / 2 - 0.125) - 0.13, cx + hx + 0.005, cy + s * (L / 2 - 0.125) + 0.13, 0.015, hgt + 0.005, M_['tin'])
                else:
                    box(p['ref'] + 'e', cx + s * (L / 2 - 0.125) - 0.13, cy - hy - 0.005, cx + s * (L / 2 - 0.125) + 0.13, cy + hy + 0.005, 0.015, hgt + 0.005, M_['tin'])
            continue
        inset = 0.05
        if kind == 'jst':
            # body on the fab outline; mating opening on the side away from the four signal pads; tin side tabs
            sig = [q for q in p['pads'] if q[4] in ('1', '2', '3', '4')]
            sx = sum(q[0] for q in sig) / len(sig)
            box(p['ref'], x0, y0 + 0.3, x1, y1 - 0.3, 0.0, hgt, M_['jst'])
            front_right = sx < (x0 + x1) / 2
            fx = x1 if front_right else x0
            d = -0.6 if front_right else 0.6
            box(p['ref'] + 'o', min(fx, fx + d), y0 + 1.2, max(fx, fx + d) + (0.01 if front_right else -0.01), y1 - 1.2, 0.5, hgt - 0.45, M_['hole'])
            for q in p['pads']:
                x, y, sw, sh = q[0], q[1], q[2], q[3]
                box(p['ref'] + 'p' + q[4], x - sw / 2 * 0.8, y - sh / 2 * 0.8, x + sw / 2 * 0.8, y + sh / 2 * 0.8, 0.0, 0.12 if q[4] in '1234' else 0.9, M_['tin'])
            continue
        box(p['ref'], x0 + inset, y0 + inset, x1 - inset, y1 - inset, 0.05 if kind != 'ic' or 'LGA' in p['name'] or 'WSON' in p['name'] else 0.1, hgt, M_[kind])
        if kind == 'diode':
            # cathode band at the pad 1 end
            p1 = [q for q in p['pads'] if q[4] == '1'][0]
            bx = x0 + 0.35 if p1[0] < (x0 + x1) / 2 else x1 - 0.55
            box(p['ref'] + 'b', bx, y0 + inset, bx + 0.2, y1 - inset, hgt - 0.01, hgt + 0.005, M_['band'])
        if p['name'].startswith(('SOT', 'D_SOD')):
            # gull-wing leads: thin tin strips from the body to the pad centre
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            for q in p['pads']:
                x, y = q[0], q[1]
                lw = 0.2 if p['name'].startswith('SOT') else 0.3
                if abs(x - cx) > abs(y - cy):
                    box(p['ref'] + 'l' + q[4], min(x, cx), y - lw / 2, max(x, cx), y + lw / 2, 0.0, 0.12, M_['tin'])
                else:
                    box(p['ref'] + 'l' + q[4], x - lw / 2, min(y, cy), x + lw / 2, max(y, cy), 0.0, 0.12, M_['tin'])
        if 'LGA' in p['name']:
            # pin-1 dot (DS Fig 1-6: pin 1 at the corner of the pin-1 pad)
            p1 = [q for q in p['pads'] if q[4] == '1'][0]
            bpy.ops.mesh.primitive_cylinder_add(radius=0.18, depth=0.02, location=(p1[0] + (0.5 if p1[0] < (x0 + x1) / 2 else -0.5), -(p1[1] + (0.45 if p1[1] < (y0 + y1) / 2 else -0.45)), THICK + hgt + 0.005))
            bpy.context.active_object.data.materials.append(M_['band'])

    # world, lights
    world = bpy.data.worlds.new('w'); sc.world = world; world.use_nodes = True
    world.node_tree.nodes['Background'].inputs['Color'].default_value = (0.92, 0.93, 0.95, 1)
    world.node_tree.nodes['Background'].inputs['Strength'].default_value = 0.6
    for loc, e, s in [((w * 0.2, -h * 0.1 + 25, 40), 1400, 30), ((w + 30, -h - 20, 25), 700, 25), ((-25, -h / 2, 15), 300, 20)]:
        ld = bpy.data.lights.new('l', 'AREA'); ld.energy = e; ld.size = s
        lo = bpy.data.objects.new('l', ld); lo.location = loc; sc.collection.objects.link(lo)
        tr = lo.constraints.new('TRACK_TO'); tgt = bpy.data.objects.get('tgt')
        if tgt is None:
            tgt = bpy.data.objects.new('tgt', None); tgt.location = (w / 2, -h / 2, THICK); sc.collection.objects.link(tgt)
        tr.target = tgt
    # ground plane with a 1 mm grid would distract; plain light floor
    bpy.ops.mesh.primitive_plane_add(size=400, location=(w / 2, -h / 2, -0.001))
    bpy.context.active_object.data.materials.append(mat('floor', (0.85, 0.86, 0.88), rough=0.9))

    sc.render.engine = 'CYCLES'
    sc.cycles.device = 'CPU'
    sc.cycles.samples = 96
    sc.cycles.use_denoising = True
    sc.render.resolution_x, sc.render.resolution_y = 1600, 1200
    sc.view_settings.view_transform = 'AgX' if 'AgX' in [v.identifier for v in sc.view_settings.bl_rna.properties['view_transform'].enum_items] else 'Filmic'
    return sc


def camera(sc, name, loc, ortho=None):
    import bpy
    cd = bpy.data.cameras.new(name)
    if ortho:
        cd.type = 'ORTHO'; cd.ortho_scale = ortho
    else:
        cd.lens = 120
    co = bpy.data.objects.new(name, cd); co.location = loc; sc.collection.objects.link(co)
    tr = co.constraints.new('TRACK_TO'); tr.target = bpy.data.objects['tgt']
    sc.camera = co
    return co


def prepare():
    """Stage 1 (pcbnew): textures and part list. pcbnew and bpy cannot share a process (TBB symbol clash, 2026-12-16)."""
    import pcbnew
    from PIL import Image
    os.makedirs(OUT, exist_ok=True)
    b = pcbnew.LoadBoard(PCB)
    e = b.GetBoardEdgesBoundingBox()
    x0, y0, x1, y1 = M(e.GetLeft()), M(e.GetTop()), M(e.GetRight()), M(e.GetBottom())
    # the edge line is 0.1 mm wide (outline at its centre): textures and mesh use the centre line
    x0, y0, x1, y1 = x0 + 0.05, y0 + 0.05, x1 - 0.05, y1 - 0.05
    w, h = x1 - x0, y1 - y0
    paths = {}
    for k, im in textures(b, x0, y0, w, h).items():
        paths[k] = os.path.join(OUT, f'_tex_{k}.png')
        im.convert('RGB').save(paths[k])
    data = dict(w=w, h=h, tex=paths, parts=footprints(b, x0, y0))
    path = os.path.join(OUT, '_scene.json')
    json.dump(data, open(path, 'w'))
    return path


def render(path, only):
    import bpy
    d = json.load(open(path))
    w, h = d['w'], d['h']
    sc = build_scene(d['tex'], d['parts'], w, h)
    cx, cy = w / 2, -h / 2
    views = [('iso', (cx + 38, cy - 52, 46), None), ('top', (cx, cy - 0.001, 80), 17.5),
             ('side', (cx + 70, cy - 8, 6), None), ('bottom', (cx - 30, cy - 45, -48), None)]
    for name, loc, ortho in views:
        if only and name not in only:
            continue
        camera(sc, name, loc, ortho)
        bpy.data.objects['Plane'].hide_render = name == 'bottom'
        sc.render.filepath = os.path.join(OUT, f'bno085_qt_3d_{name}.png')
        bpy.ops.render.render(write_still=True)
        print('rendered', name, flush=True)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, 'bno085_qt_3d.blend'))


if __name__ == '__main__':
    if len(sys.argv) > 2 and sys.argv[1] == '--render':
        render(sys.argv[2], sys.argv[3].split(',') if len(sys.argv) > 3 else None)
    else:
        p = prepare()
        subprocess.run([sys.executable, __file__, '--render', p] + sys.argv[1:2], check=True)
