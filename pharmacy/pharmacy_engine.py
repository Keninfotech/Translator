"""
pharmacy/pharmacy_engine.py
----------------------------
Disease inference engine and medicine lookup module.

ANTI-HALLUCINATION GUARANTEE:
  MedicineLookup.get_medicines() performs a strict SQL JOIN against
  kb_disease_medicine → kb_medicines.  It NEVER generates or invents
  medicine names — if there is no DB mapping, it returns an empty list.

DiseaseInferenceEngine.infer_diseases():
  Uses weighted scoring:
    score(disease) = Σ(symptom_weight * symptom_confidence) / max_possible_score
  A disease is flagged only when BOTH conditions are met:
    1. score ≥ DISEASE_SCORE_THRESHOLD (0.45) — must match ≥45% of the
       disease's symptom profile by weight.
    2. At least MIN_MATCHED_SYMPTOMS (3) distinct symptoms are detected —
       prevents generic single-symptom mentions (cough, cold) from
       triggering serious diseases like COVID-19 or Measles.
"""

from __future__ import annotations

import sqlite3
import logging
from dataclasses import dataclass, field
from typing import Optional

log = logging.getLogger(__name__)

DISEASE_SCORE_THRESHOLD: float = 0.45   # minimum normalised score (0–1) for a disease to be reported
MIN_MATCHED_SYMPTOMS:    int   = 3      # at least this many distinct symptoms must be detected
MAX_DISEASES_RETURNED:   int   = 15     # cap output list length


# ---------------------------------------------------------------------------
# Data Classes
# ---------------------------------------------------------------------------

@dataclass
class DiseaseCandidate:
    disease_id:   int
    disease_name: str
    icd10_code:   str
    score:        float          # normalised 0.0–1.0
    matched_symptoms: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "disease_id":        self.disease_id,
            "disease_name":      self.disease_name,
            "icd10_code":        self.icd10_code,
            "score":             round(self.score, 3),
            "matched_symptoms":  self.matched_symptoms,
        }


@dataclass
class MedicineRecommendation:
    medicine_id:  int
    generic_name: str
    brand_names:  str
    drug_class:   str
    form:         str
    otc:          bool
    priority:     int            # 1=first-line, 2=second-line, 3=adjunctive
    notes:        str

    def to_dict(self) -> dict:
        return {
            "medicine_id":  self.medicine_id,
            "generic_name": self.generic_name,
            "brand_names":  self.brand_names,
            "drug_class":   self.drug_class,
            "form":         self.form,
            "otc":          self.otc,
            "priority":     self.priority,
            "notes":        self.notes,
        }


# ---------------------------------------------------------------------------
# Disease Inference Engine
# ---------------------------------------------------------------------------

class DiseaseInferenceEngine:
    """
    Maps extracted SymptomHit list → ranked DiseaseCandidate list.
    Scoring is purely mathematical — no LLM involved.
    """

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn
        self._load_weights()

    def _load_weights(self) -> None:
        """Load symptom→disease weight matrix from KB into memory."""
        rows = self._conn.execute(
            """SELECT sd.symptom_id, sd.disease_id, sd.weight,
                      d.name, d.icd10_code
               FROM kb_symptom_disease sd
               JOIN kb_diseases d ON d.id = sd.disease_id"""
        ).fetchall()

        # disease_id → { symptom_id → weight }
        self._disease_weights:  dict[int, dict[int, float]] = {}
        # disease_id → (name, icd10)
        self._disease_info:     dict[int, tuple[str, str]]  = {}
        # disease_id → max possible score (sum of all weights for that disease)
        self._disease_max_score: dict[int, float] = {}

        for row in rows:
            sym_id, dis_id, weight = int(row[0]), int(row[1]), float(row[2])
            dis_name, icd10 = str(row[3]), str(row[4])

            self._disease_info[dis_id] = (dis_name, icd10)

            if dis_id not in self._disease_weights:
                self._disease_weights[dis_id] = {}
                self._disease_max_score[dis_id] = 0.0

            self._disease_weights[dis_id][sym_id] = weight
            self._disease_max_score[dis_id] += weight

    def infer_diseases(
        self,
        symptom_hits: list,          # list[SymptomHit]
        threshold: float = DISEASE_SCORE_THRESHOLD,
        min_symptoms: int = MIN_MATCHED_SYMPTOMS,
        max_results: int = MAX_DISEASES_RETURNED,
    ) -> list[DiseaseCandidate]:
        """
        Score all diseases against the provided symptom hits.
        Returns diseases sorted by score descending, filtered by threshold
        AND minimum matched-symptom count.

        A disease is only included when:
          - normalised score >= threshold (default 0.45)
          - number of distinct matched symptoms >= min_symptoms (default 3)

        This prevents vague/generic symptoms (cough, cold, fever) from
        falsely flagging serious diseases like COVID-19 or Measles.
        """
        if not symptom_hits:
            return []

        # Build {symptom_id → confidence} map
        sym_conf: dict[int, float] = {
            hit.symptom_id: hit.confidence
            for hit in symptom_hits
        }

        candidates: list[DiseaseCandidate] = []

        for dis_id, sym_weights in self._disease_weights.items():
            raw_score = 0.0
            matched_syms: list[str] = []

            for sym_id, weight in sym_weights.items():
                if sym_id in sym_conf:
                    raw_score += weight * sym_conf[sym_id]
                    # Resolve symptom name from hits
                    for hit in symptom_hits:
                        if hit.symptom_id == sym_id:
                            matched_syms.append(hit.symptom_name)
                            break

            max_score = self._disease_max_score.get(dis_id, 1.0)
            normalised = raw_score / max_score if max_score > 0 else 0.0

            unique_syms = sorted(set(matched_syms))
            # Gate 1: score threshold
            if normalised < threshold:
                continue
            # Gate 2: minimum distinct matched symptoms
            if len(unique_syms) < min_symptoms:
                log.debug(
                    "Skipping '%s' (score=%.2f): only %d/%d symptoms matched "
                    "(need %d). Matched: %s",
                    self._disease_info[dis_id][0], normalised,
                    len(unique_syms), len(sym_weights), min_symptoms,
                    unique_syms,
                )
                continue
            dis_name, icd10 = self._disease_info[dis_id]
            candidates.append(DiseaseCandidate(
                disease_id=dis_id,
                disease_name=dis_name,
                icd10_code=icd10,
                score=normalised,
                matched_symptoms=unique_syms,
            ))

        candidates.sort(key=lambda c: c.score, reverse=True)
        return candidates[:max_results]


# ---------------------------------------------------------------------------
# Medicine Lookup (Zero Hallucination)
# ---------------------------------------------------------------------------

class MedicineLookup:
    """
    Retrieves medicine recommendations for a disease via SQL JOIN.
    Strictly reads from kb_disease_medicine + kb_medicines.
    Will NEVER invent or suggest a medicine not in the database.
    """

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def get_medicines(
        self,
        disease_id: int,
        max_priority: int = 2,       # 1=first-line only, 2=include second-line
    ) -> list[MedicineRecommendation]:
        """Return medicines for a disease, ordered by priority."""
        rows = self._conn.execute(
            """SELECT
                 m.id, m.generic_name, m.brand_names,
                 m.drug_class, m.form, m.otc,
                 dm.priority, dm.notes
               FROM kb_disease_medicine dm
               JOIN kb_medicines m ON m.id = dm.medicine_id
               WHERE dm.disease_id = ?
                 AND dm.priority <= ?
               ORDER BY dm.priority ASC, m.generic_name ASC""",
            (disease_id, max_priority),
        ).fetchall()

        return [
            MedicineRecommendation(
                medicine_id=int(r[0]),
                generic_name=str(r[1]),
                brand_names=str(r[2]),
                drug_class=str(r[3]),
                form=str(r[4]),
                otc=bool(r[5]),
                priority=int(r[6]),
                notes=str(r[7]),
            )
            for r in rows
        ]

    def get_all_for_diseases(
        self,
        disease_ids: list[int],
    ) -> dict[int, list[MedicineRecommendation]]:
        """Batch medicine lookup for multiple diseases. Returns {disease_id: [meds]}."""
        result: dict[int, list[MedicineRecommendation]] = {}
        for did in disease_ids:
            result[did] = self.get_medicines(did)
        return result

    def get_medicine_demand_summary(
        self,
        diseases: list[DiseaseCandidate],
    ) -> list[dict]:
        """
        Build a flat ranked medicine demand list across all inferred diseases.
        Each medicine entry contains estimated demand level: HIGH / MEDIUM / LOW.
        """
        # Aggregate case count contribution per medicine
        medicine_score: dict[str, float] = {}     # generic_name → weighted score
        medicine_data:  dict[str, dict]  = {}     # generic_name → details

        for dc in diseases:
            meds = self.get_medicines(dc.disease_id)
            for med in meds:
                priority_factor = 1.0 if med.priority == 1 else 0.6 if med.priority == 2 else 0.3
                contribution = dc.score * priority_factor
                name = med.generic_name

                medicine_score[name] = medicine_score.get(name, 0.0) + contribution
                if name not in medicine_data:
                    medicine_data[name] = med.to_dict()
                    medicine_data[name]["diseases"] = []
                medicine_data[name]["diseases"].append(dc.disease_name)

        if not medicine_score:
            return []

        # Normalise scores and assign demand level
        max_score = max(medicine_score.values())

        result = []
        for name, score in sorted(medicine_score.items(), key=lambda x: x[1], reverse=True):
            normalised = score / max_score if max_score > 0 else 0.0
            demand = "HIGH" if normalised >= 0.65 else "MEDIUM" if normalised >= 0.30 else "LOW"
            entry = dict(medicine_data[name])
            entry["demand_score"] = round(normalised, 3)
            entry["demand_level"] = demand
            result.append(entry)

        return result
