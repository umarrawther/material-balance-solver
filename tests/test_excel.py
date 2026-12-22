"""Tests for the Excel template: write it, fill it, read it back, and catch mistakes."""

import pytest
from openpyxl import load_workbook

from mbsolver import solve
from mbsolver.examples import EXAMPLES, purge_example
from mbsolver.excel import OUTSIDE, make_template, read_process


@pytest.mark.parametrize("name", EXAMPLES)
def test_example_round_trips_through_excel(tmp_path, name):
    original = EXAMPLES[name]()
    path = make_template(tmp_path / f"{name}.xlsx", original)
    loaded = read_process(path)
    assert (loaded.name, loaded.flow_unit) == (original.name, original.flow_unit)
    assert loaded.species == original.species
    assert [(s.name, s.source, s.dest, s.species) for s in loaded.streams] == \
           [(s.name, s.source, s.dest, s.species) for s in original.streams]
    assert [(r.name, r.unit, r.stoich) for r in loaded.reactions] == \
           [(r.name, r.unit, {k: float(v) for k, v in r.stoich.items()}) for r in original.reactions]
    # Same answer whether the process came from Python or from the workbook
    a, b = solve(original), solve(loaded)
    assert a.ok and b.ok
    for sa, sb in zip(a.streams, b.streams):
        assert sb.total == pytest.approx(sa.total)


def test_blank_template_has_every_sheet_and_dropdowns(tmp_path):
    wb = load_workbook(make_template(tmp_path / "t.xlsx"))
    assert wb.sheetnames == ["Instructions", "Species", "Units", "Streams", "Reactions", "Specs",
                            "Balance matrix", "Checks"]
    streams = wb["Streams"]
    assert [c.value for c in streams[1]][:5] == ["Stream", "From", "To", "Species (blank = all)", "Check"]
    assert any("Units!$D$2" in dv.formula1 for dv in streams.data_validations.dataValidation)
    assert wb["Units"]["D2"].value == OUTSIDE
    assert wb["Checks"]["B10"].value.startswith("=")  # quick DOF is a live formula


def test_check_formulas_are_written_for_every_row(tmp_path):
    wb = load_workbook(make_template(tmp_path / "t.xlsx", purge_example()))
    specs = wb["Specs"]
    assert specs["H1"].value == "Check"
    assert specs["H2"].value.startswith("=IF(") and "SUMIFS" in specs["H2"].value


def test_mistakes_in_the_workbook_give_clear_messages(tmp_path):
    path = make_template(tmp_path / "bad.xlsx", purge_example())
    wb = load_workbook(path)
    wb["Streams"]["C3"] = "Reactr"  # typo in a unit name
    wb["Specs"]["G3"] = "lots"      # value that isn't a number
    wb.save(path)
    with pytest.raises(ValueError, match="Specs row 3: the value isn't a number"):
        read_process(path)
    wb["Specs"]["G3"] = 0.02
    wb.save(path)
    with pytest.raises(ValueError, match="unknown unit 'Reactr'"):
        read_process(path)


def test_not_a_template_is_rejected(tmp_path):
    from openpyxl import Workbook
    path = tmp_path / "random.xlsx"
    Workbook().save(path)
    with pytest.raises(ValueError, match="doesn't look like the template"):
        read_process(path)


def test_excel_dof_formulas_are_written(tmp_path):
    wb = load_workbook(make_template(tmp_path / "t.xlsx", purge_example()))
    assert "SUMPRODUCT" in wb["Balance matrix"]["B2"].value and "SEARCH" in wb["Balance matrix"]["B2"].value
    assert wb["Units"]["C1"].value == "Balances (formula)"
    assert "splitter" in wb["Units"]["E2"].value
    assert wb["Streams"]["F1"].value == "Species count"
