# TruthSeeker

A web app that estimates how credible a news article is. It combines a fine-tuned language model with reasoning from a large language model, explains its answer, and marks unclear cases as **NEEDS REVIEW** instead of guessing.

Final year project, BSc Computer Science, The University of Lahore.

## How it works

```
Article text (or image, read with OCR)
   |
   |--> DistilBERT + LoRA          -> how much it reads like real news   (50%)
   |--> Llama 3.3 70B through Groq -> reasoning about the claims         (50%)
   |
   v
Credibility score:  0-39 FAKE  |  40-75 NEEDS REVIEW  |  76-100 REAL
```

| Part | Tools |
|---|---|
| Language model | PyTorch, Hugging Face Transformers, PEFT (LoRA) |
| API | Flask, JWT login, caching, rate limiting, Docker |
| Website | React, TypeScript, Vite, Supabase |

## Results

Scores of the language model alone, on data it was not trained on. Each dataset is reported separately, because one combined number hides the weak spots.

| Test set | Rows | Accuracy | AUC |
|---|---|---|---|
| ISOT articles | 1,500 | 97.3% | 0.998 |
| WELFake articles | 1,500 | 86.2% | 0.947 |
| FakeNewsNet headlines | 1,013 | 72.0% | 0.796 |
| LIAR short claims | 1,127 | 57.6% | 0.610 |
| **Kept out of training:** McIntire | 1,500 | **74.6%** | 0.887 |
| **Kept out of training:** Horne, 2016 political news | 150 | **76.0%** | 0.840 |
| **Kept out of training:** ReCOVery, 2020 pandemic news | 1,200 | **62.4%** | 0.661 |

The last three rows are the most honest test. The gap between 97% and 62 to 76% shows how much a model can learn about a dataset instead of about fake news. ReCOVery labels an article by how reliable its publisher is, not by checking each story.

## What the first version got wrong

The first version reported 98% accuracy on its own test set. With correct labels it got 99% on ISOT but only **5%** on the rest of WELFake, because it had learned those answers backwards (it had probably trained on many of these articles). On the two collections neither version had seen, Horne and ReCOVery, it got 42% and 43%, below guessing. A setting that swapped the model's output could not fix this: it raised WELFake to 95% and dropped ISOT to 1%. There were two causes:

1. **Swapped labels in WELFake.** The dataset's description says 0 = fake and 1 = real. The file uses the opposite: all 21,416 articles it shares with the real half of ISOT are labelled 0. The test set had the same mistake, so the score looked excellent.
2. **Clues about the publisher.** The model relied on things like the "(Reuters)" dateline. Removing it dropped accuracy on ISOT from 89% to 53%.

What changed:

- Training now stops if a dataset's Reuters articles are not labelled REAL.
- Publisher names, datelines and photo credits are removed, and training and inference share the same cleaning code.
- Copies of an article are matched across datasets before the data is split.
- Every dataset has equal numbers of real and fake rows, so the source or length of a text does not give away the answer.
- Three collections stay out of training and are used only for testing.

The tests in `truthseeker/tests` cover each of these mistakes.

## Limits

- The model judges **writing style, not facts**. A calm, well-written false story can pass.
- Short claims are close to guessing (57.6% on LIAR).
- On all three collections kept out of training it wrongly flags 24% to 41% of real articles, so it is too suspicious of unfamiliar sources.
- It is weak on newer topics: 62.4% on 2020 pandemic news.
- The training data is mostly US political and celebrity news in English from about 2015 to 2018.
- The first version was trained on AWS SageMaker. The current weights come from one epoch on a CPU with a sample of 16,000 articles, so a full GPU run should do better.

## Run it

**API**

```bash
cd truthseeker/deployment
python -m venv .venv && source .venv/bin/activate
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt
cp .env.example .env     # add your own keys
python app.py            # http://localhost:5000/api/health
```

DistilBERT is downloaded on the first start. Without a Groq key, the reasoning part returns a neutral score.

**Website**

```bash
cd Website
npm install
cp .env.example .env     # add your Supabase project, and VITE_MODEL_API_URL=http://localhost:5000
npm run dev              # http://localhost:5173
```

Run `Website/supabase/setup_truthseeker.sql` in your Supabase project once to create the tables.

## Train it

Download the datasets into `truthseeker/training/data`:

```
data/isot/True.csv, Fake.csv
data/WELFake_Dataset.csv
data/liar/train.tsv, valid.tsv, test.tsv
data/fakenewsnet/politifact_real.csv, politifact_fake.csv, gossipcop_real.csv, gossipcop_fake.csv
data/mcintire.csv        (columns: title, text, label)
```

```bash
cd truthseeker/training
pip install -r requirements.txt
python train.py --data_dir ./data --holdout_csv ./data/mcintire.csv --epochs 3 --fp16
python evaluate.py --model ./model_output/final_model --csv ./data/mcintire.csv
```

Run the tests with `python -m pytest truthseeker/tests`.

**Datasets:** ISOT Fake News (University of Victoria), [WELFake](https://zenodo.org/records/4561253), [LIAR](https://github.com/tfs4/liar_dataset), [FakeNewsNet](https://github.com/KaiDMML/FakeNewsNet), [McIntire](https://github.com/GeorgeMcIntire/fake_real_news_dataset), [Horne](https://github.com/BenjaminDHorne/fakenewsdata1), [ReCOVery](https://github.com/apurvamulay/ReCOVery)

## Author

Built by **Ammad Ajaz** ([GitHub](https://github.com/Ammad-10), [LinkedIn](https://www.linkedin.com/in/ammad-ajaz)). Teammates handled the AWS deployment.
