"""
pharmacy/__init__.py
--------------------
Pharmacy Intelligence package for the offline Doctor-Patient Translator.

Provides:
  - Knowledge Base (KB) seeding for diseases, symptoms, and medicines (India-focused)
  - Hybrid NLP pipeline: keyword matching + sentence-BERT fuzzy fallback (CUDA)
  - Disease inference engine with weighted scoring (zero hallucination)
  - 7-day trend analysis and demand spike detection
"""
