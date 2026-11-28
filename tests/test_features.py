from newsrank.features import batch_candidate_features, make_vectorizer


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
