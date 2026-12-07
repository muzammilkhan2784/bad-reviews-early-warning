"""
Writes the hand-labelling workbook in the layout agreed with Muzammil (Dec 6):

  * labels tab: rows 1-150 Tanisha, 151-300 Muzammil
      split = tune  (rows 1-100)   -> may be used to improve the keyword rules
      split = test  (rows 101-300) -> only for the final score, never for tuning
      fill in: complaint_type, owner, failed_part (failure_days optional)
  * agreement_check tab: 15 rows from each half, re-labelled blind by the other person
  * How to label tab

Used by 02_make_labeling_sheet.ipynb and by the one-off conversion of the first sheet.
"""
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

TYPES = ["safety", "defect", "fake", "expired", "not_as_described", "fit",
         "packaging", "shipping", "price", "other"]
OWNERS = ["vendor", "amazon"]
TUNE_ROWS = 100
HALF = 150
N_CHECK = 15

GUIDE = [
    ("Type", "Use it when the review says…", "Examples", "owner"),
    ("safety", "it hurt someone or could: skin reaction, rash, burn, fire, smoke, melted, sharp edges, choking hazard, something you could eat (melted coating). In Beauty, 'broke me out' = safety.", "'made my skin break out', 'almost caught fire', 'eye fell out, choking risk'", "vendor"),
    ("defect", "the product broke, stopped working, leaked, fell apart, ripped, shrank, is missing pieces from its own box, or (electric device) didn't work / won't turn on.", "'stopped working after 2 weeks', 'zipper broke', 'missing glass'", "vendor"),
    ("fake", "it's counterfeit / not the real brand.", "'this is a knock-off', 'fake perfume'", "vendor"),
    ("expired", "it arrived expired, old, dried out or separated.", "'expired 2 months ago', 'mascara was dried out'", "vendor"),
    ("not_as_described", "it doesn't match the listing: looks different from the photos, wrong colour or material, see-through, not compatible, way smaller than pictured, doesn't do what the listing claims.", "'looks better online', 'stainless steel is more like aluminum'", "vendor"),
    ("fit", "size or fit is wrong: runs small/large, too tight, baggy, doesn't fit (also a case that doesn't fit the phone's buttons).", "'really baggy', 'size 0-12 was more like 0-6'", "vendor"),
    ("packaging", "only the box/package is the problem: crushed, torn, opened, re-taped, no seal, leaked in the package.", "'box was crushed', 'box torn and retaped'", "amazon"),
    ("shipping", "it arrived broken/damaged/stained, late, never arrived, an item from the order is missing, wrong item, or looked used.", "'came cracked', 'charger was not received'", "amazon"),
    ("price", "the only clear problem is price.", "'overpriced', 'dollar store quality'", "vendor"),
    ("other", "unhappy but doesn't say what went wrong ('poor quality', 'not what I expected'), the product just didn't do its job (Beauty 'didn't work for my hair', 'not absorbent'), smell/style dislike, customer service only, or not a complaint at all.", "'not worth it, don't buy', 'quality is miserable'", "(leave empty)"),
    ("", "", "", ""),
    ("More than one?", "Pick the most serious: safety > defect > fake > expired > not_as_described > fit > packaging > shipping > price > other", "", ""),
    ("owner", "Fills in by itself from complaint_type (shipping/packaging = amazon, other = empty, everything else = vendor). Only overwrite it if you really disagree.", "", ""),
    ("failed_part", "Only for defect / safety, if the review names the part (battery, zipper, handle, pump, screen, eye…).", "", ""),
    ("failure_days", "Optional. Only for defect / safety when the review says when (first use = 0, second day = 1, after 2 weeks = 14, a month = 30, a year = 365).", "", ""),
    ("", "", "", ""),
    ("Rows 1-100", "split = tune: Tanisha may look at the rules' mistakes on these to improve the word lists.", "", ""),
    ("Rows 101-300", "split = test: only for the final score. Don't use them to change the rules.", "", ""),
    ("agreement_check", "Label the 15 rows with your name WITHOUT looking at the other person's answers in the labels tab.", "", ""),
]

HEAD_FILL = PatternFill("solid", fgColor="DDE7F0")
FILL_ME = PatternFill("solid", fgColor="FFF5CC")
WIDTHS = {"label_id": 8, "review_id": 12, "department": 18, "rating": 7, "title": 28, "text": 85,
          "sample_group": 12, "split": 7, "labeler": 10, "checker": 10, "complaint_type": 18, "owner": 10,
          "failed_part": 14, "failure_days (optional)": 12, "notes": 24}
TO_FILL = {"complaint_type", "owner", "failed_part", "failure_days (optional)"}


def assign(sheet, names=("Tanisha", "Muzammil")):
    """Add split/labeler columns. `sheet` must have label_id 1..300 in its final order."""
    sheet = sheet.sort_values("label_id").reset_index(drop=True)
    sheet["split"] = ["tune" if i <= TUNE_ROWS else "test" for i in sheet.label_id]
    sheet["labeler"] = [names[0] if i <= HALF else names[1] for i in sheet.label_id]
    for c in ["complaint_type", "owner", "failed_part", "failure_days (optional)", "notes"]:
        if c not in sheet:
            sheet[c] = ""
    return sheet


def check_rows(sheet, seed=6513, names=("Tanisha", "Muzammil")):
    first = sheet[sheet.label_id <= HALF].sample(N_CHECK, random_state=seed).assign(checker=names[1])
    second = sheet[sheet.label_id > HALF].sample(N_CHECK, random_state=seed).assign(checker=names[0])
    chk = pd.concat([first, second]).sort_values("label_id")
    chk = chk[["label_id", "review_id", "department", "rating", "title", "text", "checker"]].copy()
    for c in ["complaint_type", "owner", "failed_part"]:
        chk[c] = ""
    return chk


def _write_tab(ws, df):
    cols = list(df.columns)
    ws.append(cols)
    for row in df.itertuples(index=False):
        ws.append([("" if (isinstance(v, float) and pd.isna(v)) else v) for v in row])
    n = len(df) + 1
    for j, c in enumerate(cols, start=1):
        letter = get_column_letter(j)
        ws.column_dimensions[letter].width = WIDTHS.get(c, 14)
        ws.cell(1, j).font = Font(bold=True)
        ws.cell(1, j).fill = HEAD_FILL
        for i in range(2, n + 1):
            ws.cell(i, j).alignment = Alignment(wrap_text=c in ("text", "title"), vertical="top")
            if c in TO_FILL:
                ws.cell(i, j).fill = FILL_ME
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    for col_name, values in (("complaint_type", TYPES), ("owner", OWNERS)):
        if col_name in cols:
            L = get_column_letter(cols.index(col_name) + 1)
            dv = DataValidation(type="list", formula1='"' + ",".join(values) + '"', allow_blank=True,
                                showErrorMessage=True, errorTitle="Pick from the list",
                                error="Choose one of the values in the list.")
            ws.add_data_validation(dv)
            dv.add(f"{L}2:{L}{n}")


def owner_formula(type_cell):
    """Google Sheets / Excel formula: owner follows complaint_type automatically."""
    return (f'=IF({type_cell}="","",IF(OR({type_cell}="shipping",{type_cell}="packaging"),"amazon",'
            f'IF({type_cell}="other","","vendor")))')


def _owner_formulas(ws, n_rows):
    cols = [c.value for c in ws[1]]
    if "owner" not in cols or "complaint_type" not in cols:
        return
    t = get_column_letter(cols.index("complaint_type") + 1)
    o = cols.index("owner") + 1
    for i in range(2, n_rows + 2):
        ws.cell(i, o).value = owner_formula(f"{t}{i}")


def write_workbook(sheet, path):
    order = ["label_id", "review_id", "department", "rating", "title", "text", "sample_group", "split",
             "labeler", "complaint_type", "owner", "failed_part", "failure_days (optional)", "notes"]
    sheet = assign(sheet)[order]
    wb = Workbook()
    _write_tab(wb.active, sheet)
    wb.active.title = "labels"
    _owner_formulas(wb.active, len(sheet))
    chk = check_rows(sheet)
    chk["complaint_type"] = ""          # the check is blind: never copy answers into it
    _write_tab(wb.create_sheet("agreement_check"), chk)
    _owner_formulas(wb["agreement_check"], len(chk))
    g = wb.create_sheet("How to label")
    for r in GUIDE:
        g.append(list(r))
    for j, w in enumerate([16, 95, 55, 12], start=1):
        g.column_dimensions[get_column_letter(j)].width = w
    for row in g.iter_rows():
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    for c in g[1]:
        c.font = Font(bold=True)
        c.fill = HEAD_FILL
    wb.save(path)
    return sheet
