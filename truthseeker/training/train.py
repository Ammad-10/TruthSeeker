"""
TruthSeeker: DistilBERT + LoRA training

Trains a fake news classifier on four public datasets:
  ISOT          True.csv, Fake.csv
  WELFake       WELFake_Dataset.csv
  LIAR          train.tsv, valid.tsv, test.tsv
  FakeNewsNet   politifact_{real,fake}.csv, gossipcop_{real,fake}.csv

Usage:
  python train.py --data_dir ./data --output_dir ./model_output --epochs 3 --fp16

A separate collection can be kept out of training completely and used as a
harder test:
  python train.py --data_dir ./data --holdout_csv ./data/mcintire.csv
"""

import argparse
import inspect
import json
import logging
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score, f1_score, precision_recall_fscore_support, roc_auc_score
from sklearn.model_selection import train_test_split

from preprocess import article_key, clean_text, join_title_body

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("TruthSeeker")

MODEL_NAME = "distilbert-base-uncased"
LORA_RANK = 8
LORA_ALPHA = 16
LORA_DROPOUT = 0.05
LORA_TARGET = ["q_lin", "v_lin"]
LABEL2ID = {"FAKE": 0, "REAL": 1}
ID2LABEL = {0: "FAKE", 1: "REAL"}
SEED = 42
COLUMNS = ["title", "body", "label", "source"]


# ---------------------------------------------------------------- loading

def _find(data_dir, *names):
    for name in names:
        path = Path(data_dir) / name
        if path.exists():
            return path
    logger.warning("Not found, skipping: %s", names[0])
    return None


def _frame(title, body, label, source):
    return pd.DataFrame({"title": title, "body": body, "label": label, "source": source}).fillna(
        {"title": "", "body": ""})[COLUMNS]


def check_label_direction(df, name, min_rows=50, min_share=0.95):
    """Stop training if a dataset's labels look swapped.

    Articles carrying a Reuters dateline are real wire reports, so nearly all of
    them must be labelled REAL. This caught a real problem: the published
    description of WELFake says 0 = fake and 1 = real, but the file uses the
    opposite.
    """
    wire = df[df["body"].str.contains(r"\(Reuters\)", regex=True, na=False)]
    if len(wire) < min_rows:
        return
    share = (wire["label"] == "REAL").mean()
    logger.info("%s label check: %.1f%% of %d Reuters articles are REAL", name, 100 * share, len(wire))
    if share < min_share:
        raise ValueError(f"{name}: only {share:.1%} of Reuters articles are labelled REAL. "
                         "The labels are probably swapped.")


def load_isot(data_dir):
    parts = []
    for filename, label in (("True.csv", "REAL"), ("Fake.csv", "FAKE")):
        path = _find(data_dir, f"isot/{filename}", filename)
        if path:
            df = pd.read_csv(path)
            parts.append(_frame(df["title"], df["text"], label, "isot"))
    return parts


def load_welfake(data_dir):
    path = _find(data_dir, "WELFake_Dataset.csv")
    if not path:
        return []
    df = pd.read_csv(path)
    # The file uses 0 = real and 1 = fake, the opposite of its published description.
    return [_frame(df["title"], df["text"], df["label"].map({0: "REAL", 1: "FAKE"}), "welfake")]


def load_liar(data_dir):
    fake, real = {"pants-fire", "false", "barely-true"}, {"half-true", "mostly-true", "true"}
    parts = []
    for filename in ("train.tsv", "valid.tsv", "test.tsv"):
        path = _find(data_dir, f"liar/{filename}", filename)
        if path:
            df = pd.read_csv(path, sep="\t", header=None, quoting=3, usecols=[1, 2], names=["label", "text"])
            df = df[df["label"].isin(fake | real)]
            parts.append(_frame(df["text"], "", np.where(df["label"].isin(fake), "FAKE", "REAL"), "liar"))
    return parts


def load_fakenewsnet(data_dir):
    parts = []
    for site in ("politifact", "gossipcop"):
        for kind in ("real", "fake"):
            path = _find(data_dir, f"fakenewsnet/{site}_{kind}.csv", f"{site}_{kind}.csv")
            if path:
                df = pd.read_csv(path)
                body = df["news_body"] if "news_body" in df else ""
                parts.append(_frame(df["title"], body, kind.upper(), "fakenewsnet"))
    return parts


def load_holdout(csv_path):
    df = pd.read_csv(csv_path)
    return _frame(df["title"], df["text"], df["label"].str.strip().str.upper(), "holdout")


# ---------------------------------------------------------------- preparing

def deduplicate(df):
    """Keep one copy of each article and drop articles whose copies disagree on the label."""
    df = df.copy()
    df["key"] = df["body"].map(article_key)
    short = df["key"].str.len() < 40
    df.loc[short, "key"] = "t:" + (df.loc[short, "title"] + " " + df.loc[short, "body"]).map(article_key)
    df = df[df["key"].str.len() > 12]
    before = len(df)
    disagree = df.groupby("key")["label"].transform("nunique") > 1
    df = df[~disagree].drop_duplicates("key")
    logger.info("Deduplicated %d rows to %d (%d dropped for conflicting labels)", before, len(df), disagree.sum())
    return df.reset_index(drop=True)


def build_dataset(data_dir, holdout_csv=None):
    parts = [p for load in (load_isot, load_welfake, load_liar, load_fakenewsnet) for p in load(data_dir)]
    if not parts:
        raise FileNotFoundError(f"No datasets found in {data_dir}")
    df = pd.concat(parts, ignore_index=True).dropna(subset=["label"])
    for source, group in df.groupby("source"):
        check_label_direction(group, source)
    df = deduplicate(df)

    holdout = None
    if holdout_csv:
        holdout = deduplicate(load_holdout(holdout_csv))
        titles = set(holdout["title"].map(article_key)) - {""}
        overlap = df["key"].isin(set(holdout["key"])) | df["title"].map(article_key).isin(titles)
        logger.info("Removed %d training rows that also appear in the holdout set", overlap.sum())
        df = df[~overlap].reset_index(drop=True)
    return df, holdout


def balance_within_source(df):
    """Same number of FAKE and REAL rows in every dataset, so the source cannot predict the label."""
    parts = []
    for _, group in df.groupby("source"):
        n = group["label"].value_counts().min() if group["label"].nunique() == 2 else 0
        parts += [g.sample(n, random_state=SEED) for _, g in group.groupby("label")]
    return pd.concat(parts, ignore_index=True)


def cap_articles(df, max_articles):
    """Optional: use a random subset of the long articles, which take most of the training time."""
    is_article = df["source"].isin(["isot", "welfake"])
    articles = df[is_article]
    if not max_articles or len(articles) <= max_articles:
        return df
    share = max_articles / len(articles)
    kept = [g.sample(int(round(len(g) * share)), random_state=SEED) for _, g in articles.groupby(["source", "label"])]
    return pd.concat(kept + [df[~is_article]], ignore_index=True)


def make_training_texts(df, headline_share=0.25, body_only_share=0.3):
    """Vary the input format, equally for both classes.

    Some articles are shown without a title, and some headlines are shown alone,
    so that a short text or a missing title is not a clue about the label.
    """
    rng = np.random.default_rng(SEED)
    has_body = df["body"].str.len().to_numpy() > 200
    drop_title = has_body & (rng.random(len(df)) < body_only_share)
    text = [clean_text(b) if d else join_title_body(t, b)
            for t, b, d in zip(df["title"], df["body"], drop_title)]
    out = pd.DataFrame({"text": text, "label": df["label"], "source": df["source"]})

    articles = df[has_body & (df["title"].str.split().str.len().to_numpy() >= 5)]
    n = int(headline_share * len(articles) / 2)
    headlines = pd.concat([g.sample(min(n, len(g)), random_state=SEED) for _, g in articles.groupby("label")])
    extra = pd.DataFrame({"text": headlines["title"].map(clean_text), "label": headlines["label"],
                          "source": headlines["source"] + "_headline"})
    out = pd.concat([out, extra], ignore_index=True)
    return out[out["text"].str.len() >= 20].sample(frac=1, random_state=SEED).reset_index(drop=True)


def make_eval_texts(df):
    out = pd.DataFrame({"text": [join_title_body(t, b) for t, b in zip(df["title"], df["body"])],
                        "label": df["label"], "source": df["source"]})
    return out[out["text"].str.len() >= 20].reset_index(drop=True)


# ---------------------------------------------------------------- metrics

def scores(y_true, p_real):
    """y_true: 1 = REAL, 0 = FAKE. p_real: probability of REAL."""
    y_true, pred = np.asarray(y_true), (np.asarray(p_real) >= 0.5).astype(int)
    _, recall, _, _ = precision_recall_fscore_support(y_true, pred, labels=[0, 1], zero_division=0)
    return {"n": int(len(y_true)), "accuracy": round(float(accuracy_score(y_true, pred)), 4),
            "macro_f1": round(float(f1_score(y_true, pred, average="macro")), 4),
            "auc": round(float(roc_auc_score(y_true, p_real)), 4),
            "fake_found": round(float(recall[0]), 4), "real_accepted": round(float(recall[1]), 4)}


# ---------------------------------------------------------------- main

def supported(cls, **kwargs):
    """Keep only the arguments this version of transformers knows, so old and new versions both work."""
    known = inspect.signature(cls.__init__).parameters
    renamed = {"eval_strategy": "evaluation_strategy", "processing_class": "tokenizer"}
    out = {}
    for key, value in kwargs.items():
        if key in known:
            out[key] = value
        elif renamed.get(key) in known:
            out[renamed[key]] = value
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data_dir", default="./data")
    parser.add_argument("--output_dir", default="./model_output")
    parser.add_argument("--holdout_csv", help="CSV with title, text, label (FAKE/REAL) used only for testing")
    parser.add_argument("--base_model", default=MODEL_NAME)
    parser.add_argument("--epochs", type=float, default=3)
    parser.add_argument("--batch_size", type=int, default=32)
    parser.add_argument("--learning_rate", type=float, default=2e-4)
    parser.add_argument("--max_length", type=int, default=512)
    parser.add_argument("--max_articles", type=int, default=0, help="Limit long training articles (0 = use all)")
    parser.add_argument("--max_eval", type=int, default=0, help="Limit rows per test set (0 = use all)")
    parser.add_argument("--fp16", action="store_true", help="Mixed precision on GPU")
    parser.add_argument("--bf16", action="store_true", help="bfloat16 on recent GPUs and CPUs")
    args = parser.parse_args()

    import torch
    from datasets import Dataset
    from peft import LoraConfig, TaskType, get_peft_model
    from transformers import (AutoModelForSequenceClassification, AutoTokenizer, DataCollatorWithPadding,
                              Trainer, TrainingArguments, set_seed)

    set_seed(SEED)
    df, holdout = build_dataset(args.data_dir, args.holdout_csv)
    strata = df["source"] + df["label"]
    train_df, rest = train_test_split(df, test_size=0.2, random_state=SEED, stratify=strata)
    val_df, test_df = train_test_split(rest, test_size=0.5, random_state=SEED, stratify=rest["source"] + rest["label"])

    train = make_training_texts(cap_articles(balance_within_source(train_df), args.max_articles))
    val, test = make_eval_texts(balance_within_source(val_df)), make_eval_texts(balance_within_source(test_df))
    logger.info("Training rows:\n%s", train.groupby(["source", "label"]).size().unstack().to_string())

    tokenizer = AutoTokenizer.from_pretrained(args.base_model)

    def encode(frame):
        ds = Dataset.from_dict({"text": frame["text"].tolist(), "labels": frame["label"].map(LABEL2ID).tolist()})
        ds = ds.map(lambda x: tokenizer(x["text"], truncation=True, max_length=args.max_length),
                    batched=True, remove_columns=["text"])
        return ds.add_column("length", [len(x) for x in ds["input_ids"]])

    model = AutoModelForSequenceClassification.from_pretrained(
        args.base_model, num_labels=2, id2label=ID2LABEL, label2id=LABEL2ID)
    model = get_peft_model(model, LoraConfig(task_type=TaskType.SEQ_CLS, r=LORA_RANK, lora_alpha=LORA_ALPHA,
                                             lora_dropout=LORA_DROPOUT, target_modules=LORA_TARGET, bias="none"))
    model.print_trainable_parameters()

    def limit(frame):
        return frame.sample(min(len(frame), args.max_eval or len(frame)), random_state=SEED)

    def compute_metrics(p):
        logits = np.asarray(p.predictions, dtype=np.float64)
        return scores(p.label_ids, 1 / (1 + np.exp(logits[:, 0] - logits[:, 1])))

    training_args = TrainingArguments(**supported(
        TrainingArguments, output_dir=args.output_dir, num_train_epochs=args.epochs,
        per_device_train_batch_size=args.batch_size, per_device_eval_batch_size=args.batch_size * 2,
        learning_rate=args.learning_rate, weight_decay=0.01, warmup_steps=100, lr_scheduler_type="cosine",
        eval_strategy="epoch", save_strategy="epoch", save_total_limit=2, load_best_model_at_end=True,
        metric_for_best_model="macro_f1", greater_is_better=True,
        group_by_length=True, train_sampling_strategy="group_by_length", length_column_name="length",
        fp16=args.fp16, bf16=args.bf16, use_cpu=not torch.cuda.is_available(),
        logging_steps=50, report_to="none", dataloader_num_workers=0, seed=SEED))
    trainer = Trainer(**supported(
        Trainer, model=model, args=training_args, train_dataset=encode(train), eval_dataset=encode(limit(val)),
        processing_class=tokenizer, data_collator=DataCollatorWithPadding(tokenizer), compute_metrics=compute_metrics))
    trainer.train()

    # Report every dataset separately. One combined number hides weak spots.
    results = {}
    tests = {f"test_{s}": g for s, g in test.groupby("source")}
    if holdout is not None:
        tests["holdout"] = make_eval_texts(holdout)
    for name, frame in tests.items():
        m = trainer.evaluate(encode(limit(frame)), metric_key_prefix="m")
        results[name] = {k[2:]: v for k, v in m.items()
                         if k[2:] in ("n", "accuracy", "macro_f1", "auc", "fake_found", "real_accepted")}
        logger.info("%s: %s", name, results[name])

    final = Path(args.output_dir) / "final_model"
    trainer.save_model(str(final))
    tokenizer.save_pretrained(str(final))
    meta = {"model": MODEL_NAME, "lora": True, "lora_rank": LORA_RANK, "max_length": args.max_length,
            "label2id": LABEL2ID, "id2label": ID2LABEL, "epochs": args.epochs,
            "training_rows": train.groupby("source").size().to_dict(), "results": results}
    (final / "model_meta.json").write_text(json.dumps(meta, indent=2, default=int))
    logger.info("Saved to %s", final)


if __name__ == "__main__":
    main()
