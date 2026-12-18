"""Build bno085_qt.kicad_pcb from design.py with the KiCad 7 Python API, route it with Freerouting, pour GND.

    python3 gen_pcb.py place                 placement + nets + outline only -> bno085_qt.kicad_pcb (unrouted)
    python3 gen_pcb.py route <freerouting.jar>   place, export DSN, autoroute, import SES, pour zones, save
    python3 gen_pcb.py zones                 refill zones of the saved board (after a hand edit)

Design rules (lab choice, inside the published standard 2-layer limits of common fabs; check with the fab):
track 0.15 mm, clearance 0.15 mm, via 0.3 mm drill / 0.6 mm pad, 1.6 mm FR-4, 2 layers.
"""
import os, subprocess, sys
import pcbnew
from design import P, NC, HOLES, HOLE_FP, BRD_W, BRD_H, CORNER_R, KL, LOCAL, REV, nets

# silkscreen labels (text, x, y, size, side); bottom text is mirrored
SILK = [('BNO085 0x4A', 10.8, 10.9, 0.6, 'B'), (f'SID Lab r{REV}', 10.8, 11.7, 0.6, 'B')]   # free bottom area (2026-12-16 render)

HERE = os.path.dirname(os.path.abspath(__file__))
OX, OY = 100.0, 100.0                          # board origin on the KiCad page (mm)
MM = pcbnew.FromMM
TRACK, CLEAR, VIA_D, VIA_DRILL = 0.15, 0.15, 0.6, 0.3


def V(x, y):
    return pcbnew.VECTOR2I(MM(OX + x), MM(OY + y))


def load_fp(spec):
    lib, name = spec.split(':')
    path = os.path.join(HERE, LOCAL + '.pretty') if lib == LOCAL else os.path.join(KL, lib + '.pretty')
    fp = pcbnew.FootprintLoad(path, name)
    if fp is None:
        raise SystemExit(f'footprint not found: {spec}')
    return fp


def build():
    b = pcbnew.BOARD()
    ds = b.GetDesignSettings()
    ds.SetCopperLayerCount(2)
    ds.m_TrackMinWidth = MM(TRACK)
    ds.m_MinClearance = MM(CLEAR)
    ds.m_ViasMinSize = MM(VIA_D)
    ds.m_MinThroughDrill = MM(VIA_DRILL)
    ds.m_HoleClearance = MM(0.25)
    ds.m_CopperEdgeClearance = MM(0.25)            # J1 mounting pads end 0.28 mm from the edge (J1 x in design.py)
    nc = ds.m_NetSettings.m_DefaultNetClass
    nc.SetClearance(MM(CLEAR)); nc.SetTrackWidth(MM(TRACK)); nc.SetViaDiameter(MM(VIA_D)); nc.SetViaDrill(MM(VIA_DRILL))
    ds.SetBoardThickness(MM(1.6))
    ds.SetAuxOrigin(V(0, BRD_H))                   # placement / drill origin = bottom-left board corner
    ds.SetGridOrigin(V(0, BRD_H))

    netinfo = {}
    for name in sorted(nets()):
        ni = pcbnew.NETINFO_ITEM(b, name)
        b.Add(ni)
        netinfo[name] = ni

    # rounded-rectangle outline
    r = CORNER_R
    segs = [((r, 0), (BRD_W - r, 0)), ((BRD_W, r), (BRD_W, BRD_H - r)), ((BRD_W - r, BRD_H), (r, BRD_H)), ((0, BRD_H - r), (0, r))]
    for (a, c) in segs:
        s = pcbnew.PCB_SHAPE(b); s.SetShape(pcbnew.SHAPE_T_SEGMENT); s.SetLayer(pcbnew.Edge_Cuts)
        s.SetStart(V(*a)); s.SetEnd(V(*c)); s.SetWidth(MM(0.1)); b.Add(s)
    for (cx, cy, sx, sy) in [(r, r, 0, r), (BRD_W - r, r, BRD_W - r, 0), (BRD_W - r, BRD_H - r, BRD_W, BRD_H - r), (r, BRD_H - r, r, BRD_H)]:
        s = pcbnew.PCB_SHAPE(b); s.SetShape(pcbnew.SHAPE_T_ARC); s.SetLayer(pcbnew.Edge_Cuts)
        s.SetCenter(V(cx, cy)); s.SetStart(V(sx, sy)); s.SetArcAngleAndEnd(pcbnew.EDA_ANGLE(90, pcbnew.DEGREES_T), True)
        s.SetWidth(MM(0.1)); b.Add(s)

    for i, (x, y) in enumerate(HOLES):
        fp = load_fp(HOLE_FP); fp.SetFPID(pcbnew.LIB_ID(*HOLE_FP.split(':'))); fp.SetReference(f'H{i + 1}'); fp.SetPosition(V(x, y)); b.Add(fp)

    for ref, (val, _sym, fps, mpn, pins, (x, y, rot, side)) in P.items():
        fp = load_fp(fps)
        fp.SetFPID(pcbnew.LIB_ID(*fps.split(':')))
        fp.SetReference(ref); fp.SetValue(val)
        b.Add(fp)
        fp.SetPosition(V(x, y))
        if side == 'B':
            fp.Flip(V(x, y), False)
        fp.SetOrientationDegrees(rot)
        fp.SetProperty('MPN', mpn)
        for pad in fp.Pads():
            num = pad.GetNumber()
            if num in pins:
                pad.SetNet(netinfo[pins[num]])
            elif num and num not in NC.get(ref, []):
                raise SystemExit(f'{ref} pad {num} has no net and is not marked NC')
        # small reference text on the fab layer only; silk keeps a few labels (below)
        fp.Reference().SetVisible(False)
        fp.Value().SetVisible(False)

    # keep-out inside the BNO085 pad ring (top copper and vias): no track, via or pour under the package body, so
    # nothing but the 28 pads touches its underside (design choice; the Bosch mounting guide the data sheet cites in
    # 7.3 was not read)
    cx, cy = P['U1'][5][0], P['U1'][5][1]
    k = pcbnew.ZONE(b); k.SetIsRuleArea(True); k.SetLayer(pcbnew.F_Cu)
    k.SetDoNotAllowTracks(True); k.SetDoNotAllowVias(True); k.SetDoNotAllowCopperPour(True); k.SetDoNotAllowPads(False); k.SetDoNotAllowFootprints(False)
    ol = k.Outline(); ol.NewOutline()
    for (x, y) in [(-1.9, -1.1), (1.9, -1.1), (1.9, 1.1), (-1.9, 1.1)]:
        ol.Append(MM(OX + cx + x), MM(OY + cy + y))
    b.Add(k)

    # silkscreen labels (top): name, socket pinout, address jumper, revision
    def txt(t, x, y, size=0.7, layer=pcbnew.F_SilkS, mirror=False):
        s = pcbnew.PCB_TEXT(b); s.SetText(t); s.SetPosition(V(x, y)); s.SetLayer(layer)
        s.SetTextSize(pcbnew.VECTOR2I(MM(size), MM(size))); s.SetTextThickness(MM(size * 0.15))
        if mirror:
            s.SetMirrored(True)
        b.Add(s)
    for (t, x, y, size, layer) in SILK:
        txt(t, x, y, size, pcbnew.B_SilkS if layer == 'B' else pcbnew.F_SilkS, layer == 'B')
    return b, netinfo


# GND stitching vias joining the two pours (candidates in open copper; any that break a rule are dropped by drc_clean)
# candidates on a 1.4 mm grid inside the outline; any that break a rule are dropped by drc_clean
STITCH = [(0.7 + 1.4 * i, 0.7 + 1.4 * j) for i in range(int((BRD_W - 1.0) / 1.4) + 1) for j in range(int((BRD_H - 1.0) / 1.4) + 1)] + [(0.8, 8.85)]


def add_stitching(b, netinfo):
    vias = []
    for (x, y) in STITCH:
        d = pcbnew.PCB_VIA(b); d.SetNet(netinfo['GND']); d.SetPosition(V(x, y))
        d.SetWidth(MM(VIA_D)); d.SetDrill(MM(VIA_DRILL)); d.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu); b.Add(d)
        vias.append(d)
    return vias


def drc_errors(b, path):
    import re
    pcbnew.WriteDRCReport(b, path, pcbnew.EDA_UNITS_MILLIMETRES, True)
    return [bl for bl in re.split(r'\n(?=\[)', open(path).read())[1:] if 'Severity: error' in bl]


def drc_clean(b, vias):
    """Remove stitching vias that DRC flags (clearance to tracks / pads)."""
    rpt = os.path.join(HERE, 'build', 'drc_stitch.rpt')
    for d in vias:
        p = d.GetPosition()
        tag = f'({pcbnew.ToMM(p.x):.4f} mm, {pcbnew.ToMM(p.y):.4f} mm)'
        if any(tag in e for e in drc_errors(b, rpt)):
            b.Remove(d)
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())


def add_zones(b, netinfo):
    r = 0.4
    for layer in (pcbnew.F_Cu, pcbnew.B_Cu):
        z = pcbnew.ZONE(b)
        z.SetLayer(layer); z.SetNet(netinfo['GND'])
        z.SetLocalClearance(MM(0.2)); z.SetMinThickness(MM(0.2))
        z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)          # solid: reflow assembly (the LGA needs it anyway)
        z.SetThermalReliefGap(MM(0.2)); z.SetThermalReliefSpokeWidth(MM(0.25))
        z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
        z.SetIsFilled(False)
        ol = z.Outline(); ol.NewOutline()
        for (x, y) in [(r, r), (BRD_W - r, r), (BRD_W - r, BRD_H - r), (r, BRD_H - r)]:
            ol.Append(MM(OX + x), MM(OY + y))
        b.Add(z)
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())


def save(b, name='bno085_qt.kicad_pcb'):
    p = os.path.join(HERE, name)
    b.Save(p)
    return p


def import_ses(b, ses):
    """Add the wires and vias of a Freerouting session file (KiCad 7's ImportSpecctraSES needs the editor frame)."""
    import re
    txt = open(ses).read()
    m = re.search(r'\(resolution (\w+) (\d+)\)', txt)
    unit, res = m.group(1), int(m.group(2))
    k = {'um': 1e-3, 'mm': 1.0, 'mil': 0.0254}[unit] / res          # file units -> mm
    nets = {n.GetNetname(): n for n in b.GetNetInfo().NetsByName().values()}
    layer = {'F.Cu': pcbnew.F_Cu, 'B.Cu': pcbnew.B_Cu}
    body = txt[txt.index('(network_out'):]
    for nm in re.finditer(r'\(net ("[^"]+"|\S+)(.*?)\n      \)', body, re.S):
        name, blk = nm.group(1).strip('"'), nm.group(2)
        net = nets[name]
        for w in re.finditer(r'\(path (\S+) (\d+)\s+([-\d.\s]+)\)', blk):
            lay, width = layer[w.group(1)], int(w.group(2)) * k
            v = [float(t) for t in w.group(3).split()]
            pts = [(v[i] * k, -v[i + 1] * k) for i in range(0, len(v), 2)]
            for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
                t = pcbnew.PCB_TRACK(b); t.SetLayer(lay); t.SetNet(net); t.SetWidth(MM(width))
                t.SetStart(pcbnew.VECTOR2I(MM(x0), MM(y0))); t.SetEnd(pcbnew.VECTOR2I(MM(x1), MM(y1))); b.Add(t)
        for vm in re.finditer(r'\(via "?([^"\s]+)"? (-?\d+) (-?\d+)', blk):
            d = pcbnew.PCB_VIA(b); d.SetNet(net)
            d.SetPosition(pcbnew.VECTOR2I(MM(float(vm.group(2)) * k), MM(-float(vm.group(3)) * k)))
            d.SetWidth(MM(VIA_D)); d.SetDrill(MM(VIA_DRILL)); d.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu); b.Add(d)


def drc_summary(b, path):
    import re
    pcbnew.WriteDRCReport(b, path, pcbnew.EDA_UNITS_MILLIMETRES, True)
    txt = open(path).read()
    errs = [bl for bl in re.split(r'\n(?=\[)', txt)[1:] if 'Severity: error' in bl and not bl.startswith('[unconnected')]
    unc = int(re.search(r'Found (\d+) unconnected pads', txt).group(1))
    return len(errs), unc


def route_once(jar):
    b, ni = build()
    p = save(b)
    b = pcbnew.LoadBoard(p)
    # the router works with 0.155 mm clearance, so widening its necked tracks to 0.15 mm below does not bring a gap
    # under the 0.15 mm board rule (2026-12-16: 0.148 mm next to the WSON pad with 0.15; 0.165 left LGA pins unrouted)
    nc = b.GetDesignSettings().m_NetSettings.m_DefaultNetClass
    nc.SetClearance(MM(0.155))
    dsn, ses = os.path.join(HERE, 'build', 'bno085_qt.dsn'), os.path.join(HERE, 'build', 'bno085_qt.ses')
    os.makedirs(os.path.dirname(dsn), exist_ok=True)
    if not pcbnew.ExportSpecctraDSN(b, dsn):
        raise SystemExit('DSN export failed')
    subprocess.run([os.environ.get('JAVA', 'java'), '-Djava.awt.headless=true', '-jar', jar, '-de', dsn, '-do', ses, '-mp', '40', '-da', '--gui.enabled=false'],
                   check=True, timeout=900, capture_output=True)
    import_ses(b, ses)
    nc.SetClearance(MM(CLEAR))
    for t in list(b.GetTracks()):                 # Freerouting necks tracks down at some pads (0.11 mm, under the fab minimum)
        if t.GetClass() == 'PCB_TRACK' and t.GetWidth() < MM(TRACK):
            if t.GetNetname() == 'GND':
                b.Remove(t)                       # GND: the pour connects the pad (DRC checks it is not left unconnected)
            else:
                t.SetWidth(MM(TRACK))
    ni = {n.GetNetname(): n for n in b.GetNetInfo().NetsByName().values()}
    vias = add_stitching(b, ni)
    add_zones(b, ni)
    drc_clean(b, vias)
    return b


def route(jar, attempts=6):
    """Freerouting is not deterministic (multi-threaded); keep the first result that DRC passes with 0 errors and
    0 unconnected pads (2026-12-16: on this board about half the runs leave one pad open or one 0.148 mm gap)."""
    for i in range(attempts):
        b = route_once(jar)
        e, u = drc_summary(b, os.path.join(HERE, 'build', 'drc_route.rpt'))
        print(f'attempt {i + 1}: {e} DRC errors, {u} unconnected pads', flush=True)
        if e == 0 and u == 0:
            save(b)
            print('routed:', len(b.GetTracks()), 'track items')
            return
    save(b)
    raise SystemExit('no clean routing in %d attempts (last one saved)' % attempts)

if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'place'
    if cmd == 'place':
        b, ni = build(); save(b); print('placed', len(P), 'parts')
    elif cmd == 'route':
        route(sys.argv[2])
    elif cmd == 'zones':
        b = pcbnew.LoadBoard(os.path.join(HERE, 'bno085_qt.kicad_pcb'))
        pcbnew.ZONE_FILLER(b).Fill(b.Zones()); save(b)
