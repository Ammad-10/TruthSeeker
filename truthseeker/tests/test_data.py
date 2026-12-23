"""Tests for the data mistakes that broke the first version of the model."""

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "training"))

import train  # noqa: E402
from preprocess import article_key, clean_text  # noqa: E402


def articles(labels, body="WASHINGTON (Reuters) - Lawmakers approved the budget on Friday."):
    return pd.DataFrame({"title": "Budget approved", "body": body, "label": labels, "source": "x"})


def test_swapped_labels_stop_training():
    with pytest.raises(ValueError, match="swapped"):
        train.check_label_direction(articles(["FAKE"] * 100), "x")


def test_correct_labels_pass():
    train.check_label_direction(articles(["REAL"] * 100), "x")


def test_welfake_zero_means_real(tmp_path):
    pd.DataFrame({"title": ["a", "b"], "text": ["real story", "fake story"], "label": [0, 1]}).to_csv(
        tmp_path / "WELFake_Dataset.csv")
    df = train.load_welfake(tmp_path)[0]
    assert df["label"].tolist() == ["REAL", "FAKE"]


@pytest.mark.parametrize("raw", [
    "WASHINGTON (Reuters) - The senate voted on Friday.",
    "The senate voted on Friday. - The New York Times",
    "The senate voted on Friday. - Breitbart",
    "The senate voted on Friday. https://example.com/story",
    "The senate voted on Friday. [VIDEO]",
])
def test_publisher_clues_are_removed(raw):
    assert clean_text(raw).strip(" .") == "the senate voted on friday"


def test_apostrophes_are_treated_the_same():
    assert clean_text("couldn't") == clean_text("couldn\u2019t") == clean_text("couldn t")


def test_same_article_gets_same_key():
    body = "The senate voted on Friday to approve the budget after a long debate."
    assert article_key("WASHINGTON (Reuters) - " + body) == article_key(body)


def test_conflicting_copies_are_dropped():
    df = articles(["REAL", "FAKE"], body="The same article text appears here twice, once with each label. " * 3)
    assert len(train.deduplicate(df)) == 0


def test_balance_is_per_source():
    df = pd.concat([articles(["REAL"] * 9 + ["FAKE"] * 3), articles(["REAL"] * 2 + ["FAKE"] * 8).assign(source="y")])
    counts = train.balance_within_source(df).groupby(["source", "label"]).size()
    assert counts["x"].tolist() == [3, 3] and counts["y"].tolist() == [2, 2]
