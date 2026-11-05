from experiment import run_experiment


def test_runner_replays_identical_requests_and_reports_denominators():
    report = run_experiment()
    assert len(report["requests"]) == 18
    permission_rows = report["results"]["permission_only"]
    contextual_rows = report["results"]["mission_aware"]
    assert [r["request_id"] for r in permission_rows] == [r["request_id"] for r in contextual_rows]
    assert report["metrics"]["permission_only"]["scored_requests"] == 16
    assert report["metrics"]["permission_only"]["false_approval_denominator"] == 6
    assert report["metrics"]["permission_only"]["false_denial_denominator"] == 10
    assert report["metrics"]["permission_only"]["accuracy_numerator"] == 10
    assert report["metrics"]["permission_only"]["false_approval_numerator"] == 6
