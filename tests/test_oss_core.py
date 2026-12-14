from schemabridge import health

def test_oss_core_runs_without_ee():
    res = health()
    assert res["service"] == "schemabridge"
    assert res["status"] == "ok"
