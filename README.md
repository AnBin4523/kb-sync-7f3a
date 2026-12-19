# kb-sync-7f3a

Scrapes a help center into Markdown, syncs it to a Gemini File Search store once a day, and answers support questions from those docs with cited URLs.

`scraper.py` (Zendesk API → clean Markdown) → `uploader.py` (upload only the delta) → `ask.py` (assistant). `main.py` runs the first two.

## Setup

Requires Python 3.12+ and a [Gemini API key](https://aistudio.google.com).

```bash
git clone https://github.com/AnBin4523/kb-sync-7f3a.git && cd kb-sync-7f3a
python -m venv .venv && source .venv/bin/activate   # Windows Git Bash: .venv/Scripts/activate
pip install -r requirements.txt
cp .env.sample .env                                 # then set GEMINI_API_KEY

# Create the store once, then put the printed name in FILE_SEARCH_STORE
python -c "from dotenv import load_dotenv; load_dotenv(); from google import genai; c = genai.Client(); print(c.file_search_stores.create(config={'display_name': 'optibot-kb'}).name)"
```

## Run locally

```bash
python main.py                                # scrape + sync
python ask.py "How do I add a YouTube video?"

docker build -t kb-sync .                     # same job in Docker: runs once, exits 0
docker run --rm -e GEMINI_API_KEY=... -e FILE_SEARCH_STORE=fileSearchStores/... kb-sync
```

Tests run offline against a fake store: `pip install -r requirements-dev.txt && python -m pytest`.

The first sync uploads every article and can take over 30 minutes; later runs take about a minute.

## How it works

- **Delta:** each document stores its article ID and a SHA-256 of its Markdown as metadata. A run compares hashes, then adds, updates or skips. State lives in the store, so the container needs no disk.
- **Chunking:** 400 tokens with 60 overlap. Articles are short how-tos, so a chunk holds a step or two, and the overlap keeps context across the cut. The full set is 399 files and about 2,080 chunks. Chunk counts are estimates (4 characters per token), because the API does not return them.
- **Failures:** temporary API errors are retried. If an article still fails, the rest continue and the job exits 1.

## Daily job

Runs at 09:00 (UTC+7) on AWS: EventBridge Scheduler → ECS Fargate → CloudWatch, with a public copy of each log in S3. Definitions are in [`infra/`](infra/).

- **Last run:** [summary](https://kb-sync-logs-7b8efe.s3.ap-southeast-1.amazonaws.com/public/last_run.json) · [full log](https://kb-sync-logs-7b8efe.s3.ap-southeast-1.amazonaws.com/public/last_run.log)
- **Earlier scheduled run:** [18 Dec 2026](https://kb-sync-logs-7b8efe.s3.ap-southeast-1.amazonaws.com/public/runs/2026-12-18T02-00-20Z.log)

## Sample answer

`ask.py` sends the required system prompt verbatim and lists the articles it retrieved. I used it in place of the AI Studio chat.

![Assistant answering "How do I add a YouTube video?" with a cited article URL](docs/assistant-youtube.png)

## What I cut

- Articles deleted from the help center stay in the store.
- The AWS resources were created with the CLI; I would move them to Terraform next.
- `ask.py` and the AWS setup have no automated tests.
