"""
pharmacy/kb_seed.py
--------------------
One-time (idempotent) seeder for the Pharmacy Intelligence knowledge base.
All data is India-focused: common Indian generics, brands, and diseases
seen in Indian primary/secondary care settings.

Call seed_knowledge_base(conn) after init_database() in server startup.
Uses INSERT OR IGNORE everywhere — safe to call multiple times.
"""

import sqlite3
import logging

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 1. SYMPTOMS CATALOGUE
# ---------------------------------------------------------------------------
# Each entry: (canonical_name, aliases_comma_sep)
SYMPTOMS: list[tuple[str, str]] = [
    # General
    ("fever",           "temperature,pyrexia,high fever,mild fever,low grade fever"),
    ("chills",          "rigors,shivering,feeling cold"),
    ("fatigue",         "tiredness,exhaustion,lethargy,weakness,lassitude"),
    ("weight loss",     "losing weight,unexplained weight loss"),
    ("weight gain",     "gaining weight,obesity"),
    ("night sweats",    "sweating at night,nocturnal sweating"),
    ("loss of appetite","anorexia,not eating,poor appetite"),
    ("pallor",          "pale,anaemic look,whitish"),
    # Respiratory
    ("cough",           "coughing,dry cough,wet cough,chronic cough,productive cough"),
    ("breathlessness",  "shortness of breath,dyspnea,difficulty breathing,breathless"),
    ("wheezing",        "wheeze,whistling breath"),
    ("chest tightness", "tight chest,chest heaviness,chest pressure"),
    ("chest pain",      "chest discomfort,thoracic pain"),
    ("blood in sputum", "haemoptysis,coughing blood,bloody sputum"),
    ("runny nose",      "rhinorrhea,nasal discharge,watery nose"),
    ("nasal congestion","stuffy nose,blocked nose,congestion"),
    ("sneezing",        "frequent sneezing,sneezes"),
    ("sore throat",     "throat pain,painful throat,pharyngeal pain"),
    ("difficulty swallowing", "dysphagia,odynophagia"),
    # Gastrointestinal
    ("nausea",          "feeling sick,queasiness,sick feeling"),
    ("vomiting",        "vomit,throwing up,emesis"),
    ("diarrhoea",       "diarrhea,loose stools,watery stools,frequent stools"),
    ("constipation",    "hard stools,difficulty passing stool,no bowel movement"),
    ("abdominal pain",  "stomach pain,belly pain,tummy pain,abdominal cramps"),
    ("heartburn",       "acidity,acid reflux,chest burn,regurgitation"),
    ("bloating",        "abdominal distension,gas,flatulence,burping,belching"),
    ("blood in stool",  "haematochezia,rectal bleeding,bloody stool"),
    ("jaundice",        "yellowing,yellow eyes,yellow skin,icterus"),
    # Urinary
    ("burning urination","dysuria,pain while urinating,painful urination"),
    ("frequent urination","polyuria,urinary frequency,passing urine often"),
    ("blood in urine",  "haematuria,red urine,pink urine"),
    ("pelvic pain",     "lower abdominal pain,suprapubic pain"),
    ("flank pain",      "loin pain,kidney pain,back pain on side"),
    # Neurological
    ("headache",        "head pain,head ache,cephalgia"),
    ("severe headache", "migraine,throbbing headache,intense headache"),
    ("dizziness",       "light-headedness,feeling dizzy,giddiness"),
    ("vertigo",         "spinning sensation,room spinning,loss of balance"),
    ("seizure",         "fits,convulsions,epileptic episode"),
    ("jerking movements","twitching,myoclonus"),
    ("loss of consciousness","fainting,syncope,blackout"),
    ("tingling",        "pins and needles,paraesthesia"),
    ("numbness",        "numbness in hands,numbness in feet,loss of sensation"),
    ("memory problems", "forgetfulness,confusion,cognitive decline"),
    # Eyes/Ears
    ("red eye",         "pink eye,conjunctival redness,bloodshot eye"),
    ("eye discharge",   "eye pus,sticky eye,watery eye discharge"),
    ("itching eyes",    "eye itch,eye pruritus"),
    ("ear pain",        "otalgia,earache"),
    ("ear discharge",   "otorrhoea,ear pus,ear draining"),
    ("hearing loss",    "deafness,reduced hearing"),
    # Skin
    ("rash",            "skin rash,eruption,exanthem"),
    ("itching",         "pruritus,skin itch,itchiness"),
    ("hives",           "urticaria,welts,wheals"),
    ("dry skin",        "xerosis,scaly skin"),
    ("redness",         "erythema,skin redness"),
    ("scaling",         "peeling skin,flaking,desquamation"),
    ("swelling",        "oedema,puffiness,inflammation"),
    ("wound",           "cut,laceration,sore,ulcer"),
    # Musculoskeletal
    ("joint pain",      "arthralgia,joint ache,pain in joints"),
    ("back pain",       "lower back pain,lumbar pain,backache,lumbago"),
    ("muscle pain",     "myalgia,muscle ache,body ache,body pain"),
    ("stiffness",       "joint stiffness,morning stiffness,rigidity"),
    ("muscle weakness", "proximal weakness,leg weakness,arm weakness"),
    ("bone pain",       "ossalgia,pain in bones"),
    # Cardiovascular
    ("palpitations",    "racing heart,irregular heartbeat,heart pounding,fast heartbeat"),
    ("high blood pressure","hypertension,elevated BP"),
    ("chest pain",      "angina,cardiac pain,heart pain"),
    # Endocrine/Metabolic
    ("excessive thirst","polydipsia,drinking lots of water,always thirsty"),
    ("high cholesterol","hypercholesterolaemia,raised lipids"),
    ("cold intolerance","feeling cold all time,sensitivity to cold"),
    ("hair loss",       "alopecia,thinning hair,hair fall"),
    # Psychiatric
    ("anxiety",         "anxious,nervousness,panic,worried,restlessness"),
    ("depression",      "depressed,sadness,hopelessness,low mood"),
    ("insomnia",        "sleeplessness,trouble sleeping,difficulty sleeping,sleep disturbance"),
    # Reproductive
    ("menstrual pain",  "dysmenorrhoea,period pain,painful periods,cramps"),
    # Infections
    ("pus",             "abscess,discharge,purulent"),
    ("worms in stool",  "intestinal worms,parasites"),
    ("itching anus",    "perianal itch,anal pruritus"),
    # Eye
    ("light sensitivity","photophobia,sensitivity to light"),
    ("blurred vision",  "blurry vision,vision changes,poor vision"),
    # Facial
    ("facial pain",     "sinus pain,cheek pain,face ache"),
    ("post-nasal drip", "mucus in throat,catarrh"),
]

# ---------------------------------------------------------------------------
# 2. DISEASES CATALOGUE
# ---------------------------------------------------------------------------
# Each entry: (name, description, icd10_code)
DISEASES: list[tuple[str, str, str]] = [
    ("Common Cold",         "Viral upper respiratory tract infection",          "J00"),
    ("Influenza",           "Seasonal flu caused by influenza virus",            "J11"),
    ("Pneumonia",           "Infection of the lung parenchyma",                  "J18"),
    ("Asthma",              "Chronic airway inflammation with bronchospasm",     "J45"),
    ("COPD",                "Chronic obstructive pulmonary disease",             "J44"),
    ("Tuberculosis",        "Mycobacterium tuberculosis lung infection",         "A15"),
    ("Gastroenteritis",     "Infection/inflammation of stomach and intestines",  "A09"),
    ("GERD",                "Gastroesophageal reflux disease / acid reflux",     "K21"),
    ("Peptic Ulcer",        "Ulcer in stomach or duodenum",                     "K27"),
    ("Typhoid Fever",       "Salmonella typhi infection",                        "A01"),
    ("Malaria",             "Plasmodium parasite infection via mosquito",        "B54"),
    ("Dengue Fever",        "Dengue virus infection via Aedes mosquito",         "A90"),
    ("COVID-19",            "SARS-CoV-2 viral infection",                        "U07.1"),
    ("Hypertension",        "Persistently elevated blood pressure",              "I10"),
    ("Type 2 Diabetes",     "Insulin resistance and hyperglycaemia",             "E11"),
    ("Hypothyroidism",      "Underactive thyroid gland",                         "E03.9"),
    ("Iron Deficiency Anaemia", "Anaemia due to insufficient iron",             "D50"),
    ("Vitamin B12 Deficiency",  "Deficiency of cobalamin",                       "E53.8"),
    ("Vitamin D Deficiency",    "Deficiency of cholecalciferol",                 "E55.9"),
    ("UTI",                 "Urinary tract infection",                           "N39.0"),
    ("Kidney Stones",       "Nephrolithiasis — renal calculi",                   "N20"),
    ("Migraine",            "Episodic severe headache with aura",                "G43"),
    ("Epilepsy",            "Recurrent seizure disorder",                        "G40"),
    ("Anxiety Disorder",    "Generalised anxiety or panic disorder",             "F41"),
    ("Depression",          "Major depressive disorder",                         "F32"),
    ("Arthritis",           "Joint inflammation (OA or RA)",                     "M13"),
    ("Gout",                "Uric acid crystal deposition in joints",            "M10"),
    ("Back Pain",           "Non-specific lumbar pain or muscle spasm",          "M54"),
    ("Osteoporosis",        "Reduced bone density with fracture risk",           "M81"),
    ("Eczema",              "Atopic dermatitis / chronic skin inflammation",     "L20"),
    ("Fungal Skin Infection","Dermatophytosis / tinea / candidiasis",            "B35"),
    ("Scabies",             "Sarcoptes scabiei mite infestation",                "B86"),
    ("Psoriasis",           "Chronic autoimmune skin plaques",                   "L40"),
    ("Otitis Media",        "Middle ear infection",                              "H66"),
    ("Sinusitis",           "Inflammation of the paranasal sinuses",             "J32"),
    ("Pharyngitis",         "Throat infection / tonsillitis",                    "J02"),
    ("Conjunctivitis",      "Eye infection / pink eye",                          "H10"),
    ("Chickenpox",          "Varicella zoster virus infection",                  "B01"),
    ("Measles",             "Paramyxovirus / Rubeola infection",                 "B05"),
    ("Worm Infestation",    "Intestinal helminthiasis",                          "B82"),
    ("Febrile Seizure",     "Seizure triggered by fever in children",            "R56.0"),
    ("Dyslipidaemia",       "Abnormal blood lipid levels",                       "E78"),
    ("Heart Failure",       "Inability of heart to pump adequately",             "I50"),
    ("Hepatitis A",         "HAV liver infection — waterborne",                  "B15"),
    ("Hepatitis B",         "HBV liver infection — blood/sexual",                "B16"),
    ("Diarrhoea",           "Acute non-specific diarrhoea",                      "A09.9"),
    ("Food Poisoning",      "Foodborne illness from toxins/bacteria",            "A05"),
    ("Urticaria",           "Allergic hives / acute urticaria",                  "L50"),
    ("Allergic Rhinitis",   "Nasal allergy to pollen / dust / mites",            "J30"),
    ("Vertigo",             "Benign paroxysmal positional vertigo / Meniere's",  "H81"),
    ("Insomnia",            "Chronic or acute sleep disorder",                   "G47.0"),
    ("Dyslipidaemia",       "High cholesterol / triglycerides",                  "E78.5"),
    ("Dysmenorrhoea",       "Painful menstruation",                              "N94.4"),
    ("Dengue Fever",        "Dengue with warning signs",                         "A91"),
]

# Deduplicate by name (keep first occurrence)
seen_disease_names: set[str] = set()
_dedup_diseases: list[tuple[str, str, str]] = []
for _d in DISEASES:
    if _d[0] not in seen_disease_names:
        seen_disease_names.add(_d[0])
        _dedup_diseases.append(_d)
DISEASES = _dedup_diseases

# ---------------------------------------------------------------------------
# 3. SYMPTOM → DISEASE WEIGHTS
# ---------------------------------------------------------------------------
# Each entry: (symptom_name, disease_name, weight 0.0–1.0)
# Weight = how strongly this symptom indicates this disease
SYMPTOM_DISEASE_WEIGHTS: list[tuple[str, str, float]] = [
    # Common Cold
    ("runny nose",          "Common Cold",     0.90),
    ("sneezing",            "Common Cold",     0.80),
    ("sore throat",         "Common Cold",     0.70),
    ("cough",               "Common Cold",     0.60),
    ("nasal congestion",    "Common Cold",     0.80),
    ("fever",               "Common Cold",     0.35),
    ("headache",            "Common Cold",     0.30),
    # Influenza
    ("fever",               "Influenza",       0.85),
    ("muscle pain",         "Influenza",       0.80),
    ("fatigue",             "Influenza",       0.70),
    ("headache",            "Influenza",       0.65),
    ("cough",               "Influenza",       0.55),
    ("sore throat",         "Influenza",       0.40),
    # Pneumonia
    ("cough",               "Pneumonia",       0.75),
    ("fever",               "Pneumonia",       0.80),
    ("breathlessness",      "Pneumonia",       0.80),
    ("chest pain",          "Pneumonia",       0.60),
    ("fatigue",             "Pneumonia",       0.50),
    # Asthma
    ("wheezing",            "Asthma",          0.95),
    ("breathlessness",      "Asthma",          0.85),
    ("cough",               "Asthma",          0.60),
    ("chest tightness",     "Asthma",          0.75),
    # COPD
    ("breathlessness",      "COPD",            0.85),
    ("cough",               "COPD",            0.75),
    ("wheezing",            "COPD",            0.65),
    ("chest tightness",     "COPD",            0.50),
    # Tuberculosis
    ("cough",               "Tuberculosis",    0.70),
    ("blood in sputum",     "Tuberculosis",    0.92),
    ("night sweats",        "Tuberculosis",    0.85),
    ("weight loss",         "Tuberculosis",    0.75),
    ("fever",               "Tuberculosis",    0.55),
    ("fatigue",             "Tuberculosis",    0.50),
    # Gastroenteritis
    ("diarrhoea",           "Gastroenteritis", 0.90),
    ("vomiting",            "Gastroenteritis", 0.80),
    ("nausea",              "Gastroenteritis", 0.75),
    ("abdominal pain",      "Gastroenteritis", 0.65),
    ("fever",               "Gastroenteritis", 0.40),
    # GERD
    ("heartburn",           "GERD",            0.95),
    ("bloating",            "GERD",            0.65),
    ("nausea",              "GERD",            0.40),
    ("chest pain",          "GERD",            0.45),
    # Peptic Ulcer
    ("abdominal pain",      "Peptic Ulcer",    0.80),
    ("heartburn",           "Peptic Ulcer",    0.60),
    ("nausea",              "Peptic Ulcer",    0.50),
    ("blood in stool",      "Peptic Ulcer",    0.70),
    ("vomiting",            "Peptic Ulcer",    0.40),
    # Typhoid Fever
    ("fever",               "Typhoid Fever",   0.85),
    ("abdominal pain",      "Typhoid Fever",   0.70),
    ("headache",            "Typhoid Fever",   0.50),
    ("constipation",        "Typhoid Fever",   0.50),
    ("fatigue",             "Typhoid Fever",   0.60),
    # Malaria
    ("fever",               "Malaria",         0.88),
    ("chills",              "Malaria",         0.92),
    ("headache",            "Malaria",         0.65),
    ("muscle pain",         "Malaria",         0.55),
    ("nausea",              "Malaria",         0.45),
    # Dengue Fever
    ("fever",               "Dengue Fever",    0.85),
    ("severe headache",     "Dengue Fever",    0.75),
    ("muscle pain",         "Dengue Fever",    0.80),
    ("rash",                "Dengue Fever",    0.70),
    ("joint pain",          "Dengue Fever",    0.75),
    # COVID-19
    ("fever",               "COVID-19",        0.75),
    ("cough",               "COVID-19",        0.80),
    ("fatigue",             "COVID-19",        0.65),
    ("breathlessness",      "COVID-19",        0.70),
    ("loss of appetite",    "COVID-19",        0.50),
    # Hypertension
    ("headache",            "Hypertension",    0.40),
    ("dizziness",           "Hypertension",    0.45),
    ("high blood pressure", "Hypertension",    0.98),
    ("palpitations",        "Hypertension",    0.35),
    ("blurred vision",      "Hypertension",    0.35),
    # Type 2 Diabetes
    ("excessive thirst",    "Type 2 Diabetes", 0.88),
    ("frequent urination",  "Type 2 Diabetes", 0.85),
    ("fatigue",             "Type 2 Diabetes", 0.55),
    ("blurred vision",      "Type 2 Diabetes", 0.55),
    ("weight loss",         "Type 2 Diabetes", 0.45),
    # Hypothyroidism
    ("fatigue",             "Hypothyroidism",  0.65),
    ("weight gain",         "Hypothyroidism",  0.75),
    ("cold intolerance",    "Hypothyroidism",  0.75),
    ("constipation",        "Hypothyroidism",  0.50),
    ("hair loss",           "Hypothyroidism",  0.65),
    ("depression",          "Hypothyroidism",  0.40),
    # Iron Deficiency Anaemia
    ("fatigue",             "Iron Deficiency Anaemia", 0.70),
    ("pallor",              "Iron Deficiency Anaemia", 0.85),
    ("breathlessness",      "Iron Deficiency Anaemia", 0.55),
    ("dizziness",           "Iron Deficiency Anaemia", 0.45),
    ("palpitations",        "Iron Deficiency Anaemia", 0.45),
    # Vitamin B12 Deficiency
    ("fatigue",             "Vitamin B12 Deficiency",  0.55),
    ("tingling",            "Vitamin B12 Deficiency",  0.82),
    ("numbness",            "Vitamin B12 Deficiency",  0.78),
    ("muscle weakness",     "Vitamin B12 Deficiency",  0.45),
    ("memory problems",     "Vitamin B12 Deficiency",  0.50),
    # Vitamin D Deficiency
    ("bone pain",           "Vitamin D Deficiency",    0.75),
    ("muscle weakness",     "Vitamin D Deficiency",    0.65),
    ("fatigue",             "Vitamin D Deficiency",    0.45),
    ("back pain",           "Vitamin D Deficiency",    0.35),
    # UTI
    ("burning urination",   "UTI",             0.95),
    ("frequent urination",  "UTI",             0.85),
    ("pelvic pain",         "UTI",             0.65),
    ("blood in urine",      "UTI",             0.70),
    ("fever",               "UTI",             0.40),
    # Kidney Stones
    ("flank pain",          "Kidney Stones",   0.90),
    ("blood in urine",      "Kidney Stones",   0.75),
    ("nausea",              "Kidney Stones",   0.55),
    ("vomiting",            "Kidney Stones",   0.45),
    ("frequent urination",  "Kidney Stones",   0.50),
    # Migraine
    ("severe headache",     "Migraine",        0.92),
    ("nausea",              "Migraine",        0.65),
    ("vomiting",            "Migraine",        0.55),
    ("light sensitivity",   "Migraine",        0.75),
    # Epilepsy
    ("seizure",             "Epilepsy",        0.96),
    ("jerking movements",   "Epilepsy",        0.90),
    ("loss of consciousness","Epilepsy",        0.72),
    # Anxiety Disorder
    ("anxiety",             "Anxiety Disorder",0.92),
    ("palpitations",        "Anxiety Disorder",0.65),
    ("insomnia",            "Anxiety Disorder",0.55),
    ("fatigue",             "Anxiety Disorder",0.40),
    # Depression
    ("depression",          "Depression",      0.92),
    ("fatigue",             "Depression",      0.55),
    ("insomnia",            "Depression",      0.55),
    ("loss of appetite",    "Depression",      0.60),
    # Arthritis
    ("joint pain",          "Arthritis",       0.88),
    ("stiffness",           "Arthritis",       0.75),
    ("swelling",            "Arthritis",       0.55),
    # Gout
    ("joint pain",          "Gout",            0.78),
    ("swelling",            "Gout",            0.65),
    ("redness",             "Gout",            0.65),
    ("fever",               "Gout",            0.30),
    # Back Pain
    ("back pain",           "Back Pain",       0.96),
    ("stiffness",           "Back Pain",       0.50),
    ("muscle pain",         "Back Pain",       0.55),
    # Osteoporosis
    ("bone pain",           "Osteoporosis",    0.72),
    ("back pain",           "Osteoporosis",    0.50),
    ("muscle weakness",     "Osteoporosis",    0.35),
    # Eczema
    ("itching",             "Eczema",          0.85),
    ("rash",                "Eczema",          0.75),
    ("dry skin",            "Eczema",          0.75),
    ("redness",             "Eczema",          0.55),
    # Fungal Skin Infection
    ("itching",             "Fungal Skin Infection", 0.75),
    ("rash",                "Fungal Skin Infection", 0.65),
    ("scaling",             "Fungal Skin Infection", 0.80),
    ("redness",             "Fungal Skin Infection", 0.55),
    # Scabies
    ("itching",             "Scabies",         0.92),
    ("rash",                "Scabies",         0.75),
    # Psoriasis
    ("scaling",             "Psoriasis",       0.85),
    ("rash",                "Psoriasis",       0.70),
    ("itching",             "Psoriasis",       0.65),
    # Otitis Media
    ("ear pain",            "Otitis Media",    0.95),
    ("ear discharge",       "Otitis Media",    0.75),
    ("hearing loss",        "Otitis Media",    0.55),
    ("fever",               "Otitis Media",    0.40),
    # Sinusitis
    ("facial pain",         "Sinusitis",       0.75),
    ("nasal congestion",    "Sinusitis",       0.75),
    ("headache",            "Sinusitis",       0.55),
    ("post-nasal drip",     "Sinusitis",       0.70),
    ("fever",               "Sinusitis",       0.35),
    # Pharyngitis
    ("sore throat",         "Pharyngitis",     0.95),
    ("difficulty swallowing","Pharyngitis",    0.75),
    ("fever",               "Pharyngitis",     0.45),
    # Conjunctivitis
    ("red eye",             "Conjunctivitis",  0.92),
    ("eye discharge",       "Conjunctivitis",  0.88),
    ("itching eyes",        "Conjunctivitis",  0.75),
    # Chickenpox
    ("rash",                "Chickenpox",      0.80),
    ("itching",             "Chickenpox",      0.70),
    ("fever",               "Chickenpox",      0.60),
    # Measles
    ("rash",                "Measles",         0.85),
    ("fever",               "Measles",         0.75),
    ("cough",               "Measles",         0.50),
    # Worm Infestation
    ("itching anus",        "Worm Infestation",0.92),
    ("abdominal pain",      "Worm Infestation",0.55),
    ("loss of appetite",    "Worm Infestation",0.50),
    ("weight loss",         "Worm Infestation",0.40),
    ("worms in stool",      "Worm Infestation",0.98),
    # Febrile Seizure
    ("fever",               "Febrile Seizure", 0.75),
    ("seizure",             "Febrile Seizure", 0.90),
    # Dyslipidaemia
    ("high cholesterol",    "Dyslipidaemia",   0.96),
    ("fatigue",             "Dyslipidaemia",   0.30),
    # Heart Failure
    ("breathlessness",      "Heart Failure",   0.80),
    ("swelling",            "Heart Failure",   0.75),
    ("fatigue",             "Heart Failure",   0.65),
    ("palpitations",        "Heart Failure",   0.55),
    # Hepatitis A
    ("jaundice",            "Hepatitis A",     0.88),
    ("nausea",              "Hepatitis A",     0.65),
    ("abdominal pain",      "Hepatitis A",     0.60),
    ("fever",               "Hepatitis A",     0.55),
    ("loss of appetite",    "Hepatitis A",     0.65),
    # Hepatitis B
    ("jaundice",            "Hepatitis B",     0.85),
    ("fatigue",             "Hepatitis B",     0.65),
    ("abdominal pain",      "Hepatitis B",     0.55),
    # Diarrhoea
    ("diarrhoea",           "Diarrhoea",       0.96),
    ("nausea",              "Diarrhoea",       0.50),
    ("abdominal pain",      "Diarrhoea",       0.55),
    # Food Poisoning
    ("vomiting",            "Food Poisoning",  0.85),
    ("nausea",              "Food Poisoning",  0.80),
    ("diarrhoea",           "Food Poisoning",  0.75),
    ("abdominal pain",      "Food Poisoning",  0.60),
    # Urticaria
    ("hives",               "Urticaria",       0.96),
    ("itching",             "Urticaria",       0.78),
    ("rash",                "Urticaria",       0.60),
    # Allergic Rhinitis
    ("sneezing",            "Allergic Rhinitis",0.88),
    ("runny nose",          "Allergic Rhinitis",0.85),
    ("nasal congestion",    "Allergic Rhinitis",0.75),
    ("itching eyes",        "Allergic Rhinitis",0.65),
    # Vertigo
    ("vertigo",             "Vertigo",         0.95),
    ("dizziness",           "Vertigo",         0.85),
    ("nausea",              "Vertigo",         0.45),
    # Insomnia
    ("insomnia",            "Insomnia",        0.97),
    ("fatigue",             "Insomnia",        0.50),
    # Dysmenorrhoea
    ("menstrual pain",      "Dysmenorrhoea",   0.97),
    ("abdominal pain",      "Dysmenorrhoea",   0.55),
    ("back pain",           "Dysmenorrhoea",   0.40),
]

# ---------------------------------------------------------------------------
# 4. MEDICINES CATALOGUE (India-focused)
# ---------------------------------------------------------------------------
# Each entry: (generic_name, brand_names_comma_sep, drug_class, form, otc:int)
MEDICINES: list[tuple[str, str, str, str, int]] = [
    # Analgesics / Antipyretics
    ("Paracetamol",           "Crocin,Dolo 650,Calpol,Fepanil",          "Analgesic/Antipyretic",  "tablet/syrup",  1),
    ("Ibuprofen",             "Brufen,Combiflam,Advil",                   "NSAID",                  "tablet",        1),
    ("Diclofenac",            "Voveran,Zerodol,Voltaren",                 "NSAID",                  "tablet/gel",    0),
    ("Mefenamic Acid",        "Meftal-Spas,Ponstan,Meftal",               "NSAID",                  "tablet",        0),
    ("Naproxen",              "Naprosyn,Anaprox",                         "NSAID",                  "tablet",        1),
    ("Tramadol",              "Tramazac,Contramal",                       "Opioid Analgesic",       "tablet",        0),
    # Antihistamines
    ("Cetirizine",            "Cetzine,Alerid,Cetriz",                    "Antihistamine",          "tablet/syrup",  1),
    ("Fexofenadine",          "Allegra,Altiva",                           "Antihistamine",          "tablet",        1),
    ("Loratadine",            "Lorfast,Alavert",                          "Antihistamine",          "tablet",        1),
    ("Chlorpheniramine",      "Avil,CTM",                                 "Antihistamine",          "tablet",        1),
    ("Promethazine",          "Phenergan",                                "Antihistamine/Antiemetic","tablet/syrup", 0),
    # Respiratory
    ("Salbutamol",            "Asthalin,Ventolin,Albuterol",              "Bronchodilator",         "inhaler/syrup", 0),
    ("Budesonide",            "Budecort,Pulmicort",                       "Inhaled Corticosteroid", "inhaler",       0),
    ("Montelukast",           "Montair,Singulair",                        "Leukotriene Antagonist", "tablet",        0),
    ("Ipratropium",           "Ipravent,Atrovent",                        "Anticholinergic Bronch", "inhaler",       0),
    ("Tiotropium",            "Tiova,Spiriva",                            "LAMA Bronchodilator",    "inhaler",       0),
    ("Formoterol+Budesonide", "Foracort,Symbicort",                       "ICS+LABA",               "inhaler",       0),
    ("Ambroxol",              "Mucosolvan,Ambrodil",                      "Mucolytic",              "tablet/syrup",  1),
    ("Guaifenesin",           "Benadryl Expectorant,Grilinctus",          "Expectorant",            "syrup",         1),
    ("Dextromethorphan",      "Benadryl DR,Tussin",                       "Antitussive",            "syrup",         1),
    ("Pseudoephedrine",       "Sudafed,Nasivion",                         "Decongestant",           "tablet/drops",  1),
    ("Xylometazoline",        "Otrivin,Sinarest",                         "Nasal Decongestant",     "nasal drops",   1),
    ("Mometasone Nasal",      "Nasonex,Mometasone",                       "Intranasal Steroid",     "nasal spray",   0),
    # Antibiotics
    ("Amoxicillin",           "Mox,Novamox,Amoxil",                       "Penicillin Antibiotic",  "capsule/syrup", 0),
    ("Amoxicillin+Clavulanate","Augmentin,Clavam",                        "Penicillin+BLI",         "tablet",        0),
    ("Azithromycin",          "Azee,Zithromax,Azifast",                   "Macrolide Antibiotic",   "tablet",        0),
    ("Ciprofloxacin",         "Ciplox,Ciprobid,Cipro",                    "Fluoroquinolone",        "tablet",        0),
    ("Levofloxacin",          "Levoflox,Levoquin",                        "Fluoroquinolone",        "tablet",        0),
    ("Doxycycline",           "Doxybact,Doxt",                            "Tetracycline",           "capsule",       0),
    ("Cefixime",              "Zifi,Taxim-O,Cefspan",                     "3rd Gen Cephalosporin",  "tablet/syrup",  0),
    ("Cefuroxime",            "Cefagen,Zinnat",                           "2nd Gen Cephalosporin",  "tablet",        0),
    ("Nitrofurantoin",        "Nitrofural,Macrobid",                      "Urinary Antibiotic",     "capsule",       0),
    ("Cotrimoxazole",         "Bactrim,Septran",                          "Sulfonamide+Trimethoprim","tablet",       0),
    ("Metronidazole",         "Flagyl,Metro",                             "Antiprotozoal/Antibiotic","tablet/syrup", 0),
    ("Erythromycin",          "Erythrocin,Althrocin",                     "Macrolide",              "tablet",        0),
    # Anti-TB (first-line DOTS)
    ("Rifampicin",            "Rimactane,Rifacin",                        "Anti-TB",                "capsule",       0),
    ("Isoniazid",             "INH,Isokin",                               "Anti-TB",                "tablet",        0),
    ("Pyrazinamide",          "Pyrazinamide",                             "Anti-TB",                "tablet",        0),
    ("Ethambutol",            "Myambutol,Combutol",                       "Anti-TB",                "tablet",        0),
    # Anti-malarial
    ("Artemether+Lumefantrine","Coartem,Lumether",                        "Anti-malarial",          "tablet",        0),
    ("Chloroquine",           "Lariago,Resochin",                         "Anti-malarial",          "tablet",        0),
    ("Primaquine",            "Primaquine",                               "Anti-malarial",          "tablet",        0),
    # Antivirals
    ("Oseltamivir",           "Tamiflu,Antiflu",                          "Antiviral (Flu)",        "capsule",       0),
    ("Acyclovir",             "Acivir,Zovirax",                           "Antiviral (HSV/VZV)",    "tablet/cream",  0),
    # Anti-fungal
    ("Clotrimazole",          "Candid,Clotrasone,Canesten",               "Topical Antifungal",     "cream/powder",  1),
    ("Fluconazole",           "Fluconac,Forcan,Diflucan",                 "Systemic Antifungal",    "tablet",        0),
    ("Terbinafine",           "Terbicip,Lamisil",                         "Antifungal",             "tablet/cream",  0),
    # Anti-parasitic
    ("Albendazole",           "Zentel,Albendazole",                       "Anthelmintic",           "tablet/syrup",  1),
    ("Mebendazole",           "Mebex,Vermox",                             "Anthelmintic",           "tablet",        1),
    ("Ivermectin",            "Ivermectin,Scabo",                         "Antiparasitic",          "tablet",        0),
    ("Permethrin",            "Scabper,Elimite",                          "Scabicide",              "cream",         0),
    # Gastrointestinal
    ("ORS",                   "Electral,Enerzal,Pedialyte",               "Oral Rehydration",       "sachet",        1),
    ("Pantoprazole",          "Pantop,Pan,Pantocid",                      "PPI",                    "tablet",        0),
    ("Omeprazole",            "Omez,Losec",                               "PPI",                    "capsule",       0),
    ("Ranitidine",            "Rantac,Zantac",                            "H2 Blocker",             "tablet",        1),
    ("Antacid",               "Digene,Gelusil,Maalox",                    "Antacid",                "suspension",    1),
    ("Ondansetron",           "Emeset,Emigo,Zofran",                      "Antiemetic",             "tablet/syrup",  0),
    ("Domperidone",           "Domstal,Motilium",                         "Prokinetic/Antiemetic",  "tablet/syrup",  0),
    ("Metoclopramide",        "Perinorm,Reglan",                          "Antiemetic",             "tablet",        0),
    ("Lactulose",             "Duphalac,Normolax",                        "Laxative",               "syrup",         1),
    ("Bisacodyl",             "Dulcolax,Laxbis",                          "Laxative",               "tablet/suppository",1),
    ("Ispaghula",             "Isabgol,Fybogel",                          "Laxative",               "powder",        1),
    ("Zinc Supplement",       "Zincovit,Zinconia",                        "Micronutrient",          "tablet/syrup",  1),
    # Cardiovascular
    ("Amlodipine",            "Amlovas,Amcard,Norvasc",                   "Calcium Channel Blocker","tablet",        0),
    ("Telmisartan",           "Telma,Telsartan,Micardis",                 "ARB",                    "tablet",        0),
    ("Losartan",              "Losartan,Cozaar",                          "ARB",                    "tablet",        0),
    ("Enalapril",             "Envas,Vasotec",                            "ACE Inhibitor",          "tablet",        0),
    ("Ramipril",              "Cardace,Altace",                           "ACE Inhibitor",          "tablet",        0),
    ("Atenolol",              "Aten,Tenormin",                            "Beta Blocker",           "tablet",        0),
    ("Metoprolol",            "Met-XL,Lopressor",                         "Beta Blocker",           "tablet",        0),
    ("Carvedilol",            "Carloc,Carvidon",                          "Alpha+Beta Blocker",     "tablet",        0),
    ("Furosemide",            "Lasix,Frusenex",                           "Loop Diuretic",          "tablet",        0),
    ("Spironolactone",        "Aldactone,Spiroctan",                      "Potassium-Sparing Diuretic","tablet",     0),
    ("Clopidogrel",           "Clopilet,Plavix",                          "Antiplatelet",           "tablet",        0),
    ("Aspirin",               "Aspirin,Ecosprin",                         "Antiplatelet/NSAID",     "tablet",        1),
    # Lipid-lowering
    ("Atorvastatin",          "Atorva,Lipitor,Storvas",                   "Statin",                 "tablet",        0),
    ("Rosuvastatin",          "Rozucor,Crestor,Rozavel",                  "Statin",                 "tablet",        0),
    ("Fenofibrate",           "Tricor,Lipicard",                          "Fibrate",                "capsule",       0),
    # Diabetes
    ("Metformin",             "Glycomet,Glucophage,Obimet",               "Biguanide",              "tablet",        0),
    ("Glipizide",             "Glipizide",                                "Sulfonylurea",           "tablet",        0),
    ("Gliclazide",            "Diamicron,Glycinorm",                      "Sulfonylurea",           "tablet",        0),
    ("Sitagliptin",           "Januvia,Glictab",                          "DPP-4 Inhibitor",        "tablet",        0),
    ("Insulin Glargine",      "Lantus,Basalin",                           "Long-acting Insulin",    "injection",     0),
    # Thyroid
    ("Levothyroxine",         "Eltroxin,Thyronorm",                       "Thyroid Hormone",        "tablet",        0),
    # Neurological
    ("Sumatriptan",           "Suminat,Imitrex",                          "Triptan (Migraine)",     "tablet",        0),
    ("Propranolol",           "Inderal,Ciplar",                           "Beta Blocker",           "tablet",        0),
    ("Topiramate",            "Topamax,Topamac",                          "Anticonvulsant",         "tablet",        0),
    ("Valproate",             "Valparin,Encorate,Depakote",               "Anticonvulsant",         "tablet/syrup",  0),
    ("Carbamazepine",         "Mazetol,Tegretol",                         "Anticonvulsant",         "tablet",        0),
    ("Levetiracetam",         "Levipil,Keppra",                           "Anticonvulsant",         "tablet",        0),
    ("Phenytoin",             "Eptoin,Dilantin",                          "Anticonvulsant",         "capsule",       0),
    ("Diazepam",              "Valium,Calmpose",                          "Benzodiazepine",         "tablet/injection",0),
    ("Betahistine",           "Vertin,Betaserc",                          "Vestibular Agent",       "tablet",        0),
    ("Cinnarizine",           "Stugeron,Stemetil",                        "Antivertigo",            "tablet",        0),
    ("Melatonin",             "Melatonin,Melzap",                         "Sleep Hormone",          "tablet",        1),
    ("Alprazolam",            "Alprax,Xanax",                             "Benzodiazepine",         "tablet",        0),
    ("Clonazepam",            "Clonotril,Klonopin",                       "Benzodiazepine",         "tablet",        0),
    # Psychiatric
    ("Escitalopram",          "Nexito,Cipralex,Stalopam",                 "SSRI",                   "tablet",        0),
    ("Sertraline",            "Serlift,Zoloft",                           "SSRI",                   "tablet",        0),
    ("Fluoxetine",            "Fludac,Prozac",                            "SSRI",                   "capsule",       0),
    ("Amitriptyline",         "Amitone,Tryptomer",                        "TCA",                    "tablet",        0),
    # Musculoskeletal
    ("Thiocolchicoside",      "Myoril,Nucoxia MR",                        "Muscle Relaxant",        "tablet",        0),
    ("Baclofen",              "Baclof,Lioresal",                          "Muscle Relaxant",        "tablet",        0),
    ("Allopurinol",           "Zyloric,Zyloprim",                         "Xanthine Oxidase Inhibitor","tablet",     0),
    ("Colchicine",            "Colchicine",                               "Anti-gout",              "tablet",        0),
    # Bone/Vitamin
    ("Calcium+Vitamin D",     "Shelcal,Calcimax,Calcirol D3",             "Calcium Supplement",     "tablet",        1),
    ("Alendronate",           "Alendonate,Fosamax",                       "Bisphosphonate",         "tablet",        0),
    ("Cholecalciferol",       "Calcirol,D-Rise,D3",                       "Vitamin D3",             "sachet/capsule",1),
    ("Methylcobalamin",       "Methycobal,Neurobion,Cobadex CZS",         "Vitamin B12",            "tablet",        1),
    ("Folic Acid",            "Folvite,Megalifer,Folart",                 "Vitamin B9",             "tablet",        1),
    ("Ferrous Sulphate",      "Orofer,Fersolate",                         "Iron Supplement",        "tablet/syrup",  0),
    # Steroids / Topical
    ("Prednisolone",          "Predone,Deltacortril,Omnacortil",          "Oral Corticosteroid",    "tablet",        0),
    ("Dexamethasone",         "Dexona,Decadron",                          "Corticosteroid",         "tablet/injection",0),
    ("Hydrocortisone Cream",  "Dermacort,HC Cream",                       "Topical Steroid",        "cream",         1),
    ("Betamethasone Cream",   "Betnovate,Diprovate",                      "Potent Topical Steroid", "cream",         0),
    ("Calamine Lotion",       "Lacto Calamine,Calamine",                  "Antipruritic",           "lotion",        1),
    # Eye drops
    ("Tobramycin Eye Drops",  "Tobagel,Tobi",                             "Ophthalmic Antibiotic",  "eye drops",     0),
    ("Ciprofloxacin Eye Drops","Ciplox Eye,Cipro Eye",                    "Ophthalmic Fluoroquinolone","eye drops",  0),
    ("Moxifloxacin Eye Drops","Moxiflox Eye,Vigamox",                    "Ophthalmic Fluoroquinolone","eye drops",  0),
    # Ear drops
    ("Ciprofloxacin Ear Drops","Ciplox Ear",                              "Otic Antibiotic",        "ear drops",     0),
    # Vitamins
    ("Vitamin A",             "Aquasol A,Vitamin A",                      "Vitamin",                "capsule",       1),
    ("Vitamin C",             "Limcee,Celin,Ascorbic Acid",               "Vitamin",                "tablet",        1),
    ("Vitamin B Complex",     "Becosules,Bcomplex",                       "Multivitamin",           "capsule",       1),
    # Anticoagulant
    ("Tranexamic Acid",       "Pause,Tranexa",                            "Antifibrinolytic",       "tablet",        0),
    # Hepatitis
    ("Tenofovir",             "Tenvir,Viread",                            "Antiviral (HBV/HIV)",    "tablet",        0),
    ("Entecavir",             "Baraclude,Entavir",                        "Antiviral (HBV)",        "tablet",        0),
    # Alpha blocker (Kidney stones)
    ("Tamsulosin",            "Urimax,Flomax",                            "Alpha Blocker",          "capsule",       0),
    ("Dicyclomine",           "Cyclopam,Mebeverine",                      "Antispasmodic",          "tablet",        0),
    ("Calcipotriol Cream",    "Daivonex,Psorcutan",                       "Vitamin D Analogue",     "cream",         0),
    ("Calcitriol",            "Rocaltrol,Calcitriol",                     "Active Vitamin D",       "capsule",       0),
]

# ---------------------------------------------------------------------------
# 5. DISEASE → MEDICINE MAPPINGS
# ---------------------------------------------------------------------------
# Each entry: (disease_name, medicine_generic_name, priority:int, notes:str)
# priority: 1 = first-line, 2 = second-line, 3 = adjunctive
DISEASE_MEDICINE: list[tuple[str, str, int, str]] = [
    # Common Cold
    ("Common Cold", "Paracetamol",           1, "For fever and headache"),
    ("Common Cold", "Cetirizine",            1, "For runny nose and sneezing"),
    ("Common Cold", "Pseudoephedrine",       2, "Decongestant for blocked nose"),
    ("Common Cold", "Ambroxol",              2, "For productive cough"),
    ("Common Cold", "Xylometazoline",        2, "Nasal drops for congestion"),
    # Influenza
    ("Influenza",   "Paracetamol",           1, "Fever and body ache"),
    ("Influenza",   "Oseltamivir",           1, "Start within 48 hours of symptoms"),
    ("Influenza",   "Cetirizine",            2, "Symptomatic relief"),
    # Pneumonia
    ("Pneumonia",   "Amoxicillin",           1, "First-line for community-acquired pneumonia"),
    ("Pneumonia",   "Azithromycin",          1, "Atypical pneumonia coverage"),
    ("Pneumonia",   "Levofloxacin",          2, "Severe or treatment failure"),
    ("Pneumonia",   "Paracetamol",           3, "Fever management"),
    # Asthma
    ("Asthma",      "Salbutamol",            1, "Rescue inhaler for acute bronchospasm"),
    ("Asthma",      "Budesonide",            1, "Inhaled steroid for maintenance"),
    ("Asthma",      "Montelukast",           1, "Controller for mild-moderate asthma"),
    ("Asthma",      "Formoterol+Budesonide", 2, "Severe/uncontrolled asthma"),
    ("Asthma",      "Ipratropium",           2, "Adjunct bronchodilator in acute attacks"),
    # COPD
    ("COPD",        "Salbutamol",            1, "Relief inhaler"),
    ("COPD",        "Tiotropium",            1, "Maintenance LAMA"),
    ("COPD",        "Formoterol+Budesonide", 1, "Maintenance ICS+LABA"),
    ("COPD",        "Prednisolone",          2, "Short course for acute exacerbation"),
    # Tuberculosis (DOTS Category I)
    ("Tuberculosis","Rifampicin",            1, "Intensive and continuation phase"),
    ("Tuberculosis","Isoniazid",             1, "Intensive and continuation phase"),
    ("Tuberculosis","Pyrazinamide",          1, "Intensive phase only"),
    ("Tuberculosis","Ethambutol",            1, "Intensive phase only"),
    # Gastroenteritis
    ("Gastroenteritis","ORS",               1, "Oral rehydration — critical first step"),
    ("Gastroenteritis","Ondansetron",        1, "Antiemetic for vomiting"),
    ("Gastroenteritis","Metronidazole",      2, "If parasitic or bacterial cause suspected"),
    ("Gastroenteritis","Zinc Supplement",    2, "Paediatric gastroenteritis"),
    # GERD
    ("GERD",        "Pantoprazole",          1, "PPI for acid suppression"),
    ("GERD",        "Omeprazole",            1, "Alternative PPI"),
    ("GERD",        "Antacid",              1, "Symptomatic relief (on-demand)"),
    ("GERD",        "Ranitidine",           2, "H2 blocker — mild GERD"),
    # Peptic Ulcer
    ("Peptic Ulcer","Pantoprazole",          1, "Acid suppression for ulcer healing"),
    ("Peptic Ulcer","Amoxicillin",           1, "H. pylori eradication triple therapy"),
    ("Peptic Ulcer","Azithromycin",          2, "Alternative for H. pylori eradication"),
    ("Peptic Ulcer","Antacid",              3, "Symptomatic relief"),
    # Typhoid Fever
    ("Typhoid Fever","Azithromycin",         1, "First-line uncomplicated typhoid"),
    ("Typhoid Fever","Cefixime",             1, "Alternative first-line"),
    ("Typhoid Fever","Ciprofloxacin",        2, "Only if fluoroquinolone sensitive"),
    ("Typhoid Fever","Paracetamol",          3, "Fever management"),
    # Malaria (Vivax)
    ("Malaria",     "Chloroquine",           1, "P. vivax"),
    ("Malaria",     "Primaquine",            1, "Radical cure of P. vivax"),
    ("Malaria",     "Artemether+Lumefantrine",1,"P. falciparum (ACT first-line India)"),
    ("Malaria",     "Paracetamol",           3, "Fever management"),
    # Dengue Fever
    ("Dengue Fever","Paracetamol",           1, "Fever — NO NSAIDs (bleeding risk)"),
    ("Dengue Fever","ORS",                   1, "Prevent dehydration"),
    # COVID-19
    ("COVID-19",    "Paracetamol",           1, "Fever and pain management"),
    ("COVID-19",    "Vitamin C",             1, "Immune support"),
    ("COVID-19",    "Zinc Supplement",       1, "Immune support"),
    ("COVID-19",    "Cholecalciferol",       2, "Vitamin D supplementation"),
    ("COVID-19",    "Dexamethasone",         2, "Severe hypoxic disease only"),
    # Hypertension
    ("Hypertension","Amlodipine",            1, "First-line CCB"),
    ("Hypertension","Telmisartan",           1, "First-line ARB"),
    ("Hypertension","Enalapril",             1, "ACE inhibitor"),
    ("Hypertension","Losartan",             2, "ARB alternative"),
    ("Hypertension","Atenolol",             2, "Beta-blocker — if needed"),
    ("Hypertension","Furosemide",           2, "Diuretic for resistant hypertension"),
    # Type 2 Diabetes
    ("Type 2 Diabetes","Metformin",          1, "First-line — if no contraindication"),
    ("Type 2 Diabetes","Gliclazide",         2, "Add-on sulfonylurea"),
    ("Type 2 Diabetes","Glipizide",          2, "Sulfonylurea alternative"),
    ("Type 2 Diabetes","Sitagliptin",        2, "DPP-4 add-on"),
    ("Type 2 Diabetes","Insulin Glargine",   2, "When oral agents fail"),
    # Hypothyroidism
    ("Hypothyroidism","Levothyroxine",       1, "Thyroid hormone replacement — lifelong"),
    # Iron Deficiency Anaemia
    ("Iron Deficiency Anaemia","Ferrous Sulphate",1,"Iron replacement oral"),
    ("Iron Deficiency Anaemia","Folic Acid",  1, "Co-prescribed folate"),
    ("Iron Deficiency Anaemia","Vitamin C",   3, "Improves iron absorption"),
    # Vitamin B12 Deficiency
    ("Vitamin B12 Deficiency","Methylcobalamin",1,"Oral or IM B12 replacement"),
    ("Vitamin B12 Deficiency","Vitamin B Complex",2,"Supportive multivitamin"),
    # Vitamin D Deficiency
    ("Vitamin D Deficiency","Cholecalciferol",1,"High-dose Vit D3 weekly/monthly"),
    ("Vitamin D Deficiency","Calcium+Vitamin D",1,"Combined supplement maintenance"),
    # UTI
    ("UTI",         "Nitrofurantoin",        1, "Uncomplicated lower UTI"),
    ("UTI",         "Cotrimoxazole",         1, "Trimethoprim-sulphamethoxazole"),
    ("UTI",         "Ciprofloxacin",         2, "Upper UTI / complicated"),
    ("UTI",         "Cefuroxime",            2, "Alternative second-line"),
    # Kidney Stones
    ("Kidney Stones","Tamsulosin",           1, "Alpha blocker for stone passage"),
    ("Kidney Stones","Dicyclomine",          1, "Smooth muscle antispasmodic for colic"),
    ("Kidney Stones","Diclofenac",           1, "NSAID for pain"),
    ("Kidney Stones","Paracetamol",          2, "If NSAIDs contraindicated"),
    # Migraine
    ("Migraine",    "Sumatriptan",           1, "Acute migraine attack"),
    ("Migraine",    "Paracetamol",           1, "Mild migraine"),
    ("Migraine",    "Ibuprofen",             1, "Mild-moderate migraine"),
    ("Migraine",    "Propranolol",           1, "Prophylaxis"),
    ("Migraine",    "Topiramate",            2, "Alternative prophylaxis"),
    ("Migraine",    "Metoclopramide",        3, "Antiemetic during migraine"),
    # Epilepsy
    ("Epilepsy",    "Valproate",             1, "First-line generalised epilepsy"),
    ("Epilepsy",    "Carbamazepine",         1, "First-line focal epilepsy"),
    ("Epilepsy",    "Levetiracetam",         1, "Broad-spectrum anticonvulsant"),
    ("Epilepsy",    "Phenytoin",             2, "Alternative — therapeutic monitoring needed"),
    ("Epilepsy",    "Diazepam",              1, "Acute seizure rescue"),
    # Anxiety Disorder
    ("Anxiety Disorder","Escitalopram",      1, "First-line SSRI"),
    ("Anxiety Disorder","Sertraline",        1, "Alternative SSRI"),
    ("Anxiety Disorder","Alprazolam",        2, "Short-term adjunct — avoid dependence"),
    ("Anxiety Disorder","Clonazepam",        2, "Short-term benzodiazepine"),
    # Depression
    ("Depression",  "Escitalopram",          1, "First-line SSRI"),
    ("Depression",  "Sertraline",            1, "Alternative SSRI"),
    ("Depression",  "Fluoxetine",            1, "Alternative SSRI"),
    ("Depression",  "Amitriptyline",         2, "TCA — second-line or neuropathic pain"),
    # Arthritis
    ("Arthritis",   "Diclofenac",            1, "NSAID for pain and inflammation"),
    ("Arthritis",   "Ibuprofen",             1, "NSAID alternative"),
    ("Arthritis",   "Paracetamol",           2, "For pain without inflammation"),
    ("Arthritis",   "Prednisolone",          2, "Short course for acute flare"),
    ("Arthritis",   "Calcium+Vitamin D",     3, "Bone protection with steroids"),
    # Gout
    ("Gout",        "Allopurinol",           1, "Long-term urate lowering"),
    ("Gout",        "Colchicine",            1, "Acute gout attack"),
    ("Gout",        "Ibuprofen",             1, "Acute pain"),
    ("Gout",        "Prednisolone",          2, "Refractory acute gout"),
    # Back Pain
    ("Back Pain",   "Diclofenac",            1, "NSAID for acute back pain"),
    ("Back Pain",   "Thiocolchicoside",      1, "Muscle relaxant"),
    ("Back Pain",   "Paracetamol",           1, "Mild pain"),
    ("Back Pain",   "Calcium+Vitamin D",     3, "Adjunctive bone support"),
    # Osteoporosis
    ("Osteoporosis","Calcium+Vitamin D",     1, "First-line supplementation"),
    ("Osteoporosis","Alendronate",           1, "Bisphosphonate — weekly"),
    ("Osteoporosis","Cholecalciferol",       1, "Vitamin D3 supplementation"),
    ("Osteoporosis","Calcitriol",            2, "If malabsorption of D3"),
    # Eczema
    ("Eczema",      "Hydrocortisone Cream",  1, "Mild topical steroid"),
    ("Eczema",      "Betamethasone Cream",   1, "Moderate-severe eczema"),
    ("Eczema",      "Cetirizine",            1, "Antihistamine for itch"),
    ("Eczema",      "Calamine Lotion",       2, "Soothing antipruritic"),
    # Fungal Skin Infection
    ("Fungal Skin Infection","Clotrimazole", 1, "Topical antifungal cream"),
    ("Fungal Skin Infection","Terbinafine",  1, "Topical or systemic"),
    ("Fungal Skin Infection","Fluconazole",  2, "Systemic for resistant cases"),
    # Scabies
    ("Scabies",     "Permethrin",            1, "Apply to entire body, repeat in 1 week"),
    ("Scabies",     "Ivermectin",            2, "Oral alternative"),
    ("Scabies",     "Cetirizine",            3, "For post-scabies itch"),
    ("Scabies",     "Calamine Lotion",       3, "Soothing"),
    # Psoriasis
    ("Psoriasis",   "Betamethasone Cream",   1, "Topical steroid for plaques"),
    ("Psoriasis",   "Calcipotriol Cream",    1, "Vitamin D analogue"),
    ("Psoriasis",   "Cetirizine",            2, "For itch"),
    # Otitis Media
    ("Otitis Media","Amoxicillin+Clavulanate",1,"First-line antibiotic"),
    ("Otitis Media","Paracetamol",           1, "Pain relief"),
    ("Otitis Media","Ciprofloxacin Ear Drops",1,"Topical — if perforated"),
    # Sinusitis
    ("Sinusitis",   "Amoxicillin",           1, "Bacterial sinusitis"),
    ("Sinusitis",   "Xylometazoline",        1, "Decongestant nasal drops"),
    ("Sinusitis",   "Mometasone Nasal",      1, "Intranasal steroid"),
    ("Sinusitis",   "Paracetamol",           2, "Sinus headache"),
    # Pharyngitis
    ("Pharyngitis", "Paracetamol",           1, "Pain and fever"),
    ("Pharyngitis", "Amoxicillin",           2, "If streptococcal — after swab"),
    ("Pharyngitis", "Cetirizine",            2, "Allergic component"),
    # Conjunctivitis
    ("Conjunctivitis","Tobramycin Eye Drops",1,"Bacterial conjunctivitis"),
    ("Conjunctivitis","Ciprofloxacin Eye Drops",1,"Alternative antibiotic drops"),
    ("Conjunctivitis","Moxifloxacin Eye Drops",2,"Broad spectrum ophthalmic"),
    ("Conjunctivitis","Cetirizine",          2, "Allergic conjunctivitis"),
    # Chickenpox
    ("Chickenpox",  "Paracetamol",           1, "Fever — NO aspirin in children"),
    ("Chickenpox",  "Calamine Lotion",       1, "Soothe skin"),
    ("Chickenpox",  "Cetirizine",            1, "Antihistamine for itch"),
    ("Chickenpox",  "Acyclovir",             2, "Start within 24h in adults/immunocompromised"),
    # Measles
    ("Measles",     "Paracetamol",           1, "Fever and discomfort"),
    ("Measles",     "Vitamin A",             1, "WHO recommendation — reduces severity"),
    ("Measles",     "ORS",                   1, "Hydration"),
    # Worm Infestation
    ("Worm Infestation","Albendazole",       1, "Broad spectrum — single dose 400mg"),
    ("Worm Infestation","Mebendazole",       1, "Alternative anthelmintic"),
    # Febrile Seizure
    ("Febrile Seizure","Paracetamol",        1, "Treat underlying fever"),
    ("Febrile Seizure","Diazepam",           1, "Rectal/IV for active seizure"),
    # Dyslipidaemia
    ("Dyslipidaemia","Atorvastatin",         1, "High potency statin"),
    ("Dyslipidaemia","Rosuvastatin",         1, "Alternative high-potency statin"),
    ("Dyslipidaemia","Fenofibrate",          2, "For elevated triglycerides"),
    # Heart Failure
    ("Heart Failure","Furosemide",           1, "Loop diuretic for fluid overload"),
    ("Heart Failure","Enalapril",            1, "ACE inhibitor for LV function"),
    ("Heart Failure","Carvedilol",           1, "Beta blocker for cardioprotection"),
    ("Heart Failure","Spironolactone",       2, "Aldosterone antagonist"),
    # Hepatitis A
    ("Hepatitis A", "ORS",                   1, "Supportive hydration"),
    ("Hepatitis A", "Paracetamol",           2, "Use cautiously — hepatotoxic risk"),
    # Hepatitis B
    ("Hepatitis B", "Tenofovir",             1, "Antiviral for chronic HBV"),
    ("Hepatitis B", "Entecavir",             1, "Alternative antiviral"),
    # Diarrhoea
    ("Diarrhoea",   "ORS",                   1, "Critical rehydration"),
    ("Diarrhoea",   "Zinc Supplement",       1, "Paediatric — 14-day course"),
    ("Diarrhoea",   "Metronidazole",         2, "Parasitic cause"),
    # Food Poisoning
    ("Food Poisoning","ORS",                 1, "Rehydration"),
    ("Food Poisoning","Ondansetron",         1, "Antiemetic"),
    ("Food Poisoning","Metronidazole",       2, "If bacterial aetiology"),
    # Urticaria
    ("Urticaria",   "Cetirizine",            1, "Non-sedating antihistamine"),
    ("Urticaria",   "Fexofenadine",          1, "Non-sedating alternative"),
    ("Urticaria",   "Prednisolone",          2, "Severe/refractory urticaria"),
    # Allergic Rhinitis
    ("Allergic Rhinitis","Cetirizine",       1, "Non-sedating antihistamine"),
    ("Allergic Rhinitis","Fexofenadine",     1, "Alternative antihistamine"),
    ("Allergic Rhinitis","Mometasone Nasal", 1, "Intranasal steroid first-line"),
    ("Allergic Rhinitis","Montelukast",      2, "Add-on for persistent symptoms"),
    # Vertigo
    ("Vertigo",     "Betahistine",           1, "First-line for Menière's/BPPV"),
    ("Vertigo",     "Cinnarizine",           1, "Antivertigo / anti-nausea"),
    ("Vertigo",     "Promethazine",          2, "Acute nausea with vertigo"),
    # Insomnia
    ("Insomnia",    "Melatonin",             1, "Sleep initiation — OTC, safe"),
    ("Insomnia",    "Alprazolam",            2, "Short-term only — risk of dependence"),
    ("Insomnia",    "Clonazepam",            2, "Short-term benzodiazepine"),
    # Dysmenorrhoea
    ("Dysmenorrhoea","Mefenamic Acid",       1, "First-line NSAID for period pain"),
    ("Dysmenorrhoea","Ibuprofen",            1, "Alternative NSAID"),
    ("Dysmenorrhoea","Dicyclomine",          1, "Antispasmodic for cramps"),
    ("Dysmenorrhoea","Tranexamic Acid",      2, "If heavy menstrual bleeding"),
]


# ---------------------------------------------------------------------------
# SEEDER FUNCTION
# ---------------------------------------------------------------------------

def seed_knowledge_base(conn: sqlite3.Connection) -> dict:
    """
    Idempotently seeds all six KB tables.
    Returns a summary dict with row counts.
    """
    log.info("Seeding pharmacy knowledge base...")

    # -- Symptoms --
    conn.executemany(
        "INSERT OR IGNORE INTO kb_symptoms (name, aliases) VALUES (?, ?)",
        SYMPTOMS,
    )

    # -- Diseases --
    conn.executemany(
        "INSERT OR IGNORE INTO kb_diseases (name, description, icd10_code) VALUES (?, ?, ?)",
        DISEASES,
    )

    # -- Build lookup maps --
    symptom_map: dict[str, int] = {
        row[0]: row[1]
        for row in conn.execute("SELECT name, id FROM kb_symptoms").fetchall()
    }
    disease_map: dict[str, int] = {
        row[0]: row[1]
        for row in conn.execute("SELECT name, id FROM kb_diseases").fetchall()
    }

    # -- Symptom-Disease weights --
    sdw_rows = []
    for sym_name, dis_name, weight in SYMPTOM_DISEASE_WEIGHTS:
        s_id = symptom_map.get(sym_name)
        d_id = disease_map.get(dis_name)
        if s_id and d_id:
            sdw_rows.append((s_id, d_id, weight))
    conn.executemany(
        "INSERT OR IGNORE INTO kb_symptom_disease (symptom_id, disease_id, weight) VALUES (?, ?, ?)",
        sdw_rows,
    )

    # -- Medicines --
    conn.executemany(
        """INSERT OR IGNORE INTO kb_medicines
           (generic_name, brand_names, drug_class, form, otc)
           VALUES (?, ?, ?, ?, ?)""",
        MEDICINES,
    )

    # Build medicine map
    medicine_map: dict[str, int] = {
        row[0]: row[1]
        for row in conn.execute("SELECT generic_name, id FROM kb_medicines").fetchall()
    }

    # -- Disease-Medicine mappings --
    dm_rows = []
    for dis_name, med_name, priority, notes in DISEASE_MEDICINE:
        d_id = disease_map.get(dis_name)
        m_id = medicine_map.get(med_name)
        if d_id and m_id:
            dm_rows.append((d_id, m_id, priority, notes))
    conn.executemany(
        """INSERT OR IGNORE INTO kb_disease_medicine
           (disease_id, medicine_id, priority, notes) VALUES (?, ?, ?, ?)""",
        dm_rows,
    )

    counts = {
        "symptoms":         conn.execute("SELECT COUNT(*) FROM kb_symptoms").fetchone()[0],
        "diseases":         conn.execute("SELECT COUNT(*) FROM kb_diseases").fetchone()[0],
        "symptom_disease":  conn.execute("SELECT COUNT(*) FROM kb_symptom_disease").fetchone()[0],
        "medicines":        conn.execute("SELECT COUNT(*) FROM kb_medicines").fetchone()[0],
        "disease_medicine": conn.execute("SELECT COUNT(*) FROM kb_disease_medicine").fetchone()[0],
    }
    log.info("KB seeded: %s", counts)
    return counts
