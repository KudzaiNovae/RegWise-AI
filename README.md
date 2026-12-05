---
title: RegWise AI
emoji: ⚖️
colorFrom: indigo
colorTo: blue
sdk: docker
app_port: 8000
pinned: true
license: mit
short_description: Compliance assistant for Zimbabwean businesses
---

# RegWise AI

Compliance assistant for Zimbabwean businesses — powered by retrieval-augmented generation over the Constitution, Acts, statutory instruments, and Government Gazette notices.

## What it does

| Pillar | Description |
|--------|-------------|
| **Ask** | Natural-language Q&A with cited legislation |
| **Watch** | Monitor regulatory changes relevant to your sector |
| **Check** | Compliance checklist against your business profile |
| **Review** | Upload a contract or policy document for risk analysis |
| **Draft** | Generate compliance documents, clauses, and memos |

## Architecture

```
data/raw/ (PDF/HTML/TXT)
   │  ingest/extract.py      text extraction (pdfplumber / BeautifulSoup)
   │  ingest/chunker.py      section-aware chunking + legal metadata
   ▼
data/processed/chunks.jsonl
   │  index/build_index.py   Chroma vector index (local embeddings)
   ▼
index/retriever.py           hybrid search: vector + BM25, RRF fusion
   ▼
agent.py                     LLM tool-use loop (multi-provider)
server.py                    FastAPI + SSE streaming
web/                         single-page frontend
```

## Providers

RegWise chains across multiple LLM providers with automatic fallback:

- **CAIMEx** (default) — Zimbabwe-hosted gateway, `caimex/auto`
- **OpenAI** — GPT-4o-mini
- **Anthropic** — Claude
- **Gemini** — gemini-3.6-flash

Set your preferred provider with `PROVIDER=` in `.env`. The agent falls back to the next available provider on failure.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # add your API key(s)
```

### Build the index

```bash
python -m ingest.download
python -m ingest.run
python -m index.build_index
```

### Run the server

```bash
python server.py
```

Open `http://localhost:8000` in your browser.

### CLI

```bash
python cli.py "What does the Labour Act say about notice periods?"
```

## Adding documents

1. Drop PDFs/HTML into `data/raw/` (sources: zimlii.org, veritaszim.net, Government Gazette).
2. Scanned PDFs: `ocrmypdf in.pdf out.pdf` (or the built-in CAIMEx OCR fallback handles them on upload).
3. Re-run: `python -m ingest.run && python -m index.build_index`

## Deployment

See [DEPLOY.md](DEPLOY.md) for Docker and Azure Container Apps deployment.

```bash
docker build -t regwise .
docker run -p 8000:8000 --env-file .env regwise
```

## Tests

```bash
python -m pytest -q
```

## License

MIT

**Disclaimer**: RegWise AI provides legal information, not legal advice. Always consult a qualified legal professional for specific compliance decisions.
