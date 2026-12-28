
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

import json
import os
from pathlib import Path
import re
import subprocess
import urllib.error
import urllib.request
import numpy as np
from docx import Document
from rank_bm25 import BM25Okapi
from FlagEmbedding import BGEM3FlagModel, FlagReranker

DATA_DIR = Path("~/Documents/proj/ai-rag-local-bge-ranker/data").expanduser()
CACHE_DIR = Path("~/Documents/proj/ai-rag-local-bge-ranker/.preprocessed_rtf").expanduser()
CHUNK_SIZE = 220      # words per chunk
CHUNK_OVERLAP = 40    # overlapping words between consecutive chunks

LLM_BASE_URL = os.getenv("RAG_LLM_BASE_URL", "http://localhost:8080/v1").rstrip("/")
LLM_API_KEY = os.getenv("RAG_LLM_API_KEY", "llama-cpp")
LLM_MODEL = os.getenv("RAG_LLM_MODEL", "Qwen4-35B-A3B-Q4_K_M.gguf")
LLM_TIMEOUT = int(os.getenv("RAG_LLM_TIMEOUT", "180"))

PHONE_PATTERN = re.compile(r"(?:\+?1[-.\s]?)?\(?(\d{3})\)?[-.\s]?(\d{3})[-.\s]?(\d{4})")
TD_TAG_PATTERN = re.compile(r"</?td\b[^>]*>", re.IGNORECASE)
RTF_GROUP_PATTERN = re.compile(r"\\[a-z]+-?\d*\s?|不动|[{}]")
WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

SECTION_HEADINGS = {
    "CORE SKILLS",
    "ACCOMPLISHMENTS",
    "TECHNICAL SKILLS",
    "CERTIFICATIONS",
    "EXPERIENCE",
    "EDUCATION",
    "AWARDS & ACTIVITIES",
    "EXECUTIVE SUMMARY",
    "COMPETENCIES",
    "PROFESSIONAL EXPERIENCE",
    "LEADERSHIP & AWARDS",
}


def clean_text(text: str) -> str:
    text = TD_TAG_PATTERN.sub(" ", text)
    text = re.sub(r"\b(\w{3,})\1\b", r"\1", text)
    text = re.sub(r"\(\s*(\d{3})\s*\)\s*\(\s*\1\s*\)", r"(\1)", text)
    text = re.sub(r"[-–—]{2,}", "-", text)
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


def docx_to_rtf_cached(docx_path: Path, cache_dir: Path) -> Path:
    """Converts a .docx to .rtf using macOS textutil (fallback: LibreOffice) if newer."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    rtf_path = cache_dir / f"{docx_path.stem}.rtf"
    if rtf_path.exists() and rtf_path.stat().st_mtime >= docx_path.stat().st_mtime:
        return rtf_path

    # Try macOS textutil first, then LibreOffice
    cmds = [
        ["textutil", "-convert", "rtf", "-output", str(rtf_path), str(docx_path)],
        ["soffice", "--headless", "--convert-to", "rtf", "--outdir", str(cache_dir), str(docx_path)],
    ]
    for cmd in cmds:
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if res.returncode == 0 and rtf_path.exists():
                return rtf_path
        except FileNotFoundError:
            continue
    return docx_path  # Fallback to direct DOCX parsing if no converter is installed


def iter_docx_lines(docx_path: Path) -> list[str]:
    doc = Document(docx_path)
    seen_tc_ids: set[int] = set()
    lines: list[str] = []

    for child in doc._element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            text = clean_text("".join(child.itertext()))
            if text:
                lines.append(text)
        elif tag == "tbl":
            for tr in child.findall(f".//{WORD_NS}tr"):
                row_cells: list[str] = []
                for tc in tr.findall(f"./{WORD_NS}tc"):
                    tc_id = id(tc)
                    if tc_id in seen_tc_ids:
                        continue
                    seen_tc_ids.add(tc_id)
                    cell_text = clean_text("".join(tc.itertext()))
                    if cell_text and (not row_cells or row_cells[-1] != cell_text):
                        row_cells.append(cell_text)
                if row_cells:
                    lines.append(" | ".join(row_cells))
    return lines


def parse_rtf_or_pipe_lines(rtf_path: Path) -> list[str]:
    raw = rtf_path.read_text(encoding="utf-8", errors="replace")
    # If already a pipe-delimited text/RTF export (like BF_Cloud_VP_20250117.rtf), keep lines directly
    if raw.lstrip().startswith("{\\rtf"):
        raw = re.sub(r"\\'[0-9a-fA-F]{2}", " ", raw)
        raw = RTF_GROUP_PATTERN.sub(" ", raw)

    lines: list[str] = []
    for line in raw.splitlines():
        cleaned = clean_text(line.replace("|", " | "))
        if cleaned and set(cleaned) <= {"|", " "}:
            continue
        if cleaned:
            lines.append(cleaned)
    return lines


def detect_heading(line: str) -> str | None:
    parts = [p.strip(" |") for p in line.split("|") if p.strip(" |")]
    for part in parts:
        norm = part.upper().strip(":")
        if norm in SECTION_HEADINGS:
            return norm
    if line.isupper() and 2 <= len(line) <= 80:
        return line.strip(":")
    return None


def load_and_chunk_documents(
    data_dir: Path,
    chunk_size: int = 220,
    overlap: int = 40,
    preprocess_rtf: bool = True,
) -> list[dict]:
    if not data_dir.exists():
        raise FileNotFoundError(f"Data directory not found: {data_dir}")

    chunks: list[dict] = []
    files = sorted(
        p for p in data_dir.rglob("*")
        if p.suffix.lower() in {".docx", ".rtf"} and not p.name.startswith("~$")
    )

    # Prefer explicit .rtf if a matching .docx exists unless you want both
    rtf_stems = {p.stem for p in files if p.suffix.lower() == ".rtf"}
    selected_files = [
        p for p in files
        if not (p.suffix.lower() == ".docx" and p.stem in rtf_stems and not preprocess_rtf)
    ]

    for file_path in selected_files:
        if file_path.suffix.lower() == ".docx":
            if preprocess_rtf:
                rtf_path = docx_to_rtf_cached(file_path, CACHE_DIR)
                lines = parse_rtf_or_pipe_lines(rtf_path) if rtf_path.suffix.lower() == ".rtf" else iter_docx_lines(file_path)
            else:
                lines = iter_docx_lines(file_path)
        else:
            lines = parse_rtf_or_pipe_lines(file_path)

        full_text = "\n".join(lines)
        doc_phones, doc_area_codes = extract_phone_info(full_text)
        area_summary = ", ".join(doc_area_codes) if doc_area_codes else "none"
        phone_summary = ", ".join(doc_phones) if doc_phones else "none"

        current_heading = "General"
        section_lines: list[str] = []

        def flush_section():
            if not section_lines:
                return
            joined = "\n".join(section_lines)
            words = joined.split()
            prefix = (
                f"[File: {file_path.name} | Section: {current_heading} "
                f"| Area Codes: {area_summary} | Phones: {phone_summary}]\n"
            )
            if len(words) <= chunk_size:
                chunks.append({
                    "source": file_path.name,
                    "heading": current_heading,
                    "area_codes": doc_area_codes,
                    "phones": doc_phones,
                    "text": prefix + joined,
                })
                return
            step = max(1, chunk_size - overlap)
            for start in range(0, len(words), step):
                window = words[start : start + chunk_size]
                if not window:
                    break
                chunks.append({
                    "source": file_path.name,
                    "heading": current_heading,
                    "area_codes": doc_area_codes,
                    "phones": doc_phones,
                    "text": prefix + " ".join(window),
                })
                if start + chunk_size >= len(words):
                    break

        for line in lines:
            heading = detect_heading(line)
            if heading:
                flush_section()
                current_heading = heading
                section_lines = [f"{heading}:"]
            else:
                section_lines.append(line)

        flush_section()
        print(f"  - {file_path.name}: area_codes={doc_area_codes or ['none']} phones={doc_phones or ['none']}")

    print(f"Loaded {len(selected_files)} file(s) -> {len(chunks)} chunks")
    return chunks


def tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def rrf_fuse(rank_lists: list[list[int]], k: int = 60) -> list[int]:
    scores: dict[int, float] = {}
    for ranked in rank_lists:
        for rank, doc_id in enumerate(ranked):
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (k + rank + 1)
    return [doc_id for doc_id, _ in sorted(scores.items(), key=lambda x: x[1], reverse=True)]


def resolve_model_name(base_url: str, fallback: str) -> str:
    if os.getenv("RAG_LLM_MODEL"):
        return os.environ["RAG_LLM_MODEL"]
    req = urllib.request.Request(
        f"{base_url}/models",
        headers={"Authorization": f"Bearer {LLM_API_KEY}"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if data.get("data"):
                return data["data"][0]["id"]
    except Exception:
        pass
    return fallback


def synthesize_answer(base_url: str, query: str, hits: list[tuple[dict, float]], model: str = LLM_MODEL) -> str:
    context_blocks = [
        f"[Source {i} | score={score:.3f} | file={rec['source']} | section={rec['heading']}]\n{rec['text']}"
        for i, (rec, score) in enumerate(hits, start=1)
    ]
    payload = json.dumps({
        "model": model,
        "temperature": 0.1,
        "max_tokens": 1536,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are a grounded resume analyst. Answer using ONLY the provided sources. "
                    "Cite sources inline as [Source N]. If a fact is missing, say so clearly."
                ),
            },
            {
                "role": "user",
                "content": f"Question:\n{query}\n\nRetrieved Sources:\n" + "\n\n---\n\n".join(context_blocks),
            },
        ],
    }).encode("utf-8")

    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=payload,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {LLM_API_KEY}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=LLM_TIMEOUT) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} from {base_url}/chat/completions: {detail}") from exc
    return body["choices"][0]["message"]["content"] or ""


def main():
    chunk_records = load_and_chunk_documents(DATA_DIR, CHUNK_SIZE, CHUNK_OVERLAP, preprocess_rtf=True)
    if not chunk_records:
        return

    chunk_texts = [c["text"] for c in chunk_records]
    bm25 = BM25Okapi([tokenize(t) for t in chunk_texts])
    embedder = BGEM3FlagModel("BAAI/bge-m3", use_fp16=True)
    reranker = FlagReranker("BAAI/bge-reranker-v2-m3", use_fp16=True)

    print("Encoding chunk embeddings with bge-m3...")
    doc_embs = embedder.encode(chunk_texts, batch_size=16)["dense_vecs"]

    active_model = resolve_model_name(LLM_BASE_URL, LLM_MODEL)
    print(f"Using LLM endpoint: {LLM_BASE_URL} | model: {active_model}")

    def search(query: str, top_n_candidates: int = 100, top_k_final: int = 6, strict_area_filter: bool = True):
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

        query_lower = query.lower()
        section_hits = [i for i, rec in enumerate(chunk_records) if rec["heading"].lower() in query_lower]

        if requested_area:
            matching_ids = [i for i, rec in enumerate(chunk_records) if requested_area in rec["area_codes"]]
            if matching_ids and strict_area_filter:
                prioritized = [i for i in section_hits if i in set(matching_ids)] + [
                    i for i in fused_ids if i in set(matching_ids)
                ]
                fused_ids = list(dict.fromkeys(prioritized + matching_ids))[:n_cand]
            elif matching_ids:
                fused_ids = list(dict.fromkeys(section_hits + matching_ids + fused_ids))[:n_cand]
        elif section_hits:
            fused_ids = list(dict.fromkeys(section_hits + fused_ids))[:n_cand]

        pairs = [[query, chunk_texts[i]] for i in fused_ids]
        rerank_scores = reranker.compute_score(pairs)
        if np.ndim(rerank_scores) == 0:
            rerank_scores = [float(rerank_scores)]

        reranked = sorted(zip(fused_ids, rerank_scores), key=lambda x: x[1], reverse=True)
        return [(chunk_records[i], float(score)) for i, score in reranked[:top_k_final]]

    while True:
        query = input("\nQuery (or 'exit'): ").strip()
        if not query or query.lower() == "exit":
            break

        hits = search(query, top_k_final=6)
        print("\n--- Top Reranked Sources ---")
        for i, (record, score) in enumerate(hits, start=1):
            areas = ",".join(record["area_codes"]) or "none"
            print(f"[Source {i}] [{score:.3f}] {record['source']} | {record['heading']} | area_codes=[{areas}]")

        try:
            answer = synthesize_answer(LLM_BASE_URL, query, hits, model=active_model)
            print("\n--- LLM Answer ---")
            print(answer)
        except Exception as exc:
            print(f"\n[LLM synthesis skipped: {exc}]")


if __name__ == "__main__":
    main()

