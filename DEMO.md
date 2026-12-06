# Demo

A cash flow forecaster for early-stage fintech teams. It answers two questions: will we
have enough operating cash, and how long is our runway? Plain Python does the math. The
"what if" box turns a question into a scenario change, reruns the same forecast, and
explains the result. Customer funds are never counted as operating cash.

## Run it

Needs Python 3.9+, Node 20+, and `make`. From the repo root:

```bash
make demo
```

The first run installs everything (a `.venv` and `web/node_modules`) and builds the web
app; that takes a minute or two and needs a network connection. Later runs start in a
few seconds and work offline. It then starts:

- the API on http://localhost:8000 with the **danger** dataset already loaded
- the app on http://localhost:3000 (dashboard at http://localhost:3000/dashboard)

Ctrl-C stops both. If a port is taken: `make demo API_PORT=8001 WEB_PORT=3001`.

Other targets:

```bash
make test     # API endpoint tests, plus the team's tests folder
make check    # reruns the demo data story checks against the real forecast
make dev      # same as demo, with hot reload
make demo DATASET=normal   # start on the healthy dataset instead
```

## Before you present

1. Run `make demo` once at your desk so the install and build are done.
2. Open http://localhost:3000 in a window about 1440px wide.
3. Click through the script once, then press **Back to baseline**.

## The 3-minute script

The numbers below are what the danger dataset produces. `make check` asserts them.

**0:00 Data screen.** Open http://localhost:3000 (the **Data** tab).
"This is for an early-stage fintech. Two questions: do we have enough operating cash,
and how long is our runway. Money we hold for customers never counts."
Point at the row at the top: what the forecast is running on now, with the customer
funds account marked **Not counted**.

**0:15 Upload.** In **Import files**, click **Use sample files** (or browse to the three
files in `data/demo/csv/`). Click **Check files**. The page moves to the review: a
preview of each file, then the two accounts with a suggested tag. "It read the account
names and suggested that the FBO account is customer funds. I confirm that, and nothing
loads until I do." Click **Load and forecast**.

The files are the danger dataset written out as CSV, so the forecast opens on the same
numbers as the sample. If you would rather skip the upload, click **Open forecast**
instead and carry on from the next step.

**0:35 The warning.** The dashboard opens on **4.3 months of runway**, status **Urgent**,
cash runs out **Apr 16, 2027**.
"Operating cash is about $349,000. The $4.2 million in the customer funds account is
shown, and it is not counted."
Point at the accounts strip.

**1:00 Why.** The chart sits right under the runway number; the two lists are further
down.
"Our main processor usually pays about four days late, so the forecast already expects
that. One large payout is being held until mid January. And the usage-based vendor fees
are climbing every month." Toggle 30 / 60 / 90 days; the lowest point is marked.

**1:30 Ask.** In the panel on the right, click the first suggested question. After the
upload it reads **What if our biggest customer pays 30 days late?** (on the sample
dataset, **What if our processor pays 30 days late?**). Both delay Northgate Payments.
The runway counts down from 4.3 to **2.2 months**, cash-out moves to **Feb 10, 2027**,
and a second line draws on the chart and drops below zero in the 90-day view.
"Same forecast, one change. The explanation is written from the forecast's own numbers."
With a model key the answer takes two to three seconds and ends with one extra sentence
on why (for example which payments land on the day cash runs short). You can also type
your own question here, such as "what if we drop the office lease" or "push the audit
out two months".

**2:10 Follow-up.** Ask **What if we close a $400k bridge round on Feb 1?** After the
upload, type it; on the sample dataset it is a suggested question. The status chip flips
from **Urgent** to **Watch** and the panel shows both changes applied. Runway goes to
**7.6 months**, cash-out **Jul 23, 2027** after the upload, or **7.1 months**, cash-out
**Jul 10, 2027** on the sample dataset. (The sample also expects the processor's usual
four days of lateness from its payout history; uploaded files carry no payout history.)
"Changes stack, so this is the late processor and the bridge together."

**2:40 Reset.** Click **Back to baseline**. Runway returns to 4.3 months, Urgent.
"Everything on screen comes from the deterministic forecast. The language layer only
picks the change and explains it."

**2:50 Close.** If there is time, go to the **Data** tab and load the healthy
dataset: more than 24 months, **Safe**, and the same late-processor question leaves it
safe (20.4 months).

### Things to avoid on stage

- Ask the bridge round right after the late-processor question. Asking all three
  suggested questions in a row ends at 5.7 months, still Urgent, so the chip does not flip.
- "What about 60 days?" replaces the 30-day change rather than adding to it. That is
  intended, and it makes the picture worse (1.6 months).
- A funding date after the cash-out date does not help: runway stops at the first day
  the balance reaches zero.

## What is real and what is standing in

- **Real:** every dollar figure and date. They come from the team's forecast, runway,
  scenario and late-payout code, called as is.
- **Real, with a key:** the language step. With `ANTHROPIC_API_KEY` set, a model reads
  the question against the loaded data and picks the change (any kind the forecast
  supports, plus follow-ups such as "what about 60 days?" or "make it $500k"). The
  forecast then runs it, the answer is built from the forecast's output, and the model
  adds one sentence that is kept only if every figure in it matches the forecast. It
  also answers plain questions about the data ("what is our biggest cost?") the same
  checked way.
- **Fallback:** with no key, or if the model is slow or fails, built-in rules read the
  question. They cover the suggested questions and common phrasings, and give the same
  numbers.
- **Standing in:** the CSV loader. `src/api/adapter.py` maps uploaded CSVs to the
  forecast's input. The team's loader (`src/data/data_processing.py`) is not used yet
  because it adds customer funds into operating cash. It counts money in only when it is
  invoiced or scheduled, so the sample CSVs list scheduled payouts 24 months ahead, the
  same as the sample dataset. `python data/demo/make_csv.py` rewrites them.

To use the model, put `ANTHROPIC_API_KEY=...` in a `.env` file in the repo root (it is
not committed). `make demo` loads it. http://localhost:8000/health shows `"llm": true`
when the model is in use. Switches, all optional:

- `ASK_MODEL=off` presents on the rules alone, whatever keys are set.
- `ASK_MODEL_NOTE=off` keeps the model for reading questions but drops its extra sentence.
- `ASK_MODEL_SPEED=standard` turns off fast output (on by default; it costs more per
  question and roughly halves the wait).
- `ASK_MODEL_ID` picks the model (default `claude-opus-5-5`).

Details: `docs/integration-notes.md` (gaps and owners), `docs/decisions.md` (calls made),
`docs/contract.md` (API shapes).
