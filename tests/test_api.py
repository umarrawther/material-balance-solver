"""Tests for the JSON bridge the web page uses."""

import json

from mbsolver import api
from mbsolver.examples import EXAMPLES


def test_every_example_round_trips_and_solves():
    for name in EXAMPLES:
        d = api.example_dict(name)
        assert api.process_to_dict(api.process_from_dict(d)) == d
        out = json.loads(api.solve_json(json.dumps(d)))
        assert out["status"] == "solved" and out["ok"]
        assert out["dof_table"] and out["streams"] and out["order"]


def test_errors_come_back_as_messages_not_exceptions():
    out = api.solve_dict({"species": ["A"], "units": [], "streams": [{"name": "S", "source": "X"}]})
    assert out["status"] == "error" and "unknown unit 'X'" in out["message"]
    out = api.solve_dict({"species": ["A"], "units": [{"name": "U"}],
                          "streams": [{"name": "S", "dest": "U"}], "specs": [{"kind": "total_flow"}]})
    assert out["status"] == "error"


def test_blank_strings_mean_outside_and_all_species():
    d = api.example_dict("distillation")
    d["streams"][0]["source"] = ""
    d["streams"][0]["species"] = []
    p = api.process_from_dict(d)
    assert p.streams[0].source is None and p.streams[0].species is None


def test_excel_template_round_trip_through_bytes():
    d = api.example_dict("purge")
    data = api.template_bytes(d)
    back = api.excel_bytes_to_dict(data)
    assert back["status"] == "ok" and back["process"]["streams"] == d["streams"]
    assert api.excel_bytes_to_dict(b"not a workbook")["status"] == "error"
