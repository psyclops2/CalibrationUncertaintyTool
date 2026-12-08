"""Paths for sample projects and local verification output."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / 'examples'
OUTPUT = ROOT / 'tmp' / 'example-verification'
EURAMET_CG19_MODELS = ('flask', 'pycnometer')
