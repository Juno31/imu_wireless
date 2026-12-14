"""All participants in one Excel file: data/participants.xlsx, one row per Subject ID.

Step 2 (Session & participant) saves participant.json in the subject folder as before (every trial copies it) and also updates
that subject's row here. The sheet can be opened, sorted and extended in Excel: columns it does not know are kept
when the GUI rewrites the file (cell formatting is not). The first time the file is needed it is built from the
participant.json files already in the data folder.

Plain .xlsx (Office Open XML) written and read with the standard library only (zipfile + xml), so no extra package.

list_participants(root) -> {"items": [...], "file": path, "error": None | text}
upsert(root, subject, data, date) -> None, or an error text (e.g. the file is open in Excel)
participant_data(root, subject) -> what exists for the subject (delete popup)
delete_participant(root, subject) -> moves the subject's folders to data/_deleted/, removes the row
"""
import glob
import json
import os
import re
import time
import xml.etree.ElementTree as ET
import zipfile
from xml.sax.saxutils import escape

import recorder

FILE = "participants.xlsx"

# participant.json key -> column header, in sheet order
COLUMNS = [
    ("subject", "Subject ID"), ("name", "Name"), ("age", "Age (years)"), ("sex", "Sex"), ("height_cm", "Height (cm)"),
    ("weight_kg", "Weight (kg)"), ("bmi", "BMI"), ("waist_cm", "Waist (cm)"), ("hand", "Dominant hand"),
    ("leg", "Dominant leg"), ("group", "Group"), ("activity", "Activity level"), ("low_back_pain", "Low back pain"),
    ("pain_nrs", "Pain today (NRS 0-10)"), ("history", "Medical history"), ("consent", "Consent signed"),
    ("eligible", "Criteria checked"), ("clothing", "Back accessible"), ("trial_notes", "Trial notes"),
    ("first_session", "First session"), ("last_session", "Last session"), ("sessions", "Sessions"),
    ("updated", "Updated"),
]
KEY_OF = {h: k for k, h in COLUMNS}
HEAD_OF = dict(COLUMNS)
BOOL_KEYS = {"consent", "eligible", "clothing"}

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NSR = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NSP = "http://schemas.openxmlformats.org/package/2006/relationships"


def path_of(root):
    return os.path.join(root, FILE)


# ---------------- xlsx I/O ----------------
def _col(n):                       # 0 -> A, 25 -> Z, 26 -> AA
    s = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _col_index(ref):               # "AB12" -> 27
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n - 1


def read_xlsx(path):
    """First sheet -> (headers, rows as lists of str). Strings, numbers and booleans; formulas give their cached value."""
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        shared = []
        if "xl/sharedStrings.xml" in names:
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(f"{{{NS}}}si"):
                shared.append("".join(t.text or "" for t in si.iter(f"{{{NS}}}t")))
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        first = wb.find(f"{{{NS}}}sheets/{{{NS}}}sheet")
        target = "worksheets/sheet1.xml"
        if first is not None and "xl/_rels/workbook.xml.rels" in names:
            rid = first.get(f"{{{NSR}}}id")
            for rel in ET.fromstring(z.read("xl/_rels/workbook.xml.rels")):
                if rel.get("Id") == rid:
                    target = rel.get("Target")
        target = target.lstrip("/")
        sheet = ET.fromstring(z.read(target if target.startswith("xl/") else "xl/" + target))
    grid = []
    for row in sheet.iter(f"{{{NS}}}row"):
        vals = {}
        for c in row.iter(f"{{{NS}}}c"):
            t, v = c.get("t"), c.find(f"{{{NS}}}v")
            if t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter(f"{{{NS}}}t"))
            elif v is None or v.text is None:
                val = ""
            elif t == "s":
                val = shared[int(v.text)]
            elif t == "b":
                val = "yes" if v.text == "1" else "no"
            else:
                val = v.text
                if re.fullmatch(r"-?\d+\.0+", val):
                    val = val.split(".")[0]
            vals[_col_index(c.get("r"))] = val
        if vals:
            grid.append([vals.get(i, "") for i in range(max(vals) + 1)])
    if not grid:
        return [], []
    headers = [h.strip() for h in grid[0]]
    width = len(headers)
    rows = [(r + [""] * width)[:width] for r in grid[1:] if any(str(x).strip() for x in r)]
    return headers, rows


def _cell(ref, val, style=0):
    s = f' s="{style}"' if style else ""
    if val is None or val == "":
        return f'<c r="{ref}"{s}/>' if style else ""
    txt = str(val)
    if re.fullmatch(r"-?(0|[1-9]\d{0,14})(\.\d+)?", txt):
        return f'<c r="{ref}"{s}><v>{txt}</v></c>'
    txt = escape(txt.replace("\r\n", "\n"))
    return f'<c r="{ref}" t="inlineStr"{s}><is><t xml:space="preserve">{txt}</t></is></c>'


def write_xlsx(path, headers, rows):
    """Write one sheet "Participants": bold frozen header row, filter, column widths. Atomic (temp file + replace)."""
    last = _col(len(headers) - 1)
    widths = []
    for i, h in enumerate(headers):
        w = max([len(str(h))] + [len(str(r[i])) for r in rows if i < len(r)])
        widths.append(min(max(w + 2, 8), 50))
    cols = "".join(f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>' for i, w in enumerate(widths))
    body = [f'<row r="1">' + "".join(_cell(f"{_col(i)}1", h, 1) for i, h in enumerate(headers)) + "</row>"]
    for n, r in enumerate(rows, start=2):
        body.append(f'<row r="{n}">' + "".join(_cell(f"{_col(i)}{n}", v) for i, v in enumerate(r)) + "</row>")
    sheet = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<worksheet xmlns="{NS}" xmlns:r="{NSR}">'
             f'<dimension ref="A1:{last}{len(rows) + 1}"/><sheetViews><sheetView workbookViewId="0">'
             '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
             f'<sheetFormatPr defaultRowHeight="15"/><cols>{cols}</cols><sheetData>{"".join(body)}</sheetData>'
             f'<autoFilter ref="A1:{last}{len(rows) + 1}"/></worksheet>')
    parts = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            '</Types>',
        "_rels/.rels": f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="{NSP}">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            '</Relationships>',
        "xl/workbook.xml": f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<workbook xmlns="{NS}" xmlns:r="{NSR}">'
            '<sheets><sheet name="Participants" sheetId="1" r:id="rId1"/></sheets>'
            f'<definedNames><definedName name="_xlnm._FilterDatabase" localSheetId="0" hidden="1">Participants!$A$1:${last}${len(rows) + 1}</definedName></definedNames>'
            '</workbook>',
        "xl/_rels/workbook.xml.rels": f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="{NSP}">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
            '</Relationships>',
        "xl/styles.xml": f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<styleSheet xmlns="{NS}">'
            '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
            '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
            '<fill><patternFill patternType="solid"><fgColor rgb="FFDDEBF7"/><bgColor indexed="64"/></patternFill></fill></fills>'
            '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
            '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/></cellXfs>'
            '</styleSheet>',
        "xl/worksheets/sheet1.xml": sheet,
    }
    tmp = path + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in parts.items():
            z.writestr(name, text.encode("utf-8"))
    os.replace(tmp, path)          # PermissionError while Excel has the file open


# ---------------- registry ----------------
def _to_cell(key, v):
    if key in BOOL_KEYS:
        return "yes" if v in (True, "true", "yes", "1", 1) else ("no" if v not in (None, "") else "")
    if isinstance(v, (list, tuple)):
        return ", ".join(str(x) for x in v)
    return "" if v is None else str(v).strip()


def _from_cell(key, v):
    if key in BOOL_KEYS:
        return str(v).strip().lower() in ("yes", "true", "1", "y", "o")
    return v


def _date_of(folder):              # data/261128/sub01 -> 2026-11-28
    d = os.path.basename(os.path.dirname(folder))
    return f"20{d[:2]}-{d[2:4]}-{d[4:]}" if re.fullmatch(r"\d{6}", d) else ""


def _scan(root):
    """subject -> {"data": newest participant.json, "dates": [...]} and subject -> {"recordings", "tasks", "last"}."""
    found = {}
    files = glob.glob(os.path.join(root, "*", "*", "session_record.json")) + glob.glob(os.path.join(root, "*", "*", "participant.json"))
    for folder in sorted({os.path.dirname(p) for p in files}):
        subj, date = os.path.basename(folder), _date_of(folder)
        if not date:
            continue
        # session_record.json, else the older participant.json
        data = recorder.read_record(folder)["participant"]
        if not isinstance(data, dict):
            continue
        e = found.setdefault(subj, {"data": None, "date": "", "dates": set()})
        e["dates"].add(date)
        if date >= e["date"]:
            e["data"], e["date"] = data, date
    recs = {}
    for s in glob.glob(os.path.join(root, "*", "*", "*", "summary.json")):
        trial = os.path.dirname(s)
        subj_dir = os.path.dirname(trial)
        subj, date = os.path.basename(subj_dir), _date_of(subj_dir)
        if not date:
            continue
        r = recs.setdefault(subj, {"recordings": 0, "dates": set(), "tasks": set(), "items": []})
        r["recordings"] += 1
        r["dates"].add(date)
        m = re.match(rf"{re.escape(subj)}_(.+)_trial(\d+)$", os.path.basename(trial))
        if m:
            r["tasks"].add(m.group(1))
        r["items"].append({"rel": os.path.relpath(trial, root).replace(os.sep, "/"), "date": date,
                           "name": os.path.basename(trial), "task": m.group(1) if m else "",
                           "trial": int(m.group(2)) if m else 0, "mtime": os.path.getmtime(s)})
    return found, recs


def _load(root):
    """(headers, rows) of the sheet; created from the participant.json files when there is no sheet yet."""
    p = path_of(root)
    if os.path.isfile(p):
        return read_xlsx(p)
    found, _ = _scan(root)
    headers = [h for _, h in COLUMNS]
    rows = []
    for subj in sorted(found):
        e = found[subj]
        d = dict(e["data"] or {}, subject=subj, first_session=min(e["dates"]), last_session=max(e["dates"]),
                 sessions=", ".join(sorted(e["dates"])), updated=(e["data"] or {}).get("saved", ""))
        rows.append([_to_cell(k, d.get(k)) for k, _ in COLUMNS])
    if rows:
        try:
            write_xlsx(p, headers, rows)
        except OSError:
            pass
    return headers, rows


def list_participants(root):
    """All participants (sheet rows, by Subject ID: lowest number first) plus their recordings found in the data folder."""
    err = None
    try:
        headers, rows = _load(root)
    except (OSError, zipfile.BadZipFile, ET.ParseError, KeyError) as e:
        headers, rows, err = [], [], f"cannot read {FILE}: {e}"
    _, recs = _scan(root)
    items, seen = [], set()
    for r in rows:
        d = {KEY_OF.get(h, h): _from_cell(KEY_OF.get(h, h), v) for h, v in zip(headers, r)}
        subj = str(d.get("subject") or "").strip()
        if not subj or subj in seen:
            continue
        seen.add(subj)
        items.append(d)
    for subj in recs:                          # recorded but never saved in step 2
        # a subject folder that holds only camera / jig calibrations (kept when its participant was deleted, or a
        # "jig" subject for the boards) is not a participant
        only_shared = recs[subj]["tasks"] and recs[subj]["tasks"] <= set(SHARED_TASKS)
        if subj not in seen and not only_shared:
            items.append({"subject": subj, "unregistered": True})
    for d in items:
        r = recs.get(d["subject"], {})
        d["recordings"] = r.get("recordings", 0)
        d["tasks"] = sorted(r.get("tasks", ()))
        d["recording_dates"] = sorted(r.get("dates", ()))
        d["recent"] = sorted(r.get("items", []), key=lambda x: -x["mtime"])[:30]
        last = max([str(d.get("last_session") or "")] + d["recording_dates"])
        d["last_seen"] = last
    items.sort(key=lambda d: subject_order(d["subject"]))
    return {"items": items, "file": path_of(root), "error": err}


def subject_order(subject):
    """Sort key for Subject IDs: by number, lowest first (S015 < S016 < S998 < S999 < S1000), letters compared
    without case; IDs with no digit at all (MAGTEST) after the numbered ones, alphabetically. The step 2 list was
    sorted by last session until 2026-12-11; the user asked for the subject ID order instead."""
    s = str(subject or "").strip()
    parts = tuple((0, int(t), "") if t.isdigit() else (1, 0, t.lower()) for t in re.split(r"(\d+)", s) if t)
    return (0 if any(c.isdigit() for c in s) else 1, parts, s)


# Subject IDs (user, 2026-12-14): "S" + three digits, e.g. S021. New participants get the next number. S900 to S999
# are kept for test recordings (S999 is the lab's test subject, S998 / S887 were used for tests): lab convention, no
# source. Older IDs of another form (MAGTEST, sub01) stay usable for the participants that already have them.
SUBJECT_RE = re.compile(r"S\d{3}")
TEST_FROM = 900


def valid_subject_id(subject):
    return bool(SUBJECT_RE.fullmatch(str(subject or "")))


def normalize_subject_id(text):
    """What the operator typed -> S + 3 digits when it is clearly one ("s21", "21", "S0021" -> "S021"), else the text."""
    t = str(text or "").strip()
    m = re.fullmatch(r"[sS]?0*(\d{1,3})", t)
    return f"S{int(m.group(1)):03d}" if m else t


def next_subject_id(items):
    """Highest S### below the test range + 1 (S001 when there is none); None when S899 is taken."""
    nums = [int(str(d.get("subject"))[1:]) for d in items if valid_subject_id(d.get("subject"))]
    nums = [n for n in nums if n < TEST_FROM]
    n = max(nums, default=0) + 1
    return f"S{n:03d}" if n < TEST_FROM else None


# ---------------- delete (moved to data/_deleted/, never erased) ----------------
TRASH = "_deleted"
# recordings that belong to the cameras or the boards, not to the participant: other participants' recordings use them
SHARED_TASKS = {"camcal": "camera calibration", "camlens": "camera lens calibration", "jigcal": "six-face jig calibration"}
_SAFE_ID = re.compile(r"[A-Za-z0-9_-]+")


def _subject_dirs(root, subject):
    """data/<date>/<subject>/ of every session day (date folders = 6 digits)."""
    return sorted(d for d in glob.glob(os.path.join(root, "*", subject))
                  if os.path.isdir(d) and re.fullmatch(r"\d{6}", os.path.basename(os.path.dirname(d))))


def _task_of(subject, name):
    m = re.match(rf"{re.escape(subject)}_(.+)_trial\d+$", name)
    return m.group(1) if m else ""


def participant_data(root, subject):
    """What exists for this subject: per session day the recordings by kind, files and bytes. Used by the delete popup."""
    if not _SAFE_ID.fullmatch(str(subject or "")):
        raise ValueError("bad Subject ID")
    days, tot = [], {"recordings": 0, "tasks": 0, "calibration": 0, "mvc": 0, "shared": 0, "files": 0, "bytes": 0}
    shared = []
    for d in _subject_dirs(root, subject):
        day = {"date": _date_of(d), "rel": os.path.relpath(d, root).replace(os.sep, "/"),
               "recordings": 0, "tasks": 0, "calibration": 0, "mvc": 0, "shared": 0, "files": 0, "bytes": 0}
        for e in sorted(os.scandir(d), key=lambda e: e.name):
            if not e.is_dir():
                continue
            if os.path.isfile(os.path.join(e.path, "summary.json")):
                task = _task_of(subject, e.name)
                day["recordings"] += 1
                if task in SHARED_TASKS:
                    day["shared"] += 1
                    shared.append({"rel": os.path.relpath(e.path, root).replace(os.sep, "/"), "kind": SHARED_TASKS[task]})
                elif task.startswith("cal") or task == "static":
                    day["calibration"] += 1
                else:
                    day["tasks"] += 1
            elif e.name == "mvc_rvc":
                day["mvc"] += len(glob.glob(os.path.join(e.path, "*", "mvc.json")))
        for base, _dirs, files in os.walk(d):
            for f in files:
                day["files"] += 1
                try:
                    day["bytes"] += os.path.getsize(os.path.join(base, f))
                except OSError:
                    pass
        days.append(day)
        for k in tot:
            tot[k] += day[k]
    try:
        headers, rows = _load(root)
    except (OSError, zipfile.BadZipFile, ET.ParseError, KeyError):
        headers, rows = [], []
    sid = headers.index("Subject ID") if "Subject ID" in headers else None
    in_sheet = sid is not None and any(str(r[sid]).strip() == subject for r in rows)
    return dict(tot, subject=subject, days=days, shared_list=shared, in_sheet=in_sheet, trash=TRASH)


def delete_participant(root, subject, keep_shared=True):
    """Delete a participant from the GUI: their row leaves participants.xlsx and every data/<date>/<subject>/ folder is
    MOVED to data/_deleted/<YYYYmmdd-HHMMSS>_<subject>/<date>/<subject>/ (rule 4: recorded data is never erased by the
    GUI; to undo, move the folders back and save the participant again). keep_shared leaves camera / jig calibration
    recordings where they are, because other participants' recordings use them. All or nothing: if a folder cannot be
    moved (a file open in another program) or the sheet cannot be written, what was moved is moved back.
    Returns {"ok", "trash", "moved", "kept", "row"} or raises OSError / ValueError with the reason."""
    if not _SAFE_ID.fullmatch(str(subject or "")):
        raise ValueError("bad Subject ID")
    info = participant_data(root, subject)
    if not info["days"] and not info["in_sheet"]:
        raise ValueError(f"{subject}: nothing to delete")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    trash = os.path.join(root, TRASH, f"{stamp}_{subject}")
    keep = {os.path.normpath(os.path.join(root, s["rel"])) for s in info["shared_list"]} if keep_shared else set()
    moves = []                                   # (from, to), in order, for the roll-back
    try:
        for d in _subject_dirs(root, subject):
            dst = os.path.join(trash, os.path.basename(os.path.dirname(d)), subject)
            kept_here = [k for k in keep if os.path.dirname(k) == os.path.normpath(d)]
            if not kept_here:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                os.rename(d, dst)
                moves.append((d, dst))
            else:                                # move everything but the shared calibration recordings
                os.makedirs(dst, exist_ok=True)
                for e in sorted(os.listdir(d)):
                    src = os.path.join(d, e)
                    if os.path.normpath(src) in keep:
                        continue
                    os.rename(src, os.path.join(dst, e))
                    moves.append((src, os.path.join(dst, e)))
        row = _remove_row(root, subject)
    except OSError:
        for src, dst in reversed(moves):
            try:
                os.makedirs(os.path.dirname(src), exist_ok=True)
                os.rename(dst, src)
            except OSError:
                pass
        for base, _dirs, _files in sorted(os.walk(trash), key=lambda x: -len(x[0])):   # empty folders left by the roll-back
            try:
                os.rmdir(base)
            except OSError:
                pass
        raise
    os.makedirs(trash, exist_ok=True)
    with open(os.path.join(trash, "deleted.json"), "w", encoding="utf-8") as f:
        json.dump({"subject": subject, "deleted": time.strftime("%Y-%m-%d %H:%M:%S"), "participants_xlsx_row": row,
                   "moved": [os.path.relpath(s, root).replace(os.sep, "/") for s, _ in moves],
                   "kept": sorted(os.path.relpath(k, root).replace(os.sep, "/") for k in keep),
                   "counts": {k: info[k] for k in ("recordings", "tasks", "calibration", "mvc", "shared", "files", "bytes")}},
                  f, indent=1, ensure_ascii=False)
    return {"ok": True, "trash": os.path.relpath(trash, root).replace(os.sep, "/"), "moved": len(moves),
            "kept": len(keep), "row": row}


def _remove_row(root, subject):
    """Take the subject's row out of participants.xlsx; returns it as {header: value} (None when it had none)."""
    p = path_of(root)
    if not os.path.isfile(p):
        return None
    headers, rows = read_xlsx(p)
    if "Subject ID" not in headers:
        return None
    sid = headers.index("Subject ID")
    gone = [r for r in rows if str(r[sid]).strip() == subject]
    if not gone:
        return None
    try:
        write_xlsx(p, headers, [r for r in rows if str(r[sid]).strip() != subject])
    except PermissionError as e:
        raise PermissionError(f"{FILE} is open in another program (Excel?): close it and delete again") from e
    return dict(zip(headers, gone[0]))


def upsert(root, subject, data, date):
    """Add or update this subject's row (date = 'YYYY-MM-DD' of the session). Returns None or an error text."""
    p = path_of(root)
    try:
        headers, rows = _load(root)
    except PermissionError:
        return f"{FILE} is open in another program (Excel?): close it and save again"
    except (OSError, zipfile.BadZipFile, ET.ParseError, KeyError) as e:
        return f"cannot read {FILE}: {e}"
    headers = list(headers) or [h for _, h in COLUMNS]
    for n, (_, h) in enumerate(COLUMNS):        # columns added to the GUI later, or removed in Excel:
        if h not in headers:                    # insert after the known column before it
            prev = [COLUMNS[k][1] for k in range(n - 1, -1, -1) if COLUMNS[k][1] in headers]
            at = headers.index(prev[0]) + 1 if prev else 0
            headers.insert(at, h)
            for r in rows:
                r.insert(at, "")
    idx = {h: i for i, h in enumerate(headers)}
    sid = idx["Subject ID"]
    row = next((r for r in rows if str(r[sid]).strip() == subject), None)
    if row is None:
        row = [""] * len(headers)
        rows.append(row)
    sessions = {s.strip() for s in str(row[idx["Sessions"]]).split(",") if s.strip()}
    if date:
        sessions.add(date)
    d = dict(data, subject=subject, sessions=", ".join(sorted(sessions)),
             first_session=min(sessions) if sessions else "", last_session=max(sessions) if sessions else "",
             updated=time.strftime("%Y-%m-%d %H:%M:%S"))
    for k, h in COLUMNS:
        if k in d:
            row[idx[h]] = _to_cell(k, d[k])
    rows.sort(key=lambda r: str(r[sid]))
    try:
        write_xlsx(p, headers, rows)
    except PermissionError:
        return f"{FILE} is open in another program (Excel?): close it and save again"
    except OSError as e:
        return f"cannot write {FILE}: {e}"
    return None
