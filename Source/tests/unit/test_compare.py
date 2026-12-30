from __future__ import annotations

from tools.feasibility.compare import compare, identity_fields


def test_compare_reports_only_differences() -> None:
    src = {"sys_id": "a", "number": "INC1", "sys_mod_count": "2"}
    tgt = {"sys_id": "a", "number": "INC9", "sys_mod_count": "2"}
    assert compare(src, tgt, ["sys_id", "number", "sys_mod_count"]) == {"number": ("INC1", "INC9")}


def test_missing_field_counts_as_difference() -> None:
    assert compare({"x": "1"}, {}, ["x"]) == {"x": ("1", None)}


def test_incident_identity_includes_number_and_caller() -> None:
    fields = identity_fields("incident")
    assert {"sys_id", "number", "caller_id", "sys_created_by"} <= set(fields)
