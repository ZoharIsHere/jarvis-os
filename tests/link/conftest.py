import os
import sys
from pathlib import Path

os.environ["JARVIS_TEST_SECRETS"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
