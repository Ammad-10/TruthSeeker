---
base_model: distilbert-base-uncased
library_name: peft
language: en
---

# TruthSeeker classifier

A LoRA adapter (rank 8) for DistilBERT that labels English news text as FAKE or REAL.

- **Trained on:** ISOT, WELFake, LIAR and FakeNewsNet, about 36,900 rows, one epoch, 256 tokens
- **Input:** text cleaned with `truthseeker/training/preprocess.py`
- **Output:** index 0 = FAKE, index 1 = REAL
- **Scores:** see `model_meta.json` and the main README

The model judges writing style, not facts. Do not use it as the only basis for a decision.
