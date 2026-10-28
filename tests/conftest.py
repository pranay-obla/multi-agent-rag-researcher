import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)  # tools resolve data/ and chroma_index/ relative to the project root
load_dotenv(ROOT / ".env")
