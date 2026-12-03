"""Compact title-only NRMS baseline for offline MIND impression ranking."""

from __future__ import annotations

import json
import math
import random
import re
import time
from collections import Counter
from pathlib import Path

import numpy as np
import torch
from torch import Tensor, nn
from torch.nn.functional import cross_entropy

from .metrics import impression_metrics, ranking_metrics, summarize_metrics

SEED = 17
HISTORY_LIMIT = 50
TITLE_LIMIT = 30
DIMENSION = 128
HEADS = 4
DROPOUT = 0.2
LEARNING_RATE = 0.001
BATCH_SIZE = 64
EVAL_BATCH_SIZE = 256
ARTICLE_BATCH_SIZE = 512
NEGATIVES = 4
MAX_EPOCHS = 20
PATIENCE = 5
PAD, UNKNOWN = 0, 1
WORDS = re.compile(r"\w+", re.UNICODE)


class AttentionEncoder(nn.Module):
    """Self-attention followed by a learned additive pooling query."""

    def __init__(self):
        super().__init__()
        self.self_attention = nn.MultiheadAttention(DIMENSION, HEADS, batch_first=True)
        self.pool_features = nn.Linear(DIMENSION, DIMENSION)
        self.pool_score = nn.Linear(DIMENSION, 1, bias=False)

    def forward(self, inputs: Tensor, present: Tensor) -> Tensor:
        ignore = ~present
        # Keep one key available to softmax for fully padded rows.
        ignore[:, 0] &= present.any(dim=1)
        contextual, _ = self.self_attention(inputs, inputs, inputs, key_padding_mask=ignore, need_weights=False)
        logits = self.pool_score(self.pool_features(contextual).tanh()).squeeze(-1)
        weights = logits.masked_fill(ignore, -torch.inf).softmax(dim=-1).masked_fill(~present, 0)
        return torch.bmm(weights.unsqueeze(1), contextual).squeeze(1)


class NRMS(nn.Module):
    def __init__(self, vocabulary_size: int):
        super().__init__()
        self.words = nn.Embedding(vocabulary_size, DIMENSION, padding_idx=PAD)
        self.embedding_dropout = nn.Dropout(DROPOUT)
        self.news = AttentionEncoder()
        self.user = AttentionEncoder()

    def encode_news(self, titles: Tensor) -> Tensor:
        return self.news(self.embedding_dropout(self.words(titles)), titles.ne(PAD))


def _titles(all_news, fit_groups):
    tokens = {
        str(article_id): WORDS.findall(str(title).casefold())[:TITLE_LIMIT]
        for article_id, title in all_news[["id", "title"]].itertuples(index=False, name=None)
    }
    fit_articles = {article_id for group in fit_groups for article_id in group["article_ids"]}
    fit_articles.update(article_id for group in fit_groups for article_id in group["history"][-HISTORY_LIMIT:])
    counts = Counter(word for article_id in fit_articles for word in tokens.get(article_id, ()))
    # Map rare fit words to UNKNOWN so its embedding can learn from the fit split.
    vocabulary = {word: index for index, word in enumerate(sorted(word for word, count in counts.items() if count >= 2), 2)}
    article_rows = {}
    title_matrix = np.zeros((len(tokens) + 1, TITLE_LIMIT), dtype=np.int64)
    for row, (article_id, words) in enumerate(tokens.items(), 1):
        article_rows[article_id] = row
        encoded = [vocabulary.get(word, UNKNOWN) for word in words] or [UNKNOWN]
        title_matrix[row, :len(encoded)] = encoded
    return vocabulary, article_rows, title_matrix


def _impressions(groups, article_rows):
    histories = np.zeros((len(groups), HISTORY_LIMIT), dtype=np.int64)
    candidates = []
    for row, group in enumerate(groups):
        history = [article_rows[item] for item in group["history"][-HISTORY_LIMIT:] if item in article_rows]
        histories[row, :len(history)] = history
        candidates.append(np.array([article_rows[item] for item in group["article_ids"]], dtype=np.int64))
    return histories, candidates


def _training_examples(groups, candidates):
    examples = []
    for row, (group, article_ids) in enumerate(zip(groups, candidates)):
        positives = [item for item, label in zip(article_ids, group["labels"]) if label]
        negatives = [item for item, label in zip(article_ids, group["labels"]) if not label]
        if negatives:
            examples.extend((row, positive, negatives) for positive in positives)
    if not examples:
        raise ValueError("NRMS training needs at least one impression with clicked and unclicked candidates")
    return examples


def _train_epoch(model, optimizer, titles, histories, examples, rng):
    model.train()
    order = list(range(len(examples)))
    rng.shuffle(order)
    total_loss = torch.zeros((), device=titles.device)
    for start in range(0, len(order), BATCH_SIZE):
        batch = [examples[index] for index in order[start:start + BATCH_SIZE]]
        history = histories[[row for row, _, _ in batch]]
        sampled = np.zeros((len(batch), 1 + NEGATIVES), dtype=np.int64)
        for row, (_, positive, negatives) in enumerate(batch):
            chosen = rng.sample(negatives, min(len(negatives), NEGATIVES))
            sampled[row, :1 + len(chosen)] = [positive, *chosen]

        # Encode each distinct title once per batch and gather its vector back into each impression.
        article_ids = np.concatenate((history, sampled), axis=1)
        unique, inverse = np.unique(article_ids, return_inverse=True)
        encoded = model.encode_news(titles[torch.as_tensor(unique, device=titles.device)])
        vectors = encoded[torch.as_tensor(inverse.reshape(article_ids.shape), device=titles.device)]
        present = torch.as_tensor(article_ids != PAD, device=titles.device)
        user = model.user(vectors[:, :HISTORY_LIMIT], present[:, :HISTORY_LIMIT])
        logits = torch.bmm(vectors[:, HISTORY_LIMIT:], user.unsqueeze(-1)).squeeze(-1)
        logits = logits.masked_fill(~present[:, HISTORY_LIMIT:], -torch.inf)
        target = torch.zeros(len(batch), dtype=torch.long, device=titles.device)
        loss = cross_entropy(logits, target)
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        optimizer.step()
        total_loss += loss.detach() * len(batch)
    result = float(total_loss.item() / len(order))
    if not math.isfinite(result):
        raise ValueError("NRMS training produced non-finite loss")
    return result


def _evaluation_articles(histories, candidates, article_count, device):
    used = np.zeros(article_count, dtype=bool)
    used[histories] = True
    if candidates:
        used[np.concatenate(candidates)] = True
    return torch.as_tensor(np.flatnonzero(used), device=device)


@torch.inference_mode()
def _score(model, titles, histories, candidates, article_rows):
    model.eval()
    news = torch.zeros((len(titles), DIMENSION), device=titles.device)
    for rows in article_rows.split(ARTICLE_BATCH_SIZE):
        news[rows] = model.encode_news(titles[rows])
    for start in range(0, len(candidates), EVAL_BATCH_SIZE):
        batch = candidates[start:start + EVAL_BATCH_SIZE]
        history = torch.as_tensor(histories[start:start + len(batch)], device=titles.device)
        users = model.user(news[history], history.ne(PAD))
        sizes = [len(items) for items in batch]
        items = torch.as_tensor(np.concatenate(batch), device=titles.device)
        owners = torch.as_tensor(np.repeat(np.arange(len(batch)), sizes), device=titles.device)
        scores = (news[items] * users[owners]).sum(dim=1).cpu().numpy()
        if not np.isfinite(scores).all():
            raise ValueError("NRMS scoring produced non-finite scores")
        yield from np.split(scores, np.cumsum(sizes)[:-1])


def _per_impression_ndcg(group, scores):
    if any(group["labels"]):
        return impression_metrics(group["labels"], scores, group["article_ids"])[0]
    return None


def _evaluate(groups, scores, ndcg=None):
    metrics = [
        ranking_metrics(group["labels"], result, group["article_ids"])
        for group, result in zip(groups, scores, strict=True)
    ]
    if ndcg is not None:
        ndcg.extend(row["ndcg_at_10"] for row in metrics)
    return summarize_metrics(metrics)


def _checkpoint(path, model, vocabulary, epoch):
    torch.save({
        "version": 1,
        "epoch": epoch,
        "state_dict": model.state_dict(),
        "vocabulary": vocabulary,
        "dimension": DIMENSION,
        "heads": HEADS,
        "title_limit": TITLE_LIMIT,
        "history_limit": HISTORY_LIMIT,
    }, path)


def _log_epoch(log, phase, epoch, loss, seconds, ndcg=None):
    row = {"phase": phase, "epoch": epoch, "loss": loss, "seconds": round(seconds, 3)}
    if ndcg is not None:
        row["validation_ndcg_at_10"] = ndcg
    log.write(json.dumps(row, allow_nan=False) + "\n")
    log.flush()
    print(f"NRMS {phase} epoch {epoch} | loss {loss:.5f}"
          + (f" | validation nDCG@10 {ndcg:.5f}" if ndcg is not None else ""), flush=True)


def train_and_score(fit_groups, tune_groups, full_groups, test_groups, all_news, run_dir, device):
    """Select a fit checkpoint by validation nDCG@10, then refit for holdout scoring."""
    run_dir = Path(run_dir)
    model_dir = run_dir / "models"
    model_dir.mkdir(parents=True, exist_ok=True)
    best_path = model_dir / "nrms_best.pt"
    final_path = model_dir / "nrms.pt"
    log_path = run_dir / "nrms_epochs.jsonl"
    device = torch.device(device)
    vocabulary, article_rows, title_matrix = _titles(all_news, fit_groups)
    titles = torch.as_tensor(title_matrix, device=device)
    fit_history, fit_candidates = _impressions(fit_groups, article_rows)
    tune_history, tune_candidates = _impressions(tune_groups, article_rows)
    fit_articles = _evaluation_articles(fit_history, fit_candidates, len(titles), device)
    tune_articles = _evaluation_articles(tune_history, tune_candidates, len(titles), device)
    fit_examples = _training_examples(fit_groups, fit_candidates)
    best_epoch, best_score = 0, -math.inf
    scores = {}
    impression_ndcg = {"validation": [], "test": []}
    start = time.perf_counter()
    with log_path.open("w", encoding="utf-8") as log:
        torch.manual_seed(SEED)
        rng = random.Random(SEED)
        model = NRMS(len(vocabulary) + 2).to(device)
        optimizer = torch.optim.Adam(model.parameters(), lr=LEARNING_RATE)

        for epoch in range(1, MAX_EPOCHS + 1):
            epoch_start = time.perf_counter()
            loss = _train_epoch(model, optimizer, titles, fit_history, fit_examples, rng)
            validation = _score(model, titles, tune_history, tune_candidates, tune_articles)
            ndcg = [
                value for group, group_scores in zip(tune_groups, validation, strict=True)
                if (value := _per_impression_ndcg(group, group_scores)) is not None
            ]
            if not ndcg:
                raise ValueError("NRMS epoch selection needs validation impressions with clicks")
            epoch_score = float(np.mean(ndcg))
            _log_epoch(log, "selection", epoch, loss, time.perf_counter() - epoch_start, epoch_score)
            if epoch_score > best_score:
                best_epoch, best_score = epoch, epoch_score
                _checkpoint(best_path, model, vocabulary, epoch)
            elif epoch - best_epoch >= PATIENCE:
                break

        validation_seconds = time.perf_counter() - start
        model.load_state_dict(torch.load(best_path, map_location=device, weights_only=True)["state_dict"])
        scores["train"] = _evaluate(fit_groups, _score(model, titles, fit_history, fit_candidates, fit_articles))
        scores["validation"] = _evaluate(
            tune_groups, _score(model, titles, tune_history, tune_candidates, tune_articles), impression_ndcg["validation"],
        )

        full_history, full_candidates = _impressions(full_groups, article_rows)
        full_examples = _training_examples(full_groups, full_candidates)
        start = time.perf_counter()
        torch.manual_seed(SEED)
        rng = random.Random(SEED)
        model = NRMS(len(vocabulary) + 2).to(device)
        optimizer = torch.optim.Adam(model.parameters(), lr=LEARNING_RATE)
        for refit_epoch in range(1, best_epoch + 1):
            epoch_start = time.perf_counter()
            loss = _train_epoch(model, optimizer, titles, full_history, full_examples, rng)
            _log_epoch(log, "refit", refit_epoch, loss, time.perf_counter() - epoch_start)
        final_seconds = time.perf_counter() - start
        _checkpoint(final_path, model, vocabulary, best_epoch)

    test_history, test_candidates = _impressions(test_groups, article_rows)
    test_articles = _evaluation_articles(test_history, test_candidates, len(titles), device)
    scores["test"] = _evaluate(
        test_groups, _score(model, titles, test_history, test_candidates, test_articles), impression_ndcg["test"],
    )
    return scores, {
        "label": "NRMS",
        "role": "title-only neural ranker",
        "reference": "https://aclanthology.org/D19-1671/",
        "artifact": final_path.relative_to(run_dir).as_posix(),
        "selection_checkpoint": best_path.relative_to(run_dir).as_posix(),
        "epoch_log": log_path.relative_to(run_dir).as_posix(),
        "selected_epochs": best_epoch,
        "epochs_evaluated": epoch,
        "maximum_epochs": MAX_EPOCHS,
        "patience": PATIENCE,
        "selection_metric": "validation nDCG@10",
        "validation_ndcg_at_10": best_score,
        "validation_fit_seconds": round(validation_seconds, 3),
        "final_fit_seconds": round(final_seconds, 3),
        "refit_on_full_train": True,
        "vocabulary_fit_scope": "titles of fit candidates and capped fit histories only",
        "vocabulary_size": len(vocabulary) + 2,
        "embedding_initialization": "learned from random initialization",
        "history_limit": HISTORY_LIMIT,
        "title_token_limit": TITLE_LIMIT,
        "embedding_dimension": DIMENSION,
        "attention_heads": HEADS,
        "embedding_dropout": DROPOUT,
        "learning_rate": LEARNING_RATE,
        "batch_size": BATCH_SIZE,
        "negative_samples_per_click_maximum": NEGATIVES,
        "negative_sampling": "without replacement from unclicked candidates in the same impression",
        "cold_start": "equal scores with the shared article ID tie-break",
        "device": str(device),
        "seed": SEED,
        "impression_ndcg": impression_ndcg,
    }
