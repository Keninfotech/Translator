"""
Indian Medicine Database
Covers common brand names, generic names, and combinations used in India.
Each entry: brand_name → { generic, category, typical_dose, unit }
"""

INDIAN_MEDICINE_DB = {

    # ── Analgesics / Antipyretics ─────────────────────────────
    "dolo":          {"generic": "Paracetamol",           "category": "Analgesic/Antipyretic",  "typical_dose": "650 mg"},
    "dolo 650":      {"generic": "Paracetamol",           "category": "Analgesic/Antipyretic",  "typical_dose": "650 mg"},
    "crocin":        {"generic": "Paracetamol",           "category": "Analgesic/Antipyretic",  "typical_dose": "500 mg"},
    "calpol":        {"generic": "Paracetamol",           "category": "Analgesic/Antipyretic",  "typical_dose": "500 mg"},
    "paracetamol":   {"generic": "Paracetamol",           "category": "Analgesic/Antipyretic",  "typical_dose": "500 mg"},
    "combiflam":     {"generic": "Ibuprofen + Paracetamol","category": "Analgesic/Anti-inflammatory", "typical_dose": "400 mg + 325 mg"},
    "brufen":        {"generic": "Ibuprofen",              "category": "NSAID",                  "typical_dose": "400 mg"},
    "ibuprofen":     {"generic": "Ibuprofen",              "category": "NSAID",                  "typical_dose": "400 mg"},
    "voveran":       {"generic": "Diclofenac",             "category": "NSAID",                  "typical_dose": "50 mg"},
    "diclofenac":    {"generic": "Diclofenac",             "category": "NSAID",                  "typical_dose": "50 mg"},
    "nimesulide":    {"generic": "Nimesulide",             "category": "NSAID",                  "typical_dose": "100 mg"},
    "nimulid":       {"generic": "Nimesulide",             "category": "NSAID",                  "typical_dose": "100 mg"},

    # ── Antibiotics ───────────────────────────────────────────
    "azithromycin":  {"generic": "Azithromycin",           "category": "Antibiotic",             "typical_dose": "500 mg"},
    "azithral":      {"generic": "Azithromycin",           "category": "Antibiotic",             "typical_dose": "500 mg"},
    "zithromax":     {"generic": "Azithromycin",           "category": "Antibiotic",             "typical_dose": "500 mg"},
    "amoxicillin":   {"generic": "Amoxicillin",            "category": "Antibiotic",             "typical_dose": "500 mg"},
    "mox":           {"generic": "Amoxicillin",            "category": "Antibiotic",             "typical_dose": "500 mg"},
    "augmentin":     {"generic": "Amoxicillin + Clavulanate","category": "Antibiotic",           "typical_dose": "625 mg"},
    "ofloxacin":     {"generic": "Ofloxacin",              "category": "Antibiotic",             "typical_dose": "200 mg"},
    "ornidazole":    {"generic": "Ornidazole",             "category": "Antibiotic",             "typical_dose": "500 mg"},
    "oflox oz":      {"generic": "Ofloxacin + Ornidazole", "category": "Antibiotic",             "typical_dose": "200 mg + 500 mg"},
    "norflox tz":    {"generic": "Norfloxacin + Tinidazole","category": "Antibiotic",            "typical_dose": "400 mg + 600 mg"},
    "ciprofloxacin": {"generic": "Ciprofloxacin",          "category": "Antibiotic",             "typical_dose": "500 mg"},
    "cifran":        {"generic": "Ciprofloxacin",          "category": "Antibiotic",             "typical_dose": "500 mg"},
    "metronidazole": {"generic": "Metronidazole",          "category": "Antibiotic",             "typical_dose": "400 mg"},
    "flagyl":        {"generic": "Metronidazole",          "category": "Antibiotic",             "typical_dose": "400 mg"},
    "doxycycline":   {"generic": "Doxycycline",            "category": "Antibiotic",             "typical_dose": "100 mg"},
    "vibramycin":    {"generic": "Doxycycline",            "category": "Antibiotic",             "typical_dose": "100 mg"},
    "cetirizine":    {"generic": "Cetirizine",             "category": "Antihistamine",          "typical_dose": "10 mg"},
    "cetzine":       {"generic": "Cetirizine",             "category": "Antihistamine",          "typical_dose": "10 mg"},

    # ── GI / Antacids ─────────────────────────────────────────
    "pantoprazole":  {"generic": "Pantoprazole",           "category": "PPI",                    "typical_dose": "40 mg"},
    "pan":           {"generic": "Pantoprazole",           "category": "PPI",                    "typical_dose": "40 mg"},
    "pantocid":      {"generic": "Pantoprazole",           "category": "PPI",                    "typical_dose": "40 mg"},
    "omeprazole":    {"generic": "Omeprazole",             "category": "PPI",                    "typical_dose": "20 mg"},
    "omez":          {"generic": "Omeprazole",             "category": "PPI",                    "typical_dose": "20 mg"},
    "ranitidine":    {"generic": "Ranitidine",             "category": "H2 Blocker",             "typical_dose": "150 mg"},
    "rantac":        {"generic": "Ranitidine",             "category": "H2 Blocker",             "typical_dose": "150 mg"},
    "ondansetron":   {"generic": "Ondansetron",            "category": "Antiemetic",             "typical_dose": "4 mg"},
    "emeset":        {"generic": "Ondansetron",            "category": "Antiemetic",             "typical_dose": "4 mg"},
    "ondem":         {"generic": "Ondansetron",            "category": "Antiemetic",             "typical_dose": "4 mg"},
    "domperidone":   {"generic": "Domperidone",            "category": "Antiemetic",             "typical_dose": "10 mg"},
    "domstal":       {"generic": "Domperidone",            "category": "Antiemetic",             "typical_dose": "10 mg"},
    "metoclopramide":{"generic": "Metoclopramide",         "category": "Antiemetic",             "typical_dose": "10 mg"},
    "perinorm":      {"generic": "Metoclopramide",         "category": "Antiemetic",             "typical_dose": "10 mg"},
    "racecadotril":  {"generic": "Racecadotril",           "category": "Antidiarrheal",          "typical_dose": "100 mg"},

    # ── Respiratory ───────────────────────────────────────────
    "salbutamol":    {"generic": "Salbutamol",             "category": "Bronchodilator",         "typical_dose": "2 puffs"},
    "asthalin":      {"generic": "Salbutamol",             "category": "Bronchodilator",         "typical_dose": "2 puffs"},
    "levolin":       {"generic": "Levosalbutamol",         "category": "Bronchodilator",         "typical_dose": "2 puffs"},
    "budesonide":    {"generic": "Budesonide",             "category": "Inhaled Corticosteroid", "typical_dose": "1 puff"},
    "budecort":      {"generic": "Budesonide",             "category": "Inhaled Corticosteroid", "typical_dose": "1 puff"},
    "montelukast":   {"generic": "Montelukast",            "category": "Leukotriene Antagonist", "typical_dose": "10 mg"},
    "montair":       {"generic": "Montelukast",            "category": "Leukotriene Antagonist", "typical_dose": "10 mg"},
    "telekast":      {"generic": "Montelukast",            "category": "Leukotriene Antagonist", "typical_dose": "10 mg"},
    "dextromethorphan":{"generic": "Dextromethorphan",     "category": "Cough Suppressant",      "typical_dose": "10 mg"},
    "benadryl":      {"generic": "Diphenhydramine",        "category": "Antihistamine/Cough",    "typical_dose": "10 ml"},
    "alex":          {"generic": "Chlorpheniramine + DM",  "category": "Cough Syrup",            "typical_dose": "10 ml"},

    # ── Diabetes ─────────────────────────────────────────────
    "metformin":     {"generic": "Metformin",              "category": "Antidiabetic",           "typical_dose": "500 mg"},
    "glycomet":      {"generic": "Metformin",              "category": "Antidiabetic",           "typical_dose": "500 mg"},
    "glucophage":    {"generic": "Metformin",              "category": "Antidiabetic",           "typical_dose": "500 mg"},
    "glimepiride":   {"generic": "Glimepiride",            "category": "Antidiabetic",           "typical_dose": "2 mg"},
    "amaryl":        {"generic": "Glimepiride",            "category": "Antidiabetic",           "typical_dose": "2 mg"},
    "glipizide":     {"generic": "Glipizide",              "category": "Antidiabetic",           "typical_dose": "5 mg"},
    "voglibose":     {"generic": "Voglibose",              "category": "Antidiabetic",           "typical_dose": "0.2 mg"},

    # ── Cardiovascular / Hypertension ────────────────────────
    "amlodipine":    {"generic": "Amlodipine",             "category": "Calcium Channel Blocker","typical_dose": "5 mg"},
    "stamlo":        {"generic": "Amlodipine",             "category": "Calcium Channel Blocker","typical_dose": "5 mg"},
    "atenolol":      {"generic": "Atenolol",               "category": "Beta Blocker",           "typical_dose": "50 mg"},
    "tenormin":      {"generic": "Atenolol",               "category": "Beta Blocker",           "typical_dose": "50 mg"},
    "losartan":      {"generic": "Losartan",               "category": "ARB",                    "typical_dose": "50 mg"},
    "losar":         {"generic": "Losartan",               "category": "ARB",                    "typical_dose": "50 mg"},
    "telmisartan":   {"generic": "Telmisartan",            "category": "ARB",                    "typical_dose": "40 mg"},
    "telma":         {"generic": "Telmisartan",            "category": "ARB",                    "typical_dose": "40 mg"},
    "ramipril":      {"generic": "Ramipril",               "category": "ACE Inhibitor",          "typical_dose": "5 mg"},

    # ── Urology ──────────────────────────────────────────────
    "tamsulosin":    {"generic": "Tamsulosin",             "category": "Alpha Blocker",          "typical_dose": "0.4 mg"},
    "urimax":        {"generic": "Tamsulosin",             "category": "Alpha Blocker",          "typical_dose": "0.4 mg"},
    "nitrofurantoin":{"generic": "Nitrofurantoin",         "category": "Urinary Antibiotic",     "typical_dose": "100 mg"},
    "macrobid":      {"generic": "Nitrofurantoin",         "category": "Urinary Antibiotic",     "typical_dose": "100 mg"},

    # ── Vitamins / Supplements ───────────────────────────────
    "zinc":          {"generic": "Zinc Sulfate",           "category": "Supplement",             "typical_dose": "20 mg"},
    "zincovit":      {"generic": "Zinc + Vitamins",        "category": "Supplement",             "typical_dose": "1 tablet"},
    "becosules":     {"generic": "Vitamin B Complex",      "category": "Supplement",             "typical_dose": "1 capsule"},
    "limcee":        {"generic": "Vitamin C",              "category": "Supplement",             "typical_dose": "500 mg"},
    "vitamin c":     {"generic": "Ascorbic Acid",          "category": "Supplement",             "typical_dose": "500 mg"},
    "vitamin d":     {"generic": "Cholecalciferol",        "category": "Supplement",             "typical_dose": "60000 IU"},
    "calcirol":      {"generic": "Vitamin D3",             "category": "Supplement",             "typical_dose": "60000 IU"},
    "shelcal":       {"generic": "Calcium + Vitamin D3",   "category": "Supplement",             "typical_dose": "500 mg"},

    # ── ORS / Fluids ─────────────────────────────────────────
    "ors":           {"generic": "Oral Rehydration Salts", "category": "Rehydration",            "typical_dose": "1 sachet in 200ml water"},
    "electral":      {"generic": "ORS",                   "category": "Rehydration",            "typical_dose": "1 sachet"},
    "pedialyte":     {"generic": "ORS",                   "category": "Rehydration",            "typical_dose": "1 sachet"},
}

# All brand/generic names as a flat lookup set (lowercase)
ALL_MEDICINE_NAMES = set(INDIAN_MEDICINE_DB.keys())

def lookup_medicine(name: str) -> dict | None:
    """Exact lookup by brand or generic name (case-insensitive)."""
    return INDIAN_MEDICINE_DB.get(name.lower().strip())


def fuzzy_lookup(name: str, threshold: int = 80) -> tuple[str, dict] | None:
    """
    Fuzzy match a medicine name against the database.
    Returns (matched_name, info_dict) or None if no match above threshold.
    """
    from rapidfuzz import process, fuzz
    result = process.extractOne(
        name.lower().strip(),
        ALL_MEDICINE_NAMES,
        scorer=fuzz.WRatio,
        score_cutoff=threshold
    )
    if result:
        matched_name = result[0]
        return matched_name, INDIAN_MEDICINE_DB[matched_name]
    return None
