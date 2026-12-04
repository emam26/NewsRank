import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4
from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from newsrank import api, news_source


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


def test_concurrent_event_idempotency_on_sqlite(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "concurrent-events.sqlite")
    monkeypatch.setattr(api, "fetch_headlines", lambda _category, *, country="", force_refresh=False: ([], "demo"))
    api.initialize_db()
    impression_id, article_id = str(uuid4()), "world-01"
    with api.connect() as db:
        db.execute("INSERT INTO impressions(id, profile_id, created_at, source_mode, ranking_mode, surface) VALUES (?, ?, ?, ?, ?, ?)",
                   (impression_id, "new", datetime.now(timezone.utc).isoformat(), "test", "test", "for_you"))
        db.execute("INSERT INTO impression_items(impression_id, article_id, position, article_data) VALUES (?, ?, ?, ?)",
                   (impression_id, article_id, 1, '{"id":"world-01"}'))
    payload = api.EventRequest(event_id=uuid4(), impression_id=impression_id, profile_id="new",
                               article_id=article_id, event_type="preview_open")
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: api.record_event(payload), range(8)))
    assert sum(not result["duplicate"] for result in results) == 1
    assert sum(result["duplicate"] for result in results) == 7

    exposure = api.ExposureRequest(event_id=uuid4(), impression_id=impression_id,
                                   profile_id="new", article_id=article_id)
    with ThreadPoolExecutor(max_workers=8) as pool:
        exposures = list(pool.map(lambda _: api.record_exposure(exposure), range(8)))
    assert sum(not result["duplicate"] for result in exposures) == 1
    assert sum(result["duplicate"] for result in exposures) == 7


def test_profile_deletion_cascades_reader_rows_on_sqlite(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "profile-delete.sqlite")
    monkeypatch.setattr(api, "fetch_headlines", lambda *_args, **_kwargs: ([], "demo"))
    api.initialize_db()
    feed = api.feed(profile_id="new", category="all", limit=1)
    article_id = feed["articles"][0]["id"]
    api.record_event(api.EventRequest(event_id=uuid4(), impression_id=feed["impression_id"], profile_id="new",
                                      article_id=article_id, event_type="preview_open"))
    api.click("world-01", api.ClickRequest(profile_id="new"))
    with api.connect(write=True) as db:
        db.execute("INSERT INTO public_sessions VALUES (?, ?, ?, ?)",
                   ("synthetic-session", "new", "2026-12-05T00:00:00+00:00", "2026-12-04T00:00:00+00:00"))
        db.execute("DELETE FROM profiles WHERE id='new'")
    with api.connect() as db:
        for table in ("clicks", "impressions", "events", "feedback_events", "exposures", "public_sessions", "event_id_registry"):
            assert db.execute(f"SELECT COUNT(*) FROM {table} WHERE profile_id='new'").fetchone()[0] == 0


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


def test_request_metrics_use_nearest_rank_for_p95(monkeypatch):
    monkeypatch.setattr(api, "latencies", [10.0, 20.0, 30.0, 40.0])
    result = api.request_metrics()
    assert result == {"requests": 4, "p50_ms": 20.0, "p95_ms": 40.0}


def test_load_test_endpoint_reports_missing_or_filtered_local_artifact(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "LOAD_TEST_PATH", tmp_path / "load_test.json")
    assert api.load_test_results()["status"] == "not_run"
    api.LOAD_TEST_PATH.write_text('{"requests": 20, "p95_latency_ms": 42.5, "error_rate": 0.05, "endpoint": "private"}', encoding="utf-8")

    report = api.load_test_results()

    assert report["available"] is True
    assert report["p95_latency_ms"] == 42.5
    assert "endpoint" not in report


def test_gdelt_search_adapter_uses_bounded_plain_phrase_and_normalizes_results(monkeypatch):
    calls = []

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return json.dumps({"articles": [{
                "title": "A climate headline", "url": "https://publisher.example/story",
                "domain": "publisher.example", "seendate": "20261201T101112Z",
            }]}).encode("utf-8")

    monkeypatch.setattr(news_source, "urlopen", lambda request, **kwargs: calls.append((request, kwargs)) or FakeResponse())

    articles = news_source._request_gdelt_search(" climate   OR sourcecountry:unitedstates ", country="BD", timespan="7d")

    request, kwargs = calls[0]
    params = parse_qs(urlsplit(request.full_url).query)
    assert params["query"] == ['"climate OR sourcecountry unitedstates" sourcecountry:bangladesh sourcelang:english']
    assert params["mode"] == ["ArtList"]
    assert params["format"] == ["json"]
    assert params["timespan"] == ["7d"]
    assert params["maxrecords"] == [str(news_source.SEARCH_RESULT_LIMIT)]
    assert kwargs["timeout"] == news_source.REQUEST_TIMEOUT_SECONDS
    assert articles[0]["title"] == "A climate headline"
    assert articles[0]["provider_name"] == "GDELT"
    assert articles[0]["source_name"] == "publisher.example"
    assert articles[0]["published_at"] == "2026-12-01T10:11:12+00:00"


def test_search_cache_keys_query_country_and_timespan_and_can_refresh(monkeypatch):
    news_source.clear_cache()
    monkeypatch.setattr(news_source, "API_KEY", "")
    monkeypatch.setattr(news_source, "FREENEWSAPI_KEY", "")
    calls = []

    def fetch(query, *, country="", timespan="24h"):
        calls.append((query, country, timespan))
        return []

    monkeypatch.setattr(news_source, "_request_gdelt_search", fetch)
    assert news_source.fetch_search_headlines("  AI   chips ", country="bd")[1] == "live"
    assert news_source.fetch_search_headlines("AI chips", country="BD")[1] == "live"
    assert news_source.fetch_search_headlines("AI chips", country="BD", timespan="7d")[1] == "live"
    assert news_source.fetch_search_headlines("AI chips", country="BD", timespan="7d", force_refresh=True)[1] == "live"

    assert calls == [("AI chips", "BD", "24h"), ("AI chips", "BD", "7d"), ("AI chips", "BD", "7d")]
    news_source.clear_cache()


def test_search_cache_is_bounded_and_refresh_failure_uses_stale_query_results(monkeypatch):
    news_source.clear_cache()
    monkeypatch.setattr(news_source, "API_KEY", "")
    monkeypatch.setattr(news_source, "FREENEWSAPI_KEY", "")
    monkeypatch.setattr(news_source, "SEARCH_CACHE_MAX_ENTRIES", 2)
    fail = False

    def fetch(query, *, country="", timespan="24h"):
        if fail:
            raise news_source.NewsSourceError("private provider detail")
        return [{"id": query, "title": query, "published_at": datetime.now(timezone.utc).isoformat()}]

    monkeypatch.setattr(news_source, "_request_gdelt_search", fetch)
    for query in ("first story", "second story", "third story"):
        news_source.fetch_search_headlines(query)
    assert len(news_source._search_cache) == 2

    fail = True
    articles, state, provider = news_source.fetch_search_headlines("third story", force_refresh=True)

    assert state == "stale"
    assert provider == "GDELT"
    assert articles[0]["id"] == "third story"
    news_source.clear_cache()


def test_search_endpoint_records_surface_without_logging_or_storing_query(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "search.sqlite")
    monkeypatch.setattr(api, "METRICS_PATH", tmp_path / "requests.jsonl")
    calls = []
    story = {
        "id": "search-story", "title": "A publisher headline", "category": "World",
        "url": "https://publisher.example/search-story", "source_name": "Example Publisher",
        "provider_name": "GDELT", "provider_rank": 0,
    }
    monkeypatch.setattr(api, "fetch_search_headlines", lambda query, **kwargs: calls.append((query, kwargs)) or ([story], "live", "GDELT"))
    api.initialize_db()

    with TestClient(api.app) as client:
        response = client.post("/api/search", json={
            "query": "  sentinelxylophone   world news ", "profile_id": "new", "country": "bd", "timespan": "7d",
        })

    assert response.status_code == 200
    body = response.json()
    assert body["surface"] == "search"
    assert body["profile_id"] == "new"
    assert body["country"] == "BD"
    assert body["timespan"] == "7d"
    assert body["source_mode"] == "live"
    assert body["source_provider"] == "GDELT"
    assert body["articles"] == [{**story, "related_ids": []}]
    assert "query" not in body
    assert calls == [("sentinelxylophone world news", {"country": "BD", "timespan": "7d", "force_refresh": False})]
    with api.connect() as db:
        impression = db.execute("SELECT profile_id, surface, source_mode, ranking_mode FROM impressions").fetchone()
        stored_items = db.execute("SELECT article_data FROM impression_items").fetchall()
    assert tuple(impression) == ("new", "search", "live", "gdelt_search")
    assert "sentinelxylophone" not in str([row[0] for row in stored_items])
    assert "sentinelxylophone" not in (tmp_path / "requests.jsonl").read_text(encoding="utf-8")


def test_search_validation_empty_results_and_sanitized_provider_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "search-validation.sqlite")
    api.initialize_db()
    monkeypatch.setattr(api, "fetch_search_headlines", lambda *_args, **_kwargs: ([], "unavailable", None))

    with TestClient(api.app) as client:
        empty = client.post("/api/search", json={"query": "no matching stories"})
        blank = client.post("/api/search", json={"query": "   "})
        oversized = client.post("/api/search", json={"query": "x" * 161})
        bad_country = client.post("/api/search", json={"query": "news", "country": "XX"})
        bad_timespan = client.post("/api/search", json={"query": "news", "timespan": "30d"})

    assert empty.status_code == 200
    assert empty.json()["source_mode"] == "unavailable"
    assert empty.json()["articles"] == []
    assert blank.status_code == oversized.status_code == bad_timespan.status_code == 422
    assert bad_country.status_code == 400
    with api.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM impression_items").fetchone()[0] == 0
        assert db.execute("SELECT surface FROM impressions").fetchone()[0] == "search"

    monkeypatch.setattr(api, "fetch_search_headlines", lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("private provider diagnostics")))
    with TestClient(api.app) as client:
        failed = client.post("/api/search", json={"query": "secret terms"})
    assert failed.status_code == 502
    assert failed.json()["detail"] == "News search is temporarily unavailable."
    assert "private provider diagnostics" not in failed.text


def test_feed_impressions_get_explicit_surface_and_legacy_rows_migrate_safely(tmp_path, monkeypatch):
    db_path = tmp_path / "surface.sqlite"
    monkeypatch.setattr(api, "DB_PATH", db_path)
    monkeypatch.setattr(api, "fetch_headlines", lambda *_args, **_kwargs: ([], "demo"))
    with sqlite3.connect(db_path) as db:
        db.execute("CREATE TABLE profiles(id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL)")
        db.execute("INSERT INTO profiles VALUES ('new', 'New reader', 'Legacy profile')")
        db.execute("CREATE TABLE impressions(id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, created_at TEXT NOT NULL, source_mode TEXT NOT NULL, ranking_mode TEXT NOT NULL)")
        db.execute("INSERT INTO impressions VALUES ('legacy-id', 'new', '2026-12-01T00:00:00+00:00', 'demo', 'sample_popularity')")

    api.initialize_db()
    for tab in ("for-you", "trending"):
        api.feed(profile_id="new", tab=tab, limit=1)
    with api.connect() as db:
        surfaces = [row[0] for row in db.execute("SELECT surface FROM impressions ORDER BY created_at, id")]

    assert surfaces.count("legacy") == 1
    assert surfaces.count("for_you") == 1
    assert surfaces.count("headlines") == 1


def test_publisher_and_title_mutes_apply_before_ranking_storage_and_survive_cursor_pages(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "muted-feed.sqlite")
    monkeypatch.setattr(api, "METRICS_PATH", tmp_path / "muted-feed-requests.jsonl")

    def story(index, *, title=None, publisher="Allowed Press", domain="allowed.example"):
        return {
            "id": f"mute-story-{index}", "title": title or f"Independent headline {index}",
            "category": "World", "subcategory": publisher, "source_name": publisher,
            "source_url": f"https://{domain}", "url": f"https://{domain}/story-{index}",
            "provider_name": "GNews", "provider_rank": index,
        }

    first_batch = [
        story(0, publisher="Blocked Press", domain="blocked.example"),
        story(1, publisher="Allowed Press", domain="muted-domain.example"),
        story(2, title="Sponsored Offer: special coverage"),
        *[story(index) for index in range(3, 10)],
    ]
    next_batch = [
        story(10, publisher="Blocked Press", domain="blocked.example"),
        story(11, publisher="Allowed Press", domain="muted-domain.example"),
        story(12, title="The Sponsored Offer is back"),
        *[story(index) for index in range(13, 17)],
    ]
    monkeypatch.setattr(api, "fetch_headlines", lambda *_args, **_kwargs: (first_batch, "live"))
    monkeypatch.setattr(api, "can_fetch_gnews_page", lambda page: 2 <= page <= 100)
    page_calls = []
    monkeypatch.setattr(api, "fetch_gnews_page", lambda category, page, country="": page_calls.append((category, page, country)) or (next_batch, False))
    api.initialize_db()
    mute_params = [
        ("profile_id", "new"), ("category", "all"), ("limit", "4"),
        ("muted_publishers", "Blocked Press"), ("muted_publishers", "muted-domain.example"),
        ("muted_title_phrases", "sponsored offer"),
    ]

    with TestClient(api.app) as client:
        first_response = client.get("/api/feed", params=mute_params)
        assert first_response.status_code == 200
        first = first_response.json()
        assert first["muted_story_count"] == 3
        assert all("mute-story-0" != item["id"] for item in first["articles"])
        changed_filters = client.get("/api/feed", params=[
            ("profile_id", "new"), ("category", "all"), ("limit", "4"), ("cursor", first["next_cursor"]),
        ])
        assert changed_filters.status_code == 400

        pages = [first]
        while pages[-1]["next_cursor"]:
            response = client.get("/api/feed", params=[*mute_params, ("cursor", pages[-1]["next_cursor"])])
            assert response.status_code == 200
            pages.append(response.json())
    story_ids = [item["id"] for page in pages for item in page["articles"]]
    assert len(story_ids) == len(set(story_ids))
    assert not set(story_ids) & {"mute-story-0", "mute-story-1", "mute-story-2", "mute-story-10", "mute-story-11", "mute-story-12"}
    assert page_calls == [("general", 2, "")]
    assert pages[-1]["muted_story_count"] == 6
    with api.connect() as db:
        stored_ids = {row[0] for row in db.execute("SELECT article_id FROM impression_items")}
    assert stored_ids == set(story_ids)
    assert not stored_ids & {"mute-story-0", "mute-story-1", "mute-story-2", "mute-story-10", "mute-story-11", "mute-story-12"}


def test_category_spread_is_deterministic_post_rank_and_focused_preserves_default(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "category-spread.sqlite")
    categories = ["Technology", "Technology", "Technology", "Business", "Business", "World", "Health"]
    stories = [
        {"id": f"spread-{index}", "title": f"Headline {index}", "category": category,
         "provider_name": "GDELT", "provider_rank": index, "url": f"https://spread.example/{index}"}
        for index, category in enumerate(categories)
    ]
    monkeypatch.setattr(api, "fetch_headlines", lambda *_args, **_kwargs: (stories, "live"))
    api.initialize_db()

    focused = api.feed(profile_id="new", category="all", limit=20)
    balanced = api.feed(profile_id="new", category="all", limit=20, category_spread="balanced")
    broad = api.feed(profile_id="new", category="all", limit=20, category_spread="broad")
    balanced_again = api.feed(profile_id="new", category="all", limit=20, category_spread="balanced")
    headlines = api.feed(profile_id="new", tab="trending", category="all", limit=20, category_spread="broad")

    ids = lambda response: [item["id"] for item in response["articles"]]
    assert focused["category_spread"] == "focused"
    assert ids(focused) == [f"spread-{index}" for index in range(7)]
    assert ids(balanced) == ["spread-0", "spread-3", "spread-5", "spread-6", "spread-1", "spread-4", "spread-2"]
    assert ids(broad) == ["spread-0", "spread-3", "spread-5", "spread-6", "spread-1", "spread-2", "spread-4"]
    assert ids(balanced_again) == ids(balanced)
    assert headlines["category_spread"] == "focused"
    assert ids(headlines) == [f"spread-{index}" for index in range(7)]
    focused_scores = {item["id"]: item["ranking_score"] for item in focused["articles"]}
    assert {item["id"]: item["ranking_score"] for item in broad["articles"]} == focused_scores
    focused_features = {item["id"]: item["ranking_features"] for item in focused["articles"]}
    assert {item["id"]: item["ranking_features"] for item in broad["articles"]} == focused_features


def test_feed_and_search_attach_related_ids_as_discovery_hints(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "related-responses.sqlite")
    articles = [
        {"id": "related-a", "title": "Senate passes climate spending bill after lengthy debate",
         "category": "World", "source_name": "Alpha News", "provider_name": "GDELT",
         "url": "https://alpha.example/story/a", "published_at": "2026-12-01T12:00:00Z", "provider_rank": 0},
        {"id": "related-b", "title": "Senate approves climate spending bill after debate",
         "category": "World", "source_name": "Beta News", "provider_name": "GDELT",
         "url": "https://beta.example/story/b", "published_at": "2026-12-01T12:30:00Z", "provider_rank": 1},
    ]
    monkeypatch.setattr(api, "fetch_headlines", lambda *_args, **_kwargs: (articles, "live"))
    monkeypatch.setattr(api, "fetch_search_headlines", lambda *_args, **_kwargs: (articles, "live", "GDELT"))
    relation_calls = []

    def related_for_fixture(items):
        relation_calls.append([item["id"] for item in items])
        return {"related-a": ["related-b"], "related-b": ["related-a"]}

    monkeypatch.setattr(api, "related_coverage", related_for_fixture)
    api.initialize_db()

    feed = api.feed(profile_id="new", category="all", limit=10)
    search = api.search(api.SearchRequest(query="climate spending", profile_id="new"))

    feed_by_id = {item["id"]: item["related_ids"] for item in feed["articles"]}
    search_by_id = {item["id"]: item["related_ids"] for item in search["articles"]}
    assert feed_by_id == search_by_id == {"related-a": ["related-b"], "related-b": ["related-a"]}
    assert relation_calls == [["related-a", "related-b"], ["related-a", "related-b"]]
    assert "do not verify accuracy" in feed["related_coverage_note"]
    assert "do not verify accuracy" in search["related_coverage_note"]


def test_feedback_events_are_reversible_idempotent_and_excluded_from_ranking_history(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "feedback.sqlite")
    monkeypatch.setattr(api, "fetch_headlines", lambda *_args, **_kwargs: ([], "demo"))
    api.initialize_db()

    initial_feed = api.feed(profile_id="new", category="all", limit=3)
    original_ids = [article["id"] for article in initial_feed["articles"]]
    article_id = original_ids[0]
    base = {"impression_id": initial_feed["impression_id"], "profile_id": "new", "article_id": article_id}
    save = api.EventRequest(event_id=uuid4(), **base, event_type="save")

    assert api.record_event(save) == {"ok": True, "duplicate": False, "event_id": str(save.event_id), "event_type": "save"}
    assert api.record_event(save) == {"ok": True, "duplicate": True, "event_id": str(save.event_id), "event_type": "save"}
    with pytest.raises(HTTPException) as reused_id:
        api.record_event(api.EventRequest(event_id=save.event_id, **base, event_type="unsave"))
    assert reused_id.value.status_code == 409

    for event_type in ("unsave", "hide", "unhide"):
        api.record_event(api.EventRequest(event_id=uuid4(), **base, event_type=event_type))

    next_feed = api.feed(profile_id="new", category="all", limit=3)
    assert next_feed["history_count"] == initial_feed["history_count"] == 0
    assert next_feed["ranking_mode"] == initial_feed["ranking_mode"]
    assert [article["id"] for article in next_feed["articles"]] == original_ids
    assert api.interaction_history(profile_id="new")["entries"] == []

    with api.connect() as db:
        feedback_rows = db.execute("SELECT event_type FROM feedback_events ORDER BY created_at, event_id").fetchall()
        ranking_event_count = db.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    assert sorted(row[0] for row in feedback_rows) == ["hide", "save", "unhide", "unsave"]
    assert ranking_event_count == 0
    counts = api.engagement_metrics()["feedback_action_counts"]
    assert counts == {"save": 1, "unsave": 1, "hide": 1, "unhide": 1}

    cleared = api.clear_interaction_history(profile_id="new")
    assert cleared == {"ok": True, "deleted": 4}
    with api.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM feedback_events WHERE profile_id='new'").fetchone()[0] == 0
    assert api.engagement_metrics()["feedback_action_counts"] == {"save": 0, "unsave": 0, "hide": 0, "unhide": 0}


def test_feedback_events_require_matching_profile_and_impression_item(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "feedback-ownership.sqlite")
    monkeypatch.setattr(api, "fetch_headlines", lambda *_args, **_kwargs: ([], "demo"))
    api.initialize_db()
    feed = api.feed(profile_id="new", category="all", limit=2)
    article_id = feed["articles"][0]["id"]

    wrong_profile = api.EventRequest(
        event_id=uuid4(), impression_id=feed["impression_id"], profile_id="sports",
        article_id=article_id, event_type="hide",
    )
    wrong_item = api.EventRequest(
        event_id=uuid4(), impression_id=feed["impression_id"], profile_id="new",
        article_id="not-in-this-impression", event_type="save",
    )
    for payload in (wrong_profile, wrong_item):
        with pytest.raises(HTTPException) as rejected:
            api.record_event(payload)
        assert rejected.value.status_code == 404

    with api.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM feedback_events").fetchone()[0] == 0


def test_search_engagement_is_separate_from_recommendation_funnel(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "surface-engagement.sqlite")
    api.live_article_by_id.clear()
    feed_story = {
        "id": "surface-feed-story", "title": "Technology headline", "category": "Technology",
        "source_name": "Feed News", "provider_name": "GDELT", "url": "https://feed.example/story",
        "published_at": "2026-12-02T10:00:00Z", "provider_rank": 0,
    }
    search_story = {
        "id": "surface-search-story", "title": "Search result headline", "category": "World",
        "source_name": "Search News", "provider_name": "GDELT", "url": "https://search.example/story",
        "published_at": "2026-12-02T10:30:00Z", "provider_rank": 0,
    }
    monkeypatch.setattr(api, "fetch_headlines", lambda *_args, **_kwargs: ([feed_story], "live"))
    monkeypatch.setattr(api, "fetch_search_headlines", lambda *_args, **_kwargs: ([search_story], "live", "GDELT"))
    api.initialize_db()

    feed = api.feed(profile_id="new", category="all", limit=5)
    search = api.search(api.SearchRequest(query="search result", profile_id="new"))
    for served, event_type in ((feed, "save"), (search, "hide")):
        article_id = served["articles"][0]["id"]
        fields = {"impression_id": served["impression_id"], "profile_id": "new", "article_id": article_id}
        api.record_exposure(api.ExposureRequest(event_id=uuid4(), **fields))
        api.record_event(api.EventRequest(event_id=uuid4(), **fields, event_type="preview_open"))
        api.record_event(api.EventRequest(event_id=uuid4(), **fields, event_type=event_type))

    metrics = api.engagement_metrics()
    assert metrics["served_items"] == 1
    assert metrics["viewport_exposures"] == 1
    assert metrics["previewed_items"] == 1
    assert metrics["feedback_action_counts"] == {"save": 1, "unsave": 0, "hide": 0, "unhide": 0}
    assert sum(row["served"] for row in metrics["position_funnel"]) == 1
    assert metrics["surfaces"]["for_you"]["served_items"] == 1
    assert metrics["surfaces"]["search"] == {
        "served_items": 1, "viewport_exposures": 1, "previewed_items": 1,
        "publisher_clicked_items": 0, "feedback_action_counts": {"save": 0, "unsave": 0, "hide": 1, "unhide": 0},
        "exposure_rate": 1.0,
    }

    next_feed = api.feed(profile_id="new", category="all", limit=5)
    assert next_feed["history_count"] == 1
    assert next_feed["ranking_mode"] == "content_heuristic"
