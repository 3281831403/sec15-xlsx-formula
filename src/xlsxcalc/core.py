"""Spreadsheet formula gate: A1 references, ranges, evaluation order and cache."""

from __future__ import annotations

ERROR = "invalid worksheet"
STAGES = ("sheet", "cells", "formula", "eval", "policy")
POLICIES = ("strict", "relaxed")
DEFAULT_POLICY = "strict"
COLUMNS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
KINDS = ("value", "ref", "sum")
TOKEN = frozenset(
    "abcdefghijklmnopqrstuvwxyz"
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "0123456789_"
)
MAX_CELLS = 8
MAX_ROWS = 999
MAX_ROW_INDEX = 999
MAX_AMOUNT = 1000000
MAX_NAME = 8


class Reject(ValueError):
    """Validation failure that remembers the stage which rejected the input."""

    def __init__(self, stage):
        super().__init__(ERROR)
        self.stage = stage


def _count(value, low, high, stage):
    if not isinstance(value, int) or isinstance(value, bool):
        raise Reject(stage)
    if not low <= value <= high:
        raise Reject(stage)
    return value


def _token(value, stage):
    if not isinstance(value, str) or not 1 <= len(value) <= MAX_NAME:
        raise Reject(stage)
    if any(char not in TOKEN for char in value):
        raise Reject(stage)
    return value


def profile(policy=DEFAULT_POLICY):
    """Report the vocabulary, the stage order and the worksheet budgets."""
    if policy not in POLICIES:
        raise ValueError(ERROR)
    return {
        "policy": policy,
        "policies": list(POLICIES),
        "stages": list(STAGES),
        "kinds": list(KINDS),
        "columns": COLUMNS,
        "max_cells": MAX_CELLS,
        "max_rows": MAX_ROWS,
    }


def parse_ref(text):
    """Decode one A1 reference into a column index and a row number."""
    if not isinstance(text, str) or not 2 <= len(text) <= 4:
        raise Reject("cells")
    letter = text[0]
    digits = text[1:]
    if letter not in COLUMNS:
        raise Reject("cells")
    if not digits.isdigit():
        raise Reject("cells")
    if len(digits) > 1 and digits[0] == "0":
        raise Reject("cells")
    row = int(digits)
    if not 1 <= row <= MAX_ROW_INDEX:
        raise Reject("cells")
    return COLUMNS.index(letter), row


def _bound_ref(text, rows, stage="cells"):
    """Parse a reference and enforce that its row fits the worksheet height."""
    column, row = parse_ref(text)
    if row > rows:
        raise Reject(stage)
    return column, row


def parse_sheet(sheet):
    """Validate the sheet header and the cell list."""
    if not isinstance(sheet, dict):
        raise Reject("sheet")
    if set(sheet) != {"name", "rows", "cells"}:
        raise Reject("sheet")
    name = _token(sheet["name"], "sheet")
    rows = _count(sheet["rows"], 1, MAX_ROWS, "sheet")
    cells = sheet["cells"]
    if not isinstance(cells, list) or not 1 <= len(cells) <= MAX_CELLS:
        raise Reject("cells")
    seen = set()
    kept = []
    for raw in cells:
        if not isinstance(raw, dict) or set(raw) != {"ref", "impl", "cached"}:
            raise Reject("cells")
        reference = raw["ref"]
        _bound_ref(reference, rows)
        if reference in seen:
            raise Reject("cells")
        cached = _count(raw["cached"], -MAX_AMOUNT, MAX_AMOUNT, "cells")
        impl = raw["impl"]
        if not isinstance(impl, dict) or "kind" not in impl:
            raise Reject("cells")
        kind = impl["kind"]
        if kind == "value":
            if set(impl) != {"kind", "value"}:
                raise Reject("cells")
            _count(impl["value"], -MAX_AMOUNT, MAX_AMOUNT, "cells")
        elif kind == "ref":
            if set(impl) != {"kind", "target"}:
                raise Reject("cells")
            _bound_ref(impl["target"], rows)
        elif kind == "sum":
            if set(impl) != {"kind", "range"}:
                raise Reject("cells")
            text = impl["range"]
            if not isinstance(text, str) or text.count(":") != 1:
                raise Reject("formula")
            first, second = text.split(":")
            _bound_ref(first, rows)
            _bound_ref(second, rows)
        else:
            raise Reject("cells")
        seen.add(reference)
        kept.append(
            {"ref": reference, "impl": dict(impl), "cached": cached}
        )
    return {
        "name": name,
        "rows": rows,
        "cells": kept,
        "index": {item["ref"]: item for item in kept},
    }


def dependencies(cell):
    """Cell references one formula reads, in range order."""
    impl = cell["impl"]
    if impl["kind"] == "value":
        return []
    if impl["kind"] == "ref":
        return [impl["target"]]
    first, second = impl["range"].split(":")
    left, row_left = parse_ref(first)
    right, row_right = parse_ref(second)
    if left != right or row_left > row_right:
        raise Reject("formula")
    return [COLUMNS[left] + str(row) for row in range(row_left, row_right + 1)]


def _value_of(cell, values):
    impl = cell["impl"]
    if impl["kind"] == "value":
        return impl["value"]
    if impl["kind"] == "ref":
        if impl["target"] not in values:
            raise Reject("eval")
        return values[impl["target"]]
    total = 0
    for reference in dependencies(cell):
        if reference not in values:
            raise Reject("eval")
        total += values[reference]
    return total


def _evaluate_state(state):
    """Depth-first post-order evaluation over the parsed cell graph."""
    values = {}
    order = []
    visiting = set()

    def visit(reference):
        if reference in values:
            return
        if reference in visiting:
            # Self reference or a multi-cell cycle: never paper over with zero.
            raise Reject("eval")
        cell = state["index"].get(reference)
        if cell is None:
            raise Reject("eval")
        visiting.add(reference)
        try:
            # Dependencies first, so forward-declared references resolve.
            for dependency in dependencies(cell):
                visit(dependency)
            values[reference] = _value_of(cell, values)
        finally:
            visiting.discard(reference)
        order.append(reference)

    for cell in state["cells"]:
        visit(cell["ref"])
    return {"order": order, "values": values}


def evaluate(sheet):
    """Evaluate every cell after its dependencies; cycles and gaps reject."""
    return _evaluate_state(parse_sheet(sheet))


def _reject(stage, reason, policy):
    walked = STAGES.index(stage) + 1
    return {
        "state": "rejected",
        "stage": stage,
        "reason": reason,
        "stages": list(STAGES[:walked]),
        "policy": policy,
        "cells": [],
        "total": 0,
        "restated": 0,
    }


def check_sheet(sheet, policy=DEFAULT_POLICY):
    """Run sheet, cells, formula, eval and the cached-value policy."""
    if policy not in POLICIES:
        raise ValueError(ERROR)
    reasons = {
        "sheet": "sheet_shape",
        "cells": "cell_shape",
        "formula": "range_shape",
        "eval": "evaluation",
    }
    try:
        state = parse_sheet(sheet)
        result = _evaluate_state(state)
    except Reject as exc:
        return _reject(exc.stage, reasons[exc.stage], policy)
    stale = [
        reference
        for reference in result["order"]
        if state["index"][reference]["cached"] != result["values"][reference]
    ]
    if stale and policy == "strict":
        return _reject("policy", "stale_cache", policy)
    restated = len(stale)
    return {
        "state": "restated" if restated else "consistent",
        "stage": "policy",
        "reason": "",
        "stages": list(STAGES),
        "policy": policy,
        "cells": [
            [reference, result["values"][reference]]
            for reference in result["order"]
        ],
        "total": sum(result["values"].values()),
        "restated": restated,
    }
