import json

import pytest

from scripts.check_coverage import check, main


def report(lines=100, branches=100):
    return {"meta":{"branch_coverage":True},"totals":{
        "covered_lines":lines,"num_statements":100,
        "covered_branches":branches,"num_branches":100,
    }}


def test_independent_thresholds():
    assert check(report())
    assert not check(report(99,100))
    assert not check(report(100,99))
    assert not check(report(99,99))


def test_rounded_display_cannot_hide_missing_coverage():
    for covered, total in [("covered_lines", "num_statements"), ("covered_branches", "num_branches")]:
        data = report()
        data["totals"].update({covered:999999, total:1000000})
        assert not check(data)


def test_invalid_totals():
    data = report()
    data["meta"]["branch_coverage"] = False
    with pytest.raises(ValueError):
        check(data)
    data = report()
    data["totals"]["num_branches"] = 0
    with pytest.raises(ValueError):
        check(data)
    with pytest.raises(ValueError):
        check(report(101))


def test_cli(tmp_path):
    path = tmp_path/"report.json"
    path.write_text(json.dumps(report()))
    assert main([str(path)]) == 0
    path.write_text(json.dumps(report(branches=80)))
    assert main([str(path)]) == 1
    path.write_text("not json")
    assert main([str(path)]) == 2
    assert main([]) == 2
    assert main([str(tmp_path/"missing")]) == 2
