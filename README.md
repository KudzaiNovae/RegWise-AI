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

**Powered by CAIMEx & Econet AI** | Built for the Econet E-Novate Hackathon

## Inspiration

Running a business in Zimbabwe means being bound by hundreds of laws you have never read. The Companies and Other Business Entities Act, the Labour Act, the Income Tax Act, the Cyber and Data Protection Act, the Consumer Protection Act, exchange control regulations, and a steady stream of Statutory Instruments that amend them. SI 155 of 2024 is the case in point: every data controller had to be licensed by 12 March 2025, inspections began 1 September 2026, and most SMEs found out from a Facebook post. The law is published, but it is not accessible. We wanted a tool that reads it for you and shows its sources.

## What it does

RegWise AI is a multilingual legal and regulatory assistant for Zimbabwean businesses. An owner, compliance officer, HR lead or accountant asks a plain question in English, Shona or Ndebele: "Do I need a data controller licence?", "What notice period does the Labour Act require?", "What is the penalty for late PAYE?" RegWise retrieves the relevant sections from the Acts, Statutory Instruments and regulator notices that apply to businesses, answers with the exact section cited, and attaches any deadline or penalty it finds. If nothing in the law supports an answer, it refuses instead of guessing.

Five modes:

1. **Ask**: grounded question answering with section level citations across the Constitution, Acts, SIs and regulator circulars (RBZ, ZIMRA, POTRAZ, NSSA, ZIMDEF).
2. **Watch**: new SIs and notices are ingested as gazetted, matched to the sector and size of a business, and surfaced as obligation and deadline alerts.
3. **Check**: a business describes itself (sector, staff count, turnover, data handled) and RegWise lists the licences, registrations and filings that apply to it, with a compliance score (0-100).
4. **Review**: upload a contract or policy document for risk analysis against current legislation.
5. **Draft**: generate compliance documents, clauses, and memos grounded in the law.

## How we built it

- **Corpus**: Zimbabwean legislation from ZimLII, Veritas and the Government Gazette, filtered to the Acts and SIs that bind businesses, plus regulator circulars and public notices.
- **Ingestion**: pdfplumber and BeautifulSoup extract PDFs and HTML; scanned Gazettes go through ocrmypdf. A section aware chunker keeps clause boundaries and attaches legal metadata (act, SI number, section, commencement date).
- **Retrieval**: hybrid search. Chroma vector index with local MiniLM embeddings plus BM25 keyword search, fused with reciprocal rank fusion so section numbers and exact legal terms are never lost.
- **Reasoning**: open weight models served through CAIMEx in a tool use loop. The model calls `search_legislation`, reads the returned sections, and answers only from them. A grounding prompt forces every claim to carry a citation and refuses when the context does not support an answer; an extraction prompt pulls dates, obligations and penalties into structured fields.
- **Cross lingual retrieval**: Shona and Ndebele queries are embedded and matched against the English corpus, so legislation does not need translating.
- **Frontend**: FastAPI wrapper over the agent and a single page app: ask box, answer, cited section panel showing the original text, deadline and penalty chips.
- **APIs**: compliance score endpoint (`/api/score`), WhatsApp webhook (`/api/whatsapp`) for Twilio integration, and a B2B API (`/api/v1/score`) for bank and fintech compliance checks.
- **Model abstraction**: the LLM client is swappable between CAIMEx, a locally hosted model for data residency, and commercial APIs.

## Challenges we ran into

Gazette PDFs are scanned inconsistently, so OCR quality drove retrieval quality and we rebuilt the chunker around section boundaries. Amendments are the hard part: an SI often changes one subsection of an Act, so the agent must retrieve both and reason about which is in force. Deadline extraction had to handle relative dates ("within 90 days of publication") as well as absolute ones. Ndebele retrieval needed careful evaluation because embedding models cover it less well than Shona.

**CAIMEx learning curve**: this was our first time using the CAIMEx gateway. We initially hit a wall when DeepSeek's thinking mode on CAIMEx consumed two-thirds of our token budget on internal chain-of-thought reasoning, leaving almost nothing for the actual answer. We solved this by setting `CAIMEX_THINKING=off`, which dramatically cut response times and costs. Getting the tool-use loop right with CAIMEx's OpenAI-compatible API also took iteration — making sure `search_legislation`, `read_instrument`, `get_amendment_history` and `list_legislation` were called correctly through the gateway, handling tool-call responses, and tuning the prompts so the model used the tools effectively rather than guessing.

## Accomplishments that we're proud of

- Section level citations on every answer, with the original legal text visible beside it.
- A refusal path that works: questions the law does not answer get "not found in the sources" rather than a confident guess.
- Shona and Ndebele questions answered against English legislation without translating the corpus.
- The Check mode, which turns a two line business description into a list of applicable obligations with sources and a compliance score.
- A WhatsApp bot so businesses can query compliance from their phone.
- Runs on open weight models via CAIMEx, so the whole stack can be hosted in Zimbabwe.

## What we learned

Citations matter more than fluency. Testers trusted a short answer with the section visible far more than a polished paragraph without one. Refusing well is a feature. Hybrid retrieval is non negotiable for legal text, because pure vector search loses section numbers. And most business owners do not know which law to ask about, so the Check mode matters as much as the Ask mode.

## What's next for RegWise AI

In force tracking so repealed and amended provisions are flagged automatically. A scheduled Gazette scraper so Watch mode runs without human upload. Sector packs for retail, agriculture, transport, fintech and telecoms. A 50 question evaluation set per sector built with practising lawyers. EcoCash micro-payments for per-query WhatsApp access.

---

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

## Safety and Responsible AI

- **Not legal advice**: RegWise AI provides legal information, not legal advice. Users are always directed to consult a qualified legal professional for specific compliance decisions. A disclaimer is displayed on every session.
- **Grounded answers only**: every response is retrieved from the indexed legislation corpus with section-level citations. The system is prompted to refuse rather than guess when the law does not support an answer.
- **No data storage**: user queries are not persisted. Chat history lives in the browser session only and is cleared on close.
- **Privacy by design**: no personal or business data is sent to third parties beyond the LLM provider needed to generate the response. No analytics or tracking.
- **API security**: the B2B compliance score endpoint (`/api/v1/score`) requires API key authentication. The public endpoint (`/api/score`) is rate-limited to prevent abuse.
- **Transparent sourcing**: cited legislation sections are shown alongside every answer so users can verify claims against the original text.
- **Open-weight models**: runs on open-weight models via CAIMEx, so the entire stack can be hosted in-country for data sovereignty.

## Credits and Tools Used

- **CAIMEx** — Primary AI gateway (api.caimex.ai), OpenAI-compatible API for model routing, tool-use and OCR
- **Econet AI** — Hackathon sponsor and infrastructure partner
- **Claude Code** — AI-assisted development tool used during the build
- **Open-source**: FastAPI, ChromaDB, sentence-transformers, pdfplumber, BeautifulSoup, rank-bm25
- **Data sources**: ZimLII (zimlii.org), Veritas Zimbabwe (veritaszim.net), Government Gazette

## License

MIT

**Disclaimer**: RegWise AI provides legal information, not legal advice. Always consult a qualified legal professional for specific compliance decisions.
