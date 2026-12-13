"""Guideline RAG — kept separate from patient records (it never queries patient tables).

ingest (official PDFs via pypdf + the bundled plain-language summary pack) → page-aware chunks →
multilingual embeddings (multilingual-e5 locally, or an OpenAI-compatible /embeddings API) stored in pgvector →
hybrid retrieval (BM25 over chunk text + keyword map + vector similarity, fused with reciprocal rank fusion) →
deterministic reranking (language match, keyword overlap) → grounded generation with an LLM when configured,
accepted only if every [n] citation points at a retrieved chunk; otherwise an extractive answer is returned
and labelled as such. Too little evidence → "not found"."""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import unicodedata
from collections import Counter
from pathlib import Path

import httpx
from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from ..config import ROOT, settings
from ..models import RagChunk, RagDocument
from . import clinical

log = logging.getLogger("asha.rag")
PACK = ROOT / "src" / "config" / "knowledge.json"
_WORD = re.compile(r"[\wऀ-෿]+", re.UNICODE)
STOP = set("a an the is are was of to in on for and or with what when how should does do i we she he it her his can my be at by if as not this that from which who give get kya hai ka ki ke ko se me mein aur".split())
PRESCRIBE = re.compile(r"\b(dose|dosage|mg\b|prescri|which medicine should|kitni goli|kaunsi dawa|antibiotic)|कितनी गोली|कौन सी दवा", re.I)
FLOOR = 0.03


def toks(s: str) -> list[str]:
    return [t for t in _WORD.findall(unicodedata.normalize("NFC", s.lower())) if len(t) > 1 and t not in STOP]


# ───────────────────────── embeddings ─────────────────────────
_model = None


class EmbeddingUnavailable(Exception):
    pass


def embed(texts: list[str], kind: str) -> list[list[float]]:
    s = settings()
    if s.embeddings_provider == "none":
        raise EmbeddingUnavailable("embeddings disabled")
    prefix = "query: " if kind == "query" else "passage: "
    if s.embeddings_provider == "local":
        global _model
        try:
            if _model is None:
                from sentence_transformers import SentenceTransformer

                _model = SentenceTransformer(s.embedding_model)
            return [list(map(float, v)) for v in _model.encode([prefix + t for t in texts], normalize_embeddings=True)]
        except Exception as e:
            raise EmbeddingUnavailable(f"local embedding model unavailable: {e.__class__.__name__}")
    try:
        r = httpx.post(f"{s.embeddings_api_base.rstrip('/')}/embeddings", headers={"Authorization": f"Bearer {s.embeddings_api_key}"},
                       json={"model": s.embedding_model, "input": [prefix + t for t in texts], "dimensions": s.embedding_dim}, timeout=30)
        r.raise_for_status()
        return [d["embedding"] for d in r.json()["data"]]
    except Exception as e:
        raise EmbeddingUnavailable(f"embedding API unavailable: {e.__class__.__name__}")


# ───────────────────────── ingestion ─────────────────────────


def chunk_text(t: str, size: int = 900, overlap: int = 150) -> list[str]:
    t = re.sub(r"\s+", " ", t).strip()
    out, i = [], 0
    while i < len(t):
        j = min(len(t), i + size)
        if j < len(t):
            k = t.rfind(". ", i + size // 2, j)
            j = k + 1 if k > 0 else j
        out.append(t[i:j].strip())
        if j >= len(t):
            break
        i = max(j - overlap, i + 1)
    return [c for c in out if c]


def _add_chunks(db: Session, doc: RagDocument, chunks: list[dict]):
    vecs = None
    try:
        vecs = embed([c["text"] for c in chunks], "passage")
    except EmbeddingUnavailable as e:
        log.warning("ingesting %s without embeddings: %s", doc.title, e)
    for i, c in enumerate(chunks):
        db.add(RagChunk(document_id=doc.id, embedding=vecs[i] if vecs else None, **c))


def ingest_pack(db: Session) -> int:
    raw = PACK.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if db.scalar(select(RagDocument).where(RagDocument.sha256 == sha)):
        return 0
    db.execute(delete(RagDocument).where(RagDocument.kind == "summary"))
    pack = json.loads(raw)
    n = 0
    doc = RagDocument(title="ASHA Vaani plain-language summaries", publisher="Team_VoiceCode (paraphrased from the cited MoHFW guidance)",
                      version=pack["pack_version"], kind="summary", lang="multi", programmes=["ANC", "PNC_IMM", "NCD"], sha256=sha)
    db.add(doc)
    db.flush()
    chunks = []
    for card in pack["cards"]:
        src = card["source"]
        for lang, simple in card["simple"].items():
            body = (card["body"] + " " + simple) if lang == "en" else simple
            chunks.append({"page": None, "section": f"{src['title']} — {src.get('section', '')}", "lang": lang, "card_id": card["id"], "text": body,
                           "keywords": card["keywords"] + list(card["title"].values())})
            n += 1
    _add_chunks(db, doc, chunks)
    return n


def ingest_pdf(db: Session, path: Path, meta: dict) -> RagDocument:
    from pypdf import PdfReader

    raw = path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    existing = db.scalar(select(RagDocument).where(RagDocument.sha256 == sha))
    if existing:
        return existing
    reader = PdfReader(str(path))
    doc = RagDocument(title=meta.get("title") or (reader.metadata.title if reader.metadata and reader.metadata.title else path.stem), publisher=meta.get("publisher"),
                      version=meta.get("version"), source_url=meta.get("source_url"), kind="pdf", lang=meta.get("lang", "en"), programmes=meta.get("programmes", []),
                      pages=len(reader.pages), sha256=sha)
    db.add(doc)
    db.flush()
    chunks = []
    for pno, page in enumerate(reader.pages, start=1):
        try:
            txt = page.extract_text() or ""
        except Exception:
            txt = ""
        for piece in chunk_text(txt):
            chunks.append({"page": pno, "section": None, "lang": doc.lang, "card_id": None, "text": piece, "keywords": meta.get("keywords", [])})
    if not chunks:
        raise ValueError(f"No extractable text in {path.name} (scanned PDF? run OCR first)")
    _add_chunks(db, doc, chunks)
    return doc


def ingest_dir(db: Session) -> dict:
    n_pack = ingest_pack(db)
    pdfs = []
    d = Path(settings().rag_pdf_dir)
    for p in sorted(d.glob("*.pdf")) if d.exists() else []:
        meta_p = p.with_suffix(".meta.json")
        meta = json.loads(meta_p.read_text()) if meta_p.exists() else {}
        try:
            pdfs.append(ingest_pdf(db, p, meta).title)
        except ValueError as e:
            log.warning("%s", e)
    return {"summary_chunks_added": n_pack, "pdfs": pdfs}


# ───────────────────────── retrieval ─────────────────────────


def _bm25(q: list[str], docs: list[tuple[int, list[str]]]) -> dict[int, float]:
    n = len(docs) or 1
    df: Counter = Counter()
    for _, t in docs:
        df.update(set(t))
    avg = sum(len(t) for _, t in docs) / n
    out = {}
    for cid, t in docs:
        tf = Counter(t)
        s = 0.0
        for w in q:
            f = tf.get(w, 0)
            if not f and len(w) >= 4:  # tolerate Indic case endings (ಮಗುವಿಗೆ ~ ಮಗು)
                f = sum(v * 0.6 for k, v in tf.items() if len(k) >= 3 and (w.startswith(k) or k.startswith(w)))
            if f:
                idf = math.log(1 + (n - df.get(w, 0) + 0.5) / (df.get(w, 0) + 0.5))
                s += idf * f * 2.4 / (f + 1.4 * (0.25 + 0.75 * len(t) / avg))
        if s > 0:
            out[cid] = s
    return out


def retrieve(db: Session, query: str, lang: str, programme: str | None = None, k: int = 4) -> list[dict]:
    rows = db.execute(select(RagChunk, RagDocument).join(RagDocument, RagDocument.id == RagChunk.document_id)).all()
    if programme:
        rows = [(c, d) for c, d in rows if not d.programmes or programme in d.programmes]
    if not rows:
        return []
    by_id = {c.id: (c, d) for c, d in rows}
    q = toks(query)
    qn = query.lower()
    lex = _bm25(q, [(c.id, toks(c.text + " " + " ".join(c.keywords or []))) for c, _ in rows])
    kw = {c.id: float(sum(1 for w in (c.keywords or []) if w and w.lower() in qn)) for c, _ in rows}
    kw = {k_: v for k_, v in kw.items() if v}
    vec: dict[int, float] = {}
    mode = ["bm25", "keywords"]
    try:
        qv = embed([query], "query")[0]
        res = db.execute(text("SELECT id, 1 - (embedding <=> CAST(:v AS vector)) AS sim FROM rag_chunks WHERE embedding IS NOT NULL ORDER BY embedding <=> CAST(:v AS vector) LIMIT 30"),
                         {"v": str(qv)}).all()
        vec = {r.id: r.sim for r in res if r.id in by_id and r.sim > 0.78}
        mode.append("vector")
    except EmbeddingUnavailable:
        pass
    fused: Counter = Counter()
    for ranking in (lex, kw, vec):
        for rank, (cid, _) in enumerate(sorted(ranking.items(), key=lambda x: -x[1])[:20]):
            fused[cid] += 1 / (10 + rank)
    # deterministic rerank: same language as the question, then keyword overlap
    def rerank(cid):
        c, _ = by_id[cid]
        return fused[cid] + (0.02 if c.lang == lang else 0) + 0.005 * len(set(q) & set(toks(c.text)))

    out, seen_cards = [], set()
    for cid in sorted(fused, key=rerank, reverse=True):
        c, d = by_id[cid]
        if c.card_id:
            if c.card_id in seen_cards:
                continue
            seen_cards.add(c.card_id)
            same = next((x for x, _ in rows if x.card_id == c.card_id and x.lang == lang), None)
            c = same or c
        out.append({"chunk": c, "doc": d, "score": round(rerank(cid), 4), "retrieval": mode})
        if len(out) >= k:
            break
    return out


def citation(h: dict) -> dict:
    c, d = h["chunk"], h["doc"]
    return {"title": c.section.split(" — ")[0] if d.kind == "summary" and c.section else d.title, "document": d.title, "publisher": d.publisher, "version": d.version,
            "page": c.page, "section": c.section.split(" — ")[1] if d.kind == "summary" and c.section and " — " in c.section else c.section,
            "kind": d.kind, "source_url": d.source_url, "excerpt": c.text[:400], "chunk_id": c.id}


def urgent_terms(query: str) -> list[str]:
    qn = unicodedata.normalize("NFC", query.lower())
    hits = []
    for e in clinical.rules()["lexicon"]:
        if not e.get("danger"):
            continue
        terms = [t for ts in e.get("terms", {}).values() for t in ts] + list(e.get("label", {}).values())
        if any(t and t.lower() in qn for t in terms):
            hits.append(e["id"])
    return hits


def llm_answer(query: str, lang: str, hits: list[dict], client: httpx.Client | None = None) -> str | None:
    s = settings()
    if not s.llm_api_key or not s.data_processing_approved:
        return None
    langname = {"hi": "Hindi", "kn": "Kannada", "te": "Telugu", "mr": "Marathi", "en": "English"}.get(lang, "English")
    sources = "\n\n".join(f"[{i + 1}] ({citation(h)['title']}) {h['chunk'].text}" for i, h in enumerate(hits))
    system = ("You answer questions from ASHA community health workers using ONLY the numbered sources. Reply in simple "
              f"{langname}, at most 4 short sentences, and cite sources like [1]. Never diagnose, never give medicine doses, never "
              "contradict the sources. If the sources do not answer the question, reply exactly: NOT_IN_SOURCES")
    c = client or httpx.Client(timeout=25)
    try:
        r = c.post(f"{s.llm_api_base.rstrip('/')}/chat/completions", headers={"Authorization": f"Bearer {s.llm_api_key}"},
                   json={"model": s.llm_model, "temperature": 0, "messages": [{"role": "system", "content": system}, {"role": "user", "content": f"Sources:\n{sources}\n\nQuestion: {query}"}]})
        r.raise_for_status()
        out = r.json()["choices"][0]["message"]["content"].strip()
    except Exception as e:
        log.warning("LLM unavailable: %s", e.__class__.__name__)
        return None
    finally:
        if client is None:
            c.close()
    if "NOT_IN_SOURCES" in out:
        return "NOT_IN_SOURCES"
    refs = [int(x) for x in re.findall(r"\[(\d+)\]", out)]
    if not refs or any(not 1 <= r <= len(hits) for r in refs):
        log.info("LLM answer rejected: citations missing or out of range")
        return None
    return out


def answer(db: Session, query: str, lang: str, programme: str | None = None, redact_names: list[str] | None = None, client: httpx.Client | None = None) -> dict:
    hits = retrieve(db, query, lang, programme)
    urgent = urgent_terms(query)
    prescribing = bool(PRESCRIBE.search(query))
    base = {"urgent": urgent, "prescribing": prescribing, "lang": lang}
    if not hits or hits[0]["score"] < FLOOR:
        return {**base, "found": False, "answer": None, "citations": [], "mode": "none", "message": "Not found in the approved guidance. Ask your ANM or medical officer."}
    safe_q = query
    for n in redact_names or []:
        if len(n) >= 3:
            safe_q = re.sub(re.escape(n), "[name]", safe_q, flags=re.I)
    safe_q = re.sub(r"\d{6,}", "[number]", safe_q)
    gen = llm_answer(safe_q, lang, hits, client)
    if gen == "NOT_IN_SOURCES":
        return {**base, "found": False, "answer": None, "citations": [citation(h) for h in hits], "mode": "llm", "message": "The retrieved guidance does not answer this. Ask your ANM."}
    top = hits[0]["chunk"]
    if gen:
        text_, mode = gen, "llm_grounded"
    elif top.card_id:
        text_, mode = top.text if top.lang != "en" else _card_simple(top.card_id, "en"), "extractive"
    else:
        q = set(toks(query))
        sents = sorted(re.split(r"(?<=[.!?])\s+", top.text), key=lambda s_: -len(q & set(toks(s_))))
        text_, mode = " ".join(sents[:2]), "extractive"
    return {**base, "found": True, "answer": text_, "mode": mode, "card_id": top.card_id, "citations": [citation(h) for h in hits],
            "retrieval": hits[0]["retrieval"]}


def _card_simple(card_id: str, lang: str) -> str:
    for c in json.loads(PACK.read_text(encoding="utf-8"))["cards"]:
        if c["id"] == card_id:
            return c["simple"][lang]
    return ""
