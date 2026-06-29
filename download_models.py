"""
download_models.py
------------------
Downloads IndicTrans2 models for English <-> Indic translation.
Run this ONCE before starting the server.
"""

import os
from huggingface_hub import snapshot_download
from huggingface_hub.utils import GatedRepoError, RepositoryNotFoundError
from requests.exceptions import HTTPError

MODELS = {
    "en_to_indic": "ai4bharat/indictrans2-en-indic-1B",
    "indic_to_en": "ai4bharat/indictrans2-indic-en-1B",
    "vits_tts": "ai4bharat/vits_rasa_13"
}

DOWNLOAD_DIR = "./models"

def download_models():
    os.makedirs(DOWNLOAD_DIR, exist_ok=True)
    
    # Try to load token from .env file so you don't have to export it manually
    env_path = os.path.join(os.path.dirname(__file__), '.env')
    if os.path.exists(env_path):
        with open(env_path, 'r') as f:
            for line in f:
                if line.startswith('HF_TOKEN='):
                    os.environ['HF_TOKEN'] = line.strip().split('=', 1)[1]
                    break

    token = os.getenv("HF_TOKEN")
    
    # Only download the VITS TTS model (skip translation models)
    for name, repo_id in MODELS.items():
        if name != "vits_tts":
            continue
        print(f"\n Downloading {name} ({repo_id})...")
        try:
            path = snapshot_download(
                repo_id=repo_id,
                local_dir=os.path.join(DOWNLOAD_DIR, name),
                ignore_patterns=["*.msgpack", "*.h5", "flax_model*"],
                token=token
            )
            print(f" Saved to: {path}")
        except GatedRepoError as e:
            print(f" ERROR: {repo_id} is a gated model.")
            print(f" Please visit https://huggingface.co/{repo_id} to accept the terms.")
            print(" Then set your token: `export HF_TOKEN='your_token'` or put it in .env")
        except HTTPError as e:
            if "401 Client Error" in str(e) or "403 Client Error" in str(e):
                print(f" ERROR: Access denied for {repo_id}. It may be gated.")
                print(f" Visit https://huggingface.co/{repo_id} and use HF_TOKEN.")
            else:
                print(f" HTTP Error downloading {repo_id}: {e}")
        except Exception as e:
            print(f" Error downloading {repo_id}: {e}")

    print("\n All downloads finished!")
    print("You can now run: python server.py")

if __name__ == "__main__":
    download_models()
