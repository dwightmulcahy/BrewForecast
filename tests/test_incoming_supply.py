from datetime import date

from brewforecast.forecast import project_with_receipts


def test_receipts():
    today = date(2026,12,3)
    def project(receipts, stock=1000, daily=100):
        return project_with_receipts(stock,daily,2,1,today,receipts)
    assert project([])["days_remaining"] == 10
    assert project([{"ready_date":"2026-12-08","volume_ml":1000}])["days_remaining"] == 20
    assert project([{"ready_date":"2026-12-14","volume_ml":1000}])["days_remaining"] == 10
    assert project([{"ready_date":"2026-12-02","volume_ml":1000}])["days_remaining"] == 10
    assert project([],stock=None)["status"] == "missing_count"
    assert project([],daily=0)["status"] == "no_observed_demand"
    assert project([{"ready_date":"2026-12-04","volume_ml":1000}],stock=0)["days_remaining"] == 0
