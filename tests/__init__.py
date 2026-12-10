"""Unit tests.

Importing this package (which unittest does before any test module) points the
bot at sample settings and a fictional sample profile in tests/fixtures/, so the
tests never read your own resume, settings or job data.
"""
import os
from pathlib import Path

_FIXTURES = Path(__file__).resolve().parent / "fixtures"
os.environ["MY_SETTINGS_FILE"] = str(_FIXTURES / "settings.json")
os.environ["CANDIDATE_PROFILE_FILE"] = str(_FIXTURES / "sample_profile.json")
os.environ.pop("RESUME_TEXT", None)
