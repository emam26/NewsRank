from newsrank import api


def test_demo_profiles_have_distinct_feeds_and_new_reader_falls_back(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "demo.sqlite")
    api.initialize_db()
    technology = api.feed(profile_id="technology", tab="for-you", limit=10)
    sports = api.feed(profile_id="sports", tab="for-you", limit=10)
    new_reader = api.feed(profile_id="new", tab="for-you", limit=10)
    assert technology["articles"][0]["category"] == "Technology"
    assert sports["articles"][0]["category"] == "Sports"
    assert new_reader["fallback"] is True
    assert new_reader["articles"][0]["reason"] == "Popular with readers"
    api.click("world-01", api.ClickRequest(profile_id="new"))
    assert api.profiles()[-1]["history_count"] == 1


def test_results_endpoint_distinguishes_missing_output_from_error(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "RESULTS_PATH", tmp_path / "evaluation.json")
    assert api.results()["status"] == "not_run"
