from datetime import timedelta

from newsrank.related import related_coverage


def story(article_id, title, domain, published_at="2026-12-01T12:00:00Z"):
    return {
        "id": article_id,
        "title": title,
        "url": f"https://{domain}/story/{article_id}",
        "published_at": published_at,
    }


def test_finds_similar_recent_headlines_from_distinct_publishers():
    articles = [
        story("a", "Senate passes climate spending bill after lengthy debate", "alpha.example"),
        story("b", "Senate approves climate spending bill after debate", "beta.example"),
        story("c", "Arsenal signs young striker before transfer deadline", "gamma.example"),
    ]

    result = related_coverage(articles)

    assert result == {"a": ["b"], "b": ["a"]}


def test_does_not_link_unrelated_topics_or_same_publisher_domain():
    unrelated = [
        story("a", "Earthquake damages buildings near Tokyo", "alpha.example"),
        story("b", "Arsenal signs young striker before transfer deadline", "beta.example"),
    ]
    same_publisher = [
        story("a", "Senate passes climate spending bill after lengthy debate", "www.alpha.example"),
        story("b", "Senate approves climate spending bill after debate", "alpha.example"),
    ]

    assert related_coverage(unrelated) == {}
    assert related_coverage(same_publisher) == {}


def test_requires_nearby_parseable_dates_and_distinct_domains():
    similar = "Senate approves climate spending bill after debate"
    articles = [
        story("missing", similar, "alpha.example", ""),
        story("invalid", similar, "beta.example", "not-a-date"),
        story("old", similar, "gamma.example", "2026-10-01T12:00:00Z"),
    ]

    assert related_coverage(articles) == {}


def test_empty_and_sparse_inputs_are_safe_and_deterministic():
    assert related_coverage([]) == {}
    assert related_coverage([story("only", "One story", "alpha.example")]) == {}

    articles = [
        story("b", "Senate approves climate spending bill after debate", "beta.example"),
        story("a", "Senate passes climate spending bill after lengthy debate", "alpha.example"),
    ]
    assert related_coverage(articles, max_age=timedelta(hours=1)) == related_coverage(articles, max_age=timedelta(hours=1))
