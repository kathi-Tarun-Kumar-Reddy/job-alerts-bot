"""Explainable, weighted job matching against config/candidate_profile.json.

Dimension            Default weight   How it is measured
technical_skills     35   required/optional skills in the posting vs profile skills
role_relevance       25   title rules of your job types (+ semantic title similarity)
experience           15   parsed years vs your experience (unknown -> neutral 0.5)
responsibilities     15   all-MiniLM-L6-v2 similarity of requirement sentences to profile
location             10   your city > Remote India > other Indian city > India > unknown

Missing data never earns points: an unknown dimension gets a neutral, below-
threshold value and the result is flagged data_quality=LIMITED.
"""
import json
import math
import re
from pathlib import Path

from jobbot.core.config_loader import get_config
from jobbot.core import settings as user_settings
from jobbot.matching.job_description_cleaner import extract_requirements
from jobbot.matching.job_filters import experience_check, job_location
from jobbot.matching.location_utils import location_score

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"

# canonical skill -> regex alternatives (matched on lower-case text)
SKILL_PATTERNS = {
    "AWS": r"\baws\b|amazon web services",
    "Azure": r"\bazure\b(?!\s+container registry)",
    "GCP": r"\bgcp\b|google cloud",
    "Kubernetes": r"\bkubernetes\b|\bk8s\b",
    "EKS": r"\beks\b",
    "AKS": r"\baks\b",
    "GKE": r"\bgke\b",
    "OpenShift": r"\bopenshift\b",
    "Docker": r"\bdocker\b",
    "Helm": r"\bhelm\b",
    "Argo CD": r"\bargo\s?cd\b|\bargocd\b|\bargo\b",
    "GitOps": r"\bgitops\b",
    "Terraform": r"\bterraform\b",
    "CloudFormation": r"\bcloudformation\b",
    "Pulumi": r"\bpulumi\b",
    "Ansible": r"\bansible\b",
    "Chef/Puppet": r"\bchef\b|\bpuppet\b",
    "Jenkins": r"\bjenkins\b",
    "GitHub Actions": r"github actions",
    "GitLab CI": r"gitlab(?:\s|-)?ci",
    "Azure DevOps": r"azure devops",
    "CI/CD": r"\bci\s?/\s?cd\b|continuous integration|continuous delivery|continuous deployment",
    "Git": r"\bgit\b(?!hub|lab|ops)",
    "Linux": r"\blinux\b|\bunix\b|\brhel\b|\bubuntu\b",
    "Bash": r"\bbash\b|shell script",
    "Python": r"\bpython\b",
    "Go": r"\bgolang\b|\bgo\s+(?:language|programming)\b",
    "Java": r"\bjava\b(?!\s*(?:trust|key)stores?)",
    "PowerShell": r"\bpowershell\b",
    "Vault": r"\bvault\b",
    "External Secrets": r"external secrets",
    "Prometheus": r"\bprometheus\b",
    "Grafana": r"\bgrafana\b",
    "ELK": r"\belk\b|elasticsearch|kibana|logstash",
    "Splunk": r"\bsplunk\b",
    "Dynatrace": r"\bdynatrace\b",
    "Datadog": r"\bdatadog\b",
    "CloudWatch": r"\bcloudwatch\b",
    "Kafka": r"\bkafka\b|\bstrimzi\b",
    "Nginx": r"\bnginx\b",
    "Tomcat": r"\btomcat\b",
    "Istio/Envoy": r"\bistio\b|\benvoy\b|service mesh",
    "IAM": r"\biam\b",
    "VPC/Networking": r"\bvpc\b|networking|load balanc",
    "EC2": r"\bec2\b",
    "S3": r"\bs3\b",
    "EBS/EFS": r"\bebs\b|\befs\b",
    "Lambda": r"\blambda\b|serverless",
    "TLS/SSL": r"\btls\b|\bssl\b|certificates?",
    "Container Registry": r"container registry|\bacr\b|\becr\b|docker registry",
    "SQL": r"\bsql\b|mysql|postgres",
    "Redis": r"\bredis\b",
    "Maven/Gradle": r"\bmaven\b|\bgradle\b",
    "SonarQube": r"sonarqube",
    "Nexus/Artifactory": r"\bnexus\b|artifactory",
    # software development
    "JavaScript": r"\bjavascript\b|\becmascript\b",
    "TypeScript": r"\btypescript\b",
    "React": r"\breact(?:\.?js)?\b(?!\s+native)",
    "React Native": r"react native",
    "Angular": r"\bangular(?:js)?\b",
    "Vue": r"\bvue(?:\.?js)?\b",
    "Node.js": r"\bnode(?:\.?js)?\b",
    "HTML/CSS": r"\bhtml5?\b|\bcss3?\b",
    "Spring Boot": r"\bspring(?:\s?boot)?\b",
    "Hibernate": r"\bhibernate\b",
    "Django": r"\bdjango\b",
    "Flask": r"\bflask\b",
    "FastAPI": r"\bfastapi\b",
    "C#/.NET": r"\bc#|\.net\b|\bdotnet\b|asp\.net",
    "C++": r"\bc\+\+",
    "Kotlin": r"\bkotlin\b",
    "Swift/iOS": r"\bswift\b|\bios\b",
    "Android": r"\bandroid\b",
    "Flutter": r"\bflutter\b|\bdart\b",
    "PHP": r"\bphp\b|\blaravel\b",
    "Ruby": r"\bruby\b|\brails\b",
    "Scala": r"\bscala\b",
    "Microservices": r"micro-?services",
    "REST APIs": r"\brest(?:ful)?\s+(?:apis?|services?|web services?)\b|\brestful\b",
    "GraphQL": r"\bgraphql\b",
    "MongoDB": r"\bmongo(?:db)?\b",
    "NoSQL": r"\bnosql\b|\bcassandra\b|\bdynamodb\b",
    "Data Structures & Algorithms": r"data structures|algorithms",
    "System Design": r"system design|low[- ]level design|high[- ]level design",
    "Unit Testing": r"unit test|\bjunit\b|\bpytest\b|\bjest\b|\bmockito\b",
    # data and AI
    "Spark": r"\bspark\b|pyspark",
    "Hadoop": r"\bhadoop\b|\bhive\b",
    "Airflow": r"\bairflow\b",
    "Snowflake": r"\bsnowflake\b",
    "Databricks": r"\bdatabricks\b",
    "dbt": r"\bdbt\b",
    "BigQuery/Redshift": r"\bbigquery\b|\bredshift\b",
    "ETL": r"\betl\b|\belt\b|data pipelines?",
    "Data Warehousing": r"data warehous|data lake|\blakehouse\b",
    "Pandas/NumPy": r"\bpandas\b|\bnumpy\b",
    "Excel": r"\bexcel\b|spreadsheets?",
    "Power BI": r"power ?bi",
    "Tableau": r"\btableau\b",
    "Statistics": r"\bstatistic",
    "Machine Learning": r"machine learning|\bml\b",
    "Deep Learning": r"deep learning|neural network",
    "TensorFlow/PyTorch": r"\btensorflow\b|\bpytorch\b|\bkeras\b",
    "Scikit-learn": r"scikit|sklearn",
    "NLP": r"\bnlp\b|natural language",
    "LLM/GenAI": r"\bllms?\b|generative ai|\bgenai\b|\brag\b|prompt engineering|langchain",
    "Computer Vision": r"computer vision|\bopencv\b",
    # testing
    "Selenium": r"\bselenium\b",
    "Cypress": r"\bcypress\b",
    "Playwright": r"\bplaywright\b",
    "Appium": r"\bappium\b",
    "TestNG/Cucumber": r"\btestng\b|\bcucumber\b|\bbdd\b",
    "API Testing": r"api testing|\bpostman\b|rest assured",
    "Performance Testing": r"performance testing|\bjmeter\b|\bgatling\b|\bk6\b",
    "Manual Testing": r"manual testing|test cases|test plans?",
    "Jira": r"\bjira\b",
    # IT support and security
    "Windows Server": r"windows server|\bwindows\b",
    "Active Directory": r"active directory|\bldap\b",
    "ITIL": r"\bitil\b|incident management|change management",
    "ServiceNow": r"\bservicenow\b",
    "Networking": r"\btcp/ip\b|\bdns\b|\bdhcp\b|\brouting\b|\bswitching\b|\bccna\b",
    "VMware": r"\bvmware\b|\bvsphere\b|\besxi\b",
    "Office 365": r"office 365|\bo365\b|microsoft 365|\bintune\b",
    "SIEM": r"\bsiem\b|\bqradar\b|\bsentinel\b",
    "Firewalls": r"firewall|\bids\b|\bips\b|palo alto|fortinet",
    "Vulnerability Management": r"vulnerabilit|\bnessus\b|\bqualys\b|\bvapt\b|penetration test|burp suite",
    "OWASP": r"\bowasp\b",
    "Compliance (ISO/SOC2)": r"iso ?27001|\bsoc ?2\b|\bgdpr\b|\bpci\b",
}
_COMPILED = {name: re.compile(p) for name, p in SKILL_PATTERNS.items()}

OPTIONAL_HEADER = re.compile(r"(nice|good)[ -]to[ -]have|preferred|bonus|desirable|optional|plus points|added advantage")
REQUIRED_HEADER = re.compile(r"requirement|qualification|must[ -]have|what you('|’)ll (need|bring)|skills|responsibilit|what you will do|about the role|experience")
OPTIONAL_INLINE = re.compile(r"nice to have|good to have|is a plus|\ba plus\b|preferred|bonus|desirable|added advantage|exposure to")

_ROLE_CACHE = {}


def _role_regexes(roles):
    key = (roles["score_strong"], roles["score_medium"], roles["score_negative"])
    if key not in _ROLE_CACHE:
        _ROLE_CACHE[key] = tuple(re.compile(p or r"(?!x)x") for p in key)
    return _ROLE_CACHE[key]


def load_profile(path=None):
    return json.loads(Path(path or user_settings.PROFILE_FILE).read_text(encoding="utf-8"))


def detect_skills(text):
    lower = (text or "").lower()
    return {name for name, pattern in _COMPILED.items() if pattern.search(lower)}


def candidate_skills(profile):
    """canonical skill -> credit (primary 1.0, secondary 0.85)."""
    skills = profile["technical_skills"]
    credit = {}
    for weight, group in ((0.85, skills.get("secondary", [])), (1.0, skills.get("primary", []))):
        for item in group:
            # A generated profile stores canonical names; a hand-written one may use free text.
            for name in ({item} if item in SKILL_PATTERNS else detect_skills(item)):
                credit[name] = max(credit.get(name, 0), weight)
    # Responsibilities are real experience too (e.g. "Kafka-based integrations").
    for item in profile.get("responsibilities", []):
        for name in detect_skills(item):
            credit.setdefault(name, 0.85)
    return credit


def build_candidate_items(profile):
    skills = profile["technical_skills"]
    items = list(profile["responsibilities"])
    items.extend(f"Hands-on experience with {s}" for s in skills["primary"])
    items.extend(f"Experience supporting {s}" for s in skills["secondary"])
    return items


def split_required_optional(description):
    """Return (required_skills, optional_skills) found in the description."""
    required, optional = set(), set()
    mode = "required"
    for raw in re.split(r"\n+|(?<=[.;!?])\s+|[•●▪]", description or ""):
        line = raw.strip()
        if not line:
            continue
        lower = line.lower()
        is_header = len(line) <= 60 and (line.endswith(":") or len(line.split()) <= 6)
        if is_header and OPTIONAL_HEADER.search(lower):
            mode = "optional"
            continue
        if is_header and REQUIRED_HEADER.search(lower):
            mode = "required"
            continue
        found = detect_skills(line)
        if not found:
            continue
        if mode == "optional" or OPTIONAL_INLINE.search(lower):
            optional |= found
        else:
            required |= found
    return required, optional - required


def skill_dimension(job, cand_credit):
    text = f"{job.get('title', '')}\n{job.get('description', '')}"
    required, optional = split_required_optional(text)
    if not required and not optional:
        return 0.4, {"matched": [], "missing": [], "optional_missing": [], "known": False}
    num = sum(cand_credit.get(s, 0) for s in required) + 0.5 * sum(cand_credit.get(s, 0) for s in optional)
    den = len(required) + 0.5 * len(optional)
    score = num / den if den else 0.4
    matched = sorted(s for s in required | optional if s in cand_credit)
    missing = sorted(s for s in required if s not in cand_credit)
    optional_missing = sorted(s for s in optional if s not in cand_credit)
    return score, {"matched": matched, "missing": missing, "optional_missing": optional_missing, "known": True}


def role_keyword_score(title, roles=None):
    """How well a title fits your job types: 1.0 core title ... 0.15 another field."""
    strong_re, medium_re, negative_re = _role_regexes(roles or get_config()["roles"])
    lower = (title or "").lower()
    strong, medium = strong_re.search(lower), medium_re.search(lower)
    negative = negative_re.search(lower)
    if negative and not strong:
        return 0.15
    if strong:
        return 0.85 if negative else 1.0
    if medium:
        return 0.75
    return 0.3


def _dot(a, b):
    return float(sum(x * y for x, y in zip(a, b)))


def _similarity_matrix(left, right):
    try:
        import numpy as np  # available whenever sentence-transformers is installed
        return (np.asarray(left) @ np.asarray(right).T).tolist()
    except ImportError:
        return [[_dot(a, b) for b in right] for a in left]


class JobMatcher:
    def __init__(self, profile=None, config=None, encoder=None):
        self.profile = profile or load_profile()
        self.config = config or get_config()
        if encoder is None:
            from sentence_transformers import SentenceTransformer  # heavy import, only when needed
            encoder = SentenceTransformer(MODEL_NAME, device="cpu")
        self.model = encoder
        self.candidate_items = build_candidate_items(self.profile)
        self.candidate_embeddings = self._encode(self.candidate_items)
        self.skill_credit = candidate_skills(self.profile)
        roles = self.profile.get("candidate", {}).get("target_roles", [])
        self.role_embeddings = self._encode(roles) if roles else []

    def _encode(self, texts):
        vectors = self.model.encode(list(texts), normalize_embeddings=True, show_progress_bar=False)
        return [list(map(float, v)) for v in vectors]

    def _responsibilities(self, requirements):
        if not requirements:
            return 0.0, [], []
        sims = _similarity_matrix(self._encode(requirements), self.candidate_embeddings)
        best = [max(row) if row else 0.0 for row in sims]
        mean = sum(min(max(b, 0.0), 1.0) for b in best) / len(best)
        ranked = sorted(zip(requirements, best), key=lambda item: item[1], reverse=True)
        matched = [t for t, v in ranked if v >= 0.55][:5]
        missing = [t for t, v in ranked if v < 0.35][:5]
        return mean, matched, missing

    def _role(self, title):
        keyword = role_keyword_score(title, self.config["roles"])
        if not self.role_embeddings or not title:
            return keyword
        sims = _similarity_matrix(self._encode([title]), self.role_embeddings)[0]
        semantic = min(max((max(sims) - 0.3) / 0.5, 0.0), 1.0)
        return 0.8 * keyword + 0.2 * semantic

    def match(self, job):
        cfg = self.config["scoring"]
        weights = cfg["weights"]
        description = job.get("description", "") or ""
        requirements = extract_requirements(description)

        skill_score, skills = skill_dimension(job, self.skill_credit)
        role_score = self._role(job.get("title", ""))
        exp = experience_check(job, self.config)
        mean_similarity, matched, missing = self._responsibilities(requirements)
        responsibility_score = min(max((mean_similarity - 0.30) / 0.40, 0.0), 1.0)
        loc = job_location(job, self.config)
        loc_score = location_score(loc["status"])

        dims = {
            "technical_skills": (skill_score, f"{len(skills['matched'])} matched, {len(skills['missing'])} missing"
                                 if skills["known"] else "no recognisable skills in posting"),
            "role_relevance": (role_score, job.get("title", "")),
            "experience": (exp["score"], exp["label"]),
            "responsibilities": (responsibility_score, f"{len(requirements)} requirement sentences"),
            "location": (loc_score, loc["label"] or "Not stated"),
        }
        total = sum(weights[k] * v[0] for k, v in dims.items())
        limited = (
            len(description) < cfg["minimum_description_chars"]
            or len(requirements) < cfg["minimum_requirements_for_full_confidence"]
            or not skills["known"]
        )
        score = round(min(max(total, 0.0), 100.0), 2)
        if not math.isfinite(score):
            score = 0.0
        return {
            "score": score,
            "dimensions": {k: {"score": round(v[0], 3), "weight": weights[k],
                               "points": round(weights[k] * v[0], 2), "detail": v[1]} for k, v in dims.items()},
            "matched_skills": skills["matched"],
            "missing_skills": skills["missing"],
            "optional_missing_skills": skills["optional_missing"],
            "matched": matched,
            "missing": missing,
            "requirements_count": len(requirements),
            "responsibility_similarity": round(mean_similarity * 100, 2),
            "data_quality": "LIMITED" if limited else "FULL",
            "experience": exp,
            "location": loc,
        }
