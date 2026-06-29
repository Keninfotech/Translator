"""
pharmacy/pharmacy_nlp.py
------------------------
Hybrid offline NLP pipeline for symptom extraction from multilingual
consultation transcripts.

Strategy:
  1. PRIMARY  — Keyword matching against KB symptom names + aliases (fast, exact)
  2. FALLBACK — Sentence-BERT cosine similarity for fuzzy / paraphrased symptom
                mentions not caught by keywords (runs on CUDA when available)

The BERT model (all-MiniLM-L6-v2, ~90 MB) is downloaded once by
sentence-transformers and cached. If it is unavailable (offline / not installed)
the system falls back gracefully to keyword-only mode.

GPU usage: BERT embeddings run on CUDA (RTX 3050 6 GB). Batched for throughput.
"""

from __future__ import annotations

import logging
import sqlite3
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

log = logging.getLogger(__name__)

# Cosine similarity threshold for BERT-based symptom matching
BERT_SIM_THRESHOLD: float = 0.52

# Maximum words per chunk when batching long texts
MAX_CHUNK_WORDS: int = 120

# ---------------------------------------------------------------------------
# Data Classes
# ---------------------------------------------------------------------------

@dataclass
class SymptomHit:
    symptom_id:   int
    symptom_name: str
    confidence:   float          # 0.0–1.0 (1.0 = exact keyword match)
    source:       str            # "keyword" | "bert"
    matched_text: str = ""       # the text fragment that triggered the match

    def to_dict(self) -> dict:
        return {
            "symptom_id":   self.symptom_id,
            "symptom_name": self.symptom_name,
            "confidence":   round(self.confidence, 3),
            "source":       self.source,
            "matched_text": self.matched_text[:80],
        }


# ---------------------------------------------------------------------------
# KB Loader
# ---------------------------------------------------------------------------

class SymptomKB:
    """Loads symptom data from SQLite and builds fast lookup structures."""

    def __init__(self, conn: sqlite3.Connection):
        rows = conn.execute(
            "SELECT id, name, aliases FROM kb_symptoms"
        ).fetchall()

        self.id_to_name:      dict[int, str]       = {}
        self.name_to_id:      dict[str, int]       = {}
        # token → (symptom_id, canonical_name)  — for keyword matching
        self.token_index:     dict[str, tuple[int, str]] = {}

        for row in rows:
            sid, name, aliases = int(row[0]), str(row[1]), str(row[2])
            self.id_to_name[sid] = name
            self.name_to_id[name.lower()] = sid

            all_names = [name] + [a.strip() for a in aliases.split(",") if a.strip()]
            for alias in all_names:
                alias_lower = alias.lower().strip()
                if alias_lower:
                    self.token_index[alias_lower] = (sid, name)

        self.canonical_names: list[str] = [row[1] for row in rows]
        self.canonical_ids:   list[int] = [int(row[0]) for row in rows]

    def __len__(self) -> int:
        return len(self.canonical_ids)


# ---------------------------------------------------------------------------
# BERT Model Singleton
# ---------------------------------------------------------------------------

class _BERTSingleton:
    _instance: Optional["_BERTSingleton"] = None
    model = None
    available: bool = False

    @classmethod
    def get(cls) -> "_BERTSingleton":
        if cls._instance is None:
            cls._instance = cls()
            cls._instance._load()
        return cls._instance

    def _load(self) -> None:
        try:
            from sentence_transformers import SentenceTransformer  # type: ignore
            import torch

            device = "cuda" if torch.cuda.is_available() else "cpu"
            log.info("Loading sentence-BERT (all-MiniLM-L6-v2) on %s…", device)
            self.model = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2", device=device)
            self.available = True
            log.info("Sentence-BERT loaded successfully for pharmacy NLP.")
        except ImportError:
            log.warning(
                "sentence-transformers not installed. "
                "Pharmacy NLP will use keyword-only mode. "
                "Install with: pip install sentence-transformers"
            )
            self.available = False
        except Exception as exc:
            log.warning("Could not load sentence-BERT (%s). Keyword-only mode.", exc)
            self.available = False

    def encode(self, texts: list[str]) -> "list":
        """Return a list of numpy arrays (embeddings), or empty list if unavailable."""
        if not self.available or not self.model:
            return []
        try:
            return self.model.encode(texts, convert_to_tensor=False, show_progress_bar=False)
        except Exception as exc:
            log.warning("BERT encode failed: %s", exc)
            return []


# ---------------------------------------------------------------------------
# Cosine Similarity
# ---------------------------------------------------------------------------

def _cosine_sim(a, b) -> float:
    """Fast numpy cosine similarity for two 1-D arrays."""
    try:
        import numpy as np
        a = np.asarray(a, dtype=float)
        b = np.asarray(b, dtype=float)
        denom = (np.linalg.norm(a) * np.linalg.norm(b))
        if denom == 0:
            return 0.0
        return float(np.dot(a, b) / denom)
    except Exception:
        return 0.0


# ---------------------------------------------------------------------------
# Main NLP Class
# ---------------------------------------------------------------------------

class PharmacyNLP:
    """
    Extracts symptom hits from English consultation text.
    Hybrid: keyword matching (primary) + BERT similarity (fallback).
    """

    def __init__(self, conn: sqlite3.Connection):
        self.kb = SymptomKB(conn)
        self._bert = _BERTSingleton.get()
        self._symptom_embeddings: list = []

        # Pre-compute symptom embeddings for BERT mode
        if self._bert.available and self.kb.canonical_names:
            self._symptom_embeddings = self._bert.encode(self.kb.canonical_names)
            log.info("Pre-computed %d symptom embeddings for BERT matching.",
                     len(self._symptom_embeddings))

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def extract_symptoms(self, en_text: str) -> list[SymptomHit]:
        """Extract all symptom hits from a single English text string."""
        if not en_text or not en_text.strip():
            return []

        hits: dict[int, SymptomHit] = {}  # symptom_id → best SymptomHit

        # Step 1: Keyword matching
        keyword_hits = self._keyword_match(en_text)
        for hit in keyword_hits:
            if hit.symptom_id not in hits or hits[hit.symptom_id].confidence < hit.confidence:
                hits[hit.symptom_id] = hit

        # Step 2: BERT fallback for symptoms not yet found
        if self._bert.available and self._symptom_embeddings:
            missing_ids = {
                self.kb.canonical_ids[i]
                for i in range(len(self.kb.canonical_ids))
                if self.kb.canonical_ids[i] not in hits
            }
            if missing_ids:
                bert_hits = self._bert_match(en_text, missing_ids)
                for hit in bert_hits:
                    if hit.symptom_id not in hits:
                        hits[hit.symptom_id] = hit

        return sorted(hits.values(), key=lambda h: h.confidence, reverse=True)

    def batch_extract(self, records: list[dict]) -> list[SymptomHit]:
        """
        Extract symptoms from multiple translation records.
        Each record should have 'source_lang', 'original_text', 'translated_text'.
        Returns aggregated unique symptom hits (highest confidence per symptom).
        """
        best_hits: dict[int, SymptomHit] = {}

        for rec in records:
            en_text = self._pick_english(rec)
            if not en_text:
                continue
            for hit in self.extract_symptoms(en_text):
                existing = best_hits.get(hit.symptom_id)
                if existing is None or existing.confidence < hit.confidence:
                    best_hits[hit.symptom_id] = hit

        return sorted(best_hits.values(), key=lambda h: h.confidence, reverse=True)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _pick_english(rec: dict) -> str:
        """Return the English side of a translation record."""
        src = str(rec.get("source_lang", "")).lower()
        if src == "english":
            return str(rec.get("original_text", "")).strip()
        return str(rec.get("translated_text", "")).strip()

    def _keyword_match(self, text: str) -> list[SymptomHit]:
        """Scan text for symptom keywords and aliases using word-boundary matching."""
        text_lower = text.lower()
        hits: list[SymptomHit] = []

        for token, (sid, name) in self.kb.token_index.items():
            # Use regex word boundaries for multi-word tokens
            pattern = r"(?<!\w)" + re.escape(token) + r"(?!\w)"
            if re.search(pattern, text_lower):
                hits.append(SymptomHit(
                    symptom_id=sid,
                    symptom_name=name,
                    confidence=1.0,
                    source="keyword",
                    matched_text=token,
                ))

        # Deduplicate keeping only highest confidence per symptom_id
        best: dict[int, SymptomHit] = {}
        for h in hits:
            if h.symptom_id not in best or best[h.symptom_id].confidence < h.confidence:
                best[h.symptom_id] = h
        return list(best.values())

    def _bert_match(self, text: str, candidate_ids: set[int]) -> list[SymptomHit]:
        """
        BERT-based fuzzy matching for symptoms not found by keyword matching.
        Splits long text into chunks before encoding.
        """
        # Chunk the text
        words = text.split()
        chunks = []
        for i in range(0, len(words), MAX_CHUNK_WORDS):
            chunk = " ".join(words[i: i + MAX_CHUNK_WORDS])
            if chunk.strip():
                chunks.append(chunk)

        if not chunks:
            return []

        chunk_embeddings = self._bert.encode(chunks)
        if not chunk_embeddings:
            return []

        hits: list[SymptomHit] = []
        for chunk_emb, chunk_text in zip(chunk_embeddings, chunks):
            for i, sym_id in enumerate(self.kb.canonical_ids):
                if sym_id not in candidate_ids:
                    continue
                if i >= len(self._symptom_embeddings):
                    continue
                sim = _cosine_sim(chunk_emb, self._symptom_embeddings[i])
                if sim >= BERT_SIM_THRESHOLD:
                    hits.append(SymptomHit(
                        symptom_id=sym_id,
                        symptom_name=self.kb.canonical_names[i],
                        confidence=round(sim, 3),
                        source="bert",
                        matched_text=chunk_text[:60],
                    ))

        # Keep best per symptom
        best: dict[int, SymptomHit] = {}
        for h in hits:
            if h.symptom_id not in best or best[h.symptom_id].confidence < h.confidence:
                best[h.symptom_id] = h
        return list(best.values())
