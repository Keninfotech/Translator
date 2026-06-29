"""
server.py
---------
Local FastAPI translation server using IndicTrans2.
Supports English <-> Kannada, Malayalam, Hindi, Tamil, Telugu.

Run with:
    python server.py
"""

import asyncio
import gc
import logging
import secrets
import shutil
import socket
import sqlite3
import subprocess
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
import os
import json
import collections
import smtplib
from email.message import EmailMessage
from dotenv import load_dotenv

# Pharmacy Intelligence modules (imported lazily after DB init)
_pharmacy_ready: bool = False

load_dotenv()

SMTP_SERVER = os.getenv("SMTP_SERVER", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", 587))
SMTP_USERNAME = os.getenv("SMTP_USERNAME", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM_EMAIL = os.getenv("SMTP_FROM_EMAIL", SMTP_USERNAME)
PHARMACY_EMAIL = os.getenv("PHARMACY_EMAIL", "pharmacy@example.com")

import torch
import uvicorn
from fastapi import FastAPI, HTTPException, Query, Cookie, Request, Response
from fastapi.responses import RedirectResponse
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from IndicTransToolkit.processor import IndicProcessor
from medical_hybrid import SPACY_MODEL as HYBRID_SPACY_MODEL
from medical_hybrid import summarise as hybrid_summarise
from pydantic import BaseModel, Field
from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

# Cache for pharmacy report (keyed by window_days)
_pharmacy_cache: dict = {}
# Singleton cached analyser instance (holds pre-computed BERT embeddings)
_pharmacy_analyser_instance = None
_pharmacy_analyser_lock = None  # threading.Lock, created after import
_hybrid_summary_nlp = None
_ollama_proc = None
_ollama_runtime_lock = threading.Lock()
_translation_models_lock = threading.RLock()
_tts_model = None
_tts_tokenizer = None

# ---------------------------------------------------------------------------
# Authentication  (hardcoded credentials — change before production use)
# ---------------------------------------------------------------------------

# Credentials: {username: {"password": str, "role": "doctor"|"pharmacy"}}
AUTH_USERS: dict = {
    "doctor":   {"password": "doctor123",   "role": "doctor"},
    "pharmacy": {"password": "pharmacy123", "role": "pharmacy"},
}

# In-memory session store: {session_token: {"username": str, "role": str}}
_sessions: dict[str, dict] = {}

SESSION_COOKIE = "clinic_session"

# Pages pharmacy role is allowed to access
PHARMACY_ALLOWED_PAGES = {"/insights"}
# Pages that require ANY valid login
PROTECTED_PAGES = {"/", "/dashboard", "/consultation", "/workspace", "/insights"}


def _get_session(session_token: str | None) -> dict | None:
    """Return session dict if token is valid, else None."""
    if not session_token:
        return None
    return _sessions.get(session_token)


def _require_auth(request: Request, session_token: str | None) -> dict | None:
    """
    Return the session dict if the request is authenticated, else None.
    Page routes call this to decide whether to redirect to /login.
    """
    return _get_session(session_token)


logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
log = logging.getLogger(__name__)

DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
MODEL_DIR = Path("./models")
DATA_DIR = Path("./data")
DB_PATH = DATA_DIR / "clinic_sessions.db"
SUMMARY_JSON_DIR = DATA_DIR / "summaries"
OLLAMA_HOST = "127.0.0.1"
OLLAMA_PORT = 11434
OLLAMA_START_TIMEOUT_SECONDS = 20

LANG_CODES = {
    "english": "eng_Latn",
    "kannada": "kan_Knda",
    "malayalam": "mal_Mlym",
    "hindi": "hin_Deva",
    "tamil": "tam_Taml",
    "telugu": "tel_Telu",
}

models: dict = {}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def is_ollama_running() -> bool:
    try:
        with socket.create_connection((OLLAMA_HOST, OLLAMA_PORT), timeout=0.5):
            return True
    except OSError:
        return False


def resolve_ollama_executable() -> str | None:
    env_value = os.getenv("OLLAMA_EXE", "").strip()
    if env_value:
        return env_value

    resolved = shutil.which("ollama")
    if resolved:
        return resolved

    candidate = Path.home() / "AppData" / "Local" / "Programs" / "Ollama" / "ollama.exe"
    if candidate.exists():
        return str(candidate)
    return None


def start_ollama_if_needed() -> bool:
    global _ollama_proc

    if is_ollama_running():
        return False

    with _ollama_runtime_lock:
        if is_ollama_running():
            return False

        ollama_exe = resolve_ollama_executable()
        if not ollama_exe:
            raise RuntimeError("Ollama executable was not found on this machine.")

        log.info("Starting Ollama on demand for summary generation.")
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        _ollama_proc = subprocess.Popen(
            [ollama_exe, "serve"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )

    deadline = time.time() + OLLAMA_START_TIMEOUT_SECONDS
    while time.time() < deadline:
        if is_ollama_running():
            return True
        if _ollama_proc and _ollama_proc.poll() is not None:
            break
        time.sleep(0.5)

    stop_managed_ollama()
    raise RuntimeError("Ollama did not start in time.")


def stop_managed_ollama() -> None:
    global _ollama_proc

    with _ollama_runtime_lock:
        proc = _ollama_proc
        _ollama_proc = None

    if not proc or proc.poll() is not None:
        return

    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_database() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with get_db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS patients (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                patient_code TEXT NOT NULL DEFAULT '',
                name TEXT NOT NULL,
                phone_number TEXT NOT NULL DEFAULT '',
                email TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                consultation_summary TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS translations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                patient_id INTEGER NOT NULL,
                original_text TEXT NOT NULL,
                detected_language TEXT NOT NULL,
                source_lang TEXT NOT NULL,
                target_lang TEXT NOT NULL,
                translated_text TEXT NOT NULL,
                latency_ms REAL NOT NULL DEFAULT 0,
                speaker_role TEXT NOT NULL DEFAULT 'doctor',
                created_at TEXT NOT NULL,
                FOREIGN KEY(patient_id) REFERENCES patients(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_patients_updated_at
                ON patients(updated_at DESC);

            CREATE INDEX IF NOT EXISTS idx_translations_patient_created_at
                ON translations(patient_id, created_at ASC);

            -- -------------------------------------------------------
            -- Pharmacy Intelligence Knowledge Base tables
            -- -------------------------------------------------------
            CREATE TABLE IF NOT EXISTS kb_symptoms (
                id      INTEGER PRIMARY KEY AUTOINCREMENT,
                name    TEXT NOT NULL UNIQUE COLLATE NOCASE,
                aliases TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS kb_diseases (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                name        TEXT NOT NULL UNIQUE COLLATE NOCASE,
                description TEXT NOT NULL DEFAULT '',
                icd10_code  TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS kb_symptom_disease (
                symptom_id  INTEGER NOT NULL REFERENCES kb_symptoms(id),
                disease_id  INTEGER NOT NULL REFERENCES kb_diseases(id),
                weight      REAL NOT NULL DEFAULT 1.0,
                PRIMARY KEY (symptom_id, disease_id)
            );

            CREATE TABLE IF NOT EXISTS kb_medicines (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                generic_name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                brand_names  TEXT NOT NULL DEFAULT '',
                drug_class   TEXT NOT NULL DEFAULT '',
                form         TEXT NOT NULL DEFAULT '',
                otc          INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS kb_disease_medicine (
                disease_id  INTEGER NOT NULL REFERENCES kb_diseases(id),
                medicine_id INTEGER NOT NULL REFERENCES kb_medicines(id),
                priority    INTEGER NOT NULL DEFAULT 1,
                notes       TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (disease_id, medicine_id)
            );

            CREATE TABLE IF NOT EXISTS pharmacy_demand_log (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                computed_at  TEXT NOT NULL,
                window_days  INTEGER NOT NULL DEFAULT 7,
                disease_id   INTEGER REFERENCES kb_diseases(id),
                disease_name TEXT NOT NULL,
                case_count   INTEGER NOT NULL DEFAULT 0,
                medicines    TEXT NOT NULL DEFAULT '',
                alert_sent   INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(patients)").fetchall()}
        if "patient_code" not in columns:
            conn.execute("ALTER TABLE patients ADD COLUMN patient_code TEXT NOT NULL DEFAULT ''")
        if "consultation_summary" not in columns:
            conn.execute("ALTER TABLE patients ADD COLUMN consultation_summary TEXT NOT NULL DEFAULT ''")

        legacy_rows = conn.execute(
            "SELECT id FROM patients WHERE patient_code IS NULL OR TRIM(patient_code) = ''"
        ).fetchall()
        for row in legacy_rows:
            conn.execute(
                "UPDATE patients SET patient_code = ? WHERE id = ?",
                (build_default_patient_code(int(row["id"])), int(row["id"])),
            )

        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_patients_patient_code_unique
                ON patients(patient_code COLLATE NOCASE)
            """
        )


def load_model(direction: str) -> dict:
    path = str(MODEL_DIR / direction)
    log.info("Loading %s model from %s on %s...", direction, path, DEVICE)
    tokenizer = AutoTokenizer.from_pretrained(path, trust_remote_code=True)
    model = AutoModelForSeq2SeqLM.from_pretrained(
        path,
        trust_remote_code=True,
        low_cpu_mem_usage=True,
    ).to(DEVICE)
    model.eval()
    processor = IndicProcessor(inference=True)
    log.info("%s model loaded.", direction)
    return {"tokenizer": tokenizer, "model": model, "processor": processor}


def load_translation_models() -> None:
    with _translation_models_lock:
        if "en_to_indic" not in models:
            models["en_to_indic"] = load_model("en_to_indic")
        if "indic_to_en" not in models:
            models["indic_to_en"] = load_model("indic_to_en")

def load_tts_model():
    global _tts_model, _tts_tokenizer
    from transformers import AutoModel, AutoTokenizer
    with _translation_models_lock:
        if _tts_model is None:
            path = str(MODEL_DIR / "vits_tts")
            if not Path(path).exists():
                raise HTTPException(status_code=503, detail="TTS model not downloaded. Set HF_TOKEN in .env and run download_models.py")
            log.info("Loading TTS model from %s on %s...", path, DEVICE)
            _tts_tokenizer = AutoTokenizer.from_pretrained(path, trust_remote_code=True)
            _tts_model = AutoModel.from_pretrained(path, trust_remote_code=True).to(DEVICE)
            _tts_model.eval()
            log.info("TTS model loaded.")


def unload_translation_models() -> bool:
    with _translation_models_lock:
        had_models = any(key in models for key in ("en_to_indic", "indic_to_en"))
        if not had_models:
            return False

        for key in ("en_to_indic", "indic_to_en"):
            bundle = models.pop(key, None)
            if not bundle:
                continue
            model = bundle.get("model")
            if model is not None:
                try:
                    model.to("cpu")
                except Exception:
                    pass
            bundle.clear()

    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    return True


def patient_summary_query() -> str:
    return """
        SELECT
            p.id,
            p.patient_code,
            p.name,
            p.phone_number,
            p.email,
            p.notes,
            p.consultation_summary,
            p.created_at,
            p.updated_at,
            COUNT(t.id) AS translation_count,
            MAX(t.created_at) AS last_translation_at
        FROM patients p
        LEFT JOIN translations t ON t.patient_id = p.id
    """


def row_to_patient(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "patient_code": row["patient_code"],
        "name": row["name"],
        "phone_number": row["phone_number"],
        "email": row["email"],
        "notes": row["notes"],
        "consultation_summary": row["consultation_summary"] if "consultation_summary" in row.keys() else "",
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "translation_count": row["translation_count"],
        "last_translation_at": row["last_translation_at"],
    }


def row_to_translation(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "patient_id": row["patient_id"],
        "original_text": row["original_text"],
        "detected_language": row["detected_language"],
        "source_lang": row["source_lang"],
        "target_lang": row["target_lang"],
        "translated_text": row["translated_text"],
        "latency_ms": row["latency_ms"],
        "speaker_role": row["speaker_role"],
        "created_at": row["created_at"],
    }


def ensure_patient_exists(conn: sqlite3.Connection, patient_id: int) -> sqlite3.Row:
    row = conn.execute(
        """
        SELECT
            p.id,
            p.patient_code,
            p.name,
            p.phone_number,
            p.email,
            p.notes,
            p.consultation_summary,
            p.created_at,
            p.updated_at,
            COUNT(t.id) AS translation_count,
            MAX(t.created_at) AS last_translation_at
        FROM patients p
        LEFT JOIN translations t ON t.patient_id = p.id
        WHERE p.id = ?
        GROUP BY p.id
        """,
        (patient_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Patient not found")
    return row


def normalize_patient_code(value: str) -> str:
    code = " ".join(str(value or "").strip().upper().split())
    return code


def build_default_patient_code(patient_id: int) -> str:
    return f"PT-{patient_id:04d}"


def next_patient_code(conn: sqlite3.Connection) -> str:
    next_id = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM patients").fetchone()[0]
    return build_default_patient_code(int(next_id))


@asynccontextmanager
async def lifespan(app: FastAPI):
    import threading
    global _pharmacy_ready, _pharmacy_analyser_lock
    _pharmacy_analyser_lock = threading.Lock()
    init_database()
    # Seed pharmacy KB (idempotent — safe to call every startup)
    try:
        from pharmacy.kb_seed import seed_knowledge_base
        with get_db() as conn:
            seed_knowledge_base(conn)
        _pharmacy_ready = True
        log.info("Pharmacy KB seeded successfully.")
    except Exception as _exc:
        log.warning("Pharmacy KB seed failed: %s", _exc)
        _pharmacy_ready = False
    load_translation_models()
    log.info("Server ready. Models and patient session store initialized.")
    # Warm up pharmacy NLP + cache in background so first page visit is instant
    asyncio.create_task(_warmup_pharmacy_cache())
    yield
    models.clear()


app = FastAPI(title="Doctor-Patient Translator", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

if Path("static").exists():
    app.mount("/static", StaticFiles(directory="static"), name="static")


class TranslateRequest(BaseModel):
    text: str
    source_lang: str
    target_lang: str


class TranslateResponse(BaseModel):
    translated_text: str
    source_lang: str
    target_lang: str
    latency_ms: float


class PatientCreate(BaseModel):
    patient_code: str = ""
    name: str = Field(min_length=1)
    phone_number: str = ""
    email: str = ""


class PortalSessionCreate(BaseModel):
    patient_code: str = Field(min_length=1)
    name: str = Field(min_length=1)
    email: str = Field(min_length=1)


class PatientNotesUpdate(BaseModel):
    notes: str = ""


class PatientSummaryUpdate(BaseModel):
    summary: str = ""


class TranslationEntryCreate(BaseModel):
    original_text: str = Field(min_length=1)
    detected_language: str = Field(min_length=1)
    source_lang: str = Field(min_length=1)
    target_lang: str = Field(min_length=1)
    translated_text: str = Field(min_length=1)
    latency_ms: float = 0
    speaker_role: str = "doctor"


def translate(text: str, src: str, tgt: str) -> tuple[str, float]:
    with _translation_models_lock:
        src_code = LANG_CODES.get(src.lower())
        tgt_code = LANG_CODES.get(tgt.lower())

        if not src_code:
            raise ValueError(f"Unsupported source language: {src}")
        if not tgt_code:
            raise ValueError(f"Unsupported target language: {tgt}")

        is_en_source = src.lower() == "english"
        direction = "en_to_indic" if is_en_source else "indic_to_en"

        if direction not in models:
            load_translation_models()

        model_bundle = models[direction]
        tokenizer = model_bundle["tokenizer"]
        model = model_bundle["model"]
        processor = model_bundle["processor"]

        t0 = time.perf_counter()
        batch = processor.preprocess_batch([text], src_lang=src_code, tgt_lang=tgt_code)

        inputs = tokenizer(
            batch,
            truncation=True,
            padding="longest",
            return_tensors="pt",
            return_attention_mask=True,
        ).to(DEVICE)

        with torch.no_grad():
            generated = model.generate(
                **inputs,
                num_beams=5,
                num_return_sequences=1,
                max_length=256,
            )

        with tokenizer.as_target_tokenizer():
            decoded = tokenizer.batch_decode(
                generated.detach().cpu().tolist(),
                skip_special_tokens=True,
                clean_up_tokenization_spaces=True,
            )

        result = processor.postprocess_batch(decoded, lang=tgt_code)
        latency_ms = (time.perf_counter() - t0) * 1000
        return result[0], latency_ms


@app.post("/translate", response_model=TranslateResponse)
async def translate_endpoint(req: TranslateRequest):
    if not req.text.strip():
        raise HTTPException(status_code=400, detail="Text cannot be empty")
    try:
        translated, latency = translate(req.text, req.source_lang, req.target_lang)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        log.exception("Translation failed")
        raise HTTPException(status_code=500, detail=f"Translation error: {exc}")

    log.info("[%s -> %s] %.0fms | '%s'", req.source_lang, req.target_lang, latency, req.text[:60])
    return TranslateResponse(
        translated_text=translated,
        source_lang=req.source_lang,
        target_lang=req.target_lang,
        latency_ms=round(latency, 1),
    )

class TTSRequest(BaseModel):
    text: str
    language: str

@app.post("/tts")
async def tts_endpoint(req: TTSRequest):
    if not req.text.strip():
        raise HTTPException(status_code=400, detail="Text cannot be empty")
    
    try:
        load_tts_model()
    except HTTPException:
        raise
    except Exception as exc:
        log.exception("Error loading TTS model")
        raise HTTPException(status_code=500, detail=f"Error loading TTS model: {exc}")
        
    lang_to_speaker = {
        "english": 2,
        "hindi": 3,
        "kannada": 8,
        "malayalam": 10,
        "tamil": 19,
        "telugu": 20,
    }
    speaker_id = lang_to_speaker.get(req.language.lower(), 2)
    
    import io
    import soundfile as sf
    import torch
    
    try:
        inputs = _tts_tokenizer(text=req.text, return_tensors="pt").to(DEVICE)
        with torch.no_grad():
            outputs = _tts_model(inputs['input_ids'], speaker_id=speaker_id, emotion_id=0)
        
        waveform = outputs.waveform.squeeze().detach().cpu().numpy()
        sample_rate = _tts_model.config.sampling_rate
        
        buf = io.BytesIO()
        sf.write(buf, waveform, sample_rate, format='WAV')
        buf.seek(0)
        
        return Response(content=buf.read(), media_type="audio/wav")
    except Exception as exc:
        log.exception("TTS generation failed")
        raise HTTPException(status_code=500, detail=f"TTS error: {exc}")

@app.get("/patients")
async def list_patients(search: str | None = Query(default=None)):
    params: tuple = ()
    where_sql = ""
    if search:
        needle = f"%{search.strip()}%"
        where_sql = """
            WHERE p.patient_code LIKE ? COLLATE NOCASE
               OR p.name LIKE ? COLLATE NOCASE
               OR p.phone_number LIKE ? COLLATE NOCASE
               OR p.email LIKE ? COLLATE NOCASE
        """
        params = (needle, needle, needle, needle)

    query = (
        patient_summary_query()
        + where_sql
        + """
        GROUP BY p.id
        ORDER BY COALESCE(MAX(t.created_at), p.updated_at) DESC, p.name COLLATE NOCASE ASC
        """
    )

    with get_db() as conn:
        rows = conn.execute(query, params).fetchall()
    return {"patients": [row_to_patient(row) for row in rows]}


@app.post("/portal/session")
async def start_portal_session(payload: PortalSessionCreate):
    patient_code = normalize_patient_code(payload.patient_code)
    cleaned_name = payload.name.strip()
    cleaned_email = payload.email.strip()

    if not patient_code:
        raise HTTPException(status_code=400, detail="Patient ID cannot be empty")
    if not cleaned_name:
        raise HTTPException(status_code=400, detail="Patient name cannot be empty")
    if not cleaned_email:
        raise HTTPException(status_code=400, detail="Email address cannot be empty")

    now = utc_now()
    with get_db() as conn:
        existing = conn.execute(
            "SELECT id FROM patients WHERE patient_code = ? COLLATE NOCASE",
            (patient_code,),
        ).fetchone()

        if existing:
            conn.execute(
                """
                UPDATE patients
                SET name = ?, email = ?, updated_at = ?
                WHERE id = ?
                """,
                (cleaned_name, cleaned_email, now, int(existing["id"])),
            )
            row = ensure_patient_exists(conn, int(existing["id"]))
            return {"created": False, "patient": row_to_patient(row)}

        cursor = conn.execute(
            """
            INSERT INTO patients (patient_code, name, phone_number, email, notes, consultation_summary, created_at, updated_at)
            VALUES (?, ?, '', ?, '', '', ?, ?)
            """,
            (patient_code, cleaned_name, cleaned_email, now, now),
        )
        row = ensure_patient_exists(conn, int(cursor.lastrowid))
    return {"created": True, "patient": row_to_patient(row)}


@app.post("/patients")
async def create_patient(payload: PatientCreate):
    cleaned_name = payload.name.strip()
    if not cleaned_name:
        raise HTTPException(status_code=400, detail="Patient name cannot be empty")
    now = utc_now()
    with get_db() as conn:
        resolved_code = normalize_patient_code(payload.patient_code) or next_patient_code(conn)
        try:
            cursor = conn.execute(
                """
                INSERT INTO patients (patient_code, name, phone_number, email, notes, consultation_summary, created_at, updated_at)
                VALUES (?, ?, ?, ?, '', '', ?, ?)
                """,
                (
                    resolved_code,
                    cleaned_name,
                    payload.phone_number.strip(),
                    payload.email.strip(),
                    now,
                    now,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail="Patient ID already exists") from exc
        patient_id = cursor.lastrowid
        row = ensure_patient_exists(conn, patient_id)
    return {"patient": row_to_patient(row)}


@app.get("/patients/{patient_id}")
async def get_patient(patient_id: int):
    with get_db() as conn:
        row = ensure_patient_exists(conn, patient_id)
    return {"patient": row_to_patient(row)}


@app.patch("/patients/{patient_id}/notes")
async def update_patient_notes(patient_id: int, payload: PatientNotesUpdate):
    now = utc_now()
    with get_db() as conn:
        ensure_patient_exists(conn, patient_id)
        conn.execute(
            "UPDATE patients SET notes = ?, updated_at = ? WHERE id = ?",
            (payload.notes.strip(), now, patient_id),
        )
        row = ensure_patient_exists(conn, patient_id)
    return {"patient": row_to_patient(row)}


@app.patch("/patients/{patient_id}/summary")
async def update_patient_summary(patient_id: int, payload: PatientSummaryUpdate):
    now = utc_now()
    with get_db() as conn:
        ensure_patient_exists(conn, patient_id)
        conn.execute(
            "UPDATE patients SET consultation_summary = ?, updated_at = ? WHERE id = ?",
            (payload.summary.strip(), now, patient_id),
        )
        row = ensure_patient_exists(conn, patient_id)
    return {"patient": row_to_patient(row)}


# ---------------------------------------------------------------------------
# Rule-based local consultation summarizer (no external API required)
# ---------------------------------------------------------------------------

MEDICINE_KEYWORDS: set[str] = {
    # dosage indicators
    "mg", "ml", "mcg", "tablet", "tablets", "capsule", "capsules", "syrup",
    "injection", "drops", "patch", "cream", "ointment", "inhaler", "spray",
    "dose", "doses", "dosage", "twice", "thrice", "daily", "once",
    # common generics / drug classes
    "paracetamol", "acetaminophen", "ibuprofen", "aspirin", "amoxicillin",
    "azithromycin", "ciprofloxacin", "metformin", "atorvastatin", "omeprazole",
    "pantoprazole", "cetirizine", "loratadine", "salbutamol", "prednisolone",
    "prednisone", "dexamethasone", "metronidazole", "fluconazole", "amlodipine",
    "lisinopril", "losartan", "hydrochlorothiazide", "insulin", "metoprolol",
    "atenolol", "clopidogrel", "warfarin", "diclofenac", "naproxen",
    "tramadol", "codeine", "morphine", "ranitidine", "antacid", "laxative",
    "antibiotic", "antifungal", "antiviral", "antihistamine", "analgesic",
    "antiemetic", "vitamin", "iron", "calcium", "zinc", "folic", "b12",
    "supplement", "multivitamin", "steroid", "corticosteroid",
    "levothyroxine", "thyroxine", "glipizide", "glyburide", "sitagliptin",
    "albuterol", "montelukast", "fluticasone", "budesonide", "sertraline",
    "escitalopram", "fluoxetine", "alprazolam", "diazepam", "clonazepam",
    "amitriptyline", "gabapentin", "pregabalin", "donepezil", "risperidone",
    "haloperidol", "quetiapine", "chlorpromazine", "phenobarbitol",
    "carbamazepine", "valproate", "levetiracetam", "phenytoin",
    "bisoprolol", "ramipril", "furosemide", "spironolactone",
    "hydrocortisone", "betamethasone", "calamine", "clotrimazole",
    "mupirocin", "erythromycin", "doxycycline", "rifampicin", "isoniazid",
    "ethambutol", "pyrazinamide",
    # brand names (India-common)
    "crocin", "dolo", "combiflam", "augmentin", "zithromax", "pan", "pantop",
    "rantac", "digene", "gelusil", "voveran", "zerodol", "calpol",
    "betadine", "savlon", "lactulose", "duphalac", "normolax", "cremaffin",
    "ors", "electral", "glycomet", "glucophage", "telma", "amlokind",
    "atorva", "rozat", "cetzine", "allegra", "montair", "asthalin",
    "budecort", "seroflo", "foracort", "ventolin",
}

SYMPTOM_KEYWORDS: set[str] = {
    "pain", "ache", "aching", "sore", "fever", "temperature", "chills",
    "cough", "cold", "runny", "congestion", "sneeze", "sneezing",
    "headache", "migraine", "dizziness", "dizzy", "vertigo",
    "nausea", "vomiting", "vomit", "diarrhea", "diarrhoea", "constipation",
    "bloating", "indigestion", "heartburn", "acidity",
    "breathless", "breathlessness", "shortness", "wheezing", "asthma",
    "fatigue", "tired", "weakness", "lethargy", "exhausted",
    "rash", "itching", "swelling", "inflammation", "infection",
    "bleeding", "discharge", "pus", "wound", "injury",
    "insomnia", "sleep", "anxiety", "stress", "depression",
    "palpitations", "irregular", "chest", "throat", "ear",
    "stomach", "abdomen", "back", "joint", "knee", "shoulder", "neck",
    "urination", "burning", "frequent", "blood",
}

DOCTOR_INSTRUCTION_KEYWORDS: set[str] = {
    "take", "drink", "apply", "use", "avoid", "rest", "follow", "continue",
    "stop", "reduce", "increase", "monitor", "check", "test", "scan",
    "x-ray", "blood", "urine", "return", "revisit", "follow-up", "consult",
    "advised", "recommend", "prescribed", "prescribe", "refer", "eat",
    "diet", "exercise", "walk", "admission", "admit", "surgery", "procedure",
    "fast", "hydrate", "water", "fluids",
}


def _extract_keywords_from_text(text: str, keyword_set: set[str]) -> list[str]:
    """Case-insensitive word-boundary match against a keyword set."""
    words = text.lower().split()
    found: list[str] = []
    seen: set[str] = set()
    for w in words:
        clean = w.strip(".,;:!?()[]\"'")
        if clean in keyword_set and clean not in seen:
            found.append(clean)
            seen.add(clean)
    return found


def _format_dt(iso: str) -> str:
    """Format ISO datetime to a readable string."""
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return dt.strftime("%d %b %Y, %I:%M %p")
    except Exception:
        return iso


def generate_consultation_summary(translations: list[dict], patient: dict) -> str:
    """
    Build a structured consultation summary from the translation history
    using rule-based keyword extraction. No external API needed.
    """
    if not translations:
        return "No translation records found for this session."

    doctor_texts: list[str] = []
    patient_texts: list[str] = []
    medicines_found: set[str] = set()
    symptoms_found: set[str] = set()
    instructions_found: set[str] = set()
    languages_used: set[str] = set()

    for t in translations:
        role = str(t.get("speaker_role", "doctor")).lower()
        original = t.get("original_text", "").strip()
        translated = t.get("translated_text", "").strip()
        src = t.get("source_lang", "").lower()
        tgt = t.get("target_lang", "").lower()

        if src:
            languages_used.add(src.capitalize())
        if tgt:
            languages_used.add(tgt.capitalize())

        # Prefer the English text for keyword extraction
        en_text = original if src == "english" else translated
        non_en_text = translated if src == "english" else original

        meds = _extract_keywords_from_text(en_text, MEDICINE_KEYWORDS)
        medicines_found.update(meds)

        syms = _extract_keywords_from_text(en_text, SYMPTOM_KEYWORDS)
        symptoms_found.update(syms)

        if role == "doctor":
            instr = _extract_keywords_from_text(en_text, DOCTOR_INSTRUCTION_KEYWORDS)
            instructions_found.update(instr)
            if en_text:
                doctor_texts.append(en_text)
        else:
            if en_text:
                patient_texts.append(en_text)

    # Session metadata
    first_ts = _format_dt(translations[0]["created_at"])
    last_ts = _format_dt(translations[-1]["created_at"])
    total = len(translations)

    lines: list[str] = []
    lines.append("=" * 56)
    lines.append("CONSULTATION SUMMARY")
    lines.append(f"Patient: {patient.get('name', 'Unknown')}  |  ID: {patient.get('patient_code', 'N/A')}")
    lines.append("=" * 56)
    lines.append("")

    # Session overview
    lines.append("SESSION OVERVIEW")
    lines.append("-" * 28)
    lines.append(f"Date / Time   : {first_ts}")
    if first_ts != last_ts:
        lines.append(f"Last Exchange  : {last_ts}")
    lines.append(f"Total Exchanges: {total}")
    langs_str = ", ".join(sorted(languages_used)) if languages_used else "English"
    lines.append(f"Languages Used : {langs_str}")
    lines.append("")

    # Symptoms / complaints raised
    if symptoms_found:
        lines.append("REPORTED SYMPTOMS / COMPLAINTS")
        lines.append("-" * 28)
        for s in sorted(symptoms_found):
            lines.append(f"  • {s.capitalize()}")
        lines.append("")

    # Medicines & treatments mentioned
    if medicines_found:
        lines.append("MEDICINES / TREATMENTS MENTIONED")
        lines.append("-" * 28)
        for m in sorted(medicines_found):
            lines.append(f"  • {m.capitalize()}")
        lines.append("")

    # Doctor key statements
    if doctor_texts:
        lines.append("DOCTOR'S KEY STATEMENTS")
        lines.append("-" * 28)
        # Show up to 5 most informative doctor statements
        for i, txt in enumerate(doctor_texts[:5], 1):
            lines.append(f"  {i}. {txt}")
        if len(doctor_texts) > 5:
            lines.append(f"  ... and {len(doctor_texts) - 5} more exchange(s).")
        lines.append("")

    # Patient key concerns
    if patient_texts:
        lines.append("PATIENT'S REPORTED CONCERNS")
        lines.append("-" * 28)
        for i, txt in enumerate(patient_texts[:5], 1):
            lines.append(f"  {i}. {txt}")
        if len(patient_texts) > 5:
            lines.append(f"  ... and {len(patient_texts) - 5} more exchange(s).")
        lines.append("")

    # Instructions given by doctor
    if instructions_found:
        lines.append("DOCTOR'S INSTRUCTIONS (KEYWORDS DETECTED)")
        lines.append("-" * 28)
        for kw in sorted(instructions_found):
            lines.append(f"  • {kw.capitalize()}")
        lines.append("")

    # Footer note
    lines.append("=" * 56)
    lines.append("This summary was auto-generated from the translation")
    lines.append("transcript. Please verify with the attending doctor.")
    lines.append("=" * 56)

    return "\n".join(lines)


def english_text_from_translation(entry: dict) -> str:
    original = str(entry.get("original_text", "") or "").strip()
    translated = str(entry.get("translated_text", "") or "").strip()
    source_lang = str(entry.get("source_lang", "") or "").strip().lower()
    target_lang = str(entry.get("target_lang", "") or "").strip().lower()

    if source_lang == "english" and original:
        return original
    if target_lang == "english" and translated:
        return translated
    return translated or original


def build_summary_conversation(translations: list[dict]) -> str:
    lines: list[str] = []
    for entry in translations:
        text = english_text_from_translation(entry)
        if not text:
            continue
        role = "Doctor" if str(entry.get("speaker_role", "doctor")).lower() == "doctor" else "Patient"
        lines.append(f"{role}: {text}")
    return "\n\n".join(lines)


def get_hybrid_summary_nlp():
    global _hybrid_summary_nlp
    if _hybrid_summary_nlp is None:
        import spacy

        log.info("Loading hybrid summary NLP model: %s", HYBRID_SPACY_MODEL)
        _hybrid_summary_nlp = spacy.load(HYBRID_SPACY_MODEL)
    return _hybrid_summary_nlp


def build_hybrid_summary_payload(translations: list[dict], patient: dict) -> dict:
    """Build summary and structured JSON from the translation history."""
    if not translations:
        raise RuntimeError("No translation records found for this session.")

    conversation = build_summary_conversation(translations)
    if not conversation.strip():
        raise RuntimeError("No English conversation could be reconstructed from this session.")

    output = hybrid_summarise(conversation, get_hybrid_summary_nlp())
    summary = str(output.get("summary", "") or "").strip()

    if not summary:
        raise RuntimeError("Hybrid summarizer returned an empty summary.")
    if summary.startswith("[Ollama"):
        raise RuntimeError(summary)

    return {
        "summary": summary,
        "clean_note": output.get("clean_note", ""),
        "structured_data": output.get("structured_data", {}),
        "raw_entities": output.get("raw_entities", []),
        "conversation": conversation,
        "patient": {
            "id": patient.get("id"),
            "patient_code": patient.get("patient_code"),
            "name": patient.get("name"),
        },
        "generated_at": utc_now(),
    }


def generate_consultation_summary(translations: list[dict], patient: dict) -> str:
    payload = build_hybrid_summary_payload(translations, patient)
    return str(payload["summary"])


def save_summary_json(patient: dict, payload: dict) -> str:
    SUMMARY_JSON_DIR.mkdir(parents=True, exist_ok=True)
    patient_code = normalize_patient_code(patient.get("patient_code", "")) or f"patient_{patient.get('id', 'unknown')}"
    safe_code = patient_code.replace("/", "_").replace("\\", "_").replace(" ", "_")
    output_path = SUMMARY_JSON_DIR / f"{safe_code}.json"
    output_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return str(output_path)


def generate_consultation_summary_on_demand(translations: list[dict], patient: dict) -> dict:
    with _translation_models_lock:
        unloaded_translation_models = unload_translation_models()
        started_here = False
        try:
            started_here = start_ollama_if_needed()
            payload = build_hybrid_summary_payload(translations, patient)
            payload["json_path"] = save_summary_json(patient, payload)
            return payload
        finally:
            if started_here:
                stop_managed_ollama()
            if unloaded_translation_models:
                load_translation_models()


@app.post("/patients/{patient_id}/generate_summary")
async def generate_summary_endpoint(patient_id: int):
    """Generate and save a structured consultation summary from translation history."""
    with get_db() as conn:
        patient_row = ensure_patient_exists(conn, patient_id)
        patient = row_to_patient(patient_row)
        translations_rows = conn.execute(
            "SELECT * FROM translations WHERE patient_id = ? ORDER BY created_at ASC",
            (patient_id,),
        ).fetchall()
        translations = [row_to_translation(row) for row in translations_rows]

    if not translations:
        raise HTTPException(status_code=400, detail="No translations found. Please add some translation records first.")

    try:
        summary_payload = await run_in_threadpool(generate_consultation_summary_on_demand, translations, patient)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    summary_text = str(summary_payload["summary"])
    now = utc_now()

    with get_db() as conn:
        conn.execute(
            "UPDATE patients SET consultation_summary = ?, updated_at = ? WHERE id = ?",
            (summary_text, now, patient_id),
        )
        row = ensure_patient_exists(conn, patient_id)

    return {
        "summary": summary_text,
        "patient": row_to_patient(row),
        "json_path": summary_payload.get("json_path", ""),
    }


@app.get("/patients/{patient_id}/translations")
async def list_translations(patient_id: int, search: str | None = Query(default=None)):
    with get_db() as conn:
        ensure_patient_exists(conn, patient_id)
        params: list = [patient_id]
        where_sql = "WHERE patient_id = ?"
        if search:
            needle = f"%{search.strip()}%"
            where_sql += """
                AND (
                    original_text LIKE ? COLLATE NOCASE
                    OR translated_text LIKE ? COLLATE NOCASE
                    OR detected_language LIKE ? COLLATE NOCASE
                    OR source_lang LIKE ? COLLATE NOCASE
                    OR target_lang LIKE ? COLLATE NOCASE
                )
            """
            params.extend([needle, needle, needle, needle, needle])

        rows = conn.execute(
            f"""
            SELECT *
            FROM translations
            {where_sql}
            ORDER BY created_at DESC, id DESC
            """,
            tuple(params),
        ).fetchall()
    return {"translations": [row_to_translation(row) for row in rows]}


@app.post("/patients/{patient_id}/translations")
async def create_translation_entry(patient_id: int, payload: TranslationEntryCreate):
    _pharmacy_cache.clear()
    now = utc_now()
    original_text = payload.original_text.strip()
    translated_text = payload.translated_text.strip()
    source_lang = payload.source_lang.strip()
    target_lang = payload.target_lang.strip()
    detected_language = payload.detected_language.strip() or payload.source_lang.strip()
    if not original_text or not translated_text or not source_lang or not target_lang:
        raise HTTPException(status_code=400, detail="Translation entry fields cannot be empty")
    with get_db() as conn:
        ensure_patient_exists(conn, patient_id)
        cursor = conn.execute(
            """
            INSERT INTO translations (
                patient_id,
                original_text,
                detected_language,
                source_lang,
                target_lang,
                translated_text,
                latency_ms,
                speaker_role,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                patient_id,
                original_text,
                detected_language,
                source_lang,
                target_lang,
                translated_text,
                payload.latency_ms,
                payload.speaker_role.strip() or "doctor",
                now,
            ),
        )
        conn.execute(
            "UPDATE patients SET updated_at = ? WHERE id = ?",
            (now, patient_id),
        )
        row = conn.execute(
            "SELECT * FROM translations WHERE id = ?",
            (cursor.lastrowid,),
        ).fetchone()
    return {"translation": row_to_translation(row)}


@app.delete("/patients/{patient_id}/translations")
async def delete_translation_history(patient_id: int):
    _pharmacy_cache.clear()
    now = utc_now()
    with get_db() as conn:
        ensure_patient_exists(conn, patient_id)
        conn.execute("DELETE FROM translations WHERE patient_id = ?", (patient_id,))
        conn.execute(
            "UPDATE patients SET consultation_summary = '', updated_at = ? WHERE id = ?",
            (now, patient_id),
        )
        row = ensure_patient_exists(conn, patient_id)
    return {
        "success": True,
        "message": "Translation history cleared for this patient.",
        "patient": row_to_patient(row),
    }


@app.delete("/patients/{patient_id}")
async def delete_patient(patient_id: int):
    _pharmacy_cache.clear()
    with get_db() as conn:
        row = ensure_patient_exists(conn, patient_id)
        patient = row_to_patient(row)
        conn.execute("DELETE FROM patients WHERE id = ?", (patient_id,))
    return {
        "success": True,
        "message": f"Deleted patient {patient['name']}.",
        "patient": patient,
    }


@app.post("/patients/{patient_id}/email_report")
async def email_patient_report(patient_id: int):
    with get_db() as conn:
        patient_row = ensure_patient_exists(conn, patient_id)
        patient = row_to_patient(patient_row)
        translations_rows = conn.execute(
            "SELECT * FROM translations WHERE patient_id = ? ORDER BY created_at DESC, id DESC", (patient_id,)
        ).fetchall()
        translations = [row_to_translation(row) for row in translations_rows]

    if not patient["email"]:
        raise HTTPException(status_code=400, detail="Patient has no email address configured.")

    if not SMTP_USERNAME or not SMTP_PASSWORD:
        raise HTTPException(status_code=500, detail="SMTP credentials are not configured on the server. Please check the .env file.")

    # ------------------------------------------------------------------
    # ALWAYS generate a fresh AI summary for the email report
    # ------------------------------------------------------------------
    try:
        summary_payload = await run_in_threadpool(generate_consultation_summary_on_demand, translations, patient)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    summary_text = str(summary_payload["summary"])
    patient["consultation_summary"] = summary_text

    # Also save this fresh summary to the database
    now = utc_now()
    with get_db() as conn:
        conn.execute(
            "UPDATE patients SET consultation_summary = ?, updated_at = ? WHERE id = ?",
            (summary_text, now, patient_id),
        )

    # ------------------------------------------------------------------
    # Build HTML email body (matches browser print layout)
    # ------------------------------------------------------------------
    generated_on = datetime.now().strftime("%d %b %Y, %I:%M %p")
    summary_html = ""
    if patient.get("consultation_summary"):
        escaped_summary = patient["consultation_summary"].replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br>")
        summary_html = f"""
        <section class="section">
          <h2>Consultation Summary</h2>
          <div class="note-box">{escaped_summary}</div>
        </section>"""

    notes_html = patient.get("notes", "") or "No doctor notes added."
    notes_html_escaped = notes_html.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br>")

    records_html = ""
    for idx, t in enumerate(translations, 1):
        ts = _format_dt(t["created_at"])
        direction = f"{t['source_lang'].capitalize()} to {t['target_lang'].capitalize()}"
        orig = t["original_text"].replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        trans = t["translated_text"].replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        records_html += f"""
        <div class="record">
          <p><span class="label">Record</span> <span class="accent">{idx}</span></p>
          <p><span class="label">Timestamp</span> <span class="accent">{ts}</span></p>
          <p><span class="label">Detected Language</span> {t['detected_language'].capitalize()}</p>
          <p><span class="label">Direction</span> <span class="accent">{direction}</span></p>
          <p><span class="label">Original</span> <span class="accent">{orig}</span></p>
          <p><span class="label">Translated</span> <span class="accent">{trans}</span></p>
        </div>"""

    if not records_html:
        records_html = '<div class="record"><p>No translations are stored for this patient yet.</p></div>'

    html_body = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Medical Consultation Report</title>
<style>
  body {{ font-family: 'Segoe UI', Arial, sans-serif; color: #101828; background: #fff; margin: 0; padding: 0; }}
  .page {{ max-width: 680px; margin: 0 auto; padding: 36px 32px; }}
  .header {{ display: flex; justify-content: space-between; align-items: flex-start;
             border-bottom: 2px solid #d6dde5; padding-bottom: 18px; margin-bottom: 28px; }}
  .header-left .eyebrow {{ font-size: 10px; font-weight: 800; letter-spacing: .1em;
                           text-transform: uppercase; color: #6b7a90; margin: 0 0 6px; }}
  .header-left h1 {{ margin: 0; font-size: 26px; font-weight: 800; line-height: 1.2; color: #101828; }}
  .header-left .gen-date {{ margin: 8px 0 0; color: #0f8f7d; font-size: 13px; font-weight: 600; }}
  .header-right {{ text-align: right; }}
  .header-right .eyebrow {{ font-size: 10px; font-weight: 800; letter-spacing: .1em;
                            text-transform: uppercase; color: #6b7a90; margin: 0 0 4px; }}
  .header-right .patient-name {{ font-size: 15px; font-weight: 700; color: #101828; }}
  .section {{ margin-bottom: 28px; }}
  .section h2 {{ margin: 0 0 14px; font-size: 18px; font-weight: 700; color: #101828; }}
  .patient-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px 24px; margin-top: 14px; }}
  .patient-grid div strong {{ display: block; font-size: 12px; font-weight: 700; color: #101828;
                              margin-bottom: 2px; }}
  .patient-grid div span {{ color: #0f8f7d; font-size: 14px; }}
  .note-box, .record {{ border: 1px solid #d6dde5; border-radius: 10px; padding: 14px 16px;
                        margin-top: 12px; line-height: 1.65; font-size: 14px; }}
  .record p {{ margin: 0 0 8px; }}
  .record p:last-child {{ margin: 0; }}
  .label {{ font-weight: 700; display: inline-block; min-width: 130px; font-size: 13px; }}
  .accent {{ color: #0f8f7d; }}
  .footer {{ margin-top: 32px; border-top: 1px solid #d6dde5; padding-top: 14px;
             font-size: 12px; color: #6b7a90; text-align: center; }}
</style>
</head>
<body>
<div class="page">
  <div class="header">
    <div class="header-left">
      <p class="eyebrow">Hospital Translation Report</p>
      <h1>Doctor-Patient Translation System</h1>
      <p class="gen-date">Generated on {generated_on}</p>
    </div>
    <div class="header-right">
      <p class="eyebrow">Patient Session</p>
      <p class="patient-name">{patient['name']}</p>
    </div>
  </div>

  <section class="section">
    <h2>Patient Details</h2>
    <div class="patient-grid">
      <div><strong>Patient ID</strong><span>{patient['patient_code'] or 'N/A'}</span></div>
      <div><strong>Name</strong><span>{patient['name']}</span></div>
      <div><strong>Email</strong><span>{patient['email'] or 'Not provided'}</span></div>
      <div><strong>Total Records</strong><span>{len(translations)}</span></div>
    </div>
  </section>
{summary_html}
  <section class="section">
    <h2>Doctor Notes</h2>
    <div class="note-box">{notes_html_escaped}</div>
  </section>

  <section class="section">
    <h2>Translation Conversation History</h2>
    {records_html}
  </section>

  <div class="footer">
    Clinic AI &nbsp;|&nbsp; Multilingual Medical Assistant<br>
    This report was generated automatically. Please verify details with your doctor.
  </div>
</div>
</body>
</html>"""

    # ------------------------------------------------------------------
    # Build PDF attachment (same structure as print layout)
    # ------------------------------------------------------------------
    try:
        from fpdf import FPDF

        try:
            from fpdf import FPDF
            _font_path = r'C:\Windows\Fonts\Nirmala.ttc'
            _has_nirmala = Path(_font_path).exists()
        except Exception:
            _has_nirmala = False

        class ReportPDF(FPDF):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self._body_font = "Helvetica"
                if _has_nirmala:
                    try:
                        self.add_font("Nirmala", "", _font_path)
                        self._body_font = "Nirmala"
                    except Exception:
                        pass

            def header(self):
                # Left side
                self.set_font("Helvetica", "", 7)
                self.set_text_color(107, 122, 144)
                self.cell(0, 5, "HOSPITAL TRANSLATION REPORT", new_x="LMARGIN", new_y="NEXT")
                self.set_font("Helvetica", "B", 18)
                self.set_text_color(16, 24, 40)
                title_y = self.get_y()
                self.multi_cell(120, 9, "Doctor-Patient Translation System",
                                new_x="LMARGIN", new_y="NEXT")
                after_title_y = self.get_y()
                # Right side (Patient Session)
                self.set_xy(140, title_y - 5)
                self.set_font("Helvetica", "", 7)
                self.set_text_color(107, 122, 144)
                self.cell(60, 5, "PATIENT SESSION", align="R", new_x="LMARGIN", new_y="NEXT")
                self.set_xy(140, title_y)
                self.set_font("Helvetica", "B", 11)
                self.set_text_color(16, 24, 40)
                self.cell(60, 7, patient["name"], align="R", new_x="LMARGIN", new_y="NEXT")
                # Date line
                self.set_xy(self.l_margin, after_title_y)
                self.set_font("Helvetica", "", 9)
                self.set_text_color(15, 143, 125)
                self.cell(0, 7, f"Generated on {generated_on}", new_x="LMARGIN", new_y="NEXT")
                self.ln(2)
                # Divider
                self.set_draw_color(214, 221, 229)
                self.set_line_width(0.5)
                self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
                self.ln(6)
                self.set_text_color(16, 24, 40)

            def footer(self):
                self.set_y(-13)
                self.set_font("Helvetica", "", 8)
                self.set_text_color(107, 122, 144)
                self.cell(0, 6, f"Page {self.page_no()}", align="C")

            def section_title(self, title: str):
                self.set_font("Helvetica", "B", 13)
                self.set_text_color(16, 24, 40)
                self.cell(0, 8, title, new_x="LMARGIN", new_y="NEXT")
                self.ln(1)

            def label_value(self, label: str, value: str, x_offset: float = 0):
                self.set_font("Helvetica", "B", 9)
                self.set_text_color(16, 24, 40)
                self.cell(45, 7, label, new_x="RIGHT", new_y="LAST")
                self.set_font(self._body_font, "", 9)
                self.set_text_color(15, 143, 125)
                self.multi_cell(0, 7, value, new_x="LMARGIN", new_y="NEXT")
                self.set_text_color(16, 24, 40)

            def box_start(self):
                """Record box — draw a rounded rect just before writing content."""
                self._box_start_y = self.get_y()

            def box_end(self):
                end_y = self.get_y()
                self.set_draw_color(214, 221, 229)
                self.set_line_width(0.3)
                self.rect(self.l_margin, self._box_start_y - 2,
                          self.w - self.l_margin - self.r_margin,
                          end_y - self._box_start_y + 4, style="D")

        pdf = ReportPDF()
        pdf.set_auto_page_break(auto=True, margin=20)
        pdf.add_page()
        pdf.set_margins(18, 28, 18)

        # Patient Details section
        pdf.section_title("Patient Details")
        # 2-column grid
        y_grid = pdf.get_y()
        mid = (pdf.w - pdf.l_margin - pdf.r_margin) / 2 + pdf.l_margin
        pdf.set_xy(pdf.l_margin, y_grid)
        pdf.set_font("Helvetica", "B", 9); pdf.set_text_color(16, 24, 40)
        pdf.cell(45, 7, "Patient ID", new_x="RIGHT", new_y="LAST")
        pdf.set_font("Helvetica", "", 9); pdf.set_text_color(15, 143, 125)
        pdf.cell(mid - pdf.l_margin - 45, 7, patient["patient_code"] or "N/A",
                 new_x="RIGHT", new_y="LAST")
        pdf.set_font("Helvetica", "B", 9); pdf.set_text_color(16, 24, 40)
        pdf.cell(30, 7, "Name", new_x="RIGHT", new_y="LAST")
        pdf.set_font("Helvetica", "", 9); pdf.set_text_color(15, 143, 125)
        pdf.cell(0, 7, patient["name"], new_x="LMARGIN", new_y="NEXT")
        pdf.set_xy(pdf.l_margin, pdf.get_y())
        pdf.set_font("Helvetica", "B", 9); pdf.set_text_color(16, 24, 40)
        pdf.cell(45, 7, "Email", new_x="RIGHT", new_y="LAST")
        pdf.set_font("Helvetica", "", 9); pdf.set_text_color(15, 143, 125)
        pdf.cell(mid - pdf.l_margin - 45, 7, patient["email"] or "Not provided",
                 new_x="RIGHT", new_y="LAST")
        pdf.set_font("Helvetica", "B", 9); pdf.set_text_color(16, 24, 40)
        pdf.cell(30, 7, "Total Records", new_x="RIGHT", new_y="LAST")
        pdf.set_font("Helvetica", "", 9); pdf.set_text_color(15, 143, 125)
        pdf.cell(0, 7, str(len(translations)), new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(16, 24, 40)
        pdf.ln(6)

        # Consultation Summary section
        if patient.get("consultation_summary"):
            pdf.section_title("Consultation Summary")
            pdf.box_start()
            pdf.set_font(pdf._body_font, "", 9)
            pdf.set_text_color(16, 24, 40)
            pdf.multi_cell(0, 6, patient["consultation_summary"],
                           new_x="LMARGIN", new_y="NEXT")
            pdf.box_end()
            pdf.ln(6)

        # Doctor Notes section
        pdf.section_title("Doctor Notes")
        pdf.box_start()
        pdf.set_font("Helvetica", "", 9)
        pdf.set_text_color(16, 24, 40)
        note_text = patient.get("notes", "").strip() or "No doctor notes added."
        pdf.multi_cell(0, 6, note_text, new_x="LMARGIN", new_y="NEXT")
        pdf.box_end()
        pdf.ln(6)

        # Translation Conversation History
        pdf.section_title("Translation Conversation History")
        if not translations:
            pdf.box_start()
            pdf.set_font("Helvetica", "", 9)
            pdf.multi_cell(0, 6, "No translations are stored for this patient yet.",
                           new_x="LMARGIN", new_y="NEXT")
            pdf.box_end()
        else:
            for idx, t in enumerate(translations, 1):
                if pdf.get_y() > pdf.h - 60:
                    pdf.add_page()
                ts = _format_dt(t["created_at"])
                direction = f"{t['source_lang'].capitalize()} to {t['target_lang'].capitalize()}"
                pdf.ln(2)
                pdf.box_start()
                pdf.label_value("Record", str(idx))
                pdf.label_value("Timestamp", ts)
                pdf.label_value("Detected Language", t["detected_language"].capitalize())
                pdf.label_value("Direction", direction)
                pdf.set_font("Helvetica", "B", 9); pdf.set_text_color(16, 24, 40)
                pdf.cell(45, 7, "Original", new_x="RIGHT", new_y="LAST")
                pdf.set_font(pdf._body_font, "", 9); pdf.set_text_color(15, 143, 125)
                pdf.multi_cell(0, 7, t["original_text"], new_x="LMARGIN", new_y="NEXT")
                pdf.set_font("Helvetica", "B", 9); pdf.set_text_color(16, 24, 40)
                pdf.cell(45, 7, "Translated", new_x="RIGHT", new_y="LAST")
                pdf.set_font(pdf._body_font, "", 9); pdf.set_text_color(15, 143, 125)
                pdf.multi_cell(0, 7, t["translated_text"], new_x="LMARGIN", new_y="NEXT")
                pdf.set_text_color(16, 24, 40)
                pdf.box_end()
                pdf.ln(4)

        pdf_bytes = pdf.output()

        msg = EmailMessage()
        msg["Subject"] = f"Medical Consultation Report - {patient['name']}"
        msg["From"] = f"Clinic AI <{SMTP_FROM_EMAIL}>"
        msg["To"] = patient["email"]
        # Plain text fallback
        msg.set_content(
            f"Dear {patient['name']},\n\nPlease find attached your medical consultation report.\n\nWarm regards,\nClinic AI | Multilingual Medical Assistant"
        )
        # Rich HTML body
        msg.add_alternative(html_body, subtype="html")
        # PDF attachment
        msg.add_attachment(
            pdf_bytes,
            maintype="application",
            subtype="pdf",
            filename=f"consultation_report_{patient['name'].replace(' ', '_')}.pdf",
        )
    except Exception as e:
        log.error(f"Failed to generate report: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to generate report: {str(e)}")

    try:
        log.info(f"Connecting to SMTP server {SMTP_SERVER}:{SMTP_PORT}...")
        server = smtplib.SMTP(SMTP_SERVER, SMTP_PORT)
        server.starttls()
        server.login(SMTP_USERNAME, SMTP_PASSWORD)
        server.send_message(msg)
        server.quit()
        log.info(f"Email sent successfully to {patient['email']}")
        return {"success": True, "message": f"Report emailed successfully to {patient['email']}."}
    except Exception as e:
        log.error(f"Failed to send email: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to send email: {str(e)}")


@app.get("/languages")
async def supported_languages():
    return {"languages": list(LANG_CODES.keys())}


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "device": DEVICE,
        "models_loaded": list(models.keys()),
        "database": str(DB_PATH),
        "ollama_running": is_ollama_running(),
    }


@app.get("/api/ollama/status")
async def ollama_status():
    managed_running = bool(_ollama_proc and _ollama_proc.poll() is None)
    executable = resolve_ollama_executable()
    running = is_ollama_running()
    return {
        "status": "running" if running else "stopped",
        "running": running,
        "managed": managed_running,
        "available": bool(executable),
        "executable": executable or "",
    }


@app.get("/api/insights/symptoms")
async def get_symptom_insights():
    with get_db() as conn:
        translations_rows = conn.execute("SELECT * FROM translations").fetchall()
        
    symptom_counts = collections.Counter()
    for row in translations_rows:
        t = row_to_translation(row)
        en_text = t["original_text"] if t["source_lang"].lower() == "english" else t["translated_text"]
        syms = _extract_keywords_from_text(en_text, SYMPTOM_KEYWORDS)
        for s in syms:
            symptom_counts[s] += 1
            
    ranked_symptoms = [{"symptom": k.capitalize(), "count": v} for k, v in symptom_counts.most_common()]
    return {"symptoms": ranked_symptoms}


@app.post("/api/insights/pharmacy_alert")
async def send_pharmacy_alert():
    # Redirect the old frontend endpoint to the new advanced pharmacy alert
    return await pharmacy_alert()


def serve_static_page(page_name: str):
    ui_path = Path("static") / page_name
    if ui_path.exists():
        return FileResponse(ui_path)
    return {"message": "API running. Open /docs for Swagger UI."}


# ---------------------------------------------------------------------------
# Auth page + API endpoints
# ---------------------------------------------------------------------------

@app.get("/login")
async def serve_login(request: Request, clinic_session: str | None = Cookie(default=None, alias=SESSION_COOKIE)):
    """Serve the login page. If already authenticated, redirect to the right page."""
    session = _get_session(clinic_session)
    if session:
        if session["role"] == "pharmacy":
            return RedirectResponse(url="/insights", status_code=302)
        return RedirectResponse(url="/dashboard", status_code=302)
    return serve_static_page("login.html")


class LoginRequest(BaseModel):
    username: str
    password: str
    role: str


@app.post("/api/auth/login")
async def auth_login(payload: LoginRequest):
    """Validate credentials and set a session cookie."""
    username = payload.username.strip().lower()
    role = payload.role.strip().lower()

    user = AUTH_USERS.get(username)
    if not user or user["password"] != payload.password or user["role"] != role:
        raise HTTPException(status_code=401, detail="Invalid username, password, or role.")

    token = secrets.token_urlsafe(32)
    _sessions[token] = {"username": username, "role": user["role"]}

    response = JSONResponse(content={"success": True, "role": user["role"], "username": username})
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        httponly=True,
        samesite="lax",
        max_age=60 * 60 * 12,   # 12-hour session
    )
    log.info("Login: %s (%s)", username, user["role"])
    return response


@app.post("/api/auth/logout")
async def auth_logout(clinic_session: str | None = Cookie(default=None, alias=SESSION_COOKIE)):
    """Clear the session cookie and invalidate the server-side session."""
    if clinic_session and clinic_session in _sessions:
        del _sessions[clinic_session]
    response = JSONResponse(content={"success": True})
    response.delete_cookie(key=SESSION_COOKIE)
    return response


@app.get("/api/auth/me")
async def auth_me(clinic_session: str | None = Cookie(default=None, alias=SESSION_COOKIE)):
    """Return current session info (used by JS to show user info in nav)."""
    session = _get_session(clinic_session)
    if not session:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return {"username": session["username"], "role": session["role"]}


# ---------------------------------------------------------------------------
# Protected page routes
# ---------------------------------------------------------------------------

def _page_auth_check(request: Request, session_token: str | None, page_path: str):
    """
    Check auth for a page route.
    Returns (session_or_None, redirect_response_or_None).
    If redirect is not None, the caller should return it immediately.
    """
    session = _get_session(session_token)
    if not session:
        return None, RedirectResponse(url="/login", status_code=302)
    if session["role"] == "pharmacy" and page_path not in PHARMACY_ALLOWED_PAGES:
        # Pharmacy staff can only access insights
        return session, RedirectResponse(url="/insights", status_code=302)
    return session, None


@app.get("/")
@app.get("/dashboard")
async def serve_dashboard(request: Request, clinic_session: str | None = Cookie(default=None, alias=SESSION_COOKIE)):
    _session, redirect = _page_auth_check(request, clinic_session, "/dashboard")
    if redirect:
        return redirect
    return serve_static_page("index.html")


@app.get("/consultation")
async def serve_consultation(request: Request, clinic_session: str | None = Cookie(default=None, alias=SESSION_COOKIE)):
    _session, redirect = _page_auth_check(request, clinic_session, "/consultation")
    if redirect:
        return redirect
    return serve_static_page("consultation.html")


@app.get("/workspace")
async def serve_workspace(request: Request, clinic_session: str | None = Cookie(default=None, alias=SESSION_COOKIE)):
    _session, redirect = _page_auth_check(request, clinic_session, "/workspace")
    if redirect:
        return redirect
    return serve_static_page("workspace.html")


@app.get("/insights")
async def serve_insights(request: Request, clinic_session: str | None = Cookie(default=None, alias=SESSION_COOKIE)):
    _session, redirect = _page_auth_check(request, clinic_session, "/insights")
    if redirect:
        return redirect
    if _session["role"] == "pharmacy":
        return serve_static_page("pharmacy_insights.html")
    return serve_static_page("insights.html")


# ===========================================================================
# PHARMACY INTELLIGENCE API  (/api/pharmacy/*)
# ===========================================================================

def _get_cached_analyser(conn):
    """
    Return a singleton PharmacyTrendAnalyser whose PharmacyNLP (and BERT
    embeddings) are computed only once and reused across all requests.
    """
    global _pharmacy_analyser_instance
    from pharmacy.pharmacy_trends import PharmacyTrendAnalyser
    with _pharmacy_analyser_lock:
        if _pharmacy_analyser_instance is None:
            log.info("Initialising PharmacyTrendAnalyser (first-time BERT warm-up)…")
            _pharmacy_analyser_instance = PharmacyTrendAnalyser(conn)
            log.info("PharmacyTrendAnalyser ready.")
    # Update the DB connection so the cached analyser uses the current conn
    _pharmacy_analyser_instance._conn = conn
    _pharmacy_analyser_instance._nlp._bert  # touch to ensure BERT stays alive
    return _pharmacy_analyser_instance


async def _warmup_pharmacy_cache():
    """Called once at startup — builds the BERT model and pre-fills the cache."""
    try:
        log.info("Pharmacy warm-up started in background…")
        def _do_warmup():
            with get_db() as conn:
                analyser = _get_cached_analyser(conn)
                result = analyser.analyse(window_days=7).to_dict()
                _pharmacy_cache[7] = {"timestamp": time.time(), "data": result}
        await run_in_threadpool(_do_warmup)
        log.info("Pharmacy warm-up complete — cache ready.")
    except Exception as exc:
        log.warning("Pharmacy warm-up failed (non-fatal): %s", exc)


async def _get_report_data(window_days: int) -> dict:
    now = time.time()
    cache_entry = _pharmacy_cache.get(window_days)
    if cache_entry and (now - cache_entry["timestamp"] < 120):
        return cache_entry["data"]

    def run_sync():
        with get_db() as conn:
            analyser = _get_cached_analyser(conn)
            return analyser.analyse(window_days=window_days).to_dict()

    data = await run_in_threadpool(run_sync)
    _pharmacy_cache[window_days] = {"timestamp": now, "data": data}
    return data


@app.get("/api/pharmacy/report")
async def pharmacy_report(window_days: int = Query(default=7, ge=1, le=365)):
    """
    Full Pharmacy Intelligence report.
    Analyses all consultation transcripts, infers diseases, maps medicines,
    detects demand spikes, and returns a structured JSON report.
    """
    try:
        return await _get_report_data(window_days)
    except Exception as exc:
        log.exception("Pharmacy report generation failed")
        raise HTTPException(status_code=500, detail=f"Pharmacy report error: {exc}")


@app.get("/api/pharmacy/diseases")
async def pharmacy_diseases(window_days: int = Query(default=7, ge=1, le=365)):
    """Return inferred diseases with case counts from the analysis window."""
    try:
        report = await _get_report_data(window_days)
        return {"diseases": report.get("top_diseases", []), "window_days": window_days}
    except Exception as exc:
        log.exception("Pharmacy diseases endpoint failed")
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/api/pharmacy/medicines")
async def pharmacy_medicines(window_days: int = Query(default=7, ge=1, le=365)):
    """Return ranked medicine demand list from the analysis window."""
    try:
        report = await _get_report_data(window_days)
        return {"medicines": report.get("medicine_demand", []), "window_days": window_days}
    except Exception as exc:
        log.exception("Pharmacy medicines endpoint failed")
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/api/pharmacy/trends")
async def pharmacy_trends(window_days: int = Query(default=7, ge=1, le=365)):
    """Return spike detection results for the given window."""
    try:
        report = await _get_report_data(window_days)
        return {
            "spikes": report.get("demand_spikes", []),
            "window_days": window_days,
            "spike_threshold": 1.5,
        }
    except Exception as exc:
        log.exception("Pharmacy trends endpoint failed")
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/pharmacy/alert")
async def pharmacy_alert():
    """
    Generate a full pharmacy demand report and send an enhanced HTML email
    to the pharmacy team with disease intelligence + medicine demand.
    """
    if not SMTP_USERNAME or not SMTP_PASSWORD:
        raise HTTPException(
            status_code=500,
            detail="SMTP credentials not configured. Check .env file."
        )
    if not PHARMACY_EMAIL:
        raise HTTPException(status_code=500, detail="PHARMACY_EMAIL not configured.")

    try:
        def run_sync():
            with get_db() as conn:
                analyser = _get_cached_analyser(conn)
                return analyser.analyse()
        report = await run_in_threadpool(run_sync)
    except Exception as exc:
        log.exception("Pharmacy alert report generation failed")
        raise HTTPException(status_code=500, detail=f"Report generation failed: {exc}")


    generated_on = datetime.now().strftime("%d %b %Y, %I:%M %p")

    # Build disease rows
    disease_rows = ""
    for d in report.top_diseases[:10]:
        med_names = ", ".join(m["generic_name"] for m in d.get("medicines", [])[:4])
        trend_icon = "🔺" if any(s["disease_name"] == d["disease_name"] for s in report.demand_spikes) else "📊"
        disease_rows += f"""
        <tr>
          <td style="padding:10px 14px; border-bottom:1px solid #e2e8f0;">
            {trend_icon} <strong>{d['disease_name']}</strong>
            <br><span style="color:#64748b;font-size:12px;">ICD-10: {d.get('icd10_code','')}</span>
          </td>
          <td style="padding:10px 14px; border-bottom:1px solid #e2e8f0; color:#0f8f7d;">
            {', '.join(d.get('matched_symptoms', [])[:4]) or 'N/A'}
          </td>
          <td style="padding:10px 14px; border-bottom:1px solid #e2e8f0;">
            {med_names or 'See full report'}
          </td>
        </tr>"""

    # Spike alerts
    spike_html = ""
    for spike in report.demand_spikes[:5]:
        spike_meds = ", ".join(m["generic_name"] for m in spike.get("medicines", [])[:3])
        spike_html += f"""
        <div style="margin:8px 0;padding:12px 16px;background:#fff5f5;border-left:4px solid #e53e3e;
                    border-radius:8px;font-size:14px;">
          🚨 <strong>{spike['disease_name']}</strong> — Spike ratio {spike['spike_ratio']}×
          <br><span style="color:#64748b;">Key medicines needed: {spike_meds or 'See report'}</span>
        </div>"""

    # Medicine demand table
    med_rows = ""
    for med in report.medicine_demand[:15]:
        demand = med.get("demand_level", "LOW")
        color = {"HIGH": "#e53e3e", "MEDIUM": "#d97706", "LOW": "#15803d"}.get(demand, "#64748b")
        priority_label = {1: "First-line", 2: "Second-line", 3: "Adjunctive"}.get(med.get("priority", 1), "")
        med_rows += f"""
        <tr>
          <td style="padding:10px 14px; border-bottom:1px solid #e2e8f0;">
            <strong>{med['generic_name']}</strong>
            <br><span style="color:#64748b;font-size:12px;">{med.get('brand_names','')}</span>
          </td>
          <td style="padding:10px 14px; border-bottom:1px solid #e2e8f0; color:#64748b;font-size:13px;">
            {med.get('drug_class','')}
          </td>
          <td style="padding:10px 14px; border-bottom:1px solid #e2e8f0; font-size:13px;">
            {priority_label}
          </td>
          <td style="padding:10px 14px; border-bottom:1px solid #e2e8f0; text-align:center;">
            <span style="background:{color};color:#fff;padding:3px 10px;border-radius:999px;
                         font-size:12px;font-weight:700;">{demand}</span>
          </td>
        </tr>"""

    html_body = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>Pharmacy Intelligence Report</title>
</head>
<body style="font-family:'Segoe UI',Arial,sans-serif;color:#1a202c;background:#f7fafc;margin:0;padding:0;">
<div style="max-width:700px;margin:0 auto;background:#fff;border-radius:16px;overflow:hidden;
            box-shadow:0 4px 24px rgba(0,0,0,0.10);">

  <!-- Header -->
  <div style="background:linear-gradient(135deg,#0f8f7d,#0a6d60);padding:32px 36px;color:#fff;">
    <p style="margin:0 0 6px;font-size:11px;font-weight:800;letter-spacing:.12em;text-transform:uppercase;
              opacity:.75;">Pharmacy Intelligence Alert</p>
    <h1 style="margin:0 0 8px;font-size:26px;font-weight:800;">Medicine Demand Report</h1>
    <p style="margin:0;opacity:.85;font-size:14px;">Generated on {generated_on}</p>
  </div>

  <div style="padding:32px 36px;">

    <!-- KPI strip -->
    <div style="display:flex;gap:16px;margin-bottom:28px;flex-wrap:wrap;">
      <div style="flex:1;min-width:140px;padding:16px;border:1px solid #e2e8f0;border-radius:12px;
                  background:#f0fdf4;text-align:center;">
        <div style="font-size:11px;font-weight:800;color:#64748b;text-transform:uppercase;
                    letter-spacing:.1em;margin-bottom:4px;">Window</div>
        <div style="font-size:22px;font-weight:800;color:#0a6d60;">{report.window_days}d</div>
      </div>
      <div style="flex:1;min-width:140px;padding:16px;border:1px solid #e2e8f0;border-radius:12px;
                  background:#f0fdf4;text-align:center;">
        <div style="font-size:11px;font-weight:800;color:#64748b;text-transform:uppercase;
                    letter-spacing:.1em;margin-bottom:4px;">Consultations</div>
        <div style="font-size:22px;font-weight:800;color:#0a6d60;">{report.total_consultations}</div>
      </div>
      <div style="flex:1;min-width:140px;padding:16px;border:1px solid #e2e8f0;border-radius:12px;
                  background:#fff5f5;text-align:center;">
        <div style="font-size:11px;font-weight:800;color:#64748b;text-transform:uppercase;
                    letter-spacing:.1em;margin-bottom:4px;">Spikes</div>
        <div style="font-size:22px;font-weight:800;color:#e53e3e;">{len(report.demand_spikes)}</div>
      </div>
      <div style="flex:1;min-width:140px;padding:16px;border:1px solid #e2e8f0;border-radius:12px;
                  background:#f0fdf4;text-align:center;">
        <div style="font-size:11px;font-weight:800;color:#64748b;text-transform:uppercase;
                    letter-spacing:.1em;margin-bottom:4px;">Medicines</div>
        <div style="font-size:22px;font-weight:800;color:#0a6d60;">{len(report.medicine_demand)}</div>
      </div>
    </div>

    {'<h2 style="margin:0 0 12px;font-size:18px;">🚨 Demand Spikes Detected</h2>' + spike_html if spike_html else ''}

    <!-- Disease Intelligence Table -->
    <h2 style="margin:24px 0 12px;font-size:18px;">📊 Top Inferred Conditions ({report.window_days}-day window)</h2>
    <table style="width:100%;border-collapse:collapse;font-size:14px;">
      <thead>
        <tr style="background:#f0fdf4;">
          <th style="padding:10px 14px;text-align:left;font-size:12px;color:#0a6d60;">Condition</th>
          <th style="padding:10px 14px;text-align:left;font-size:12px;color:#0a6d60;">Key Symptoms</th>
          <th style="padding:10px 14px;text-align:left;font-size:12px;color:#0a6d60;">Recommended Medicines</th>
        </tr>
      </thead>
      <tbody>
        {disease_rows if disease_rows else '<tr><td colspan="3" style="padding:14px;">No diseases detected in this window. Add more consultation records.</td></tr>'}
      </tbody>
    </table>

    <!-- Medicine Demand Table -->
    <h2 style="margin:28px 0 12px;font-size:18px;">💊 Medicine Demand Forecast</h2>
    <table style="width:100%;border-collapse:collapse;font-size:14px;">
      <thead>
        <tr style="background:#f0fdf4;">
          <th style="padding:10px 14px;text-align:left;font-size:12px;color:#0a6d60;">Medicine</th>
          <th style="padding:10px 14px;text-align:left;font-size:12px;color:#0a6d60;">Class</th>
          <th style="padding:10px 14px;text-align:left;font-size:12px;color:#0a6d60;">Line</th>
          <th style="padding:10px 14px;text-align:center;font-size:12px;color:#0a6d60;">Demand</th>
        </tr>
      </thead>
      <tbody>
        {med_rows if med_rows else '<tr><td colspan="4" style="padding:14px;">No medicine recommendations generated.</td></tr>'}
      </tbody>
    </table>

    <div style="margin-top:32px;padding:16px;background:#f0fdf4;border-radius:12px;
                font-size:13px;color:#64748b;line-height:1.6;">
      <strong>Note:</strong> All medicine recommendations are derived exclusively from the
      clinic\'s curated knowledge base and clinical transcripts. No AI hallucination.
      Verify with the attending physician before procurement decisions.
    </div>
  </div>

  <div style="padding:20px 36px;background:#f7fafc;border-top:1px solid #e2e8f0;
              font-size:12px;color:#94a3b8;text-align:center;">
    Clinic AI &nbsp;|&nbsp; Pharmacy Intelligence Module &nbsp;|&nbsp;
    <em>Offline · India-Optimised · Zero-Hallucination</em>
  </div>
</div>
</body>
</html>"""

    plain_text = f"Pharmacy Intelligence Report — {generated_on}\n\n"
    plain_text += f"Total consultations: {report.total_consultations}\n"
    plain_text += f"Demand spikes: {len(report.demand_spikes)}\n\n"
    plain_text += "Top Diseases:\n"
    for d in report.top_diseases[:10]:
        plain_text += f"  - {d['disease_name']}\n"
    plain_text += "\nMedicine Demand:\n"
    for m in report.medicine_demand[:10]:
        plain_text += f"  - {m['generic_name']} [{m.get('demand_level','?')}]\n"

    msg = EmailMessage()
    msg["Subject"] = f"Pharmacy Intelligence Alert — {generated_on}"
    msg["From"] = f"Clinic AI <{SMTP_FROM_EMAIL}>"
    msg["To"] = PHARMACY_EMAIL
    msg.set_content(plain_text)
    msg.add_alternative(html_body, subtype="html")

    try:
        def send_email():
            server = smtplib.SMTP(SMTP_SERVER, SMTP_PORT)
            server.starttls()
            server.login(SMTP_USERNAME, SMTP_PASSWORD)
            server.send_message(msg)
            server.quit()
        await run_in_threadpool(send_email)
        log.info("Pharmacy intelligence alert sent to %s", PHARMACY_EMAIL)
        return {
            "success": True,
            "message": f"Pharmacy intelligence report emailed to {PHARMACY_EMAIL}.",
            "diseases_reported": len(report.top_diseases),
            "medicines_reported": len(report.medicine_demand),
            "spikes_detected": len(report.demand_spikes),
        }
    except Exception as exc:
        log.error("Failed to send pharmacy alert: %s", exc)
        raise HTTPException(status_code=500, detail=f"Failed to send email: {exc}")


@app.get("/api/pharmacy/kb/diseases")
async def kb_diseases(
    search: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
):
    """Browse the disease knowledge base."""
    with get_db() as conn:
        if search:
            needle = f"%{search.strip()}%"
            rows = conn.execute(
                """SELECT id, name, description, icd10_code FROM kb_diseases
                   WHERE name LIKE ? COLLATE NOCASE OR icd10_code LIKE ?
                   ORDER BY name LIMIT ?""",
                (needle, needle, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, name, description, icd10_code FROM kb_diseases ORDER BY name LIMIT ?",
                (limit,),
            ).fetchall()

        diseases = [
            {"id": r[0], "name": r[1], "description": r[2], "icd10_code": r[3]}
            for r in rows
        ]
    return {"diseases": diseases, "count": len(diseases)}


@app.get("/api/pharmacy/kb/medicines")
async def kb_medicines(
    search: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
):
    """Browse the medicine knowledge base."""
    with get_db() as conn:
        if search:
            needle = f"%{search.strip()}%"
            rows = conn.execute(
                """SELECT id, generic_name, brand_names, drug_class, form, otc
                   FROM kb_medicines
                   WHERE generic_name LIKE ? COLLATE NOCASE
                      OR brand_names LIKE ? COLLATE NOCASE
                      OR drug_class LIKE ? COLLATE NOCASE
                   ORDER BY generic_name LIMIT ?""",
                (needle, needle, needle, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT id, generic_name, brand_names, drug_class, form, otc
                   FROM kb_medicines ORDER BY generic_name LIMIT ?""",
                (limit,),
            ).fetchall()

        medicines = [
            {
                "id": r[0], "generic_name": r[1], "brand_names": r[2],
                "drug_class": r[3], "form": r[4], "otc": bool(r[5]),
            }
            for r in rows
        ]
    return {"medicines": medicines, "count": len(medicines)}


@app.post("/api/pharmacy/kb/seed")
async def reseed_kb():
    """Re-run the knowledge base seeder (admin endpoint)."""
    try:
        from pharmacy.kb_seed import seed_knowledge_base
        with get_db() as conn:
            counts = seed_knowledge_base(conn)
        return {"success": True, "counts": counts}
    except Exception as exc:
        log.exception("KB reseed failed")
        raise HTTPException(status_code=500, detail=str(exc))




def pick_port(start: int = 8000, attempts: int = 20) -> int:

    for port in range(start, start + attempts):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError(f"No free port found between {start} and {start + attempts - 1}")


if __name__ == "__main__":
    port = pick_port(8000)
    log.info("Starting Doctor-Patient Translator on http://localhost:%s", port)
    uvicorn.run("server:app", host="0.0.0.0", port=port, reload=False)
