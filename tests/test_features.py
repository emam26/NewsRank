from newsrank.features import (FEATURE_CONTRACT, FEATURE_CONTRACT_VERSION, batch_candidate_features,
                               article_text, make_vectorizer)


def test_features_share_zero_history_and_personalized_paths():
    articles = [
        {"id": "t1", "category": "Technology", "title": "AI tools for teams", "summary": "Software assistants"},
        {"id": "s1", "category": "Sports", "title": "Cricket match report", "summary": "A close final over"},
    ]
    by_id = {item["id"]: item for item in articles}
    vectorizer, rows = make_vectorizer(articles)
    matrix = vectorizer.transform([f"{item['title']} {item['summary']}" for item in articles])
    cold = batch_candidate_features(articles, [], {}, by_id, vectorizer, rows, matrix)
    warm = batch_candidate_features(articles, ["t1"], {"s1": 2}, by_id, vectorizer, rows, matrix)
    assert cold[0][1:] == [0.0, 0.0]
    assert warm[0][2] == 1.0
    assert warm[1][0] > 0.0


def test_feature_contract_uses_title_only_and_documents_encoder_difference():
    mind_item = {"title": "Title text", "abstract": "MIND abstract"}
    provider_item = {"title": "Title text", "summary": "Publisher metadata snippet"}

    assert FEATURE_CONTRACT["version"] == FEATURE_CONTRACT_VERSION
    assert article_text(mind_item) == article_text(provider_item) == "Title text"
    assert FEATURE_CONTRACT["offline_mind"]["text_fields"] == ["title"]
    assert FEATURE_CONTRACT["online_serving"]["text_fields"] == ["title"]
    assert FEATURE_CONTRACT["offline_mind"]["encoder"] != FEATURE_CONTRACT["online_serving"]["encoder"]
    assert FEATURE_CONTRACT["live_headlines"]["learned_ranker_qualified"] is False
