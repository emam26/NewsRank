import json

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
    monkeypatch.setattr(news_source, "_request_gdelt", lambda _category: [])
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


def test_gnews_scroll_pages_are_bounded_and_cached(monkeypatch):
    news_source.clear_cache()
    monkeypatch.setattr(news_source, "API_KEY", "local-test-key")
    calls = []

    def fetch(category, page=1):
        calls.append((category, page))
        return [{"id": f"story-{index}", "title": f"Story {index}"} for index in range(10)]

    monkeypatch.setattr(news_source, "_request_headlines", fetch)
    articles, has_more = news_source.fetch_gnews_page("world", 2)
    cached, cached_has_more = news_source.fetch_gnews_page("world", 2)

    assert len(articles) == 10
    assert has_more is cached_has_more is True
    assert cached == articles
    assert calls == [("world", 2)]
    assert news_source.can_fetch_gnews_page(5) is True
    assert news_source.can_fetch_gnews_page(6) is False
    news_source.clear_cache()


def test_news_source_without_key_and_live_headlines_reports_unavailable(monkeypatch):
    monkeypatch.setattr(news_source, "API_KEY", "")
    monkeypatch.setattr(news_source, "FREENEWSAPI_KEY", "")
    monkeypatch.setattr(news_source, "_request_sources", lambda _category: [])
    assert news_source.fetch_headlines("general") == ([], "unavailable")


def test_general_headline_categories_use_whole_words():
    assert news_source._article_category("general", "AI researchers announce a chip design", "") == "Technology"
    assert news_source._article_category("general", "Chairman discusses next year's plans", "") == "World"


def test_provider_status_keeps_error_type_without_request_secrets(monkeypatch):
    monkeypatch.setattr(news_source, "API_KEY", "")
    monkeypatch.setattr(news_source, "FREENEWSAPI_KEY", "sensitive-test-key")
    monkeypatch.setattr(news_source, "RSS_FEEDS", {category: () for category in news_source._CATEGORIES})
    monkeypatch.setattr(news_source, "_request_freenews", lambda _category: (_ for _ in ()).throw(RuntimeError("https://api.example/?key=sensitive-test-key")))
    with news_source._status_lock:
        news_source._provider_history.clear()

    news_source._request_sources("technology")
    status = news_source.get_source_status()
    latest = next(item for item in status["providers"] if item["provider"] == "FreeNewsApi.io")

    assert latest["configured"] is True
    assert latest["status"] == "error"
    assert latest["error_type"] == "RuntimeError"
    assert "sensitive-test-key" not in str(status)
