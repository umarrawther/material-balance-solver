"""Define a process in an Excel workbook, and load it into the solver.

    python -m mbsolver.excel template process_template.xlsx    # blank template
    python -m mbsolver.excel example  example_purge.xlsx       # filled-in example

Sheets (one row per item, so each is a tidy table you can filter or pivot):
    Instructions  how to fill it in
    Species       one species per row
    Units         name, kind (dropdown)
    Streams       name, from unit, to unit (dropdowns of your unit names), species it can carry
    Reactions     one row per species per reaction: reaction, unit, species, coefficient
    Specs         one row per given fact: kind, stream, species, ..., value
    Balance matrix  which species need a balance at which unit (formulas)
    Checks        formulas that catch mistakes before you load it (unknown names,
                  fractions over 1) and a degree-of-freedom count done in Excel

Excel features used:
    - Data validation dropdowns that look up names from the other sheets
    - COUNTIF / COUNTIFS / SUMIFS / SUMPRODUCT / SEARCH / SUBSTITUTE / INDEX formulas
    - Conditional formatting: green OK, red problems
The app re-checks everything when it loads the file, so a workbook with
errors gives clear messages rather than a wrong answer.
"""

import sys
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from .model import SPEC_KINDS, UNIT_KINDS, Process, Reaction, Spec, Stream, Unit

OUTSIDE = "(outside)"
ROWS = 60  # rows prepared with dropdowns and check formulas on each sheet
MATRIX = 30  # species x units covered by the Balance matrix sheet

HEADERS = {
    "Species": ["Species"],
    "Units": ["Unit", "Kind"],
    "Streams": ["Stream", "From", "To", "Species (blank = all)"],
    "Reactions": ["Reaction", "Unit", "Species", "Coefficient"],
    "Specs": ["Kind", "Stream", "Species", "Stream 2", "Species 2", "Reaction", "Value"],
}

SPEC_HELP = {
    "total_flow": "Stream, Value",
    "component_flow": "Stream, Species, Value",
    "fraction": "Stream, Species, Value (0-1)",
    "ratio": "flow(Stream, Species) = Value x flow(Stream 2, Species 2); leave a species blank for the total",
    "split_fraction": "Stream (a splitter outlet), Value (0-1)",
    "conversion": "Reaction, Species (a reactant), Value (0-1) of what enters the reactor",
    "extent": "Reaction, Value",
}

HEADER_FONT = Font(bold=True, color="FFFFFF")
HEADER_FILL = PatternFill("solid", fgColor="2563EB")
GOOD = PatternFill("solid", fgColor="D9F2E3")
BAD = PatternFill("solid", fgColor="F8D7DA")


# ---------- Writing the template ----------

def _sheet(wb: Workbook, name: str, widths: list[int]):
    ws = wb.create_sheet(name)
    for col, (title, width) in enumerate(zip(HEADERS[name], widths), start=1):
        cell = ws.cell(row=1, column=col, value=title)
        cell.font, cell.fill = HEADER_FONT, HEADER_FILL
        ws.column_dimensions[get_column_letter(col)].width = width
    ws.freeze_panes = "A2"
    return ws


def _dropdown(ws, formula: str, cells: str, prompt: str) -> None:
    dv = DataValidation(type="list", formula1=formula, allow_blank=True, showErrorMessage=False)
    dv.prompt, dv.showInputMessage = prompt, True
    ws.add_data_validation(dv)
    dv.add(cells)


def _check_column(ws, col: int, title: str, formula_for_row) -> None:
    letter = get_column_letter(col)
    head = ws.cell(row=1, column=col, value=title)
    head.font, head.fill = HEADER_FONT, HEADER_FILL
    ws.column_dimensions[letter].width = 34
    for r in range(2, ROWS + 2):
        ws.cell(row=r, column=col, value=formula_for_row(r))
    rng = f"{letter}2:{letter}{ROWS + 1}"
    ws.conditional_formatting.add(rng, FormulaRule(formula=[f'{letter}2="OK"'], fill=GOOD))
    ws.conditional_formatting.add(rng, FormulaRule(formula=[f'AND({letter}2<>"",{letter}2<>"OK")'], fill=BAD))


def make_template(path, example: Process | None = None):
    """Write the template to `path` (a file path, or a file-like object such as BytesIO)."""
    wb = Workbook()
    intro = wb.active
    intro.title = "Instructions"
    lines = [
        "Material balance solver: process template",
        "Fill in the process name and flow unit on the right (column D), then:",
        "1. Species: list every chemical, one per row.",
        "2. Units: name each box on the flowchart and pick its kind.",
        "3. Streams: name each arrow and pick where it comes from and goes to.",
        f"   Use {OUTSIDE} for feeds coming in and products leaving.",
        "   Species: a comma-separated list of what the stream can carry (blank = every species).",
        "4. Reactions: one row per species, coefficient negative for reactants (A -> 2B: A -1, B 2).",
        "5. Specs: one row per fact the problem gives you. Which columns each kind needs:",
    ] + [f"     {k}: {v}" for k, v in SPEC_HELP.items()] + [
        "",
        "6. Check the Checks sheet and the green/red Check columns, then load the file in the app.",
        "Flows can be in any consistent unit (mol/h, kg/h, ...).",
    ]
    for i, line in enumerate(lines, start=1):
        intro.cell(row=i, column=1, value=line)
    intro["A1"].font = Font(bold=True, size=14)
    intro.column_dimensions["A"].width = 100
    # The two process-wide settings, in labelled cells the reader looks for.
    for row, (label, value) in enumerate((("Process name", "My process"), ("Flow unit", "mol/h")), start=1):
        intro.cell(row=row, column=3, value=label).font = Font(bold=True)
        intro.cell(row=row, column=4, value=value).fill = PatternFill("solid", fgColor="FFF7D6")
    intro.column_dimensions["C"].width = 14
    intro.column_dimensions["D"].width = 30

    species = _sheet(wb, "Species", [22])
    units = _sheet(wb, "Units", [22, 14])
    streams = _sheet(wb, "Streams", [16, 16, 16, 30])
    reactions = _sheet(wb, "Reactions", [16, 16, 16, 14])
    specs = _sheet(wb, "Specs", [16, 14, 12, 14, 12, 14, 12])

    last = ROWS + 1
    unit_list = f"Units!$A$2:$A${last}"
    stream_list = f"Streams!$A$2:$A${last}"
    species_list = f"Species!$A$2:$A${last}"
    # A helper column on Units lists unit names plus "(outside)" for the From/To dropdowns.
    units.cell(row=1, column=4, value="(dropdown helper)").font = Font(italic=True, color="888888")
    units.cell(row=2, column=4, value=OUTSIDE)
    for r in range(3, last + 2):
        units.cell(row=r, column=4, value=f'=IF(A{r - 1}="","",A{r - 1})')
    units.column_dimensions["D"].hidden = True

    _dropdown(units, f'"{",".join(UNIT_KINDS)}"', f"B2:B{last}", "mixer, splitter, separator, reactor or general")
    _dropdown(streams, f"Units!$D$2:$D${last + 1}", f"B2:C{last}", f"A unit name, or {OUTSIDE}")
    _dropdown(reactions, unit_list, f"B2:B{last}", "The reactor unit")
    _dropdown(reactions, species_list, f"C2:C{last}", "A species from the Species sheet")
    _dropdown(specs, f'"{",".join(SPEC_KINDS)}"', f"A2:A{last}", "See the Instructions sheet for each kind")
    _dropdown(specs, stream_list, f"B2:B{last}", "A stream name")
    _dropdown(specs, stream_list, f"D2:D{last}", "Second stream (ratio specs only)")
    _dropdown(specs, species_list, f"C2:C{last}", "A species (blank = total flow for ratio specs)")
    _dropdown(specs, species_list, f"E2:E{last}", "Second species (ratio specs only)")
    _dropdown(specs, f"Reactions!$A$2:$A${last}", f"F2:F{last}", "A reaction name")

    # Check formulas: each row says OK or what's wrong.
    _check_column(streams, 5, "Check", lambda r:
        f'=IF(A{r}="","",IF(AND(B{r}="{OUTSIDE}",C{r}="{OUTSIDE}"),"Not connected to any unit",'
        f'IF(OR(AND(B{r}<>"{OUTSIDE}",COUNTIF({unit_list},B{r})=0),AND(C{r}<>"{OUTSIDE}",COUNTIF({unit_list},C{r})=0)),'
        f'"Unknown unit",IF(COUNTIF($A$2:$A${last},A{r})>1,"Duplicate name","OK"))))')
    head = streams.cell(row=1, column=6, value="Species count")
    head.font, head.fill = HEADER_FONT, HEADER_FILL
    streams.column_dimensions["F"].width = 14
    for r in range(2, last + 1):
        # Blank list = every species; otherwise count the commas and add 1.
        streams.cell(row=r, column=6, value=
            f'=IF(A{r}="","",IF(D{r}="",COUNTA({species_list}),'
            f'LEN(SUBSTITUTE(D{r}," ",""))-LEN(SUBSTITUTE(SUBSTITUTE(D{r}," ",""),",",""))+1))')

    _check_column(reactions, 5, "Check", lambda r:
        f'=IF(A{r}="","",IF(COUNTIF({unit_list},B{r})=0,"Unknown unit",'
        f'IF(COUNTIF({species_list},C{r})=0,"Unknown species",IF(D{r}=0,"Coefficient can\'t be 0","OK"))))')
    _check_column(specs, 8, "Check", lambda r:
        f'=IF(A{r}="","",IF(AND(B{r}<>"",COUNTIF({stream_list},B{r})=0),"Unknown stream",'
        f'IF(AND(OR(A{r}="fraction",A{r}="split_fraction",A{r}="conversion"),OR(G{r}<0,G{r}>1)),"Value must be 0-1",'
        f'IF(G{r}="","Missing value",'
        f'IF(AND(A{r}="fraction",SUMIFS($G$2:$G${last},$A$2:$A${last},"fraction",$B$2:$B${last},B{r})>1),'
        f'"Fractions in this stream add up to over 1","OK")))))')

    # Balance matrix: 1 where a species needs a balance at a unit (it's in one of
    # the unit's streams, or in one of its reactions), else 0.
    bm = wb.create_sheet("Balance matrix")
    bm["A1"] = "Species \\ Unit"
    bm["A1"].font = Font(bold=True)
    bm.column_dimensions["A"].width = 18
    m_last_col = get_column_letter(MATRIX + 1)
    for k in range(1, MATRIX + 1):
        col = get_column_letter(k + 1)
        bm[f"{col}1"] = f'=IF(INDEX({unit_list},{k})="","",INDEX({unit_list},{k}))'
        bm[f"{col}1"].font = Font(bold=True)
        bm[f"A{k + 1}"] = f'=IF(INDEX({species_list},{k})="","",INDEX({species_list},{k}))'
    sB, sC, sD, sA = (f"Streams!${c}$2:${c}${last}" for c in "BCDA")
    for r in range(2, MATRIX + 2):
        for k in range(2, MATRIX + 2):
            col = get_column_letter(k)
            u, sp = f"{col}$1", f"$A{r}"
            in_stream = (f'SUMPRODUCT((({sB}={u})+({sC}={u})>0)*({sA}<>"")*'
                         f'((({sD})="")+ISNUMBER(SEARCH(","&{sp}&",",","&SUBSTITUTE({sD}," ","")&","))))')
            in_rxn = f'COUNTIFS(Reactions!$B$2:$B${last},{u},Reactions!$C$2:$C${last},{sp})'
            bm[f"{col}{r}"] = f'=IF(OR({u}="",{sp}=""),0,IF({in_stream}+{in_rxn}>0,1,0))'

    for col, title in ((3, "Balances (formula)"), (5, "Splitter restrictions (formula)")):
        head = units.cell(row=1, column=col, value=title)
        head.font, head.fill = HEADER_FONT, HEADER_FILL
        units.column_dimensions[get_column_letter(col)].width = 22
    for r in range(2, last + 1):
        units.cell(row=r, column=3, value=
            f"=IF(A{r}=\"\",\"\",SUMPRODUCT(('Balance matrix'!$B$1:${m_last_col}$1=A{r})*'Balance matrix'!$B$2:${m_last_col}${MATRIX + 1}))")
        # A splitter's outlets all have the feed's composition: (outlets - 1) x (species - 1) equations.
        units.cell(row=r, column=5, value=
            f'=IF(B{r}="splitter",(COUNTIF({sB},A{r})-1)*(C{r}-1),0)')

    checks = wb.create_sheet("Checks")
    checks.column_dimensions["A"].width = 46
    checks.column_dimensions["B"].width = 14
    rows = [
        ("Degree-of-freedom count (done in Excel)", None),
        ("Species", f"=COUNTA({species_list})"),
        ("Units", f"=COUNTA({unit_list})"),
        ("Streams", f"=COUNTA({stream_list})"),
        ("Reactions", f"=SUMPRODUCT((Reactions!$A$2:$A${last}<>\"\")/COUNTIF(Reactions!$A$2:$A${last},Reactions!$A$2:$A${last}&\"\"))"),
        ("Unknowns: species flows in every stream", f"=SUM(Streams!$F$2:$F${last})"),
        ("Unknowns: reaction extents", "=B5"),
        ("Balances (one per species at each unit)", f"=SUM(Units!$C$2:$C${last})"),
        ("Specs given + splitter restrictions", f"=COUNTA(Specs!$A$2:$A${last})+SUM(Units!$E$2:$E${last})"),
        ("DOF = unknowns - balances - specs", "=B6+B7-B8-B9"),
        ("", None),
        ("Rows flagged on the Check columns", f'=COUNTIF(Streams!$E$2:$E${last},"<>OK")-COUNTBLANK(Streams!$E$2:$E${last})'
                                              f'+COUNTIF(Reactions!$E$2:$E${last},"<>OK")-COUNTBLANK(Reactions!$E$2:$E${last})'
                                              f'+COUNTIF(Specs!$H$2:$H${last},"<>OK")-COUNTBLANK(Specs!$H$2:$H${last})'),
        ("", None),
        ("This counts equations. The app uses the rank of the equation matrix instead,", None),
        ("which also notices when an equation only repeats information that's already", None),
        ("there (so a redundant spec makes Excel's DOF one lower than the app's).", None),
    ]
    for i, (label, formula) in enumerate(rows, start=1):
        checks.cell(row=i, column=1, value=label)
        if formula:
            checks.cell(row=i, column=2, value=formula)
    checks["A1"].font = Font(bold=True, size=13)
    checks["A10"].font = Font(bold=True)
    checks["B10"].font = Font(bold=True)
    checks.conditional_formatting.add("B12", FormulaRule(formula=["B12=0"], fill=GOOD))
    checks.conditional_formatting.add("B12", FormulaRule(formula=["B12>0"], fill=BAD))
    for ws in (species, units, streams, reactions, specs, checks, bm):
        for row in ws.iter_rows(min_row=2, max_row=ROWS + 1):
            for cell in row:
                cell.alignment = Alignment(vertical="center")

    if example is not None:
        _fill(wb, example)
    wb.save(path)
    return Path(path) if isinstance(path, (str, Path)) else path


def _fill(wb: Workbook, p: Process) -> None:
    wb["Instructions"].cell(row=1, column=4, value=p.name)
    wb["Instructions"].cell(row=2, column=4, value=p.flow_unit)
    for r, sp in enumerate(p.species, start=2):
        wb["Species"].cell(row=r, column=1, value=sp)
    for r, u in enumerate(p.units, start=2):
        wb["Units"].cell(row=r, column=1, value=u.name)
        wb["Units"].cell(row=r, column=2, value=u.kind)
    for r, s in enumerate(p.streams, start=2):
        ws = wb["Streams"]
        ws.cell(row=r, column=1, value=s.name)
        ws.cell(row=r, column=2, value=s.source or OUTSIDE)
        ws.cell(row=r, column=3, value=s.dest or OUTSIDE)
        ws.cell(row=r, column=4, value=", ".join(s.species) if s.species else None)
    r = 2
    for rx in p.reactions:
        for sp, nu in rx.stoich.items():
            for col, val in enumerate((rx.name, rx.unit, sp, nu), start=1):
                wb["Reactions"].cell(row=r, column=col, value=val)
            r += 1
    for r, sp in enumerate(p.specs, start=2):
        for col, val in enumerate((sp.kind, sp.stream, sp.species, sp.stream2, sp.species2, sp.reaction, sp.value),
                                  start=1):
            wb["Specs"].cell(row=r, column=col, value=val)


# ---------- Reading a filled-in workbook ----------

def _rows(ws, width: int):
    """Non-empty rows below the header, as stripped values (None for blank)."""
    for cells in ws.iter_rows(min_row=2, max_col=width, values_only=True):
        values = [v.strip() if isinstance(v, str) else v for v in cells]
        values = [None if v == "" else v for v in values]
        if values[0] is not None:
            yield values


def read_process(source) -> Process:
    """Load a Process from a template workbook (a path or a file-like object).

    Formulas aren't needed here (openpyxl reads the typed values), so this
    works the same in the browser, where the app runs this code with Pyodide.
    """
    wb = load_workbook(source, data_only=True)
    missing = [name for name in HEADERS if name not in wb.sheetnames]
    if missing:
        raise ValueError(f"This doesn't look like the template: missing sheet(s) {', '.join(missing)}")

    species = [str(r[0]) for r in _rows(wb["Species"], 1)]
    units = [Unit(str(name), str(kind or "general").lower()) for name, kind in _rows(wb["Units"], 2)]
    streams = []
    for name, src, dst, sp_list in _rows(wb["Streams"], 4):
        end = lambda v: None if v in (None, OUTSIDE) else str(v)
        listed = [s.strip() for s in str(sp_list).split(",") if s.strip()] if sp_list else None
        streams.append(Stream(str(name), end(src), end(dst), listed))

    reactions: dict[str, Reaction] = {}
    for name, unit, sp, coef in _rows(wb["Reactions"], 4):
        rx = reactions.setdefault(str(name), Reaction(str(name), str(unit), {}))
        if str(unit) != rx.unit:
            raise ValueError(f"Reaction {name} is listed in two units ({rx.unit} and {unit})")
        try:
            rx.stoich[str(sp)] = float(coef)
        except (TypeError, ValueError):
            raise ValueError(f"Reaction {name}: coefficient for {sp} isn't a number") from None

    specs = []
    for row_number, (kind, st, sp, st2, sp2, rxn, value) in enumerate(_rows(wb["Specs"], 7), start=2):
        kind = str(kind).lower()
        if kind not in SPEC_KINDS:
            raise ValueError(f"Specs row {row_number}: unknown kind '{kind}'")
        try:
            value = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"Specs row {row_number}: the value isn't a number") from None
        text = lambda v: None if v is None else str(v)
        specs.append(Spec(kind, value, text(st), text(sp), text(st2), text(sp2), text(rxn)))

    intro = wb["Instructions"] if "Instructions" in wb.sheetnames else None
    name = str(intro["D1"].value).strip() if intro is not None and intro["D1"].value else "Process"
    flow_unit = str(intro["D2"].value).strip() if intro is not None and intro["D2"].value else "mol/h"
    process = Process(species, units, streams, list(reactions.values()), specs, flow_unit=flow_unit, name=name)
    errors = process.validate()
    if errors:
        raise ValueError("The workbook has problems:\n  " + "\n  ".join(errors))
    return process


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("template", "example"):
        sys.exit("Usage: python -m mbsolver.excel template|example OUTPUT.xlsx")
    from .examples import purge_example
    out = make_template(Path(sys.argv[2]), purge_example() if sys.argv[1] == "example" else None)
    print(f"Saved {out}")
