<div align="center">

# Kitebase

**An MCP server that gives AI assistants a team's docs: hybrid search on pgvector, answers with citations, results limited to what each client may read, and evals that gate every change.**

<p><a href="https://csjony.github.io/kitebase/"><img alt="Live demo" src="https://img.shields.io/badge/Live%20demo-try%20it-1e293b?style=for-the-badge"></a></p>

<p><a href="https://github.com/csjony/kitebase/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/csjony/kitebase/actions/workflows/ci.yml/badge.svg"></a>
<a href="https://github.com/csjony/kitebase/actions/workflows/pages.yml"><img alt="Demo site build" src="https://github.com/csjony/kitebase/actions/workflows/pages.yml/badge.svg"></a><br>
<img alt="Python" src="https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white">
<img alt="Model Context Protocol" src="https://img.shields.io/badge/MCP-server-111827?style=flat-square">
<img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL-4169E1?style=flat-square&logo=postgresql&logoColor=white">
<img alt="pgvector" src="https://img.shields.io/badge/pgvector-HNSW-336791?style=flat-square">
<img alt="PGlite" src="https://img.shields.io/badge/PGlite-in%20the%20browser-0f766e?style=flat-square">
<img alt="TypeScript" src="https://img.shields.io/badge/TypeScript-3178C6?style=flat-square&logo=typescript&logoColor=white">
<img alt="Docker" src="https://img.shields.io/badge/Docker-2496ED?style=flat-square&logo=docker&logoColor=white">
<img alt="license MIT" src="https://img.shields.io/badge/license%20MIT-64748b?style=flat-square"></p>

</div>

> Portfolio project, built with AI-assisted engineering. The handbook it searches is made up, and so is the company in it.

![Kitebase walkthrough: a bookcase with one shelf per space. The support assistant finds the discount rule with two shelves closed, the HR assistant finds the leave policy, the engineering bot asks the same and never sees it, and a question typed by hand](docs/walkthrough.gif)

Teams want their assistant (Claude, Cursor, an internal bot) to answer "how do I roll back a deploy?" from the team's own runbooks, not from the internet. Kitebase is the piece in between: an MCP server that ingests Markdown into PostgreSQL with pgvector, searches it by meaning and by keyword at once, and returns the right sections with `path#Lstart-Lend` citations so the assistant can quote them. Each client gets a token that reads only some spaces, enforced in the SQL, and a set of retrieval evals runs in CI so a change that makes answers worse fails the build.

The [live demo](https://csjony.github.io/kitebase/) runs the server's own schema and hybrid SQL on PostgreSQL + pgvector compiled to WebAssembly (PGlite), in your browser, over a made-up handbook. Pick who is asking and their closed shelves shut: the HR assistant finds the leave policy, the engineering bot doesn't, and asking for that document by name gets the same reply as one that doesn't exist. The opening questions show answers recorded from the real server during the build, so the page has something to show at once; anything you type runs in the browser.

## For reviewers

**What it shows, in 30 seconds**

- An MCP server built properly: read-only tool annotations, typed structured output, a resource template and a prompt, stdio for one person and Streamable HTTP with bearer tokens for a team.
- Hybrid retrieval in one SQL query: HNSW cosine search and full-text ranking fused with Reciprocal Rank Fusion, so both "vacation days" (meaning) and `next_cursor` (exact identifier) find the right section.
- Permissions that can't be prompt-injected away: a token's spaces are filtered inside the SQL, over a connection PostgreSQL itself holds to reading, and the evals count any cross-space result as a leak that fails the build.
- Evals as a quality gate: 66 labelled questions, hit@1, recall@5 and MRR@10 for each retriever, thresholds plus a no-regression check against a committed baseline.

**Code worth reading**

| File | Why |
| --- | --- |
| [`src/kitebase/search.py`](src/kitebase/search.py) | The hybrid query: pgvector and `tsvector` candidates fused with RRF in SQL, filtered by space |
| [`src/kitebase/server.py`](src/kitebase/server.py) | The MCP tools, resource and prompt; who the caller is and what they may read; the audit log |
| [`src/kitebase/evals.py`](src/kitebase/evals.py) | Metrics, the permission-leak check and the CI gate |
| [`src/kitebase/db.py`](src/kitebase/db.py) | Schema, HNSW and GIN indexes, incremental ingest by content hash |
| [`src/kitebase/chunk.py`](src/kitebase/chunk.py) | Markdown chunking that keeps heading paths and real line numbers for citations |
| [`src/kitebase/access.py`](src/kitebase/access.py) | Hashed tokens, constant-time checks, access taken back by editing a file, the MCP token verifier |
| [`site/src/embed.ts`](site/src/embed.ts) | The embedder ported to TypeScript, tested byte for byte against Python |

## How it works

```mermaid
flowchart LR
  A[Markdown docs] -->|kitebase ingest| B[chunk by heading<br/>keep line numbers]
  B --> C[(PostgreSQL<br/>pgvector HNSW + tsvector GIN)]
  D[Assistant<br/>Claude, Cursor, a bot] -->|MCP: search_docs| E[Kitebase server]
  E -->|token -> spaces| F{hybrid SQL}
  C --> F
  F -->|RRF-fused sections<br/>with citations| E --> D
  D -->|read_document path#L12-L20| E
```

- **Ingest.** Each Markdown file is split by heading (long sections on paragraph boundaries, a long table or log between two lines), and every chunk keeps its heading path and its line range in the file. A file whose SHA-256 hasn't changed is skipped; a changed file is re-chunked in one transaction; a deleted one is removed. A folder with no Markdown in it is refused, so a typing mistake can't empty a space.
- **Search.** One query takes the 40 nearest chunks by cosine distance (HNSW) and the 40 best by `ts_rank_cd` over an OR query of the question's words (and the handbook's word for an everyday one), then fuses the two rankings with Reciprocal Rank Fusion (k = 60). Both candidate lists hold only the caller's spaces. The vector index knows nothing of spaces, so the scan is told to go on until it has enough chunks the caller may read (`hnsw.iterative_scan`); a test puts 4,000 closer matches from a closed space in front of an open one.
- **Citations.** Each hit carries `path#Lstart-Lend`, and `read_document` returns exactly those lines of the file, each with its number, so an assistant can quote and a person can check.
- **Embeddings.** The built-in embedder hashes stemmed words, word pairs and character trigrams, with a small thesaurus ("vacation" to "leave"), into 384 dimensions. It needs no API key or model download, which keeps CI and the demo self-contained. For real use, set `KITEBASE_EMBEDDINGS_URL` to any OpenAI-compatible endpoint (OpenAI, Ollama, vLLM) and re-ingest. It sends batches and waits when the endpoint is busy. The database records which embedder built it and refuses to mix them.

## The tools

| Tool | What it does |
| --- | --- |
| `search_docs(query, spaces?, limit?)` | Hybrid search; returns sections with citations, scores and which retriever found them |
| `read_document(path, space?, line_start?, line_end?)` | The document or a cited line range, with line numbers |
| `list_spaces()` | The spaces this connection may read, with sizes and last change |
| `whats_new(days?)` | Documents added or changed recently |

Plus the resource `kitebase://docs/{space}/{name}` and the prompt `answer_with_citations`. Every tool is marked read-only and idempotent.

## Evals

`kitebase eval` ingests the sample handbook, runs every question in [`evals/questions.yaml`](evals/questions.yaml) through the vector, keyword and hybrid retrievers, and checks the gate in [`evals/thresholds.yaml`](evals/thresholds.yaml). CI posts the table to the run summary. Current results:

| Retriever | hit@1 | recall@5 | MRR@10 |
| --- | --- | --- | --- |
| vector | 0.909 | 0.985 | 0.939 |
| keyword | 0.939 | 1.000 | 0.960 |
| hybrid | 0.909 | 1.000 | 0.950 |

Permission leaks: 0. The last 20 questions were added after trying the demo cold: short everyday wording ("when can a customer get their money back") that shared few words with the answer. They led to one change: the thesaurus now also feeds the keyword search, so "money back" looks for "refund" as well. On a handbook this small every retriever does well. Hybrid is the default for the cases each side misses: meaning alone puts one answer outside the top five, and a neural embedder tends to be weaker than this one on exact identifiers like `next_cursor` and `bookings.waitlist`. The gate fails a change if hybrid falls below recall@5 0.95, MRR@10 0.85 or hit@1 0.80, or drops more than 0.03 on any of them against [`evals/baseline.json`](evals/baseline.json).

## Run it

With Docker (PostgreSQL with pgvector, the sample docs ingested, the server over HTTP):

```bash
docker compose up --build
# MCP endpoint: http://localhost:8765/mcp, bearer token kb_local_demo_support (see access.example.yaml)
```

Or locally, with a PostgreSQL that has pgvector 0.8 or newer:

```bash
pip install "kitebase @ git+https://github.com/csjony/kitebase"
export KITEBASE_DATABASE_URL=postgresql://localhost/kitebase
kitebase ingest ./handbook/engineering --space engineering --base-url https://wiki.example.com/engineering
claude mcp add kitebase --env KITEBASE_DATABASE_URL=$KITEBASE_DATABASE_URL -- kitebase serve
```

For a team, over HTTP:

```bash
kitebase token support-assistant --spaces support,sales   # prints the token once and the line for the access file
KITEBASE_ACCESS_FILE=access.yaml kitebase serve --transport streamable-http --public-url https://kb.example.com
```

The server refuses to serve HTTP without an access file. Tokens are stored only as SHA-256 hashes and compared in constant time. The file is read again when it changes, so a token taken out stops working at once, and a file that is broken or gone lets nobody in. `/healthz` says whether the server can reach its database. The audit log (stderr, one JSON line per call) records the client, spaces, timing and result count, and a short hash of the question instead of the question itself.

## Develop

```bash
python -m venv .venv && . .venv/bin/activate && pip install --require-hashes -r requirements-dev.lock && pip install --no-deps -e .
export KITEBASE_TEST_DATABASE_URL=postgresql://localhost/kitebase_test   # name must contain "test"; it gets wiped
pytest -q && ruff check . && mypy
kitebase eval                       # the gate, against the committed baseline
python scripts/export_demo.py       # demo data from the Python code
cd site && npm ci && npm test && npm run dev
```

The Python tests (chunking, embedding, search, incremental ingest, every tool through an in-memory MCP client, token scoping and revoking, the gate) run against PostgreSQL with pgvector in CI, along with the eval gate, the demo's tests (the TypeScript embedder must match Python's vectors exactly), and the Docker stack, which has to refuse a wrong token and answer a right one.

## What I'd add next

- A reranking step on the top 20, measured with the same evals before it ships.
- Ingest from Confluence and Google Drive, keeping their permissions as spaces.
- Answer-level evals: citation accuracy and refusals for questions the docs don't cover.

## License

MIT
