"""Guideline Q&A. Only guideline documents are searched — never patient records."""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import RagChunk, RagDocument, User
from ..security import active_user, audit, rate_limited, require
from ..services import rag

router = APIRouter(prefix="/api/rag", tags=["guidance"])


class QueryIn(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    lang: str = Field(default="hi", pattern="^[a-z]{2}$")
    programme: str | None = Field(default=None, pattern="^(ANC|PNC_IMM|NCD)$")


@router.post("/query")
def query(body: QueryIn, user: User = Depends(active_user), db: Session = Depends(get_db)):
    if rate_limited(f"rag:{user.id}", 30):
        raise HTTPException(429, "Too many questions in a minute")
    return rag.answer(db, body.question, body.lang, body.programme)


@router.get("/documents")
def documents(user: User = Depends(active_user), db: Session = Depends(get_db)):
    rows = db.execute(select(RagDocument, func.count(RagChunk.id), func.count(RagChunk.embedding)).outerjoin(RagChunk).group_by(RagDocument.id)).all()
    return [{"id": str(d.id), "title": d.title, "publisher": d.publisher, "version": d.version, "kind": d.kind, "pages": d.pages, "source_url": d.source_url,
             "chunks": n, "embedded_chunks": e, "added": d.created_at.isoformat()} for d, n, e in rows]


@router.post("/documents")
async def upload(request: Request, file: UploadFile = File(...), title: str = Form(...), publisher: str = Form(...), version: str = Form(""),
                 source_url: str = Form(""), programmes: str = Form(""), lang: str = Form("en"), user: User = Depends(require("admin")), db: Session = Depends(get_db)):
    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(400, "Upload a PDF")
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "doc.pdf"
        with p.open("wb") as f:
            shutil.copyfileobj(file.file, f)
        try:
            doc = rag.ingest_pdf(db, p, {"title": title, "publisher": publisher, "version": version or None, "source_url": source_url or None, "lang": lang,
                                         "programmes": [x for x in programmes.split(",") if x]})
        except ValueError as e:
            raise HTTPException(422, str(e))
    audit(db, "rag.document_added", user, "rag_document", doc.id, request, title=title)
    return {"id": str(doc.id), "title": doc.title, "pages": doc.pages}


knowledge_router = APIRouter(prefix="/api/knowledge", tags=["guidance"])


@knowledge_router.post("/query")
def knowledge_query(body: QueryIn, user: User = Depends(active_user), db: Session = Depends(get_db)):
    """Alias of /api/rag/query (finale API contract)."""
    return query(body, user, db)
