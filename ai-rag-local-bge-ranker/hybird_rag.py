# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "FlagEmbedding",
#   "numpy",
#   "pymupdf",
#   "python-docx",
#   "rank-bm25",
# ]
# ///

from pathlib import Path
import re
import numpy as np
from docx import Document
from rank_bm25 import BM25Okapi
from FlagEmbedding import BGEM3FlagModel, FlagReranker

DATA_DIR = Path("~/Documents/proj/ai-rag-local-bge-ranker/data").expanduser()
CHUNK_SIZE = 220      # words per chunk
CHUNK_OVERLAP = 40    # overlapping words between consecutive chunks

PHONE_PATTERN = re.compile(r"(?:\+?1[-.\s]?)?\(?(\d{3})\)?[-.\s]?(\d{3})[-.\s]?(\d{4})")
TD_TAG_PATTERN = re.compile(r"</?td\b[^>]*>", re.IGNORECASE)
WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def clean_text(text: str) -> str:
    text = TD_TAG_PATTERN.sub(" ", text)
    # Collapse accidental adjacent duplicate tokens like "ToolsTools:"
    text = re.sub(r"\b(\w{3,})\1\b", r"\1", text)
    return " ".join(text.split()).strip()


def extract_phone_info(text: str) -> tuple[list[str], list[str]]:
    phones: list[str] = []
    area_codes: list[str] = []
    for match in PHONE_PATTERN.finditer(text):
        area, exchange, line = match.groups()
        formatted = f"({area}) {exchange}-{line}"
        if formatted not in phones:
            phones.append(formatted)
        if area not in area_codes:
            area_codes.append(area)
    return phones, area_codes


def iter_docx_blocks(doc: Document):
    """Yields ('p' | 'tbl', cleaned_text) in document order without duplicating merged cells."""
    seen_tc_ids: set[int] = set()
    parent_elm = doc._element.body

    for child in parent_elm.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            text = clean_text("".join(child.itertext()))
            if text:
                yield ("p", text)
        elif tag == "tbl":
            for tr in child.findall(f".//{WORD_NS}tr"):
                row_cells: list[str] = []
                for tc in tr.findall(f"./{WORD_NS}tc"):
                    tc_id = id(tc)
                    if tc_id in seen_tc_ids:
                        continue
                    seen_tc_ids.add(tc_id)
                    cell_text = clean_text("".join(tc.itertext()))
                    if cell_text:
                        row_cells.append(cell_text)
                if row_cells:
                    yield ("tbl", " | ".join(row_cells))


def load_and_chunk_docx(data_dir: Path, chunk_size: int = 220, overlap: int = 40) -> list[dict]:
    """Reads all .docx files (paragraphs + tables), extracts area codes, and chunks with context."""
    if not data_dir.exists():
        raise FileNotFoundError(f"Data directory not found: {data_dir}")

    chunks: list[dict] = []
    docx_files = sorted(data_dir.rglob("*.docx"))

    if not docx_files:
        print(f"No .docx files found in {data_dir}")
        return chunks

    for file_path in docx_files:
        if file_path.name.startswith("~$"):
            continue

        doc = Document(file_path)
        blocks = list(iter_docx_blocks(doc))

        full_doc_text = "\n".join(text for _, text in blocks)
        doc_phones, doc_area_codes = extract_phone_info(full_doc_text)
        area_code_summary = ", ".join(doc_area_codes) if doc_area_codes else "none"
        phone_summary = ", ".join(doc_phones) if doc_phones else "none"

        current_heading = "General"
        buffer_words: list[str] = []

        def flush_buffer():
            if not buffer_words:
                return
            step = max(1, chunk_size - overlap)
            for start in range(0, len(buffer_words), step):
                window = buffer_words[start : start + chunk_size]
                if not window:
                    break
                context_prefix = (
                    f"[File: {file_path.name} | Section: {current_heading} "
                    f"| Area Codes: {area_code_summary} | Phones: {phone_summary}]\n"
                )
                chunks.append({
                    "source": str(file_path.relative_to(data_dir)),
                    "heading": current_heading,
                    "area_codes": doc_area_codes,
                    "phones": doc_phones,
                    "text": context_prefix + " ".join(window),
                })
                if start + chunk_size >= len(buffer_words):
                    break

        for kind, text in blocks:
            is_heading = kind == "p" and (
                (text.isupper() and 2 <= len(text) <= 80)
                or text in {"EXPERIENCE", "EDUCATION", "CERTIFICATIONS", "TECHNICAL SKILLS"}
            )
            if is_heading:
                flush_buffer()
                buffer_words = []
                current_heading = text
            else:
                buffer_words.extend(text.split())

        flush_buffer()

        print(
            f"  - {file_path.name}: area_codes={doc_area_codes or ['none']} "
            f"phones={doc_phones or ['none']}"
        )

    print(f"Loaded {len(docx_files)} .docx file(s) -> {len(chunks)} chunks")
    return chunks


def tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def rrf_fuse(rank_lists: list[list[int]], k: int = 60) -> list[int]:
    scores: dict[int, float] = {}
    for ranked in rank_lists:
        for rank, doc_id in enumerate(ranked):
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (k + rank + 1)
    return [doc_id for doc_id, _ in sorted(scores.items(), key=lambda x: x[1], reverse=True)]


def main():
    chunk_records = load_and_chunk_docx(DATA_DIR, CHUNK_SIZE, CHUNK_OVERLAP)
    if not chunk_records:
        return

    chunk_texts = [c["text"] for c in chunk_records]

    bm25 = BM25Okapi([tokenize(t) for t in chunk_texts])

    embedder = BGEM3FlagModel("BAAI/bge-m3", use_fp16=True)
    reranker = FlagReranker("BAAI/bge-reranker-v2-m3", use_fp16=True)

    print("Encoding chunk embeddings with bge-m3...")
    doc_embs = embedder.encode(chunk_texts, batch_size=16)["dense_vecs"]

    def search(
        query: str,
        top_n_candidates: int = 100,
        top_k_final: int = 5,
        strict_area_filter: bool = True,
        min_rerank_score: float | None = None,
    ):
        n_docs = len(chunk_texts)
        n_cand = min(top_n_candidates, n_docs)

        area_match = re.search(r"\barea\s*code\s*(\d{3})\b|\b(\d{3})\b", query.lower())
        requested_area = (area_match.group(1) or area_match.group(2)) if area_match else None

        bm25_scores = bm25.get_scores(tokenize(query))
        bm25_ranked = np.argsort(bm25_scores)[::-1][:n_cand].tolist()

        q_emb = embedder.encode([query])["dense_vecs"][0]
        vec_scores = doc_embs @ q_emb
        vec_ranked = np.argsort(vec_scores)[::-1][:n_cand].tolist()

        fused_ids = rrf_fuse([bm25_ranked, vec_ranked])[:n_cand]

        if requested_area:
            matching_ids = [
                i for i, rec in enumerate(chunk_records) if requested_area in rec["area_codes"]
            ]
            if matching_ids and strict_area_filter:
                fused_ids = matching_ids[:n_cand]
            elif matching_ids:
                fused_ids = list(dict.fromkeys(matching_ids + fused_ids))[:n_cand]

        pairs = [[query, chunk_texts[i]] for i in fused_ids]
        rerank_scores = reranker.compute_score(pairs)
        if np.ndim(rerank_scores) == 0:
            rerank_scores = [float(rerank_scores)]

        reranked = sorted(zip(fused_ids, rerank_scores), key=lambda x: x[1], reverse=True)
        if min_rerank_score is not None:
            reranked = [(i, s) for i, s in reranked if s >= min_rerank_score]

        return [(chunk_records[i], float(score)) for i, score in reranked[:top_k_final]]

    while True:
        query = input("\nQuery (or 'exit'): ").strip()
        if not query or query.lower() == "exit":
            break
        for record, score in search(query, top_k_final=5):
            areas = ",".join(record["area_codes"]) or "none"
            print(f"\n[{score:.3f}] {record['source']} | {record['heading']} | area_codes=[{areas}]")
            print(record["text"][:420] + ("..." if len(record["text"]) > 420 else ""))


if __name__ == "__main__":
    main()
