"""Hybrydowe wyszukiwanie w Activity-Lab (FTS5 + wektorowe + RRF + Rerank).

Strategia:
1. Wyszukiwanie leksykalne FTS5 po events_fts i chunks_fts.
2. Wyszukiwanie semantyczne (wektorowe) po chunks (z wykorzystaniem embeddingów float32).
3. Łączenie rankingów za pomocą Reciprocal Rank Fusion (RRF, k=60).
4. Prze-ranking (Rerank) kandydatów przez OmniRoute /v1/rerank (model rerank-all).
5. Łagodna degradacja w przypadku braku połączenia z API (fallback do FTS5/RRF).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sqlite3
import struct
import urllib.request
from typing import Any

from . import store

from pathlib import Path

if "OMNI_KEY" not in os.environ:
    for env_path in [
        Path("/home/ubuntu/activity-lab/.env"),
        Path(__file__).parent.parent.parent / ".env",
    ]:
        if env_path.exists():
            for line in env_path.read_text().splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip())
            break

OMNI_BASE = os.environ.get("OMNI_BASE", "http://127.0.0.1:20128/v1")
OMNI_KEY = os.environ.get("OMNI_KEY", "")
EMBED_MODEL = os.environ.get("EMBED_MODEL", "hcnsec/Qwen3-Embedding-8B")
RERANK_MODEL = os.environ.get("RERANK_MODEL", "rerank-all")


def sanitize_fts_query(query: str) -> str:
    """Czyści zapytanie pod kątem składni FTS5, usuwając operatory specjalne."""
    terms = re.findall(r'[\w\-]+', query, re.UNICODE)
    if not terms:
        return '""'
    # Łączymy słowa operatorem AND
    return " AND ".join(f'"{t}"' for t in terms)


def get_embedding(text: str) -> list[float] | None:
    """Pobiera wektor cech (embedding) dla podanego tekstu z OmniRoute."""
    if not OMNI_KEY:
        return None
    url = f"{OMNI_BASE}/embeddings"
    payload = json.dumps({"input": text[:2000], "model": EMBED_MODEL}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Authorization": f"Bearer {OMNI_KEY}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data["data"][0]["embedding"]
    except Exception:
        return None


def rerank_documents(query: str, docs: list[dict], top_n: int = 10) -> list[dict]:
    """Prze-ranking dokumentów za pomocą OmniRoute /v1/rerank."""
    if not docs or not OMNI_KEY:
        return docs[:top_n]

    doc_texts = []
    for d in docs:
        t = d.get("title") or ""
        u = d.get("url") or ""
        x = d.get("text") or ""
        doc_texts.append(f"{t} {u} {x}".strip()[:1000])

    url = f"{OMNI_BASE}/rerank"
    payload = json.dumps({
        "model": RERANK_MODEL,
        "query": query,
        "documents": doc_texts,
        "top_n": top_n,
    }).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Authorization": f"Bearer {OMNI_KEY}", "Content-Type": "application/json"},
    )

    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            results = data.get("results", [])
            reranked = []
            for r in results:
                idx = r.get("index")
                score = r.get("relevance_score", 0.0)
                if idx is not None and 0 <= idx < len(docs):
                    doc = dict(docs[idx])
                    doc["rerank_score"] = score
                    reranked.append(doc)
            return reranked if reranked else docs[:top_n]
    except Exception:
        # Łagodny fallback do kolejności pierwotnej
        return docs[:top_n]


def cosine_similarity(v1: list[float], v2_bytes: bytes) -> float:
    """Oblicza podobieństwo cosinusowe wektora v1 do bajtów float32 v2."""
    num_floats = len(v2_bytes) // 4
    if num_floats != len(v1):
        return 0.0
    v2 = struct.unpack(f"{num_floats}f", v2_bytes)
    dot = 0.0
    norm1 = 0.0
    norm2 = 0.0
    for a, b in zip(v1, v2):
        dot += a * b
        norm1 += a * a
        norm2 += b * b
    if norm1 <= 0.0 or norm2 <= 0.0:
        return 0.0
    return dot / (math.sqrt(norm1) * math.sqrt(norm2))


def fts_search_events(
    con: sqlite3.Connection,
    query: str,
    limit: int = 50,
    source: str | None = None,
    since: str | None = None,
    until: str | None = None,
) -> list[dict]:
    """Wyszukiwanie pełnotekstowe w tabeli events przez FTS5."""
    clean_q = sanitize_fts_query(query)
    sql = """
        SELECT e.id, e.source, e.ts_start, e.ts_end, e.app, e.title, e.url, e.text, e.category,
               rank AS fts_rank
        FROM events e
        JOIN events_fts ON e.rowid = events_fts.rowid
        WHERE events_fts MATCH ?
    """
    params: list[Any] = [clean_q]
    if source:
        sql += " AND e.source = ?"
        params.append(source)
    if since:
        sql += " AND e.ts_start >= ?"
        params.append(since)
    if until:
        sql += " AND e.ts_start <= ?"
        params.append(until)

    sql += " ORDER BY rank LIMIT ?"
    params.append(limit)

    cur = con.execute(sql, params)
    results = []
    for row in cur.fetchall():
        d = dict(row)
        results.append(d)
    return results


def vector_search_chunks(
    con: sqlite3.Connection,
    query_vec: list[float],
    limit: int = 20,
    kind: str | None = None,
) -> list[dict]:
    """Wyszukiwanie wektorowe w chunks."""
    sql = "SELECT id, kind, ts, ref_ids, text, embedding FROM chunks WHERE embedding IS NOT NULL"
    params: list[Any] = []
    if kind:
        sql += " AND kind = ?"
        params.append(kind)

    cur = con.execute(sql, params)
    scored = []
    for row in cur.fetchall():
        emb_bytes = row["embedding"]
        sim = cosine_similarity(query_vec, emb_bytes)
        scored.append((sim, row))

    scored.sort(key=lambda x: x[0], reverse=True)
    results = []
    for sim, row in scored[:limit]:
        d = dict(row)
        d["vector_score"] = sim
        d.pop("embedding", None)
        results.append(d)
    return results


def hybrid_search(
    con: sqlite3.Connection,
    query: str,
    limit: int = 15,
    rerank: bool = True,
    source: str | None = None,
    since: str | None = None,
    until: str | None = None,
) -> list[dict]:
    """Główna funkcja wyszukiwania hybrydowego z fuzją RRF i rerankiem."""
    # 1. FTS na events
    fts_results = fts_search_events(con, query, limit=50, source=source, since=since, until=until)

    # 2. Vector search jeśli dostępny
    vec_results: list[dict] = []
    q_vec = get_embedding(query)
    if q_vec:
        chunk_hits = vector_search_chunks(con, q_vec, limit=20)
        # Pobieramy zdarzenia powiązane z trafieniami w chunks
        ref_ids = set()
        for ch in chunk_hits:
            try:
                refs = json.loads(ch.get("ref_ids", "[]"))
                for r in refs:
                    ref_ids.add(r)
            except Exception:
                pass
        if ref_ids:
            placeholders = ",".join("?" for _ in ref_ids)
            sql = f"""SELECT id, source, ts_start, ts_end, app, title, url, text, category
                     FROM events WHERE id IN ({placeholders})"""
            cur = con.execute(sql, list(ref_ids))
            vec_results = [dict(r) for r in cur.fetchall()]

    # 3. Reciprocal Rank Fusion (RRF)
    k = 60.0
    scores: dict[str, float] = {}
    items: dict[str, dict] = {}

    for rank, doc in enumerate(fts_results):
        did = doc["id"]
        items[did] = doc
        scores[did] = scores.get(did, 0.0) + 1.0 / (k + rank + 1)

    for rank, doc in enumerate(vec_results):
        did = doc["id"]
        if did not in items:
            items[did] = doc
        scores[did] = scores.get(did, 0.0) + 1.0 / (k + rank + 1)

    ranked_ids = sorted(scores.keys(), key=lambda x: scores[x], reverse=True)
    candidates = []
    seen_dedupe_keys = set()
    for did in ranked_ids:
        doc = items[did]
        dkey = doc.get("url") or f"{doc.get('app')}|{doc.get('title')}" or doc.get("text")
        if dkey and dkey in seen_dedupe_keys:
            continue
        if dkey:
            seen_dedupe_keys.add(dkey)
        doc["rrf_score"] = scores[did]
        candidates.append(doc)
        if len(candidates) >= 30:
            break
    # 4. Rerank
    if rerank and candidates:
        final_results = rerank_documents(query, candidates, top_n=limit)
    else:
        final_results = candidates[:limit]

    return final_results


def main() -> int:
    ap = argparse.ArgumentParser(description="Wyszukiwanie zdarzeń w Activity-Lab")
    ap.add_argument("query", help="Fraza zapytania")
    ap.add_argument("--limit", type=int, default=10, help="Liczba wyników")
    ap.add_argument("--no-rerank", action="store_true", help="Wyłącz rerank przez OmniRoute")
    ap.add_argument("--source", help="Filtruj po źródle (app, web, search, shell, omp, screen, thinkterm)")
    ap.add_argument("--since", help="Data początkowa ISO")
    ap.add_argument("--until", help="Data końcowa ISO")
    ap.add_argument("--json", action="store_true", help="Format JSON")
    args = ap.parse_args()

    con = store.connect()
    results = hybrid_search(
        con,
        args.query,
        limit=args.limit,
        rerank=not args.no_rerank,
        source=args.source,
        since=args.since,
        until=args.until,
    )

    if args.json:
        print(json.dumps(results, indent=2, ensure_ascii=False))
        return 0

    if not results:
        print(f"Brak wyników dla zapytania: '{args.query}'")
        return 0

    print(f"\nWyniki wyszukiwania dla: '{args.query}' ({len(results)} trafień)\n" + "=" * 70)
    for i, r in enumerate(results, 1):
        ts = r.get("ts_start", "")[:19].replace("T", " ")
        src = r.get("source", "")
        app = r.get("app") or ""
        title = (r.get("title") or r.get("url") or "")[:80]
        text_snip = (r.get("text") or "").strip()[:100].replace("\n", " ")
        score_info = ""
        if "rerank_score" in r:
            score_info = f" [rerank: {r['rerank_score']:.4f}]"
        elif "rrf_score" in r:
            score_info = f" [rrf: {r['rrf_score']:.4f}]"

        print(f"{i:2d}. [{ts}] [{src}:{app}] {title}{score_info}")
        if text_snip:
            print(f"    {text_snip}...")
        print()
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
