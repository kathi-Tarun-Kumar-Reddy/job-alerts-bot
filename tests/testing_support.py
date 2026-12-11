"""Shared test helpers: a deterministic fake sentence encoder and fake Telegram."""
import copy
import hashlib
import json
import math
import re
from pathlib import Path

from jobbot.core import config_loader

REPO = Path(__file__).resolve().parent.parent

DIM = 256


class FakeEncoder:
    """Bag-of-words hashing encoder: similar wording -> similar vectors."""

    def encode(self, texts, normalize_embeddings=True, show_progress_bar=False):
        vectors = []
        for text in texts:
            vec = [0.0] * DIM
            for word in re.findall(r"[a-z0-9]+", text.lower()):
                if len(word) < 3:
                    continue
                vec[int(hashlib.md5(word.encode()).hexdigest(), 16) % DIM] += 1.0
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            vectors.append([v / norm for v in vec])
        return vectors


def make_config(**overrides):
    config = config_loader.load_config(REPO / "config" / "config.json")
    config = copy.deepcopy(config)
    config["dry_run"] = False
    config["sources"]["workday"]["enabled"] = False     # opt-in per test (tests/test_workday.py)
    for dotted, value in overrides.items():
        target = config
        keys = dotted.split("__")
        for key in keys[:-1]:
            target = target[key]
        target[keys[-1]] = value
    return config


def profile():
    return json.loads((REPO / "tests" / "fixtures" / "sample_profile.json").read_text(encoding="utf-8"))


class FakeTelegram:
    """Records every call; never touches the network."""

    def __init__(self, configured=True, fail=False):
        self.sent = []
        self.answers = []
        self.updates = []
        self.chat_id = "1001"
        self._configured = configured
        self.fail = fail

    @property
    def configured(self):
        return self._configured

    def send_message(self, text, reply_markup=None, parse_mode="HTML", chat_id=None):
        if self.fail:
            from jobbot.telegram.telegram_notifier import TelegramError
            raise TelegramError("simulated failure")
        self.sent.append({"text": text, "reply_markup": reply_markup, "parse_mode": parse_mode})
        return {"message_id": len(self.sent)}

    def answer_callback(self, callback_id, text):
        self.answers.append((callback_id, text))

    def get_updates(self, offset=None, timeout=0):
        self.last_offset = offset
        return [u for u in self.updates if offset is None or u["update_id"] >= offset]


DEVOPS_DESCRIPTION = """
About the role:
We are hiring a DevOps Engineer for our Hyderabad platform team.

Requirements:
- 4-6 years of experience in DevOps or SRE roles.
- Hands-on experience with AWS (EKS, EC2, VPC, IAM) and Kubernetes.
- Experience building CI/CD pipelines using Jenkins and Git.
- Strong knowledge of Terraform and Ansible for infrastructure automation.
- Experience deploying containerized applications using Docker, Helm and Argo CD (GitOps).
- Troubleshoot production incidents and monitor applications with Grafana and Prometheus.
- Linux administration and Bash scripting.

Nice to have:
- Exposure to Python.
- Familiarity with Kafka.
"""

JAVA_DESCRIPTION = """
Requirements:
- 5 years of experience developing Java Spring Boot microservices.
- Build REST APIs and React front-end components.
- Experience with SQL databases and unit testing.
- Design object-oriented code and participate in code reviews.
"""
