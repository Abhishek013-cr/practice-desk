"""Hybrid retrieval over Ready documents of ONE authorised workspace. LLD/08_search_and_cache.md.

1. Candidates: top-40 by PostgreSQL full-text rank (OR of query concepts) UNION top-40 by
   pgvector cosine distance (bge-small embeddings).
2. Re-score every candidate with a transparent formula:
       coverage = sum(idf of query concepts present in chunk) / sum(idf of all query concepts)
       semantic = cosine rescaled from [0.55, 0.85] to [0, 1]
       score    = 0.6 * coverage + 0.4 * semantic          (coverage only if no embeddings)
   IDF is computed over the workspace's searchable chunks, so a rare, specific word that never
   appears in the evidence pulls the score down -> honest "Not found" instead of a weak guess.
3. Every SQL statement filters by firm_id AND workspace_id AND documents.status = 'ready' AND
   chunk.generation = documents.published_generation (never a partial index).
"""
from __future__ import annotations

import math
import re
import uuid
from dataclasses import asdict, dataclass, field

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from . import embeddings

STOPWORDS = set(
    """a an the and or of to in on for by with from at as is are was were be been being this that these those it its
    what which who whom whose when where why how do does did done can could should would may might must shall will
    our we us you your i me my their they them he she his her there here any some all each than then so if not no
    about into over under per vs via also please tell show give list find according document documents file files
    mention mentions mentioned contain contains containing say says said appear appears refer refers""".split()
)
# small domain synonym map used only for "is this concept present?" (coverage), not for answers
SYNONYMS = {
    "claim": ["claim", "remedy", "request"],
    "deadline": ["deadline", "within", "days"],
    "supplied": ["supplied", "supplier", "seller", "vendor", "billed"],
    "supply": ["supply", "supplier", "seller", "vendor"],
    "supplier": ["supplier", "seller", "vendor", "billed"],
    "manufactured": ["manufactured", "manufacturer", "manufacture"],
    "made": ["made", "manufacturer", "manufacture"],
    "gstin": ["gstin", "gst"],
    "shoes": ["shoes", "shoe", "footwear", "boots"],
    "delayed": ["delayed", "delay"],
}


@dataclass
class Evidence:
    chunk_id: int
    document_id: str
    filename: str
    doc_type: str | None
    page: int
    bbox: list
    section: str
    text: str
    context: str
    kind: str
    score: float
    coverage: float
    semantic: float | None
    matched: list[str] = field(default_factory=list)
    doc_header: str = ""

    def to_dict(self):
        return asdict(self)


IDENT_RE = re.compile(r"\b[a-z]{1,8}(?:-[a-z0-9]+)*-\d[a-z0-9-]*\b|\b\d{2}[a-z]{5}\d{4}[a-z][0-9a-z]z[0-9a-z]\b")


def query_concepts(query: str) -> list[str]:
    """Content words of a question (stop words removed). Document identifiers such as
    "MVW-0514" or GSTINs are kept whole so they match exactly."""
    low = query.lower()
    idents = IDENT_RE.findall(low)
    tokens = idents + re.findall(r"[a-z0-9]+", IDENT_RE.sub(" ", low))
    seen, out = set(), []
    for t in tokens:
        if t in STOPWORDS or (len(t) < 2 and not t.isdigit()) or t in seen:
            continue
        seen.add(t)
        out.append(t)
    return out[:12]


def _tsquery_for(concept: str) -> str:
    if "-" in concept:  # identifier: let PostgreSQL tokenise it exactly like the indexed text
        return re.sub(r"-{2,}", "-", re.sub(r"[^a-z0-9-]", "", concept)).strip("-")
    words = SYNONYMS.get(concept, [concept])
    return " | ".join(re.sub(r"[^a-z0-9]", "", w) for w in words if w)


SCOPE = """
    FROM chunks c JOIN documents d ON d.id = c.document_id
    WHERE c.firm_id = :firm AND c.workspace_id = :ws
      AND d.status = 'ready' AND c.generation = d.published_generation
      AND (CAST(:doc AS uuid) IS NULL OR c.document_id = CAST(:doc AS uuid))
"""


def retrieve(db: Session, firm_id, workspace_id, query: str, document_id=None, k: int = 8) -> list[Evidence]:
    concepts = query_concepts(query)
    params = {"firm": str(firm_id), "ws": str(workspace_id), "doc": str(document_id) if document_id else None}

    # concepts the english stemmer keeps (drops e.g. pure stop words)
    tsqs = {}
    for i, c in enumerate(concepts):
        q = _tsquery_for(c)
        if q and db.execute(text("SELECT numnode(to_tsquery('english', :q)) > 0"), {"q": q}).scalar():
            tsqs[c] = q
    any_q = " | ".join(f"({q})" for q in tsqs.values())

    cand_ids: set[int] = set()
    if any_q:
        rows = db.execute(text(f"SELECT c.id {SCOPE} AND c.tsv @@ to_tsquery('english', :anyq) "
                               "ORDER BY ts_rank_cd(c.tsv, to_tsquery('english', :anyq), 32) DESC LIMIT 40"),
                          {**params, "anyq": any_q}).all()
        cand_ids.update(r[0] for r in rows)
    qvec = embeddings.embed_query(query)
    if qvec is not None:
        rows = db.execute(text(f"SELECT c.id {SCOPE} AND c.embedding IS NOT NULL "
                               "ORDER BY c.embedding <=> CAST(:qv AS vector) LIMIT 40"),
                          {**params, "qv": str(qvec)}).all()
        cand_ids.update(r[0] for r in rows)
    if not cand_ids:
        return []

    # document frequencies for IDF, over the same authorised, searchable scope
    names = list(tsqs.keys())
    idf: dict[str, float] = {}
    if names:
        sel = ", ".join(f"count(*) FILTER (WHERE c.tsv @@ to_tsquery('english', :t{i}))" for i in range(len(names)))
        row = db.execute(text(f"SELECT count(*), {sel} {SCOPE}"), {**params, **{f"t{i}": tsqs[n] for i, n in enumerate(names)}}).one()
        total = row[0]
        for i, n in enumerate(names):
            idf[n] = math.log((total + 1) / (row[i + 1] + 1)) + 1.0
    # concepts the stemmer dropped get no weight; concepts absent from the index keep max idf
    weight_total = sum(idf.values()) or 1.0

    flags = ", ".join(f"(c.tsv @@ to_tsquery('english', :t{i}))" for i in range(len(names))) or "NULL"
    sem_sql = "1 - (c.embedding <=> CAST(:qv AS vector))" if qvec is not None else "NULL"
    stmt = text(
        f"SELECT c.id, c.document_id, d.filename, d.doc_type, c.page_number, c.bbox, c.section, c.text, c.context, c.kind, "
        f"{sem_sql}, split_part(c.search_text, E'\\n', 1), {flags} {SCOPE} AND c.id IN :ids"
    ).bindparams(bindparam("ids", expanding=True))
    rows = db.execute(stmt, {**params, "ids": list(cand_ids), "qv": str(qvec) if qvec is not None else None,
                             **{f"t{i}": tsqs[n] for i, n in enumerate(names)}}).all()

    out: list[Evidence] = []
    for r in rows:
        matched = [n for i, n in enumerate(names) if r[12 + i]] if names else []
        coverage = sum(idf[n] for n in matched) / weight_total if names else 0.0
        semantic = None
        if r[10] is not None:
            semantic = max(0.0, min(1.0, (float(r[10]) - 0.55) / 0.30))
        score = 0.6 * coverage + 0.4 * semantic if semantic is not None else coverage
        out.append(Evidence(
            chunk_id=r[0], document_id=str(r[1]), filename=r[2], doc_type=r[3], page=r[4], bbox=r[5],
            section=r[6], text=r[7], context=r[8], kind=r[9], score=round(score, 4),
            coverage=round(coverage, 4), semantic=round(semantic, 4) if semantic is not None else None, matched=matched,
            doc_header=(r[11] or "").strip("[] ").lower(),
        ))
    # an exact document identifier from the question (e.g. "MVW-0514", a GSTIN) is decisive
    idents = [n for n in names if "-" in n or IDENT_RE.fullmatch(n)]
    out.sort(key=lambda e: (any(i in e.matched for i in idents), e.score), reverse=True)
    return out[:k]


def as_uuid(v) -> uuid.UUID | None:
    return uuid.UUID(str(v)) if v else None
