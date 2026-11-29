from newsrank import api


def test_demo_profiles_have_distinct_feeds_and_new_reader_falls_back(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "demo.sqlite")
    monkeypatch.setattr(api, "fetch_headlines", lambda _category: ([], "demo"))
    api.initialize_db()
    technology = api.feed(profile_id="technology", tab="for-you", limit=10)
    sports = api.feed(profile_id="sports", tab="for-you", limit=10)
    new_reader = api.feed(profile_id="new", tab="for-you", limit=10)
    assert technology["articles"][0]["category"] == "Technology"
    assert sports["articles"][0]["category"] == "Sports"
    assert technology["source_mode"] == "demo"
    assert new_reader["fallback"] is True
    assert new_reader["articles"][0]["reason"] == "Demo popularity score"
    api.click("world-01", api.ClickRequest(profile_id="new"))
    assert api.profiles()[-1]["history_count"] == 1


def test_live_headlines_keep_attribution_and_persist_click_interest(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "live.sqlite")
    api.live_article_by_id.clear()
    story = {
        "id": "live-article-1", "category": "Technology", "subcategory": "Example News",
        "title": "New chip research changes technology", "summary": "A short publisher description.",
        "byline": "Example News", "minutes": 0, "tone": "violet", "source_name": "Example News",
        "url": "https://example.org/article", "published_at": "2026-11-28T10:00:00Z", "provider_rank": 0,
    }
    monkeypatch.setattr(api, "fetch_headlines", lambda _category: ([story], "live"))
    api.initialize_db()

    first = api.feed(profile_id="new", tab="for-you", limit=10)
    assert first["source_mode"] == "live"
    assert first["articles"][0]["url"] == story["url"]
    api.click(story["id"], api.ClickRequest(profile_id="new"))
    after_click = api.feed(profile_id="new", tab="for-you", limit=10)
    assert after_click["history_count"] == 1
    assert after_click["fallback"] is False


def test_results_endpoint_distinguishes_missing_output_from_error(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "RESULTS_PATH", tmp_path / "evaluation.json")
    assert api.results()["status"] == "not_run"


def test_provider_failure_is_reported_with_sample_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "unavailable.sqlite")
    monkeypatch.setattr(api, "fetch_headlines", lambda _category: ([], "unavailable"))
    api.initialize_db()

    feed = api.feed(profile_id="new", tab="for-you", limit=10)

    assert feed["source_mode"] == "unavailable"
    assert "Live news sources are unavailable" in feed["source_message"]
    assert feed["articles"][0]["id"] in {article["id"] for article in api.ARTICLES}
