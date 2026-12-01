from newsrank import api
from uuid import uuid4
from fastapi import HTTPException


def test_demo_profiles_have_distinct_feeds_and_new_reader_falls_back(tmp_path, monkeypatch):
    from newsrank import recommender

    monkeypatch.setattr(api, "DB_PATH", tmp_path / "demo.sqlite")
    monkeypatch.setattr(recommender, "MODEL_PATH", tmp_path / "missing-ranker.txt")
    monkeypatch.setattr(recommender, "MODEL_MANIFEST_PATH", tmp_path / "missing-manifest.json")
    recommender._load_ranker.cache_clear()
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
    assert after_click["ranking_mode"] == "content_heuristic"
    assert after_click["ranker_fallback"] is False
    assert after_click["ranking_fallback_reason"] == "live_domain_qualification_required"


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


def test_impression_events_are_idempotent_and_distinguish_preview_from_publisher_click(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "events.sqlite")
    story = {"id": "live-event-story", "title": "A permitted publisher headline", "category": "Technology",
             "url": "https://example.org/story", "source_name": "Example News", "provider_rank": 0}
    monkeypatch.setattr(api, "fetch_headlines", lambda _category: ([story], "live"))
    api.initialize_db()

    feed = api.feed(profile_id="new", tab="for-you", limit=10)
    article_id = feed["articles"][0]["id"]
    event_id = uuid4()
    opened = api.EventRequest(event_id=event_id, impression_id=feed["impression_id"], profile_id="new",
                              article_id=article_id, event_type="preview_open")
    assert api.record_event(opened)["duplicate"] is False
    assert api.record_event(opened)["duplicate"] is True
    assert api.profiles()[-1]["history_count"] == 1

    publisher_click = api.EventRequest(event_id=uuid4(), impression_id=feed["impression_id"], profile_id="new",
                                       article_id=article_id, event_type="publisher_click")
    api.record_event(publisher_click)
    with api.connect() as db:
        kinds = [row[0] for row in db.execute("SELECT event_type FROM events ORDER BY created_at")]
    assert set(kinds) == {"preview_open", "publisher_click"}
    assert api.profiles()[-1]["history_count"] == 2

    isolated = api.EventRequest(event_id=uuid4(), impression_id=feed["impression_id"], profile_id="technology",
                                article_id=article_id, event_type="preview_open")
    try:
        api.record_event(isolated)
    except HTTPException as exc:
        assert exc.status_code == 404
    else:
        raise AssertionError("another profile must not write to this impression")


def test_health_checks_the_artifact_loader_instead_of_file_presence(tmp_path, monkeypatch):
    from newsrank import recommender

    monkeypatch.setattr(recommender, "MODEL_PATH", tmp_path / "ranker.txt")
    monkeypatch.setattr(recommender, "MODEL_MANIFEST_PATH", tmp_path / "ranker_manifest.json")
    recommender._load_ranker.cache_clear()

    response = api.health()

    assert response["status"] == "ok"
    assert response["model_loaded"] is False
    assert response["model"]["status"] == "missing"
    assert response["live_ranker_enabled"] is False
    recommender._load_ranker.cache_clear()


def test_sample_story_cannot_record_a_publisher_click(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "demo-event.sqlite")
    monkeypatch.setattr(api, "fetch_headlines", lambda _category: ([], "demo"))
    api.initialize_db()
    feed = api.feed(profile_id="new", category="all", limit=10)
    event = api.EventRequest(event_id=uuid4(), impression_id=feed["impression_id"], profile_id="new",
                             article_id=feed["articles"][0]["id"], event_type="publisher_click")

    try:
        api.record_event(event)
    except HTTPException as exc:
        assert exc.status_code == 409
    else:
        raise AssertionError("sample stories have no publisher destination")
