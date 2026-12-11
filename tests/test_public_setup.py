"""Tests for the parts every new user touches: my_settings.json, job-type presets,
reading the resume and building the profile, and the privacy guards."""
import importlib.util
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import yaml

from jobbot.core import config_loader, settings
from jobbot.matching import job_filters, location_utils
from jobbot.matching.semantic_matcher import role_keyword_score
from jobbot.profile import build_profile, resume_reader
from tests.testing_support import FakeTelegram

REPO = Path(__file__).resolve().parent.parent
FIXTURES = REPO / "tests" / "fixtures"
SAMPLE_RESUME = (FIXTURES / "sample_resume.txt").read_text(encoding="utf-8")


def mine(**overrides):
    base = json.loads((FIXTURES / "settings.json").read_text(encoding="utf-8"))
    base.update(overrides)
    return base


def settings_presets():
    from jobbot.matching.role_presets import PRESETS
    return PRESETS


def config_for(**overrides):
    return config_loader.load_config(REPO / "config" / "config.json", settings=mine(**overrides))


# ================================================================= my_settings.yml
class SettingsTests(unittest.TestCase):
    def test_template_settings_file_is_valid(self):
        s = settings.load_settings(REPO / "config" / "my_settings.yml")
        self.assertEqual(s["preferred_city"], "Bengaluru")
        self.assertIsNone(s["experience_years"], "template reads experience from the resume")

    def test_city_aliases_are_accepted(self):
        self.assertEqual(settings.validate_settings(mine(preferred_city="bangalore"))["preferred_city"], "Bengaluru")
        self.assertEqual(settings.validate_settings(mine(preferred_city="Gurgaon"))["preferred_city"], "Gurugram")

    def test_mistakes_are_explained(self):
        cases = [
            (mine(preferred_city="Atlantis"), "not a known Indian city"),
            (mine(preferred_city=""), "preferred_city is empty"),
            (mine(preferred_city=["Hyderabad", "Atlantis"]), "'Atlantis' is not a known Indian city"),
            (mine(preferred_city=["Hyderabad", "Pune", "Chennai", "Mumbai", "Kochi", "Noida"]), "maximum is 5"),
            (mine(preferred_city=7), "must be a city name or a list"),
            (mine(job_types=["astronaut"]), "job_types must list"),
            (mine(job_types=[]), "job_types must list"),
            (mine(experience_years=-1), "experience_years"),
            (mine(experience_years="five"), "experience_years"),
            (mine(remote_jobs="maybe"), "remote_jobs must be true or false"),
            (mine(job_types=["software", "astrology"]), "not understood: 'astrology'"),
            ({**mine(), "prefered_city": "Pune"}, "did you mean 'preferred_city'?"),
            (mine(extra_title_keywords=5), "extra_title_keywords must be a list"),
            ({**mine(), "favourite_colour": "blue"}, "Unknown setting"),
        ]
        for raw, message in cases:
            with self.assertRaises(settings.SettingsError) as ctx:
                settings.validate_settings(raw)
            self.assertIn(message, str(ctx.exception))

    def test_invalid_json_points_to_the_line(self):
        cases = [
            ('{\n "preferred_city": "Pune",\n}', "Remove the comma"),
            ('{\n "preferred_city": "Pune"\n "remote_jobs": true\n}', "A comma is missing"),
            ('{\n "preferred_city": Pune\n}', "straight double quotes"),
            ('{\n "preferred_city": \u201cPune\u201d\n}', "curly quotes"),
        ]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "my_settings.json"
            for text, tip in cases:
                path.write_text(text, encoding="utf-8")
                with self.assertRaises(settings.SettingsError) as ctx:
                    settings.load_settings(path)
                self.assertIn("line", str(ctx.exception))
                self.assertIn(tip, str(ctx.exception), text)

    def test_help_lines_match_what_is_accepted(self):
        text = (REPO / "config" / "my_settings.yml").read_text(encoding="utf-8")
        help_text = " ".join(line for line in text.splitlines() if line.startswith("#"))
        states = {"Karnataka", "Kerala", "Maharashtra", "Tamil Nadu", "Telangana"}
        for city in sorted(set(location_utils.CITIES) - states):
            self.assertIn(city, help_text)
        for job_type in settings_presets():
            self.assertIn(job_type, help_text)
        lines = text.splitlines()
        for key in settings.DEFAULT_SETTINGS:          # every setting is present, with a comment above it
            index = next(i for i, line in enumerate(lines) if line.startswith(key + ":"))
            self.assertTrue(lines[index - 1].startswith("#"), key)

    def test_yaml_settings_as_people_write_them(self):
        text = ("# my settings\npreferred_city: [Hyderabad, Bangalore, Chennai]   # three cities\n"
                "other_indian_cities: no\nremote_jobs: yes\njob_types: software, data\n"
                "experience_years: 4 years\nexclude_title_keywords: [contract]\n")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "my_settings.yml"
            path.write_text(text, encoding="utf-8")
            s = settings.load_settings(path)
        self.assertEqual(s["preferred_cities"], ["Hyderabad", "Bengaluru", "Chennai"])
        self.assertIs(s["other_indian_cities"], False)
        self.assertEqual(s["job_types"], ["software", "data"])
        self.assertEqual(s["experience_years"], 4)
        self.assertEqual(s["exclude_title_keywords"], ["contract"])

    def test_yaml_mistakes_point_to_the_line(self):
        cases = [
            ("preferred_city: [Hyderabad, Chennai\nremote_jobs: yes\n", "typing mistake near line"),
            ("preferred_city: Pune\n\tremote_jobs: yes\n", "line 2 contains a Tab"),
            ("preferred_city:\nremote_jobs: yes\n", "preferred_city has no value"),
            ("preferred_city: \u201cPune\u201d\nremote_jobs: [yes\n", "curly quotes"),
            ("", "is empty"),
            ("preferred_city:Pune\n", "must contain lines like"),
        ]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "my_settings.yml"
            for text, message in cases:
                path.write_text(text, encoding="utf-8")
                with self.assertRaises(settings.SettingsError) as ctx:
                    settings.load_settings(path)
                self.assertIn(message, str(ctx.exception), repr(text))

    def test_older_json_settings_still_work(self):
        with tempfile.TemporaryDirectory() as d:
            legacy = Path(d) / "my_settings.json"
            legacy.write_text('{"preferred_city": "Pune"}', encoding="utf-8")
            with patch.object(settings, "SETTINGS_FILE", Path(d) / "my_settings.yml"), \
                    patch.object(settings, "LEGACY_SETTINGS_FILE", legacy), patch.dict(os.environ, {}, clear=False):
                os.environ.pop("MY_SETTINGS_FILE", None)
                self.assertEqual(settings.settings_path(), legacy)
                self.assertEqual(settings.load_settings(settings.settings_path())["preferred_city"], "Pune")

    def test_small_slips_are_accepted(self):
        s = settings.validate_settings(mine(remote_jobs="yes", walk_in_alerts="False", experience_years="4.5",
                                            job_types="DevOps, QA", Preferred_City="Bangalore",
                                            exclude_title_keywords="contract, night shift"))
        self.assertIs(s["remote_jobs"], True)
        self.assertIs(s["walk_in_alerts"], False)
        self.assertEqual(s["experience_years"], 4.5)
        self.assertEqual(s["job_types"], ["devops_cloud", "qa_testing"])
        self.assertEqual(s["preferred_cities"], ["Bengaluru"])
        self.assertEqual(s["exclude_title_keywords"], ["contract", "night shift"])
        self.assertIsNone(settings.validate_settings(mine(experience_years=""))["experience_years"])

    def test_experience_bands_follow_the_user(self):
        c = config_for(experience_years=2)["candidate"]
        self.assertEqual(c["preferred_experience"], {"minimum": 1, "maximum": 4})
        self.assertEqual((c["reject_if_minimum_years_above"], c["reject_if_maximum_years_below"]), (4, 0))
        self.assertEqual(config_for(experience_years=8)["candidate"]["reject_if_maximum_years_below"], 6)

    def test_experience_comes_from_profile_when_not_set(self):
        c = config_loader.load_config(REPO / "config" / "config.json", settings=mine(experience_years=None),
                                      profile_years=3.5)
        self.assertEqual(c["candidate"]["experience_years"], 3.5)

    def test_unknown_experience_is_an_error_except_for_diagnostics(self):
        with patch.object(settings, "profile_experience", return_value=None):
            with self.assertRaises(config_loader.ConfigError) as ctx:
                config_loader.load_config(REPO / "config" / "config.json", settings=mine(experience_years=None))
            self.assertIn("experience", str(ctx.exception))
            c = config_loader.load_config(REPO / "config" / "config.json", settings=mine(experience_years=None),
                                          allow_unknown_experience=True)
        self.assertIn("intern", c["roles"]["excluded_titles"], "unknown experience is not treated as a fresher")

    def test_old_naukri_reminder_line_is_ignored(self):
        c = config_for(naukri_reminder=True)      # copies made before it was removed still work
        self.assertNotIn("naukri_reminder", c["settings"])
        self.assertNotIn("reminders", c)

    def test_switches_map_to_engine_settings(self):
        c = config_for(walk_in_alerts=False, daily_summary=False, fortnightly_report=False,
                       remote_jobs=False, other_indian_cities=False, walk_in_other_cities=True)
        self.assertFalse(c["walk_in"]["enabled"])
        self.assertFalse(c["notifications"]["daily_summary"]["enabled"])
        self.assertFalse(c["reports"]["fortnightly"]["enabled"])
        self.assertFalse(c["locations"]["allow_remote_india"])
        self.assertFalse(c["locations"]["allow_other_indian_cities"])
        self.assertIn("INDIA_CITY", c["walk_in"]["notify_locations"])


# ======================================================================= locations
class PreferredCityTests(unittest.TestCase):
    def test_preferred_city_ranks_first(self):
        info = location_utils.classify_location("Pune, Maharashtra, India", preferred_city="Pune")
        self.assertEqual(info["status"], location_utils.PREFERRED_CITY)
        info = location_utils.classify_location("Hyderabad, India", preferred_city="Pune")
        self.assertEqual(info["status"], location_utils.INDIA_CITY)

    def test_filters_use_the_configured_city(self):
        job = {"title": "DevOps Engineer", "location": "Chennai"}
        self.assertEqual(job_filters.job_location(job, config_for(preferred_city="Chennai"))["status"],
                         "PREFERRED_CITY")

    def test_several_preferred_cities(self):
        for value in (["Hyderabad", "Bangalore", "Chennai"], "Hyderabad, Bangalore, Chennai"):
            s = settings.validate_settings(mine(preferred_city=value))
            self.assertEqual(s["preferred_cities"], ["Hyderabad", "Bengaluru", "Chennai"])
            self.assertEqual(s["preferred_city"], "Hyderabad, Bengaluru, Chennai")
        cfg = config_for(preferred_city=["Hyderabad", "Bangalore", "Chennai"], other_indian_cities=False)
        for city in ("Hyderabad", "Bengaluru, Karnataka", "Chennai, India"):
            job = {"title": "DevOps Engineer", "location": city}
            self.assertEqual(job_filters.job_location(job, cfg)["status"], "PREFERRED_CITY", city)
            self.assertTrue(job_filters.location_allowed({"location": city}, cfg), city)
        self.assertFalse(job_filters.location_allowed({"location": "Pune"}, cfg))
        self.assertEqual(location_utils.classify_location("Chennai", preferred_city=["Pune", "Chennai"])["status"],
                         location_utils.PREFERRED_CITY)

    def test_other_cities_can_be_excluded(self):
        cfg = config_for(preferred_city="Pune", other_indian_cities=False)
        self.assertTrue(job_filters.location_allowed({"location": "Pune"}, cfg))
        self.assertFalse(job_filters.location_allowed({"location": "Chennai"}, cfg))


# ========================================================================= presets
class JobTypeTests(unittest.TestCase):
    def allowed(self, title, **overrides):
        return job_filters.role_allowed({"title": title}, config_for(**overrides))

    def test_devops_default(self):
        self.assertTrue(self.allowed("Senior DevOps Engineer"))
        self.assertFalse(self.allowed("Java Developer"))
        self.assertFalse(self.allowed("Full Stack Developer (DevOps)"), "other family's title marker")

    def test_software_user(self):
        kw = {"job_types": ["software"]}
        for title in ("Software Engineer II", "Backend Developer", "Java Developer", "SDE 2", "React Developer"):
            self.assertTrue(self.allowed(title, **kw), title)
        self.assertFalse(self.allowed("DevOps Engineer", **kw))
        self.assertFalse(self.allowed("QA Engineer", **kw))

    def test_other_presets(self):
        self.assertTrue(self.allowed("Data Analyst", job_types=["data"]))
        self.assertTrue(self.allowed("Automation Test Engineer", job_types=["qa_testing"]))
        self.assertTrue(self.allowed("Application Support Engineer", job_types=["it_support"]))
        self.assertTrue(self.allowed("SOC Analyst", job_types=["security"]))
        self.assertTrue(self.allowed("Machine Learning Engineer", job_types=["ml_ai"]))
        self.assertTrue(self.allowed("Data Engineer", job_types=["devops_cloud", "data"]))

    def test_extra_and_excluded_keywords(self):
        self.assertTrue(self.allowed("Mainframe Specialist", extra_title_keywords=["mainframe"]))
        self.assertFalse(self.allowed("DevOps Engineer - Contract", exclude_title_keywords=["contract"]))

    def test_seniority_and_entry_level(self):
        self.assertFalse(self.allowed("DevOps Manager"))
        self.assertTrue(self.allowed("DevOps Manager", include_senior_roles=True))
        self.assertFalse(self.allowed("DevOps Intern"))
        self.assertTrue(self.allowed("DevOps Intern", experience_years=0), "freshers see internships")

    def test_role_scores_follow_job_types(self):
        software = config_for(job_types=["software"])["roles"]
        self.assertEqual(role_keyword_score("Backend Developer", software), 1.0)
        self.assertLess(role_keyword_score("DevOps Engineer", software), 0.3)
        devops = config_for()["roles"]
        self.assertEqual(role_keyword_score("DevSecOps Engineer", devops), 1.0)


# ========================================================================== resume
def make_docx(path, paragraphs):
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="w"><w:body>{body}</w:body></w:document>')


def make_pdf(path, lines):
    """A minimal single-page text PDF (no extra libraries needed to write it)."""
    text = "BT /F1 10 Tf 50 780 Td 12 TL " + " ".join(
        "(" + line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") '" for line in lines) + " ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(text)} >>\nstream\n{text}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = "%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out.encode("latin-1")))
        out += f"{number} 0 obj\n{body}\nendobj\n"
    xref = len(out.encode("latin-1"))
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n"
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    Path(path).write_bytes(out.encode("latin-1"))


class ResumeReaderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_txt_and_docx(self):
        (self.dir / "resume.txt").write_text(SAMPLE_RESUME, encoding="utf-8")
        text, source = resume_reader.read_resume(self.dir)
        self.assertIn("Terraform", text)
        self.assertEqual(source, "resume/resume.txt")
        (self.dir / "resume.txt").unlink()
        make_docx(self.dir / "resume.docx", SAMPLE_RESUME.splitlines())
        text, _ = resume_reader.read_resume(self.dir)
        self.assertIn("Kubernetes", text)

    def test_pdf(self):
        if importlib.util.find_spec("pypdf") is None:
            self.skipTest("pypdf not installed")
        make_pdf(self.dir / "resume.pdf", [line for line in SAMPLE_RESUME.splitlines() if line.strip()][:40])
        text, _ = resume_reader.read_resume(self.dir)
        self.assertIn("Terraform", text)

    def test_problems_are_explained(self):
        with self.assertRaises(resume_reader.ResumeError) as ctx:
            resume_reader.read_resume(self.dir)
        self.assertIn("No resume found", str(ctx.exception))
        (self.dir / "resume.txt").write_text("hi", encoding="utf-8")
        with self.assertRaises(resume_reader.ResumeError) as ctx:
            resume_reader.read_resume(self.dir)
        self.assertIn("Very little text", str(ctx.exception))
        (self.dir / "old.docx").write_bytes(b"not a zip")
        with self.assertRaises(resume_reader.ResumeError) as ctx:
            resume_reader.read_resume(self.dir)
        self.assertIn("More than one resume", str(ctx.exception))

    def test_secret_text_wins(self):
        (self.dir / "resume.txt").write_text(SAMPLE_RESUME, encoding="utf-8")
        with patch.dict(os.environ, {"RESUME_TEXT": "From the secret " * 30}):
            text, source = resume_reader.read_resume(self.dir)
        self.assertEqual(source, "RESUME_TEXT secret")
        self.assertTrue(text.startswith("From the secret"))


# ========================================================================= profile
class ProfileBuilderTests(unittest.TestCase):
    def test_experience_from_text(self):
        f = build_profile.experience_from_text
        self.assertEqual(f("DevOps engineer with 4.5 years of experience in AWS"), 4.5)
        self.assertEqual(f("Total experience: 3 years 6 months"), 3.5)
        self.assertEqual(f("5+ years of professional experience; 2 years of experience with Kafka"), 5)
        self.assertEqual(f("B.Tech 2026, fresher, eager to learn"), 0)
        self.assertIsNone(f("Skilled in Linux and Docker"))

    def test_profile_contains_no_personal_details(self):
        profile = build_profile.build(settings.validate_settings(mine(experience_years=None)), SAMPLE_RESUME,
                                      "resume/resume.txt")
        dumped = json.dumps(profile)
        for private in ("Sample Candidate", "candidate@example.com", "90000 00000", "linkedin.com/in/",
                        "github.com/sample"):
            self.assertNotIn(private, dumped)
        self.assertEqual(profile["candidate"]["experience_years"], 4)
        skills = profile["technical_skills"]
        self.assertIn("Kubernetes", skills["primary"])
        self.assertIn("Terraform", skills["primary"] + skills["secondary"])
        self.assertNotIn("React", skills["primary"] + skills["secondary"], "skills are never invented")
        self.assertTrue(profile["responsibilities"])
        self.assertEqual(profile["candidate"]["target_roles"][0], "DevOps Engineer")

    def test_settings_override_resume_experience_and_roles(self):
        profile = build_profile.build(settings.validate_settings(mine(experience_years=6, target_roles=["SRE"])),
                                      SAMPLE_RESUME, "x")
        self.assertEqual(profile["candidate"]["experience_years"], 6)
        self.assertEqual(profile["candidate"]["target_roles"], ["SRE"])

    def test_not_a_resume(self):
        with self.assertRaises(resume_reader.ResumeError):
            build_profile.build(settings.validate_settings(mine()), "Lorem ipsum dolor sit amet " * 20, "x")

    def test_main_writes_once_and_reports_on_telegram(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"BOT_STATE_FILE": str(Path(d) / "bot.json")}):
            out = Path(d) / "candidate_profile.json"
            resume_dir = Path(d) / "resume"
            resume_dir.mkdir()
            (resume_dir / "resume.txt").write_text(SAMPLE_RESUME, encoding="utf-8")
            client = FakeTelegram()
            with patch.object(settings, "PROFILE_FILE", out), patch.object(resume_reader, "RESUME_DIR", resume_dir):
                self.assertEqual(build_profile.main([], client=client), 0)
                self.assertTrue(out.exists())
                self.assertIn("Your job-alert profile", client.sent[-1]["text"])
                first = out.read_text(encoding="utf-8")
                self.assertEqual(build_profile.main([], client=client), 0)
                self.assertEqual(len(client.sent), 1, "unchanged resume: no rebuild, no message")
                self.assertEqual(out.read_text(encoding="utf-8"), first)
                out.unlink()
                self.assertEqual(build_profile.main(["--preview"], client=client), 0)
                self.assertFalse(out.exists(), "preview writes nothing")
                self.assertEqual(len(client.sent), 2)

    def test_setup_problem_is_reported_once_then_cleared(self):
        with tempfile.TemporaryDirectory() as d, patch.object(resume_reader, "RESUME_DIR", Path(d)), \
                patch.object(settings, "PROFILE_FILE", Path(d) / "candidate_profile.json"), \
                patch.dict(os.environ, {"BOT_STATE_FILE": str(Path(d) / "bot.json")}):
            client = FakeTelegram()
            self.assertEqual(build_profile.main([], client=client), build_profile.SETUP_PROBLEM)
            self.assertIn("needs one fix", client.sent[-1]["text"])
            self.assertIn("No resume found", client.sent[-1]["text"])
            self.assertEqual(build_profile.main([], client=client), build_profile.SETUP_PROBLEM)
            self.assertEqual(len(client.sent), 1, "the same problem is not repeated every hour")
            self.assertEqual(build_profile.main(["--preview"], client=client), 1)
            (Path(d) / "resume.txt").write_text(SAMPLE_RESUME, encoding="utf-8")
            self.assertEqual(build_profile.main([], client=client), 0)
            self.assertIn("Your job-alert profile", client.sent[-1]["text"])
            self.assertIsNone(json.loads((Path(d) / "bot.json").read_text(encoding="utf-8"))["last_setup_problem"])


# ========================================================================= privacy
class PrivacyTests(unittest.TestCase):
    def setUp(self):
        self.workflows = {p.name: yaml.safe_load(p.read_text(encoding="utf-8"))
                          for p in (REPO / ".github" / "workflows").glob("*.yml")}

    def test_bot_runs_only_in_private_repositories(self):
        wf = self.workflows["job-alerts.yml"]
        self.assertIn("privacy-check", wf["jobs"])
        self.assertEqual(wf["jobs"]["find-jobs"]["needs"], "privacy-check")
        self.assertIn("private == 'true'", wf["jobs"]["find-jobs"]["if"])
        setup = json.dumps(self.workflows["setup-check.yml"])
        self.assertIn("This repository is public", setup)

    def test_template_ships_no_personal_data(self):
        self.assertFalse((REPO / "config" / "candidate_profile.json").exists())
        for name in ("state_v2.json", "applications.json", "health.json"):
            self.assertEqual(json.loads((REPO / "data" / name).read_text(encoding="utf-8")), {}, name)
        resumes = [p for p in (REPO / "resume").iterdir() if p.name.lower() != "readme.md"]
        self.assertEqual(resumes, [], "no resume in the template")

    def test_bot_starts_by_itself(self):
        wf = self.workflows["job-alerts.yml"]
        triggers = wf[True] if True in wf else wf["on"]          # PyYAML reads "on" as True
        self.assertIn("schedule", triggers)
        self.assertIn("resume/**", triggers["push"]["paths"])
        self.assertIn("config/my_settings.yml", triggers["push"]["paths"])
        self.assertIn("telegram == 'true'", wf["jobs"]["find-jobs"]["if"])
        self.assertIn("go == 'true'", wf["jobs"]["find-jobs"]["if"], "duplicate scheduled runs are skipped")
        steps = wf["jobs"]["find-jobs"]["steps"]
        build = next(s for s in steps if s.get("id") == "profile")
        self.assertIn("pyyaml", build["run"])
        discover = next(s for s in steps if s.get("id") == "check")
        self.assertIn("steps.profile.outputs.ready == 'true'", discover["if"])

    def test_profile_is_committed_by_the_hourly_run(self):
        steps = json.dumps(self.workflows["job-alerts.yml"]["jobs"]["find-jobs"]["steps"])
        self.assertIn("config/candidate_profile.json", steps)
        self.assertIn("jobbot.profile.build_profile", steps)


if __name__ == "__main__":
    unittest.main(verbosity=2)
