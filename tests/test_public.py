"""Public smoke tests for the spreadsheet formula exercise."""

from __future__ import annotations

import pytest

from xlsxcalc import (
    STAGES,
    check_sheet,
    dependencies,
    evaluate,
    parse_ref,
    parse_sheet,
    profile,
)


def value_cell(reference, amount, cached=None):
    return {
        "ref": reference,
        "impl": {"kind": "value", "value": amount},
        "cached": amount if cached is None else cached,
    }


def ref_cell(reference, target, cached=0):
    return {"ref": reference, "impl": {"kind": "ref", "target": target}, "cached": cached}


def sum_cell(reference, span, cached=0):
    return {"ref": reference, "impl": {"kind": "sum", "range": span}, "cached": cached}


def sheet(cells, name="S1", rows=9):
    return {"name": name, "rows": rows, "cells": list(cells)}


def test_profile_and_reference_grammar():
    prof = profile()
    assert prof["stages"] == list(STAGES)
    assert prof["max_cells"] == 8 and prof["max_rows"] == 999
    assert parse_ref("A1") == (0, 1)
    assert parse_ref("Z99") == (25, 99)
    with pytest.raises(ValueError):
        parse_ref("a1")
    with pytest.raises(ValueError):
        parse_ref("A0")
    with pytest.raises(ValueError):
        parse_ref("AA1")
    with pytest.raises(ValueError):
        profile("loose")


def test_sheet_rows_bound_the_references():
    assert parse_sheet(sheet([value_cell("A3", 1)], rows=3))["rows"] == 3
    with pytest.raises(ValueError):
        parse_sheet(sheet([value_cell("A4", 1)], rows=3))
    out = check_sheet(sheet([value_cell("A4", 1)], rows=3))
    assert out["stage"] == "cells" and out["stages"] == list(STAGES[:2])


def test_cell_references_are_unique():
    twice = sheet([value_cell("A1", 1), value_cell("A1", 2)])
    with pytest.raises(ValueError):
        parse_sheet(twice)
    assert check_sheet(twice)["stage"] == "cells"
    assert len(parse_sheet(sheet([value_cell("A1", 1)]))["cells"]) == 1


def test_range_shape_rules():
    assert dependencies(sum_cell("B1", "A1:A3")) == ["A1", "A2", "A3"]
    assert dependencies(sum_cell("B1", "A1:A1")) == ["A1"]
    with pytest.raises(ValueError):
        dependencies(sum_cell("B1", "A3:A1"))
    with pytest.raises(ValueError):
        dependencies(sum_cell("B1", "A1:B2"))
    bad = sheet([value_cell("A1", 1), value_cell("A2", 2), sum_cell("B1", "A3:A1")])
    out = check_sheet(bad)
    assert out["stage"] == "formula" and out["stages"] == list(STAGES[:3])


def test_evaluation_runs_dependencies_first():
    cells = [
        ref_cell("C1", "B1", 3),
        sum_cell("B1", "A1:A2", 3),
        value_cell("A1", 1),
        value_cell("A2", 2),
    ]
    result = evaluate(sheet(cells))
    assert result["order"] == ["A1", "A2", "B1", "C1"]
    assert result["values"] == {"A1": 1, "A2": 2, "B1": 3, "C1": 3}
    out = check_sheet(sheet(cells))
    assert out["state"] == "consistent" and out["total"] == 9
    assert out["cells"] == [["A1", 1], ["A2", 2], ["B1", 3], ["C1", 3]]