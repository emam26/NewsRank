import json
from urllib.parse import parse_qsl, urlsplit

from newsrank import news_source


class FakeResponse:
    def __init__(self, payload):
        self.body = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return self.body


def test_fetch_headlines_normalizes_attribution_and_caches(monkeypatch):
    news_source.clear_cache()
    monkeypatch.setattr(news_source, "API_KEY", "local-test-key")
    monkeypatch.setattr(news_source, "_request_gdelt", lambda _category, _country="": [])
    calls = []
    monkeypatch.setattr(news_source, "urlopen", lambda *_args, **_kwargs: (
        calls.append(True) or FakeResponse({"articles": [
            {
                "title": "A real headline", "description": "A short summary", "url": "https://publisher.example/story",
                "publishedAt": "2026-11-28T10:00:00Z", "source": {"name": "Publisher", "url": "https://publisher.example"},
            },
            {"title": "Skip insecure links", "url": "http://publisher.example/story", "source": {"name": "Publisher"}},
        ]})
    ))

    articles, state = news_source.fetch_headlines("technology")
    cached, cached_state = news_source.fetch_headlines("technology")

    assert state == cached_state == "live"
    assert len(articles) == 1
    assert articles[0]["source_name"] == "Publisher"
    assert articles[0]["url"] == "https://publisher.example/story"
    assert articles[0]["category"] == "Technology"
    assert articles[0]["id"] == cached[0]["id"]
    assert len(calls) == 1
    news_source.clear_cache()


def test_gnews_scroll_pages_continue_to_provider_limit_and_are_cached(monkeypatch):
    news_source.clear_cache()
    monkeypatch.setattr(news_source, "API_KEY", "local-test-key")
    calls = []

    def fetch(category, page=1, country=""):
        calls.append((category, page, country))
        return [{"id": f"story-{index}", "title": f"Story {index}"} for index in range(10)]

    monkeypatch.setattr(news_source, "_request_headlines", fetch)
    articles, has_more = news_source.fetch_gnews_page("world", 2)
    cached, cached_has_more = news_source.fetch_gnews_page("world", 2)
    _, last_page_has_more = news_source.fetch_gnews_page("world", 100)

    assert len(articles) == 10
    assert has_more is cached_has_more is True
    assert last_page_has_more is False
    assert cached == articles
    assert calls == [("world", 2, ""), ("world", 100, "")]
    assert news_source.can_fetch_gnews_page(6) is True
    assert news_source.can_fetch_gnews_page(100) is True
    assert news_source.can_fetch_gnews_page(101) is False
    news_source.clear_cache()


def test_news_source_without_key_and_live_headlines_reports_unavailable(monkeypatch):
    monkeypatch.setattr(news_source, "API_KEY", "")
    monkeypatch.setattr(news_source, "FREENEWSAPI_KEY", "")
    monkeypatch.setattr(news_source, "_request_sources", lambda _category, _country="": [])
    assert news_source.fetch_headlines("general") == ([], "unavailable")


def test_general_headline_categories_use_whole_words():
    assert news_source._article_category("general", "AI researchers announce a chip design", "") == "Technology"
    assert news_source._article_category("general", "Chairman discusses next year's plans", "") == "World"


def test_provider_status_keeps_error_type_without_request_secrets(monkeypatch):
    monkeypatch.setattr(news_source, "API_KEY", "")
    monkeypatch.setattr(news_source, "FREENEWSAPI_KEY", "sensitive-test-key")
    monkeypatch.setattr(news_source, "RSS_FEEDS", {category: () for category in news_source._CATEGORIES})
    monkeypatch.setattr(news_source, "_request_freenews", lambda _category, _country="": (_ for _ in ()).throw(RuntimeError("https://api.example/?key=sensitive-test-key")))
    with news_source._status_lock:
        news_source._provider_history.clear()

    news_source._request_sources("technology")
    status = news_source.get_source_status()
    latest = next(item for item in status["providers"] if item["provider"] == "FreeNewsApi.io")

    assert latest["configured"] is True
    assert latest["status"] == "error"
    assert latest["error_type"] == "RuntimeError"
    assert "sensitive-test-key" not in str(status)


def test_country_filters_are_sent_to_apis_and_unfiltered_rss_is_skipped(monkeypatch):
    calls = []
    monkeypatch.setattr(news_source, "FREENEWSAPI_KEY", "test-free-key")
    monkeypatch.setattr(news_source, "API_KEY", "test-gnews-key")
    monkeypatch.setattr(news_source, "RSS_FEEDS", {"technology": ("https://rss.example/feed",)})
    monkeypatch.setattr(news_source, "_request_freenews", lambda category, country="": calls.append(("free", category, country)) or [])
    monkeypatch.setattr(news_source, "_request_headlines", lambda category, page=1, country="": calls.append(("gnews", category, country)) or [])
    monkeypatch.setattr(news_source, "_request_gdelt", lambda category, country="": calls.append(("gdelt", category, country)) or [])
    monkeypatch.setattr(news_source, "_request_rss", lambda *_args: calls.append(("rss",)) or [])

    assert news_source._request_sources("technology", "BD") == []
    assert sorted(calls) == [("free", "technology", "BD"), ("gdelt", "technology", "BD"), ("gnews", "technology", "BD")]


def test_headline_cache_is_separate_by_country(monkeypatch):
    news_source.clear_cache()
    calls = []
    def fetch(category, country=""):
        calls.append((category, country))
        return [{"id": country or "global", "title": country or "global"}]
    monkeypatch.setattr(news_source, "_request_sources", fetch)

    bangladesh, _ = news_source.fetch_headlines("general", country="BD")
    united_states, _ = news_source.fetch_headlines("general", country="US")
    cached_bangladesh, _ = news_source.fetch_headlines("general", country="BD")

    assert [story["id"] for story in (bangladesh[0], united_states[0], cached_bangladesh[0])] == ["BD", "US", "BD"]
    assert calls == [("general", "BD"), ("general", "US")]
    news_source.clear_cache()


def test_gdelt_and_gnews_country_parameters_use_provider_formats(monkeypatch):
    urls = []
    monkeypatch.setattr(news_source, "urlopen", lambda request, **_kwargs: urls.append(request.full_url) or FakeResponse({"articles": []}))
    monkeypatch.setattr(news_source, "API_KEY", "test-key")

    assert news_source._request_gdelt("world", "BD") == []
    assert news_source._request_headlines("world", country="BD") == []
    gdelt_query = dict(parse_qsl(urlsplit(urls[0]).query))
    gnews_query = dict(parse_qsl(urlsplit(urls[1]).query))
    assert "sourcecountry:bangladesh" in gdelt_query["query"]
    assert gnews_query["country"] == "bd"


def test_freenews_country_code_is_sent_as_filter(monkeypatch):
    calls = []
    monkeypatch.setattr(news_source, "_freenews_request", lambda path, params: calls.append((path, params)) or {"data": []})

    assert news_source._request_freenews("general", "BD") == []
    assert calls[0][0] == "/v1/news"
    assert calls[0][1]["country"] == "BD"
