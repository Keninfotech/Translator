"""
Hybrid Medical Summarizer
LLM-assisted extraction with rule-based validation from the raw conversation.
"""

import json
import logging
import re
from dataclasses import asdict, dataclass, field
from typing import Optional

import requests
import spacy

from medicine_db import INDIAN_MEDICINE_DB, fuzzy_lookup, lookup_medicine

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)

OLLAMA_URL = "http://localhost:11434/api/generate"
OLLAMA_MODEL = "llama3:8b"
SPACY_MODEL = "en_core_sci_sm"


@dataclass
class Medicine:
    name: str
    generic_name: Optional[str] = None
    category: Optional[str] = None
    dose: Optional[str] = None
    dose_specified: bool = False
    dose_source: str = "not specified"
    frequency: Optional[str] = None
    duration: Optional[str] = None
    instruction: Optional[str] = None
    matched_from_db: bool = False


@dataclass
class MedicalRecord:
    symptoms: list[str] = field(default_factory=list)
    diagnosis: list[str] = field(default_factory=list)
    medicines: list[Medicine] = field(default_factory=list)
    prescription_table: list[dict] = field(default_factory=list)
    emergency_signs: list[str] = field(default_factory=list)
    raw_entities: list[dict] = field(default_factory=list)


STRUCTURED_JSON_PROMPT = """You extract clinical facts from a doctor-patient conversation.
Return ONE valid JSON object only. No markdown, no explanation.

Schema:
{{
  "symptoms": ["confirmed symptom"],
  "diagnosis": ["doctor-stated diagnosis"],
  "medicines": [
    {{
      "name": "medicine name",
      "dose": "dose if stated",
      "frequency": "frequency if stated",
      "duration": "duration if stated",
      "instruction": "before food/after food/at night/etc if stated"
    }}
  ],
  "emergency_signs": ["red flag or danger sign"]
}}

Rules:
- Use only information stated in the conversation.
- Include only patient-confirmed symptoms, not denied symptoms.
- Include only doctor-prescribed medicines.
- Include emergency signs, red flags, or warning signs stated by the doctor.
- If a field is unknown, use an empty string or empty list.

Conversation:
{conversation}
"""

SUMMARY_PROMPT = """You are a clinical summarization assistant.
Use ONLY the structured JSON provided.

STRICT FORMAT RULES:
- Output ONLY a short paragraph
- Do NOT use markdown
- Do NOT use bullet points
- Do NOT use headings, labels, or section titles such as "Summary", "Table", "Prescription", or bold text like "**table**"
- Do NOT repeat medicine information
- Keep output under 4 sentences

Include:
- confirmed symptoms
- diagnosis if stated
- prescribed medicines with dose, frequency, duration, and instruction when available
- emergency or red-flag signs if stated

Do not add meta commentary, disclaimers, or notes about what was extracted.

JSON:
{data}
"""

MEDICINE_ACTION_WORDS = (
    "take", "start", "continue", "use", "apply", "give", "prescribe",
)
MEDICINE_BLOCKLIST = {
    "emergency", "symptoms", "diagnosis", "medicines", "signs",
    "drink", "fluids", "water", "rest", "food", "note", "here",
    "the", "a", "an", "and", "or", "take", "use",
}

SYMPTOM_PATTERNS = {
    "fever": [r"\bfever\b", r"\bhigh fever\b", r"\bmild fever\b"],
    "sore throat": [r"\bsore throat\b", r"\bthroat pain\b", r"\bthroat irritation\b"],
    "dry cough": [r"\bdry cough\b"],
    "cough": [r"\bcough\b"],
    "shortness of breath": [r"\bshortness of breath\b", r"\bbreathlessness\b", r"\bbreathing difficulty\b", r"\bdifficulty breathing\b"],
    "wheezing": [r"\bwheezing\b"],
    "chest tightness": [r"\bchest tightness\b", r"\btightness in (the )?chest\b"],
    "headache": [r"\bheadache\b", r"\bsevere headache\b"],
    "dizziness": [r"\bdizziness\b", r"\bgiddiness\b"],
    "weakness": [r"\bweakness\b", r"\btired\b", r"\bfatigue\b"],
    "body pain": [r"\bbody pain\b", r"\bbody aches\b", r"\bsevere body pain\b"],
    "muscle pain": [r"\bmuscle pain\b", r"\bmyalgia\b"],
    "joint pain": [r"\bjoint pain\b"],
    "abdominal pain": [r"\babdominal pain\b", r"\bstomach pain\b", r"\blower abdominal pain\b"],
    "lower back pain": [r"\blower back pain\b", r"\bback pain\b", r"\bsevere back pain\b"],
    "vomiting": [r"\bvomiting\b", r"\bvomit(?:ing)?\b"],
    "nausea": [r"\bnausea\b", r"\bnauseous\b"],
    "diarrhea": [r"\bdiarrhea\b", r"\bloose stools?\b"],
    "burning urination": [r"\bburning sensation while urinating\b", r"\bburning urination\b", r"\bburning while urinating\b"],
    "pain while urinating": [r"\bpain while urinating\b", r"\bpain on urination\b"],
    "frequent urination": [r"\bfrequent urination\b", r"\burinating frequently\b"],
    "excessive thirst": [r"\bexcessive thirst\b", r"\bvery thirsty\b"],
    "skin rash": [r"\bskin rash\b", r"\brash\b"],
    "itching": [r"\bitching\b", r"\bitchy\b"],
    "swelling around lips": [r"\bswelling around (my|the) lips\b", r"\blip swelling\b"],
    "throat tightness": [r"\bthroat tightness\b"],
    "runny nose": [r"\brunny nose\b", r"\bnasal discharge\b"],
    "nasal congestion": [r"\bnasal congestion\b", r"\bstuffy nose\b", r"\bblocked nose\b"],
    "chills": [r"\bchills\b", r"\bshivering\b"],
    "loss of appetite": [r"\bloss of appetite\b", r"\bpoor appetite\b", r"\bno appetite\b"],
    "bloating": [r"\bbloating\b", r"\babdominal bloating\b"],
    "cramps": [r"\bcramps\b", r"\babdominal cramps\b"],
    "constipation": [r"\bconstipation\b", r"\bconstipated\b"],
    "palpitations": [r"\bpalpitations\b", r"\bracing heart\b"],
    "swelling": [r"\bswelling\b", r"\bedema\b"],
    "burning sensation": [r"\bburning sensation\b"],
    "sensitivity to light": [r"\bsensitivity to light\b", r"\bphotophobia\b"],
    "blurred vision": [r"\bblurred vision\b"],
}

DIAGNOSIS_PATTERNS = [
    r"acute\s+gastroenteritis", r"gastritis", r"pharyngitis",
    r"acute\s+asthma(?:\s+exacerbation)?", r"nephrolithiasis",
    r"ureteric\s+colic", r"kidney\s+stone", r"dengue(?:\s+fever)?",
    r"upper\s+respiratory\s+tract\s+infection", r"urti",
    r"urinary\s+tract\s+infection", r"uti",
    r"type\s+[12]\s+diabetes(?:\s+mellitus)?", r"diabetes\s+mellitus",
    r"hypertension", r"pneumonia", r"bronchitis",
    r"viral\s+fever", r"typhoid", r"malaria",
    r"peptic\s+ulcer", r"ibs", r"irritable\s+bowel",
    r"anemia", r"hypothyroidism", r"hyperthyroidism",
    r"migraine", r"allergic reaction", r"seafood allergy",
]

EMERGENCY_CANONICAL_PATTERNS = {
    "blood in stool": [r"blood\s+in\s+stool"],
    "severe abdominal pain": [r"severe\s+abdominal\s+pain"],
    "persistent vomiting": [r"persistent\s+vomiting"],
    "high fever": [r"high\s+fever"],
    "breathing difficulty": [r"difficulty\s+breathing", r"breathing\s+difficulty"],
    "severe breathlessness": [r"severe\s+breathlessness"],
    "chest pain": [r"chest\s+pain"],
    "oxygen saturation below 92%": [r"oxygen\s+saturation\s+below\s+9[0-2]%?", r"oxygen\s+saturation\s+below\s+92"],
    "oxygen saturation below 90%": [r"oxygen\s+saturation\s+below\s+90%?", r"oxygen\s+saturation\s+below\s+90"],
    "bluish lips": [r"bluish\s+lips", r"blue\s+lips"],
    "inability to urinate": [r"inability\s+to\s+urinate", r"unable\s+to\s+urinate"],
    "blood in urine": [r"blood\s+in\s+urine"],
    "bleeding gums": [r"bleeding\s+gums"],
    "black stools": [r"black\s+stools"],
    "loss of consciousness": [r"loss\s+of\s+consciousness", r"unconscious", r"not\s+responding", r"faint(?:ing)?"],
    "seizure": [r"\bseizure\b", r"\bconvulsion\b"],
    "confusion": [r"\bconfusion\b", r"\baltered sensorium\b"],
    "blurred vision": [r"\bblurred vision\b"],
    "vision loss": [r"\bvision loss\b", r"\bsudden vision loss\b"],
    "weakness of limbs": [r"\bweakness of limbs\b", r"\blimb weakness\b"],
    "tongue swelling": [r"\btongue swelling\b"],
    "dizziness": [r"\bdizziness\b"],
}

NEGATION_PATTERNS = [
    r"\bno\b", r"\bnot\b", r"\bdenies?\b", r"\bwithout\b", r"\bnone\b",
]
DOSE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(mg|ml|mcg|g|iu|puffs?|drops?|units?|tablet(?:s)?|capsule(?:s)?|sachet(?:s)?)", re.IGNORECASE)
FRACTIONAL_DOSE_RE = re.compile(
    r"\b(?:half|quarter|one half|1/2|1/4)\s*(?:tab(?:let)?|tablet|cap(?:sule)?|capsule|teaspoon|tsp|tablespoon|tbsp|puff|drop)s?\b",
    re.IGNORECASE,
)
DURATION_RE = re.compile(r"(?:for\s+)?(\d+)\s*(days?|weeks?|months?)", re.IGNORECASE)
NUMBER_DURATION_RE = re.compile(r"\b(one|two|three|four|five|six|seven|eight|nine|ten)\s+(days?|weeks?|months?)\b", re.IGNORECASE)
COURSE_DURATION_RE = re.compile(r"\bx\s*(\d+)\s*(days?|weeks?|months?)\b", re.IGNORECASE)
INSTRUCTION_RE = re.compile(
    r"\b(before food|after food|with food|before breakfast|after breakfast|after lunch|after dinner|before dinner|on empty stomach|at bedtime|at night)\b",
    re.IGNORECASE,
)
FREQUENCY_PATTERNS = [
    (r"\bonce daily\b|\bonce a day\b|\bod\b", "once daily"),
    (r"\btwice daily\b|\btwice a day\b|\bbd\b|\bbid\b", "twice daily"),
    (r"\bthree times daily\b|\bthrice daily\b|\btid\b", "three times daily"),
    (r"\bfour times daily\b|\bqid\b", "four times daily"),
    (r"\bevery 6 hours\b|\bq6h\b", "every 6 hours"),
    (r"\bevery 8 hours\b|\bq8h\b", "every 8 hours"),
    (r"\bevery 12 hours\b|\bq12h\b", "every 12 hours"),
    (r"\bas needed\b|\bprn\b", "as needed"),
    (r"\bsos\b", "SOS"),
    (r"\bat night\b|\bat bedtime\b|\bqhs\b", "at night"),
]
SCHEDULE_PATTERNS = [
    (re.compile(r"\b1-0-0\b"), "morning only"),
    (re.compile(r"\b0-1-0\b"), "afternoon only"),
    (re.compile(r"\b0-0-1\b"), "night only"),
    (re.compile(r"\b1-0-1\b"), "twice daily (morning and night)"),
    (re.compile(r"\b1-1-0\b"), "twice daily (morning and afternoon)"),
    (re.compile(r"\b0-1-1\b"), "twice daily (afternoon and night)"),
    (re.compile(r"\b1-1-1\b"), "three times daily"),
]
WORD_NUMBERS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}


def call_ollama(prompt: str, model: str = OLLAMA_MODEL, timeout: int = 60) -> str:
    try:
        resp = requests.post(
            OLLAMA_URL,
            json={"model": model, "prompt": prompt, "stream": False},
            timeout=timeout,
        )
        resp.raise_for_status()
        return resp.json().get("response", "").strip()
    except requests.exceptions.ConnectionError:
        log.error("Ollama not reachable at %s", OLLAMA_URL)
        return "[Ollama unavailable]"
    except Exception as exc:
        log.error("Ollama error: %s", exc)
        return f"[Ollama error: {exc}]"


def normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip())


def dedupe_keep_order(items: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        value = normalize_space(item)
        if not value:
            continue
        key = value.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(value)
    return out


def split_conversation_roles(conversation: str) -> tuple[list[str], list[str]]:
    doctor_lines: list[str] = []
    patient_lines: list[str] = []
    for raw_line in conversation.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        lower = line.lower()
        if lower.startswith("doctor:"):
            doctor_lines.append(normalize_space(line.split(":", 1)[1]))
        elif lower.startswith("patient:"):
            patient_lines.append(normalize_space(line.split(":", 1)[1]))
        else:
            patient_lines.append(normalize_space(line))
    return doctor_lines, patient_lines


def parse_llm_json(conversation: str) -> dict:
    prompt = STRUCTURED_JSON_PROMPT.format(conversation=conversation)
    response = call_ollama(prompt)
    if response.startswith("[Ollama"):
        return {}

    match = re.search(r"\{.*\}", response, re.DOTALL)
    candidate = match.group(0) if match else response
    try:
        data = json.loads(candidate)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        log.warning("Could not parse LLM JSON extraction.")
        return {}


def text_has_negation(text: str, span_start: int) -> bool:
    window = text[max(0, span_start - 24):span_start].lower()
    return any(re.search(pattern, window) for pattern in NEGATION_PATTERNS)


def extract_symptoms_from_patient_lines(patient_lines: list[str], llm_symptoms: list[str]) -> list[str]:
    found: list[str] = []
    for line in patient_lines:
        lowered = line.lower()
        for canonical, patterns in SYMPTOM_PATTERNS.items():
            for pattern in patterns:
                match = re.search(pattern, lowered, re.IGNORECASE)
                if match and not text_has_negation(lowered, match.start()):
                    found.append(canonical)
                    break
    found.extend(str(item) for item in llm_symptoms if item)
    return dedupe_keep_order(found)


def extract_patterns(text: str, patterns: list[str]) -> list[str]:
    results: list[str] = []
    seen: set[str] = set()
    for pattern in patterns:
        for match in re.finditer(pattern, text, re.IGNORECASE):
            value = normalize_space(match.group(0))
            if value.lower() in seen:
                continue
            seen.add(value.lower())
            results.append(value)
    return results


def extract_diagnosis(doctor_lines: list[str], llm_diagnosis: list[str]) -> list[str]:
    found: list[str] = []
    joined = "\n".join(doctor_lines)
    found.extend(extract_patterns(joined, DIAGNOSIS_PATTERNS))
    for line in doctor_lines:
        match = re.search(r"\bdiagnosis\s+(?:is|:)\s*(.+)", line, re.IGNORECASE)
        if match:
            candidate = re.split(r"[.;]", match.group(1), maxsplit=1)[0]
            found.append(candidate)
    found.extend(str(item) for item in llm_diagnosis if item)
    return dedupe_keep_order(found)


def extract_emergency_signs(doctor_lines: list[str], llm_signs: list[str]) -> list[str]:
    found: list[str] = []
    joined = "\n".join(doctor_lines).lower()
    for canonical, patterns in EMERGENCY_CANONICAL_PATTERNS.items():
        if any(re.search(pattern, joined, re.IGNORECASE) for pattern in patterns):
            found.append(canonical)
    for line in doctor_lines:
        if not re.search(r"\b(emergency|warning|red flag)\b", line, re.IGNORECASE):
            continue
        tail = re.split(r"\b(?:include|includes|are|:)\b", line, maxsplit=1, flags=re.IGNORECASE)
        chunk = tail[1] if len(tail) > 1 else line
        parts = re.split(r",| and ", chunk)
        found.extend(part.strip(" .") for part in parts if part.strip())
    found.extend(str(item) for item in llm_signs if item)
    return dedupe_keep_order(found)


def lookup_medicine_info(name: str) -> tuple[str, Optional[dict], bool]:
    cleaned = normalize_space(name)
    if not cleaned:
        return "", None, False

    exact = lookup_medicine(cleaned)
    if exact:
        return cleaned, exact, True

    fuzzy = fuzzy_lookup(cleaned, threshold=84)
    if fuzzy:
        matched_name, info = fuzzy
        return matched_name, info, True

    return cleaned, None, False


def extract_frequency(text: str) -> Optional[str]:
    for pattern, label in FREQUENCY_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            return label
    for pattern, label in SCHEDULE_PATTERNS:
        if pattern.search(text):
            return label
    return None


def extract_duration(text: str) -> Optional[str]:
    match = DURATION_RE.search(text)
    if match:
        count = int(match.group(1))
        unit = match.group(2).lower().rstrip("s")
        return f"{count} {unit}{'' if count == 1 else 's'}"

    course_match = COURSE_DURATION_RE.search(text)
    if course_match:
        count = int(course_match.group(1))
        unit = course_match.group(2).lower().rstrip("s")
        return f"{count} {unit}{'' if count == 1 else 's'}"

    word_match = NUMBER_DURATION_RE.search(text)
    if word_match:
        count = WORD_NUMBERS[word_match.group(1).lower()]
        unit = word_match.group(2).lower().rstrip("s")
        return f"{count} {unit}{'' if count == 1 else 's'}"
    return None


def extract_instruction(text: str) -> Optional[str]:
    match = INSTRUCTION_RE.search(text)
    return match.group(1).lower() if match else None


def extract_dose(text: str, default_dose: Optional[str] = None) -> tuple[Optional[str], str]:
    matches = [f"{m.group(1)} {m.group(2).lower()}" for m in DOSE_RE.finditer(text)]
    if matches:
        return " + ".join(matches), "stated"
    fractional_match = FRACTIONAL_DOSE_RE.search(text)
    if fractional_match:
        return normalize_space(fractional_match.group(0).lower()), "stated"
    if default_dose:
        return default_dose, "db_default"
    return None, "not specified"


def normalize_frequency_text(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    text = normalize_space(value).lower()
    for pattern, label in FREQUENCY_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            return label
    for pattern, label in SCHEDULE_PATTERNS:
        if pattern.search(text):
            return label
    return normalize_space(value)


def clean_frequency_for_medical_use(value: Optional[str]) -> Optional[str]:
    normalized = normalize_frequency_text(value)
    if not normalized:
        return None
    lowered = normalized.lower()
    if lowered in {"pc", "ac", "after food", "before food", "with food", "after lunch", "after dinner", "before breakfast", "after breakfast", "at night", "at bedtime"}:
        return None
    return normalized


def clean_instruction_for_medical_use(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    normalized = normalize_space(value).lower()
    if normalized in {"pc"}:
        return "after food"
    if normalized in {"ac"}:
        return "before food"
    return normalized


def make_medicine(
    raw_name: str,
    line: str = "",
    dose: Optional[str] = None,
    frequency: Optional[str] = None,
    duration: Optional[str] = None,
    instruction: Optional[str] = None,
) -> Optional[Medicine]:
    display_name, db_info, matched_from_db = lookup_medicine_info(raw_name)
    if not display_name or display_name.lower() in MEDICINE_BLOCKLIST:
        return None

    generic_name = db_info["generic"] if db_info else None
    category = db_info["category"] if db_info else None
    default_dose = db_info.get("typical_dose") if db_info else None

    final_dose = normalize_space(dose) if dose else None
    dose_source = "stated" if final_dose else "not specified"
    if not final_dose:
        final_dose, dose_source = extract_dose(line, default_dose)

    final_frequency = clean_frequency_for_medical_use(frequency) if frequency else clean_frequency_for_medical_use(extract_frequency(line))
    final_duration = normalize_space(duration) if duration else extract_duration(line)
    final_instruction = clean_instruction_for_medical_use(instruction) if instruction else extract_instruction(line)

    name = generic_name if generic_name else display_name.title()
    return Medicine(
        name=name,
        generic_name=generic_name,
        category=category,
        dose=final_dose,
        dose_specified=dose_source == "stated",
        dose_source=dose_source,
        frequency=final_frequency,
        duration=final_duration,
        instruction=final_instruction,
        matched_from_db=matched_from_db,
    )


def extract_medicines_from_line(line: str) -> list[Medicine]:
    if not any(word in line.lower() for word in MEDICINE_ACTION_WORDS):
        return []

    found_keys: list[str] = []
    line_lower = line.lower()
    for key in sorted(INDIAN_MEDICINE_DB.keys(), key=len, reverse=True):
        pattern = rf"(?<![a-z]){re.escape(key)}(?![a-z])"
        if re.search(pattern, line_lower):
            found_keys.append(key)

    medicines: list[Medicine] = []
    if found_keys:
        for key in dedupe_keep_order(found_keys):
            medicine = make_medicine(key, line=line)
            if medicine:
                medicines.append(medicine)
        return medicines

    candidate_match = re.search(
        r"\b(?:take|start|continue|use|apply|give|prescribe)\s+([A-Za-z][A-Za-z0-9+\-/ ]{1,60})",
        line,
        re.IGNORECASE,
    )
    if not candidate_match:
        return []

    candidate = candidate_match.group(1)
    candidate = re.split(
        r"\b(?:for|if|after|before|with|once|twice|thrice|every|at|when)\b",
        candidate,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0].strip(" .,-")
    medicine = make_medicine(candidate, line=line)
    return [medicine] if medicine else []


def extract_medicines_from_conversation(doctor_lines: list[str]) -> list[Medicine]:
    medicines: list[Medicine] = []
    for line in doctor_lines:
        medicines.extend(extract_medicines_from_line(line))
    return medicines


def medicines_from_llm(items: object) -> list[Medicine]:
    medicines: list[Medicine] = []
    if not isinstance(items, list):
        return medicines
    for item in items:
        if not isinstance(item, dict):
            continue
        medicine = make_medicine(
            str(item.get("name", "") or ""),
            dose=str(item.get("dose", "") or "").strip() or None,
            frequency=str(item.get("frequency", "") or "").strip() or None,
            duration=str(item.get("duration", "") or "").strip() or None,
            instruction=str(item.get("instruction", "") or "").strip() or None,
        )
        if medicine:
            medicines.append(medicine)
    return medicines


def merge_medicines(*medicine_lists: list[Medicine]) -> list[Medicine]:
    merged: dict[str, Medicine] = {}
    for med_list in medicine_lists:
        for med in med_list:
            key = (med.generic_name or med.name).strip().lower()
            if not key:
                continue
            existing = merged.get(key)
            if not existing:
                merged[key] = med
                continue
            if not existing.dose and med.dose:
                existing.dose = med.dose
                existing.dose_source = med.dose_source
                existing.dose_specified = med.dose_specified
            if not existing.frequency and med.frequency:
                existing.frequency = med.frequency
            if not existing.duration and med.duration:
                existing.duration = med.duration
            if not existing.instruction and med.instruction:
                existing.instruction = med.instruction
            if not existing.category and med.category:
                existing.category = med.category
            if not existing.generic_name and med.generic_name:
                existing.generic_name = med.generic_name
            existing.matched_from_db = existing.matched_from_db or med.matched_from_db
    return list(merged.values())


def extract_entities(text: str, nlp) -> list[dict]:
    doc = nlp(text)
    seen = set()
    skip = {"patient", "food", "days", "breakfast", "doctor", "medicines", "symptoms"}
    entities: list[dict] = []
    for ent in doc.ents:
        key = (ent.text.lower(), ent.label_)
        if key in seen or ent.text.lower() in skip:
            continue
        seen.add(key)
        entities.append({"text": ent.text, "label": ent.label_})
    return entities


def normalize_food_timing(instruction: Optional[str]) -> str:
    return instruction or "not specified"


def build_prescription_table(medicines: list[Medicine]) -> list[dict]:
    rows: list[dict] = []
    for idx, medicine in enumerate(medicines, start=1):
        rows.append(
            {
                "sl_no": idx,
                "medicine_name": medicine.name,
                "dosage": medicine.dose or "not specified",
                "frequency": medicine.frequency or "not specified",
                "duration": medicine.duration or "not specified",
                "instruction": normalize_food_timing(medicine.instruction),
            }
        )
    return rows


def render_prescription_table(rows: list[dict]) -> str:
    if not rows:
        return "Prescription Table:\nNo medicines prescribed."

    lines = ["Prescription Table:"]
    for row in rows:
        lines.append(
            f"{row.get('sl_no', '')}. "
            f"Medicine: {row.get('medicine_name', '')}; "
            f"Dosage: {row.get('dosage', '')}; "
            f"Frequency: {row.get('frequency', '')}; "
            f"Duration: {row.get('duration', '')}; "
            f"Instruction: {row.get('instruction', '')}"
        )
    return "\n".join(lines)


def format_medicine_summary(medicines: list[Medicine]) -> list[str]:
    lines: list[str] = []
    for medicine in medicines:
        parts = [medicine.name]

        def add_part(value: Optional[str]) -> None:
            if not value:
                return
            normalized = normalize_space(value)
            if normalized.lower() not in {part.lower() for part in parts}:
                parts.append(normalized)

        if medicine.dose:
            add_part(medicine.dose)
        elif medicine.dose_source == "db_default":
            add_part("dose not stated by doctor")
        add_part(medicine.frequency)
        if medicine.duration:
            add_part(f"for {medicine.duration}")
        add_part(medicine.instruction)
        if medicine.generic_name and medicine.generic_name.lower() != medicine.name.lower():
            add_part(f"generic: {medicine.generic_name}")
        add_part(medicine.category)
        lines.append("- " + ", ".join(parts))
    return lines


def compose_summary_fallback(record: MedicalRecord) -> str:
    symptoms = ", ".join(record.symptoms) if record.symptoms else "no clear symptoms"
    diagnosis = ", ".join(record.diagnosis) if record.diagnosis else "no clear diagnosis"

    if record.medicines:
        med_parts: list[str] = []
        for medicine in record.medicines:
            parts = [medicine.name]
            if medicine.dose:
                parts.append(medicine.dose)
            if medicine.frequency:
                parts.append(medicine.frequency)
            if medicine.duration:
                parts.append(f"for {medicine.duration}")
            if medicine.instruction:
                parts.append(medicine.instruction)
            med_parts.append(" ".join(parts))
        medicines_text = "; ".join(med_parts)
    else:
        medicines_text = "no clear medicines were prescribed"

    emergency = ", ".join(record.emergency_signs) if record.emergency_signs else "no emergency signs were clearly stated"
    return (
        f"The patient reports {symptoms}. "
        f"The doctor's impression was {diagnosis}, and the prescription included {medicines_text}. "
        f"Red-flag signs mentioned were {emergency}."
    )


def summary_mentions_required_facts(summary: str, record: MedicalRecord) -> bool:
    lowered = summary.lower()

    for symptom in record.symptoms[:2]:
        if symptom.lower() not in lowered:
            return False

    for diagnosis in record.diagnosis[:1]:
        if diagnosis.lower() not in lowered:
            return False

    for medicine in record.medicines[:2]:
        medicine_name = (medicine.generic_name or medicine.name).lower()
        if medicine_name not in lowered:
            return False
        if medicine.frequency and medicine.frequency.lower() not in lowered:
            return False
        if medicine.duration and medicine.duration.lower() not in lowered:
            return False
        if medicine.instruction and medicine.instruction.lower() not in lowered:
            return False

    for sign in record.emergency_signs[:2]:
        if sign.lower() not in lowered:
            return False

    return True


def compose_clean_note(record: MedicalRecord) -> str:
    medicine_lines = format_medicine_summary(record.medicines)
    lines = [
        "Symptoms: " + (", ".join(record.symptoms) if record.symptoms else "not clearly stated"),
        "Diagnosis: " + (", ".join(record.diagnosis) if record.diagnosis else "not clearly stated"),
        "Medicines:",
    ]
    lines.extend(medicine_lines or ["- none identified"])
    lines.append(
        "Emergency signs: "
        + (", ".join(record.emergency_signs) if record.emergency_signs else "none clearly stated")
    )
    return "\n".join(lines)


def compose_summary(record: MedicalRecord) -> str:
    payload = record_to_dict(record)
    prompt = SUMMARY_PROMPT.format(data=json.dumps(payload, ensure_ascii=False, indent=2))
    summary = call_ollama(prompt).strip()
    if summary and not summary.startswith("[Ollama"):
        cleaned = " ".join(summary.split())
        if cleaned and "\n" not in summary and not any(token in summary for token in ("- ", "* ", "|")) and summary_mentions_required_facts(cleaned, record):
            return cleaned
    return compose_summary_fallback(record)


def record_to_dict(record: MedicalRecord) -> dict:
    data = asdict(record)
    data.pop("raw_entities", None)
    return data


def build_record(conversation: str, nlp) -> MedicalRecord:
    doctor_lines, patient_lines = split_conversation_roles(conversation)
    llm_data = parse_llm_json(conversation)

    symptoms = extract_symptoms_from_patient_lines(patient_lines, llm_data.get("symptoms", []))
    diagnosis = extract_diagnosis(doctor_lines, llm_data.get("diagnosis", []))
    emergency_signs = extract_emergency_signs(doctor_lines, llm_data.get("emergency_signs", []))
    medicines = merge_medicines(
        extract_medicines_from_conversation(doctor_lines),
        medicines_from_llm(llm_data.get("medicines")),
    )

    return MedicalRecord(
        symptoms=symptoms,
        diagnosis=diagnosis,
        medicines=medicines,
        prescription_table=build_prescription_table(medicines),
        emergency_signs=emergency_signs,
        raw_entities=extract_entities(conversation, nlp),
    )


def summarise(conversation: str, nlp=None) -> dict:
    if nlp is None:
        log.info("Loading SciSpacy model: %s", SPACY_MODEL)
        nlp = spacy.load(SPACY_MODEL)

    log.info("Building structured summary from raw conversation.")
    record = build_record(conversation, nlp)
    clean_note = compose_clean_note(record)
    structured = record_to_dict(record)
    summary = compose_summary(record)

    return {
        "clean_note": clean_note,
        "structured_data": structured,
        "raw_entities": record.raw_entities,
        "summary": summary,
    }


if __name__ == "__main__":
    TEST_CASES = {
        "Respiratory Infection": """
        Doctor: Good morning. What brings you here today?
        Patient: I have fever, sore throat, and dry cough for the past three days.
        Doctor: Any breathing difficulty?
        Patient: Mild breathing difficulty while climbing stairs.
        Doctor: Diagnosis is acute upper respiratory tract infection with pharyngitis.
        Doctor: Take Paracetamol 650 mg after food if fever occurs.
        Doctor: Take Azithromycin 500 mg once daily after lunch for 5 days.
        Doctor: Emergency signs include severe breathlessness, chest pain, and oxygen saturation below 92%.
        """,
    }

    log.info("Loading SciSpacy model...")
    nlp = spacy.load(SPACY_MODEL)
    for case_name, conversation in TEST_CASES.items():
        print(f"\n{'=' * 60}\nTEST CASE: {case_name}\n{'=' * 60}")
        output = summarise(conversation, nlp)
        print(output["clean_note"])
        print(json.dumps(output["structured_data"], indent=2))
        print(output["summary"])
