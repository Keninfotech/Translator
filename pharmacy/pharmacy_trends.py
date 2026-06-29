"""
pharmacy/pharmacy_trends.py
----------------------------
7-day rolling trend analysis and demand spike detection for the
Pharmacy Intelligence module.

Spike detection rule:
  If 7-day count > SPIKE_RATIO_THRESHOLD × baseline_avg_per_day × 7 → HIGH DEMAND

PharmacyReport is the canonical JSON output for /api/pharmacy/report.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from pharmacy.pharmacy_nlp import PharmacyNLP
from pharmacy.pharmacy_engine import (
    DiseaseInferenceEngine,
    MedicineLookup,
    DiseaseCandidate,
)

log = logging.getLogger(__name__)

SPIKE_RATIO_THRESHOLD: float = 1.5   # 7d rate vs baseline must exceed this
WINDOW_DAYS:           int   = 7


# ---------------------------------------------------------------------------
# Data Classes
# ---------------------------------------------------------------------------

@dataclass
class DemandSpike:
    disease_id:   int
    disease_name: str
    icd10_code:   str
    count_7d:     int
    baseline_avg: float          # expected daily count over lifetime data
    spike_ratio:  float
    medicines:    list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "disease_id":   self.disease_id,
            "disease_name": self.disease_name,
            "icd10_code":   self.icd10_code,
            "count_7d":     self.count_7d,
            "baseline_avg": round(self.baseline_avg, 2),
            "spike_ratio":  round(self.spike_ratio, 2),
            "medicines":    self.medicines,
        }


@dataclass
class PharmacyReport:
    generated_at:           str
    window_days:            int
    total_consultations:    int
    consultations_in_window:int
    top_diseases:           list[dict]
    demand_spikes:          list[dict]
    medicine_demand:        list[dict]
    top_symptoms:           list[dict]
    kb_stats:               dict

    def to_dict(self) -> dict:
        return {
            "generated_at":            self.generated_at,
            "window_days":             self.window_days,
            "total_consultations":     self.total_consultations,
            "consultations_in_window": self.consultations_in_window,
            "top_diseases":            self.top_diseases,
            "demand_spikes":           self.demand_spikes,
            "medicine_demand":         self.medicine_demand,
            "top_symptoms":            self.top_symptoms,
            "kb_stats":                self.kb_stats,
        }


# ---------------------------------------------------------------------------
# Trend Analyser
# ---------------------------------------------------------------------------

class PharmacyTrendAnalyser:
    """
    Analyses all consultation transcripts to produce a PharmacyReport.

    Architecture:
      1. Load ALL translation records from SQLite.
      2. Filter to 7-day window records (for recency).
      3. Run PharmacyNLP.batch_extract() on window records.
      4. Run PharmacyNLP.batch_extract() on ALL records (baseline).
      5. Infer diseases for both sets.
      6. Compare window disease counts vs baseline → detect spikes.
      7. Run MedicineLookup for all flagged diseases.
      8. Persist results to pharmacy_demand_log.
      9. Return PharmacyReport.
    """

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn
        self._nlp    = PharmacyNLP(conn)
        self._engine = DiseaseInferenceEngine(conn)
        self._meds   = MedicineLookup(conn)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def analyse(self, window_days: int = WINDOW_DAYS) -> PharmacyReport:
        """Run full trend analysis and return PharmacyReport."""
        now = datetime.now(timezone.utc)
        window_start = now - timedelta(days=window_days)
        window_start_iso = window_start.isoformat(timespec="seconds")

        # 1. Load records
        all_records      = self._load_records()
        window_records   = [
            r for r in all_records
            if r.get("created_at", "") >= window_start_iso
        ]

        total_count  = len(all_records)
        window_count = len(window_records)

        log.info(
            "Pharmacy analysis: %d total records, %d in %d-day window",
            total_count, window_count, window_days,
        )

        # 2. Extract symptoms
        window_hits  = self._nlp.batch_extract(window_records)  if window_records  else []
        all_hits     = self._nlp.batch_extract(all_records)     if all_records     else []

        # 3. Infer diseases
        window_diseases = self._engine.infer_diseases(window_hits)  if window_hits  else []
        all_diseases    = self._engine.infer_diseases(all_hits)     if all_hits     else []

        # 4. Top symptoms in window
        top_symptoms = self._top_symptoms(window_hits)

        # 5. Medicine demand (from window diseases)
        medicine_demand = self._meds.get_medicine_demand_summary(window_diseases)

        # 6. Spike detection
        spikes = self._detect_spikes(
            window_diseases, all_diseases, window_days, total_count
        )

        # 7. Top disease entries (enriched with medicines)
        top_diseases = self._build_top_diseases(window_diseases)

        # 8. Persist to demand log
        self._persist_log(window_diseases, window_days, now.isoformat(timespec="seconds"))

        # 9. KB stats
        kb_stats = self._kb_stats()

        return PharmacyReport(
            generated_at=now.isoformat(timespec="seconds"),
            window_days=window_days,
            total_consultations=total_count,
            consultations_in_window=window_count,
            top_diseases=top_diseases,
            demand_spikes=[s.to_dict() for s in spikes],
            medicine_demand=medicine_demand,
            top_symptoms=top_symptoms,
            kb_stats=kb_stats,
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _load_records(self) -> list[dict]:
        """Load all translation records from SQLite."""
        rows = self._conn.execute(
            "SELECT patient_id, original_text, translated_text, source_lang, "
            "target_lang, created_at FROM translations ORDER BY created_at ASC"
        ).fetchall()
        return [
            {
                "patient_id":     int(r[0]),
                "original_text":  str(r[1]),
                "translated_text":str(r[2]),
                "source_lang":    str(r[3]),
                "target_lang":    str(r[4]),
                "created_at":     str(r[5]),
            }
            for r in rows
        ]

    def _top_symptoms(self, hits: list, top_n: int = 20) -> list[dict]:
        return [
            {"symptom": h.symptom_name, "confidence": round(h.confidence, 3)}
            for h in hits[:top_n]
        ]

    def _build_top_diseases(self, diseases: list[DiseaseCandidate]) -> list[dict]:
        """Build top disease list with medicines attached."""
        result = []
        for rank, dc in enumerate(diseases[:15], 1):
            meds = self._meds.get_medicines(dc.disease_id)
            entry = dc.to_dict()
            entry["rank"] = rank
            entry["medicines"] = [m.to_dict() for m in meds]
            result.append(entry)
        return result

    def _detect_spikes(
        self,
        window_diseases: list[DiseaseCandidate],
        all_diseases:    list[DiseaseCandidate],
        window_days:     int,
        total_records:   int,
    ) -> list[DemandSpike]:
        """
        Compare window disease scores vs baseline average.
        A spike is detected when:
          window_score / (baseline_score / window_days) > SPIKE_RATIO_THRESHOLD
        """
        if not window_diseases or total_records == 0:
            return []

        # Build baseline score map
        baseline_map: dict[int, float] = {d.disease_id: d.score for d in all_diseases}
        # Total days of data (rough estimate: 1 record per ~5 min consultation)
        total_days = max(1, total_records / 20)

        spikes: list[DemandSpike] = []

        for dc in window_diseases:
            if dc.score <= 0:
                continue
            baseline_score = baseline_map.get(dc.disease_id, 0.0)
            baseline_daily = baseline_score / total_days if total_days > 0 else 0.0
            baseline_window = baseline_daily * window_days

            if baseline_window == 0:
                # New disease not seen in full history → treat as spike
                spike_ratio = SPIKE_RATIO_THRESHOLD + 1.0
            else:
                spike_ratio = dc.score / baseline_window

            if spike_ratio >= SPIKE_RATIO_THRESHOLD:
                meds = self._meds.get_medicines(dc.disease_id)
                spikes.append(DemandSpike(
                    disease_id=dc.disease_id,
                    disease_name=dc.disease_name,
                    icd10_code=dc.icd10_code,
                    count_7d=round(dc.score * 100),   # as a percentage-like score
                    baseline_avg=round(baseline_daily * 100, 2),
                    spike_ratio=round(spike_ratio, 2),
                    medicines=[m.to_dict() for m in meds],
                ))

        spikes.sort(key=lambda s: s.spike_ratio, reverse=True)
        return spikes[:10]

    def _persist_log(
        self,
        diseases: list[DiseaseCandidate],
        window_days: int,
        computed_at: str,
    ) -> None:
        """Append results to pharmacy_demand_log (for audit trail)."""
        for dc in diseases:
            meds = self._meds.get_medicines(dc.disease_id)
            med_names = json.dumps([m.generic_name for m in meds])
            self._conn.execute(
                """INSERT INTO pharmacy_demand_log
                   (computed_at, window_days, disease_id, disease_name,
                    case_count, medicines, alert_sent)
                   VALUES (?, ?, ?, ?, ?, ?, 0)""",
                (
                    computed_at,
                    window_days,
                    dc.disease_id,
                    dc.disease_name,
                    round(dc.score * 100),
                    med_names,
                ),
            )

    def _kb_stats(self) -> dict:
        """Return knowledge base row counts."""
        tables = [
            "kb_symptoms", "kb_diseases", "kb_symptom_disease",
            "kb_medicines", "kb_disease_medicine",
        ]
        stats = {}
        for table in tables:
            try:
                count = self._conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                stats[table] = count
            except Exception:
                stats[table] = 0
        return stats

    def mark_alert_sent(self, disease_id: int) -> None:
        """Mark the most recent log entry for a disease as alerted."""
        self._conn.execute(
            """UPDATE pharmacy_demand_log SET alert_sent = 1
               WHERE disease_id = ?
               ORDER BY id DESC LIMIT 1""",
            (disease_id,),
        )
