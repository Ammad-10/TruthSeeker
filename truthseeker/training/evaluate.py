"""
Score a trained model on any CSV with the columns title, text and label (FAKE or REAL).

  python evaluate.py --model ../model_output/final_model --csv ./data/mcintire.csv
"""

import argparse

import pandas as pd
import torch

from inference import TruthSeekerInference
from preprocess import join_title_body
from train import scores


@torch.no_grad()
def probability_real(engine, texts, batch_size=32):
    """Probability of REAL for texts that are already cleaned."""
    order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
    out = [0.0] * len(texts)
    for start in range(0, len(order), batch_size):
        rows = order[start:start + batch_size]
        batch = engine.tokenizer([texts[i] for i in rows], return_tensors="pt", truncation=True,
                                 max_length=engine.max_length, padding=True).to(engine.device)
        for i, p in zip(rows, torch.softmax(engine.model(**batch).logits.float(), -1)[:, 1].tolist()):
            out[i] = p
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", default="../model_output/final_model")
    parser.add_argument("--base_model", help="Local folder with DistilBERT (downloaded if not given)")
    parser.add_argument("--csv", required=True)
    parser.add_argument("--limit", type=int, default=0, help="Use a random sample of this many rows")
    args = parser.parse_args()

    df = pd.read_csv(args.csv).fillna({"title": "", "text": ""})
    if args.limit:
        df = df.sample(min(args.limit, len(df)), random_state=42)
    engine = TruthSeekerInference(args.model, base_model_path=args.base_model)
    texts = [join_title_body(t, b) for t, b in zip(df["title"], df["text"])]
    y = (df["label"].str.strip().str.upper() == "REAL").astype(int)
    for name, value in scores(y, probability_real(engine, texts)).items():
        print(f"{name:14} {value}")


if __name__ == "__main__":
    main()
