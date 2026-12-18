"""Fabrication and review files of the routed board: Gerbers + drill (zip), placement, BOM, schematic PDF, PNG views.

    python3 export_fab.py            (needs kicad-cli 7, cairosvg for the PNG views)
"""
import csv, os, shutil, subprocess, zipfile
from design import P

HERE = os.path.dirname(os.path.abspath(__file__))
PCB, SCH = os.path.join(HERE, 'bno085_qt.kicad_pcb'), os.path.join(HERE, 'bno085_qt.kicad_sch')
OUT = os.path.join(HERE, 'fab')
run = lambda *a: subprocess.run(['kicad-cli', *a], check=True, capture_output=True)

shutil.rmtree(OUT, ignore_errors=True)
g = os.path.join(OUT, 'gerber')
os.makedirs(g)
run('pcb', 'export', 'gerbers', '--layers', 'F.Cu,B.Cu,F.Paste,B.Paste,F.SilkS,B.SilkS,F.Mask,B.Mask,Edge.Cuts',
    '--subtract-soldermask', '-o', g + '/', PCB)
run('pcb', 'export', 'drill', '--format', 'excellon', '--excellon-separate-th', '--generate-map', '--map-format', 'pdf', '-o', g + '/', PCB)
with zipfile.ZipFile(os.path.join(OUT, 'bno085_qt_gerber.zip'), 'w', zipfile.ZIP_DEFLATED) as z:
    for f in sorted(os.listdir(g)):
        z.write(os.path.join(g, f), f)
run('pcb', 'export', 'pos', '--side', 'both', '--format', 'csv', '--units', 'mm', '--use-drill-file-origin', '-o', os.path.join(OUT, 'bno085_qt_pos.csv'), PCB)
# BOM grouped by value + footprint + part
rows = {}
for ref, (val, sym, fp, mpn, pins, pos) in P.items():
    if fp.startswith('TestPoint:') or fp.startswith('Jumper:'):
        continue                                           # bare copper, nothing to buy or place
    rows.setdefault((val, fp.split(':')[1], mpn), []).append(ref)
with open(os.path.join(OUT, 'bno085_qt_bom.csv'), 'w', newline='') as f:
    w = csv.writer(f)
    w.writerow(['Qty', 'References', 'Value', 'Footprint', 'Part'])
    for (val, fp, mpn), refs in sorted(rows.items(), key=lambda kv: kv[1][0]):
        w.writerow([len(refs), ' '.join(sorted(refs, key=lambda r: (r.rstrip('0123456789'), int(r[len(r.rstrip('0123456789')):]) if False else r))), val, fp, mpn])
run('sch', 'export', 'pdf', '-o', os.path.join(HERE, 'bno085_qt_schematic.pdf'), SCH)
try:
    import io
    import cairosvg
    from PIL import Image

    def png(layers, mirror, bg):
        svg = os.path.join(OUT, 'view.svg')
        run('pcb', 'export', 'svg', '--layers', layers, '--page-size-mode', '2', '--exclude-drawing-sheet',
            *(['--mirror'] if mirror else []), '-o', svg, PCB)
        im = Image.open(io.BytesIO(cairosvg.svg2png(url=svg, output_width=1600, background_color=bg))).convert('RGBA')
        os.remove(svg)
        return im
    # kicad-cli draws the bottom copper over the bottom silk whatever the layer order (2026-12-16: labels hidden),
    # so the silk is drawn separately and laid on top
    for name, layers, silk in [('top', 'F.Cu,F.Mask,Edge.Cuts', 'F.SilkS,Edge.Cuts'), ('bottom', 'B.Cu,B.Mask,Edge.Cuts', 'B.SilkS,Edge.Cuts'),
                               ('assembly', 'F.Fab,F.SilkS,Edge.Cuts', None)]:
        im = png(layers, name == 'bottom', 'white')
        if silk:
            im = Image.alpha_composite(im, png(silk, name == 'bottom', None).resize(im.size))
        im.convert('RGB').save(os.path.join(HERE, f'bno085_qt_{name}.png'))
except ImportError:
    print('cairosvg or Pillow missing: no PNG views')
print('written:', OUT)
