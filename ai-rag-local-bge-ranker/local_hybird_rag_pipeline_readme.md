# Local Hybrid RAG Pipeline (Mac M4)

A local, high-performance **Hybrid Retrieval-Augmented Generation (RAG)** pipeline designed to run on Apple Silicon (Mac M4) using **BM25**, **`BAAI/bge-m3`** dense embeddings, **Reciprocal Rank Fusion (RRF)**, and **`BAAI/bge-reranker-v2-m3`** cross-encoder reranking.

---

## Architecture Overview

None of the indexing, retrieval, fusion, or reranking steps live inside the LLM. At runtime, the application orchestrator coordinates specialized components across five layers:

```text
User Query
  |
  v
[Layer 5: App / Orchestrator (hybrid_rag.py)]
  |-- 1. Calls Layer 2 (BM25 + bge-m3 Vector Search) --> [In-Memory Indexes]
  |-- 2. Merges candidates via RRF (e.g., Top 100)
  |-- 3. Triggers Reranker (bge-reranker-v2-m3) ------> [Cross-Encoder Runtime]
  |-- 4. Applies metadata filter / score threshold
  |-- 5. Sends (Query + Top-K) to Layer 4 ------------> [Optional Local LLM]
  v
Ranked Passages / Final Answer + Source Grounding
```

| Layer | Responsibility | Implementation |
| :--- | :--- | :--- |
| **1. Storage & Ingestion** | Parse raw `.docx` files (paragraphs + tables), clean layout artifacts, extract phone/area-code metadata, chunk with context | `python-docx`, `re` |
| **2. Retrieval & Index** | Fast lexical and semantic lookup | `rank-bm25` + `BAAI/bge-m3` dense vectors |
| **3. Orchestration & Ranking** | Fuse ranked lists with RRF (`1 / (60 + rank)`), cross-encoder rerank, optional strict metadata filtering | `BAAI/bge-reranker-v2-m3` |
| **4. Generation (Optional)** | Synthesize final answer from Top-K assembled passages | Local LLM server (e.g., LM Studio at `http://localhost:1234/v1`) |
| **5. Application & Eval** | Interactive CLI query loop, source attribution, smoke tests | `hybrid_rag.py` |

---

## Prerequisites

- **Hardware:** Mac M4 (Apple Silicon with MPS acceleration enabled)
- **Python:** 3.10+ inside a dedicated virtual environment (avoid Homebrew system Python PEP 668 conflicts)
- **Data Directory:** Place `.docx` files in `~/Documents/proj/ai-rag-local-bge-ranker/data`

---

## Setup & Installation

1. **Create and activate a virtual environment:**
   ```bash
   cd ~/Documents/proj/ai-rag-local-bge-ranker
   python3 -m venv .vrag
   source .vrag/bin/activate
   ```
   Verify you are using the virtual environment's Python:
   ```bash
   which python
   ```

2. **Install dependencies:**
   ```bash
   python -m pip install --upgrade pip
   python -m pip install FlagEmbedding rank-bm25 numpy python-docx pymupdf
   ```

3. **Verify Apple MPS GPU acceleration:**
   ```bash
   python -c "import torch; print('MPS available:', torch.backends.mps.is_available())"
   ```
   Expected output: `MPS available: True`

---

## Running the Pipeline

```bash
python hybrid_rag.py
```

On the first run, Hugging Face downloads `BAAI/bge-m3` and `BAAI/bge-reranker-v2-m3` into `~/.cache/huggingface/hub/`. Once loaded, the script prints the number of indexed `.docx` files, extracted area codes, total chunks, and opens an interactive query prompt.

---

## Document Ingestion & Chunking Notes

- **Paragraphs & Tables:** Multi-column `.docx` resumes store significant content inside Word tables (`doc.tables`). `hybrid_rag.py` walks both paragraphs and table cells in document order while deduplicating merged cells.
- **Contextual Prefixing:** Every chunk is prepended with file, section heading, and extracted contact metadata:
  ```text
  [File: <filename> | Section: <heading> | Area Codes: <code> | Phones: <phone>]
  ```
- **Temporary Files:** Word lock files starting with `~$` are automatically skipped.
- **Strict Metadata Filtering:** Because `bge-reranker-v2-m3` outputs raw logits and Top-K retrieval will otherwise pad results to fill `top_k_final`, area-code queries use `strict_area_filter=True` (and optional `min_rerank_score`) to exclude non-matching documents.

---

## Smoke-Test Queries

| Query | Expected Top Source | What It Verifies |
| :--- | :--- | :--- |
| `area code 111` | `BF_Cloud_SrArchitect_20241122.docx` | Metadata extraction & strict filtering |
| `area code 888` | `BF_Cloud_VP_20250117.docx` | Metadata extraction & strict filtering |
| `area code 999` | `BF_Lead_Data_Architect.docx` | Metadata extraction & strict filtering |
| `MCP RAG prompt caching 80% faster` | `BF_Lead_Data_Architect.docx` | Exact + semantic match |
| `Boeing dates Oct 2021-Present vs Oct 2021 - Jan 2025` | Both `BF_Cloud_SrArchitect_20241122.docx` and `BF_Lead_Data_Architect.docx` | Multi-document table ingestion & reranking |
| `Azure Purview Sentinel healthcare analytics Caboodle` | `BF_Cloud_VP_20250117.docx` and `BF_Cloud_SrArchitect_20241122.docx` | Cross-resume semantic + keyword recall |

---

## Troubleshooting

- **`externally-managed-environment` (PEP 668):** Your shell resolved Homebrew's `python3` instead of `.vrag`. Run `source .vrag/bin/activate` or invoke `.vrag/bin/python -m pip install <package>` explicitly.
- **`Loaded 3 .docx file(s) -> 5 chunks` (missing files):** Indicates only `doc.paragraphs` was parsed and table-based `.docx` resumes were skipped. Ensure the table-aware `iter_docx_blocks()` parser is enabled.
- **Negative reranker scores (e.g., `-2.5`, `-8.5`):** `bge-reranker-v2-m3` outputs unnormalized logits, not probabilities. Treat them as relative ranking signals and apply `min_rerank_score` or `strict_area_filter=True` when you want irrelevant chunks dropped.
- **Scaling beyond ~50K chunks:** Replace the in-memory `rank-bm25` + NumPy array layer with **Qdrant** or **PostgreSQL + `pgvector`** for persistent hybrid indexing.
