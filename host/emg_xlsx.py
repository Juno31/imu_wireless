"""Excel copy of a recording's EMG file, with a chart: <emg>.xlsx next to <emg>.csv.

    python emg_xlsx.py <trial folder | data folder | <emg>.csv> ... [--force]

The user asked (2026-12-11): "for emg_raw_resampled, always create with an XY scatter chart with straight lines and no
markers titled Raw EMG Signals on the emg_raw_resampled worksheet". emg_raw_resampled is the EMG file name set in
Settings (Delsys EMG, File name), and the EMG is written as CSV, which holds neither worksheets nor charts. So after
every recording with EMG the server also writes <emg>.xlsx:
  - one worksheet, named like the file (<emg>; Excel allows at most 31 characters in a sheet name, so a longer name is
    cut to 31), holding the CSV's header and rows unchanged (numbers as numbers, the same text as in the CSV);
  - on that worksheet, beside the data, one XY scatter chart "Raw EMG Signals" of the type Excel calls "Scatter with
    Straight Lines": scatterStyle lineMarker, every series with marker none and smooth 0 (ECMA-376 Part 1, 21.2.2.165
    scatterStyle, 21.2.2.32 marker / 21.2.2.198 symbol, 21.2.2.194 smooth). One series per EMG column (<name>_emg), x =
    t_s (the sample column when t_s is empty: no sample rate was known), y = the column; the series take their names
    from the header cells.
The CSV stays as it is (rule 4): Review, MVC and the sync tools read the CSV, the .xlsx is only a copy to look at.

Written with the standard library only (zipfile + XML text, like participants.py), so no new package. The chart has no
cached values: Excel and LibreOffice draw it from the cells when the file opens.

Limit: a worksheet has at most 1,048,576 rows (Microsoft, "Excel specifications and limits", Worksheet and workbook
specifications), so at most 1,048,575 samples, which is 524 s of EMG at 2000 Hz. A longer recording gets no .xlsx (a
line in the log says so) instead of a cut copy.
"""
import csv
import json
import math
import os
import sys
import time
import zipfile
from xml.sax.saxutils import escape

MAX_ROWS = 1048576                 # rows per worksheet (Microsoft, Excel specifications and limits)
SHEET_NAME_MAX = 31                # characters in a sheet name (same source)
TITLE = "Raw EMG Signals"
# Line colours: the accent colours of Excel's default Office theme (2013 and later), then darker variants of them, so
# 16 EMG columns (Settings, EMG columns: all 16 slots) still get distinct colours.
COLORS = ["4472C4", "ED7D31", "A5A5A5", "FFC000", "5B9BD5", "70AD47", "264478", "9E480E",
          "636363", "997300", "255E91", "43682B", "698ED0", "F1975A", "B7B7B7", "FFCD33"]
LINE_W = 9525                      # line width in EMU (12700 EMU = 1 pt): 0.75 pt, thin, because EMG lines are dense

NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_PKG_R = "http://schemas.openxmlformats.org/package/2006/relationships"
NS_C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_XDR = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
CT = "application/vnd.openxmlformats-officedocument."


def col_letter(i):
    """0 -> A, 25 -> Z, 26 -> AA."""
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def sheet_name(base):
    """The worksheet's name: the file name without .csv, at most 31 characters. The EMG file name allows only letters,
    digits and _ - . (delsys.file_base), none of which Excel forbids in a sheet name."""
    return (base or "emg")[:SHEET_NAME_MAX]


def _num(v):
    """The CSV text if it is a finite number (written as it is, so the cell holds the CSV's value), else None."""
    v = v.strip()
    if not v:
        return None
    try:
        f = float(v)
    except ValueError:
        return None
    return v if math.isfinite(f) else None


def _chart_xml(sheet, header, x_col, y_cols, last_row):
    ref = lambda c: f"'{sheet}'!${col_letter(c)}$2:${col_letter(c)}${last_row}"   # noqa: E731
    ser = []
    for k, c in enumerate(y_cols):
        ser.append(
            f'<c:ser><c:idx val="{k}"/><c:order val="{k}"/>'
            f'<c:tx><c:strRef><c:f>\'{sheet}\'!${col_letter(c)}$1</c:f>'
            f'<c:strCache><c:ptCount val="1"/><c:pt idx="0"><c:v>{escape(header[c])}</c:v></c:pt></c:strCache>'
            f'</c:strRef></c:tx>'
            f'<c:spPr><a:ln w="{LINE_W}" cap="rnd"><a:solidFill><a:srgbClr val="{COLORS[k % len(COLORS)]}"/>'
            f'</a:solidFill><a:round/></a:ln></c:spPr>'
            f'<c:marker><c:symbol val="none"/></c:marker>'
            f'<c:xVal><c:numRef><c:f>{ref(x_col)}</c:f></c:numRef></c:xVal>'
            f'<c:yVal><c:numRef><c:f>{ref(c)}</c:f></c:numRef></c:yVal>'
            f'<c:smooth val="0"/></c:ser>')

    def title(text, size=None):
        sz = f' sz="{size}"' if size else ""
        return (f'<c:title><c:tx><c:rich><a:bodyPr/><a:p><a:pPr><a:defRPr{sz} b="1"/></a:pPr>'
                f'<a:r><a:rPr lang="en-US"{sz} b="1"/><a:t>{escape(text)}</a:t></a:r></a:p></c:rich></c:tx>'
                f'<c:overlay val="0"/></c:title>')

    x_title = "t_s (s)" if header[x_col] == "t_s" else header[x_col]
    axes = (f'<c:valAx><c:axId val="500000001"/><c:scaling><c:orientation val="minMax"/></c:scaling>'
            f'<c:delete val="0"/><c:axPos val="b"/>{title(x_title, 1000)}<c:numFmt formatCode="General" sourceLinked="1"/>'
            f'<c:majorTickMark val="out"/><c:minorTickMark val="none"/><c:tickLblPos val="low"/>'
            f'<c:crossAx val="500000002"/><c:crosses val="autoZero"/><c:crossBetween val="midCat"/></c:valAx>'
            f'<c:valAx><c:axId val="500000002"/><c:scaling><c:orientation val="minMax"/></c:scaling>'
            f'<c:delete val="0"/><c:axPos val="l"/><c:majorGridlines/>{title("EMG (V)", 1000)}'
            f'<c:numFmt formatCode="General" sourceLinked="1"/><c:majorTickMark val="out"/>'
            f'<c:minorTickMark val="none"/><c:tickLblPos val="low"/><c:crossAx val="500000001"/>'
            f'<c:crosses val="autoZero"/><c:crossBetween val="midCat"/></c:valAx>')
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<c:chartSpace xmlns:c="{NS_C}" xmlns:a="{NS_A}" xmlns:r="{NS_R}">'
            f'<c:roundedCorners val="0"/><c:chart>{title(TITLE, 1400)}<c:autoTitleDeleted val="0"/><c:plotArea>'
            f'<c:layout/><c:scatterChart><c:scatterStyle val="lineMarker"/><c:varyColors val="0"/>{"".join(ser)}'
            f'<c:axId val="500000001"/><c:axId val="500000002"/></c:scatterChart>{axes}</c:plotArea>'
            f'<c:legend><c:legendPos val="r"/><c:overlay val="0"/></c:legend><c:plotVisOnly val="1"/>'
            f'<c:dispBlanksAs val="gap"/></c:chart></c:chartSpace>')


def _drawing_xml(first_col):
    """The chart's place: from the second column right of the data, row 2, 18 columns wide and 30 rows high."""
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<xdr:wsDr xmlns:xdr="{NS_XDR}" xmlns:a="{NS_A}"><xdr:twoCellAnchor>'
            f'<xdr:from><xdr:col>{first_col}</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>1</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>'
            f'<xdr:to><xdr:col>{first_col + 18}</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>31</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:to>'
            f'<xdr:graphicFrame macro=""><xdr:nvGraphicFramePr><xdr:cNvPr id="2" name="{TITLE}"/><xdr:cNvGraphicFramePr/>'
            f'</xdr:nvGraphicFramePr><xdr:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/></xdr:xfrm>'
            f'<a:graphic><a:graphicData uri="{NS_C}"><c:chart xmlns:c="{NS_C}" xmlns:r="{NS_R}" r:id="rId1"/>'
            f'</a:graphicData></a:graphic></xdr:graphicFrame><xdr:clientData/></xdr:twoCellAnchor></xdr:wsDr>')


def write(csv_path, out=None):
    """Write <emg>.xlsx for one EMG CSV. Returns a dict: ok, file, rows, series, seconds; or ok False with skipped.
    The file appears only when complete (written to a temporary name, then renamed)."""
    t0 = time.time()
    base = os.path.splitext(os.path.basename(csv_path))[0]
    out = out or os.path.splitext(csv_path)[0] + ".xlsx"
    with open(csv_path, newline="") as f:
        n = sum(1 for _ in f)                              # lines, header included
    if n < 2:
        return {"ok": False, "skipped": "no samples in the CSV", "file": None}
    if n > MAX_ROWS:
        return {"ok": False, "file": None,
                "skipped": f"{n - 1} samples, more than an Excel worksheet holds ({MAX_ROWS - 1})"}
    sheet = sheet_name(base)
    with open(csv_path, newline="") as f:
        rd = csv.reader(f)
        header = next(rd)
        ncol = len(header)
        y_cols = [i for i, h in enumerate(header) if h.endswith("_emg")]
        if not y_cols:                                       # not a TrialWriter EMG file: every column but sample / t_s
            y_cols = [i for i, h in enumerate(header) if h not in ("sample", "t_s")]
        x_col = header.index("t_s") if "t_s" in header else 0
        letters = [col_letter(i) for i in range(ncol)]
        tmp = out + ".part"
        rows = 0
        t_empty = True
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
            with z.open("xl/worksheets/sheet1.xml", "w", force_zip64=True) as zs:
                head = "".join(f'<c r="{letters[i]}1" t="inlineStr"><is><t>{escape(h)}</t></is></c>'
                               for i, h in enumerate(header))
                zs.write((f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                          f'<worksheet xmlns="{NS_MAIN}" xmlns:r="{NS_R}">'
                          f'<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" '
                          f'activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
                          f'<sheetFormatPr defaultRowHeight="15"/><sheetData><row r="1">{head}</row>').encode())
                buf = []
                r = 1
                for row in rd:
                    r += 1
                    cells = []
                    for i, v in enumerate(row[:ncol]):
                        v = _num(v)
                        if v is not None:
                            cells.append(f'<c r="{letters[i]}{r}"><v>{v}</v></c>')
                            if i == x_col:
                                t_empty = False
                    buf.append(f'<row r="{r}">{"".join(cells)}</row>')
                    if len(buf) >= 4096:
                        zs.write("".join(buf).encode())
                        buf = []
                zs.write(("".join(buf) + '</sheetData><drawing r:id="rId1"/></worksheet>').encode())
                rows = r - 1
            if t_empty and x_col != 0:                       # t_s left empty (no sample rate known): x = sample
                x_col = 0
            z.writestr("xl/charts/chart1.xml", _chart_xml(sheet, header, x_col, y_cols, rows + 1))
            z.writestr("xl/drawings/drawing1.xml", _drawing_xml(ncol + 1))
            z.writestr("[Content_Types].xml",
                       f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                       f'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                       f'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                       f'<Default Extension="xml" ContentType="application/xml"/>'
                       f'<Override PartName="/xl/workbook.xml" ContentType="{CT}spreadsheetml.sheet.main+xml"/>'
                       f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{CT}spreadsheetml.worksheet+xml"/>'
                       f'<Override PartName="/xl/styles.xml" ContentType="{CT}spreadsheetml.styles+xml"/>'
                       f'<Override PartName="/xl/drawings/drawing1.xml" ContentType="{CT}drawing+xml"/>'
                       f'<Override PartName="/xl/charts/chart1.xml" ContentType="{CT}drawingml.chart+xml"/>'
                       f'</Types>')
            z.writestr("_rels/.rels",
                       f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="{NS_PKG_R}">'
                       f'<Relationship Id="rId1" Type="{REL}officeDocument" Target="xl/workbook.xml"/></Relationships>')
            z.writestr("xl/workbook.xml",
                       f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                       f'<workbook xmlns="{NS_MAIN}" xmlns:r="{NS_R}"><sheets>'
                       f'<sheet name="{escape(sheet)}" sheetId="1" r:id="rId1"/></sheets></workbook>')
            z.writestr("xl/_rels/workbook.xml.rels",
                       f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="{NS_PKG_R}">'
                       f'<Relationship Id="rId1" Type="{REL}worksheet" Target="worksheets/sheet1.xml"/>'
                       f'<Relationship Id="rId2" Type="{REL}styles" Target="styles.xml"/></Relationships>')
            z.writestr("xl/worksheets/_rels/sheet1.xml.rels",
                       f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="{NS_PKG_R}">'
                       f'<Relationship Id="rId1" Type="{REL}drawing" Target="../drawings/drawing1.xml"/></Relationships>')
            z.writestr("xl/drawings/_rels/drawing1.xml.rels",
                       f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="{NS_PKG_R}">'
                       f'<Relationship Id="rId1" Type="{REL}chart" Target="../charts/chart1.xml"/></Relationships>')
            z.writestr("xl/styles.xml",
                       f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<styleSheet xmlns="{NS_MAIN}">'
                       f'<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
                       f'<fills count="2"><fill><patternFill patternType="none"/></fill>'
                       f'<fill><patternFill patternType="gray125"/></fill></fills>'
                       f'<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
                       f'<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
                       f'<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs>'
                       f'<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
                       f'</styleSheet>')
    os.replace(tmp, out)
    return {"ok": True, "file": os.path.basename(out), "sheet": sheet, "rows": rows, "series": len(y_cols),
            "seconds": round(time.time() - t0, 2)}


def emg_csv_of(folder):
    """The EMG CSV of a trial folder, from emg.json's files (the name set in Settings when it was recorded)."""
    p = os.path.join(folder, "emg.json")
    if not os.path.isfile(p):
        return None
    try:
        with open(p, encoding="utf-8") as f:
            name = (json.load(f).get("files") or {}).get("emg")
    except (OSError, ValueError):
        return None
    path = os.path.join(folder, name) if name else None
    return path if path and os.path.isfile(path) else None


def main(argv):
    force = "--force" in argv
    targets = [a for a in argv if a != "--force"]
    if not targets:
        print(__doc__.split("\n\n")[1])
        return 2
    csvs = []
    for t in targets:
        if os.path.isfile(t):
            csvs.append(t)
            continue
        for d, _dirs, _files in os.walk(t):
            c = emg_csv_of(d)
            if c:
                csvs.append(c)
    for c in sorted(csvs):
        x = os.path.splitext(c)[0] + ".xlsx"
        if os.path.exists(x) and not force:
            print(f"have  {x}")
            continue
        r = write(c)
        print(f"wrote {x}: {r['rows']} rows, {r['series']} series, {r['seconds']} s" if r["ok"]
              else f"skip  {c}: {r['skipped']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
