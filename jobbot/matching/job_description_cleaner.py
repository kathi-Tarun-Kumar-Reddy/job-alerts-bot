import re
import html

TECH_SKILLS = [
    "aws", "azure", "gcp", "kubernetes", "docker",
    "terraform", "jenkins", "linux", "ansible",
    "helm", "argocd", "argo cd", "gitops",
    "ci/cd", "github actions", "python", "bash",
    "prometheus", "grafana", "splunk", "vault",
    "kafka", "eks", "ecs", "iam", "vpc",
    "cloudwatch", "nginx", "networking",
    "scripting", "infrastructure as code"
]

TECH_PATTERNS = [
    r"\bdeploy(?:ment|ing)?\b",
    r"\bautomati(?:on|ng|c)\b",
    r"\bmonitor(?:ing)?\b",
    r"\btroubleshoot(?:ing)?\b",
    r"\bincident management\b",
    r"\bproduction support\b",
    r"\bcloud infrastructure\b",
    r"\bcontainer(?:ized|ization)?\b",
    r"\bsecurity policies\b",
    r"\bload balancing\b",
    r"\bcontinuous integration\b",
    r"\bcontinuous delivery\b",
    r"\bsite reliability\b"
]

REQUIREMENT_PATTERNS = [
    r"\bexperience (?:with|in|using)\b",
    r"\bknowledge of\b",
    r"\bproficiency in\b",
    r"\bfamiliarity with\b",
    r"\bhands.on experience\b",
    r"\bability to\b",
    r"\bresponsible for\b",
    r"\bmanage\b",
    r"\bmaintain\b",
    r"\bimplement\b",
    r"\bconfigure\b",
    r"\bdevelop\b",
    r"\bbuild\b",
    r"\bsupport\b",
    r"\bdesign\b",
    r"\btroubleshoot\b"
]

EXCLUDED = [
    "about us",
    "who we are",
    "company overview",
    "our mission",
    "our vision",
    "our culture",
    "our customers",
    "our clients",
    "equal opportunity",
    "diversity and inclusion",
    "we believe",
    "we celebrate",
    "great place to work",
    "fortune 500",
    "health insurance",
    "paid time off",
    "employee benefits",
    "privacy policy",
    "recruitment process",
    "award-winning",
    "industry leader",
    "our product",
    "our platform",
    "our technology",
    "our solution",
    "customer experiences",
    "empowers financial institutions",
    "connects freight brokers",
    "collaboration cloud",
    "transportation management system",
    "mobile threat defense",
    "banking technology company"
]


def normalize(text):
    text = html.unescape(text or "")

    text = re.sub(
        r"<(?:br|li|p|div|h[1-6])\b[^>]*>",
        "\n",
        text,
        flags=re.I
    )

    text = re.sub(r"<[^>]+>", " ", text)

    text = re.sub(r"[ \t]+", " ", text)

    return text.strip()


def is_technical(sentence):
    lower = sentence.lower()

    if any(phrase in lower for phrase in EXCLUDED):
        return False

    has_skill = any(
        re.search(
            r"(?<!\w)" + re.escape(skill) + r"(?!\w)",
            lower
        )
        for skill in TECH_SKILLS
    )

    has_technical_action = any(
        re.search(pattern, lower)
        for pattern in TECH_PATTERNS
    )

    has_requirement = any(
        re.search(pattern, lower)
        for pattern in REQUIREMENT_PATTERNS
    )

    return (
        has_skill or
        (has_technical_action and has_requirement)
    )


def extract_requirements(description):
    text = normalize(description)

    sentences = re.split(
        r"(?<=[.!?;])\s+|\n+|[•●]",
        text
    )

    requirements = []
    seen = set()

    for sentence in sentences:
        sentence = sentence.strip(" -:;,.")
        lower = sentence.lower()

        if not 20 <= len(sentence) <= 450:
            continue

        if not is_technical(sentence):
            continue

        if lower in seen:
            continue

        seen.add(lower)
        requirements.append(sentence)

    return requirements[:60]
