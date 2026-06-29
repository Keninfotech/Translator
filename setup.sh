#!/bin/bash
# setup.sh — Run this once to set up everything
set -e

echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo " Doctor-Patient Translator — Setup"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

# 1. Create virtual environment
echo "[1/4] Creating Python virtual environment…"
python3 -m venv venv
source venv/bin/activate

# 2. Install dependencies
echo "[2/4] Installing dependencies…"
pip install --upgrade pip
pip install -r requirements.txt
pip install huggingface_hub
# IndicTransToolkit from AI4Bharat
pip install git+https://github.com/AI4Bharat/IndicTransToolkit.git

# 3. Download models (~5GB total, takes 5-15 min depending on connection)
echo "[3/4] Downloading IndicTrans2 models (this may take several minutes)…"
python download_models.py

echo "[4/4] Setup complete!"
echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo " ✅ Done! To start the translator:"
echo ""
echo "   source venv/bin/activate"
echo "   python server.py"
echo ""
echo " Then open: http://localhost:8000"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
