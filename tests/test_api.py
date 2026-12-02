from newsrank import api
from uuid import UUID, uuid4
from fastapi import HTTPException
import pytest


def test_demo_profiles_have_distinct_feeds_and_new_reader_falls_back(tmp_path, monkeypatch):
    from newsrank import recommender

    monkeypatch.setattr(api, "DB_PATH", tmp_path / "demo.sqlite")
    monkeypatch.setattr(recommender, "MODEL_PATH", tmp_path / "missing-ranker.txt")
    monkeypatch.setattr(recommender, "MODEL_MANIFEST_PATH", tmp_path / "missing-manifest.json")
    recommender._load_ranker.cache_clear()
    monkeypatch.setattr(api, "fetch_headlines", lambda _category, *, country="", force_refresh=False: ([], "demo"))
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
    monkeypatch.setattr(api, "fetch_headlines", lambda _category, *, country="", force_refresh=False: ([story], "live"))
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


def test_feed_marks_prior_exposures_per_profile_and_clear_history_resets_them(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "exposure-filter.sqlite")
    story = {
        "id": "exposure-filter-story", "category": "Technology", "title": "A stable story",
        "url": "https://example.org/stable-story", "source_name": "Example News", "provider_rank": 0,
    }
    monkeypatch.setattr(api, "fetch_headlines", lambda _category, *, country="", force_refresh=False: ([story], "live"))
    api.initialize_db()

    first = api.feed(profile_id="new", category="all", limit=10)
    assert first["articles"][0]["previously_exposed"] is False
    exposure = api.ExposureRequest(
        event_id=uuid4(), impression_id=UUID(first["impression_id"]), profile_id="new", article_id=story["id"]
    )
    assert api.record_exposure(exposure)["ok"] is True

    next_feed = api.feed(profile_id="new", category="all", limit=10)
    another_profile = api.feed(profile_id="technology", category="all", limit=10)
    assert next_feed["articles"][0]["previously_exposed"] is True
    assert another_profile["articles"][0]["previously_exposed"] is False

    api.clear_interaction_history(profile_id="new")
    cleared_feed = api.feed(profile_id="new", category="all", limit=10)
    assert cleared_feed["articles"][0]["previously_exposed"] is False


def test_results_endpoint_distinguishes_missing_output_from_error(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "RESULTS_PATH", tmp_path / "evaluation.json")
    assert api.results()["status"] == "not_run"


def test_provider_failure_is_reported_with_sample_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "unavailable.sqlite")
    monkeypatch.setattr(api, "fetch_headlines", lambda _category, *, country="", force_refresh=False: ([], "unavailable"))
    api.initialize_db()

    feed = api.feed(profile_id="new", tab="for-you", limit=10)

    assert feed["source_mode"] == "unavailable"
    assert "Live news sources are unavailable" in feed["source_message"]
    assert feed["articles"][0]["id"] in {article["id"] for article in api.ARTICLES}


def test_feed_refresh_is_forwarded_to_provider_cache_bypass(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "refresh.sqlite")
    calls = []

    def fetch_headlines(category, *, country="", force_refresh=False):
        calls.append((category, country, force_refresh))
        return [], "demo"

    monkeypatch.setattr(api, "fetch_headlines", fetch_headlines)
    api.initialize_db()

    api.feed(profile_id="new", category="sports", refresh=True)

    assert calls == [("sports", "", True)]


def test_country_selection_is_forwarded_and_never_uses_unfiltered_samples(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "country.sqlite")
    calls = []
    monkeypatch.setattr(api, "fetch_headlines", lambda category, *, country="", force_refresh=False: calls.append((category, country)) or ([], "unavailable"))
    api.initialize_db()

    feed = api.feed(profile_id="new", category="all", country="bd")

    assert calls == [("general", "BD")]
    assert feed["country"] == "BD"
    assert feed["articles"] == []
    assert feed["source_mode"] == "unavailable"
    assert "Bangladesh" in feed["source_message"]


def test_unknown_country_code_is_rejected():
    with pytest.raises(HTTPException, match="Unsupported country selection"):
        api.feed(profile_id="new", country="XX")


def test_gnews_scroll_continues_past_page_five(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "deep-pages.sqlite")
    def stories(prefix):
        return [{"id": f"{prefix}-{index}", "title": f"{prefix} story {index}", "category": "World",
                 "url": f"https://publisher.example/{prefix}-{index}", "source_name": "Publisher",
                 "provider_name": "GNews", "provider_rank": index} for index in range(10)]
    monkeypatch.setattr(api, "fetch_headlines", lambda _category, *, country="", force_refresh=False: (stories("page-1"), "live"))
    monkeypatch.setattr(api, "can_fetch_gnews_page", lambda page: 2 <= page <= 100)
    page_calls = []
    monkeypatch.setattr(api, "fetch_gnews_page", lambda category, page, country="": page_calls.append((page, country)) or (stories(f"page-{page}"), True))
    api.initialize_db()

    current = api.feed(profile_id="new", category="all", country="BD", limit=10)
    for page in range(2, 8):
        current = api.feed(profile_id="new", category="all", country="BD", limit=10, cursor=current["next_cursor"])
        assert len(current["articles"]) == 10
        assert current["has_more"] is True

    assert page_calls == [(page, "BD") for page in range(2, 8)]
    assert current["country"] == "BD"


def test_feed_cursor_paginates_one_ranked_snapshot_without_refetching(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "pages.sqlite")
    stories = [
        {"id": f"paged-{index}", "title": f"Headline {index}", "category": "World",
         "url": f"https://publisher.example/{index}", "source_name": "Publisher", "provider_rank": index}
        for index in range(3)
    ]
    source_calls = []
    monkeypatch.setattr(api, "fetch_headlines", lambda _category, *, country="", force_refresh=False: source_calls.append(True) or (stories, "live"))
    api.initialize_db()

    first = api.feed(profile_id="new", category="all", limit=2)
    assert [story["id"] for story in first["articles"]] == ["paged-0", "paged-1"]
    assert first["has_more"] is True
    assert first["next_cursor"]
    api.record_event(api.EventRequest(event_id=uuid4(), impression_id=first["impression_id"], profile_id="new",
                                      article_id="paged-0", event_type="preview_open"))

    second = api.feed(profile_id="new", category="all", limit=2, cursor=first["next_cursor"])
    assert [story["id"] for story in second["articles"]] == ["paged-2"]
    assert second["has_more"] is False
    assert second["next_cursor"] is None
    assert second["impression_id"] != first["impression_id"]
    assert source_calls == [True]
    assert api.record_event(api.EventRequest(event_id=uuid4(), impression_id=second["impression_id"], profile_id="new",
                                             article_id="paged-2", event_type="preview_open"))["ok"] is True


def test_feed_cursor_fetches_gnews_page_only_after_snapshot_is_exhausted(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "gnews-pages.sqlite")
    first_page = [
        {"id": f"gnews-{index}", "title": f"First page {index}", "category": "World",
         "url": f"https://publisher.example/first-{index}", "source_name": "Publisher",
         "provider_name": "GNews", "provider_rank": index}
        for index in range(10)
    ]
    next_page = [
        {"id": f"gnews-next-{index}", "title": f"Second page {index}", "category": "World",
         "url": f"https://publisher.example/next-{index}", "source_name": "Publisher",
         "provider_name": "GNews", "provider_rank": index}
        for index in range(10)
    ]
    fetch_calls = []
    page_calls = []
    monkeypatch.setattr(api, "fetch_headlines", lambda _category, *, country="", force_refresh=False: fetch_calls.append(True) or (first_page, "live"))
    monkeypatch.setattr(api, "can_fetch_gnews_page", lambda page: 2 <= page <= 100)
    monkeypatch.setattr(api, "fetch_gnews_page", lambda category, page, country="": page_calls.append((category, page, country)) or (next_page, False))
    api.initialize_db()

    hidden_ids = ",".join(story["id"] for story in first_page)
    first = api.feed(profile_id="new", category="all", limit=10, hidden_ids=hidden_ids)
    assert first["articles"] == []
    assert first["has_more"] is True
    assert page_calls == []

    second = api.feed(profile_id="new", category="all", limit=10, cursor=first["next_cursor"], hidden_ids=hidden_ids)
    assert [story["id"] for story in second["articles"]] == [story["id"] for story in next_page]
    assert second["has_more"] is False
    assert fetch_calls == [True]
    assert page_calls == [("general", 2, "")]


def test_impression_events_are_idempotent_and_distinguish_preview_from_publisher_click(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "events.sqlite")
    story = {"id": "live-event-story", "title": "A permitted publisher headline", "category": "Technology",
             "url": "https://example.org/story", "source_name": "Example News", "provider_rank": 0}
    monkeypatch.setattr(api, "fetch_headlines", lambda _category, *, country="", force_refresh=False: ([story], "live"))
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
    monkeypatch.setattr(api, "fetch_headlines", lambda _category, *, country="", force_refresh=False: ([], "demo"))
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


def test_history_endpoint_clears_preview_and_legacy_events_without_reseeding(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "history.sqlite")
    monkeypatch.setattr(api, "fetch_headlines", lambda _category, *, country="", force_refresh=False: ([], "demo"))
    api.initialize_db()

    feed = api.feed(profile_id="new", category="all", limit=10)
    event = api.EventRequest(event_id=uuid4(), impression_id=feed["impression_id"], profile_id="new",
                             article_id=feed["articles"][0]["id"], event_type="preview_open")
    api.record_event(event)
    api.record_exposure(api.ExposureRequest(event_id=uuid4(), impression_id=feed["impression_id"], profile_id="new",
                                             article_id=feed["articles"][0]["id"]))
    api.click("world-01", api.ClickRequest(profile_id="new"))

    history = api.interaction_history(profile_id="new")
    assert {entry["event_type"] for entry in history["entries"]} == {"preview_open", "legacy_preview"}
    assert all("impression_id" in entry for entry in history["entries"])
    assert next(entry for entry in history["entries"] if entry["event_type"] == "legacy_preview")["impression_id"] is None

    assert api.engagement_metrics()["viewport_exposures"] == 1
    assert api.clear_interaction_history(profile_id="new") == {"ok": True, "deleted": 3}
    assert api.interaction_history(profile_id="new")["entries"] == []
    assert api.engagement_metrics()["viewport_exposures"] == 0
    assert api.profiles()[-1]["history_count"] == 0


def test_viewport_exposure_is_deduplicated_and_separate_from_reading_history(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "exposures.sqlite")
    monkeypatch.setattr(api, "fetch_headlines", lambda _category, *, country="", force_refresh=False: ([], "demo"))
    api.initialize_db()
    feed = api.feed(profile_id="new", category="all", limit=10)
    fields = {"impression_id": feed["impression_id"], "profile_id": "new", "article_id": feed["articles"][0]["id"]}

    first_event_id = uuid4()
    first = api.record_exposure(api.ExposureRequest(event_id=first_event_id, **fields))
    second = api.record_exposure(api.ExposureRequest(event_id=uuid4(), **fields))

    assert first["duplicate"] is False
    assert second["duplicate"] is True
    try:
        api.record_exposure(api.ExposureRequest(event_id=first_event_id, impression_id=feed["impression_id"], profile_id="new", article_id=feed["articles"][1]["id"]))
    except HTTPException as exc:
        assert exc.status_code == 409
    else:
        raise AssertionError("an exposure ID cannot be reused for a different story")
    assert next(item for item in api.profiles() if item["id"] == "new")["history_count"] == 0
    metrics = api.engagement_metrics()
    assert metrics["served_items"] == 10
    assert metrics["viewport_exposures"] == 1
    assert metrics["previewed_items"] == 0
    assert metrics["publisher_clicked_items"] == 0
    assert metrics["position_funnel"][0]["exposed"] == 1


def test_live_feed_applies_topic_preferences_and_hidden_ids(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "preferences.sqlite")
    api.live_article_by_id.clear()
    candidates = [
        {"id": "zz-technology", "title": "Technology story", "category": "Technology", "provider_rank": 0, "url": "https://example.org/tech"},
        {"id": "aa-sports", "title": "Sports story", "category": "Sports", "provider_rank": 1, "url": "https://example.org/sports"},
        {"id": "hidden-sports", "title": "Hidden sports story", "category": "Sports", "provider_rank": 2, "url": "https://example.org/hidden"},
        {"id": "world-story", "title": "World story", "category": "World", "provider_rank": 3, "url": "https://example.org/world"},
        {"id": "business-story", "title": "Business story", "category": "Business", "provider_rank": 4, "url": "https://example.org/business"},
    ]
    monkeypatch.setattr(api, "fetch_headlines", lambda _category, *, country="", force_refresh=False: (candidates, "live"))
    api.initialize_db()

    feed = api.feed(profile_id="new", category="all", limit=10, preferred_topics="sports,not-a-category", hidden_ids="hidden-sports,nonexistent-id")

    assert feed["preferred_topics"] == ["sports"]
    assert feed["ranking_mode"] == "topic_preference"
    assert feed["topic_preference_boost"] == 0.3
    assert [item["id"] for item in feed["articles"]][:2] == ["aa-sports", "zz-technology"]
    assert feed["articles"][0]["ranking_score"] > feed["articles"][1]["ranking_score"]
    assert feed["articles"][0]["ranking_preference_boost"] == 0.3
    assert feed["articles"][1]["ranking_preference_boost"] == 0.0
    assert all(item["ranking_features"] is None for item in feed["articles"])
    assert feed["excluded_story_count"] == 1


def test_live_heuristic_returns_feature_diagnostics_for_ranking_inspector(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "diagnostics.sqlite")
    api.live_article_by_id.clear()
    candidates = [
        {"id": "live-tech", "title": "Technology research advances chips", "category": "Technology", "provider_rank": 0, "url": "https://example.org/tech"},
        {"id": "live-sports", "title": "Sports team wins championship", "category": "Sports", "provider_rank": 1, "url": "https://example.org/sports"},
    ]
    monkeypatch.setattr(api, "fetch_headlines", lambda _category, *, country="", force_refresh=False: (candidates, "live"))
    api.initialize_db()

    feed = api.feed(profile_id="technology", category="technology", limit=10)

    assert feed["ranking_mode"] == "content_heuristic"
    assert all(isinstance(item["ranking_score"], float) for item in feed["articles"])
    assert all(set(item["ranking_features"]) == {"recent_popularity", "content_similarity", "category_interest"} for item in feed["articles"])


def test_load_test_endpoint_reports_missing_or_filtered_local_artifact(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "LOAD_TEST_PATH", tmp_path / "load_test.json")
    assert api.load_test_results()["status"] == "not_run"
    api.LOAD_TEST_PATH.write_text('{"requests": 20, "p95_latency_ms": 42.5, "error_rate": 0.05, "endpoint": "private"}', encoding="utf-8")

    report = api.load_test_results()

    assert report["available"] is True
    assert report["p95_latency_ms"] == 42.5
    assert "endpoint" not in report
