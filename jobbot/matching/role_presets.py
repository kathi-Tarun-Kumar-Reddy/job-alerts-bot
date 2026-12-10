"""Job families a user can pick in config/my_settings.json ("job_types").

Each preset defines:
  title_patterns   regexes; a job title must match one of the selected presets
  strong / medium  regexes used to score how well a title fits (role relevance)
  markers          title words that identify this family; when the family is NOT
                   selected, titles containing them are skipped
  target_roles     example titles, compared semantically with job titles
  alert_keywords   suggested search words for Naukri / LinkedIn email alerts
"""

PRESETS = {
    "devops_cloud": {
        "label": "DevOps / Cloud / SRE / Platform",
        "title_patterns": [
            r"\bdevops\b", r"\bdev ops\b", r"\bsite reliability\b", r"\bsre\b", r"\bplatform engineer",
            r"\bcloud engineer", r"\bcloud infrastructure engineer", r"\bcloud operations engineer",
            r"\binfrastructure engineer", r"\bkubernetes engineer", r"\bci/cd engineer",
            r"\bbuild and release engineer", r"\brelease engineer", r"\bbuild engineer",
            r"\bdeployment engineer", r"\bdevsecops\b", r"\bmlops\b", r"\baiops\b", r"\bllmops\b",
            r"\bgitops\b", r"\breliability engineer", r"\bproduction engineer",
            r"\bobservability engineer", r"\bmonitoring engineer",
            r"\baws (cloud |devops |infrastructure )?(engineer|administrator|admin|consultant|specialist)",
            r"\bazure (cloud |devops |infrastructure )?(engineer|administrator|admin|consultant|specialist)",
            r"\bgcp (cloud |devops |infrastructure )?(engineer|administrator|admin|consultant|specialist)",
            r"\bcloud (support |devops )?(administrator|admin|consultant|specialist|engineer)",
            r"\bkubernetes (administrator|admin|specialist|consultant)", r"\binfra(structure)? automation",
            r"\blinux (system |systems )?(administrator|admin|engineer)", r"\bsystems? reliability",
            r"\bterraform engineer",
        ],
        "strong": r"devops|dev ops|devsecops|site reliability|\bsre\b|platform engineer|cloud engineer|"
                  r"cloud infrastructure|cloud operations|kubernetes",
        "medium": r"infrastructure engineer|build (and|&) release|release engineer|ci/?cd engineer|"
                  r"systems? engineer|production engineer|reliability",
        "markers": ["devops", "site reliability", "platform engineer", "cloud engineer", "kubernetes"],
        "target_roles": ["DevOps Engineer", "Site Reliability Engineer", "Cloud Engineer", "Platform Engineer",
                         "Kubernetes Engineer", "CI/CD Engineer"],
        "alert_keywords": "DevOps Engineer, SRE, Cloud Engineer, Platform Engineer",
    },
    "software": {
        "label": "Software development (backend, frontend, full stack, mobile)",
        "title_patterns": [
            r"\bsoftware (development )?engineer", r"\bsoftware developer", r"\b(sde|swe)\b",
            r"\bback[ -]?end (engineer|developer)", r"\bfront[ -]?end (engineer|developer)",
            r"\bfull[ -]?stack (engineer|developer)",
            r"\b(java|python|golang|go|node(\.js)?|react|angular|vue|\.net|dotnet|c#|c\+\+|php|ruby|scala|kotlin)"
            r"( js)? (developer|engineer)",
            r"\bmember of technical staff", r"\bapplication developer", r"\bweb developer",
            r"\bmobile (engineer|developer)", r"\b(android|ios|flutter|react native) (engineer|developer)",
            r"\bapi developer",
        ],
        "strong": r"software engineer|software developer|software development engineer|\bsde\b|\bswe\b|"
                  r"back[ -]?end|front[ -]?end|full[ -]?stack|web developer|mobile developer|android|ios developer|"
                  r"member of technical staff",
        "medium": r"(java|python|golang|node|react|angular|vue|\.net|php|ruby|kotlin) (developer|engineer)|"
                  r"application developer|api developer",
        "markers": ["java developer", "full stack", "fullstack", "frontend", "front end", "backend developer",
                    "software developer", "web developer", "react developer", "api developer", "android developer",
                    "ios developer"],
        "target_roles": ["Software Engineer", "Backend Developer", "Full Stack Developer", "Frontend Developer",
                         "Software Development Engineer"],
        "alert_keywords": "Software Engineer, Backend Developer, Full Stack Developer",
    },
    "data": {
        "label": "Data (engineer, analyst, scientist, BI)",
        "title_patterns": [
            r"\bdata (engineer|analyst|scientist|modeler)", r"\banalytics engineer", r"\bbusiness intelligence",
            r"\bbi (developer|engineer|analyst)", r"\betl (developer|engineer)", r"\bbig data",
            r"\bsql developer", r"\bpower bi", r"\btableau developer", r"\bbusiness analyst",
            r"\breporting analyst",
        ],
        "strong": r"data engineer|data analyst|data scientist|analytics engineer|business intelligence|"
                  r"\bbi (developer|engineer|analyst)|\betl\b|big data",
        "medium": r"business analyst|sql developer|reporting analyst|data modeler|power bi|tableau",
        "markers": ["data engineer", "data scientist", "data analyst", "business intelligence", "etl developer",
                    "bi developer", "business analyst"],
        "target_roles": ["Data Engineer", "Data Analyst", "Data Scientist", "BI Developer", "Analytics Engineer"],
        "alert_keywords": "Data Engineer, Data Analyst, Data Scientist",
    },
    "ml_ai": {
        "label": "Machine learning / AI",
        "title_patterns": [
            r"\bmachine learning", r"\bml engineer", r"\bai engineer", r"\bai/ml\b", r"\bdeep learning",
            r"\bnlp (engineer|scientist)", r"\bcomputer vision", r"\bgen(erative)? ?ai\b", r"\bllm engineer",
            r"\bapplied scientist",
        ],
        "strong": r"machine learning|\bml engineer|\bai engineer|ai/ml|deep learning|\bnlp\b|computer vision|"
                  r"generative ai|\bgenai\b|\bllm\b|applied scientist",
        "medium": r"research scientist|data scientist",
        "markers": ["machine learning", "ml engineer", "ai engineer", "deep learning", "computer vision",
                    "nlp engineer"],
        "target_roles": ["Machine Learning Engineer", "AI Engineer", "GenAI Engineer", "NLP Engineer",
                         "Data Scientist"],
        "alert_keywords": "Machine Learning Engineer, AI Engineer, GenAI Engineer",
    },
    "qa_testing": {
        "label": "QA / Testing / SDET",
        "title_patterns": [
            r"\bqa\b", r"\bquality assurance", r"\bquality engineer", r"\btest (engineer|analyst|lead)",
            r"\btest automation", r"\bautomation test", r"\bsdet\b", r"\bengineer in test", r"\btester\b",
            r"\bperformance test", r"\bmanual test",
        ],
        "strong": r"\bqa\b|quality assurance|\bsdet\b|test automation|automation test|\btester\b|test engineer|"
                  r"quality engineer|engineer in test",
        "medium": r"test analyst|performance test|manual test|test lead",
        "markers": ["qa engineer", "test engineer", "sdet", "tester", "quality assurance", "automation test",
                    "qa analyst"],
        "target_roles": ["QA Engineer", "Automation Test Engineer", "SDET", "Software Test Engineer",
                         "Performance Test Engineer"],
        "alert_keywords": "QA Engineer, Automation Tester, SDET",
    },
    "it_support": {
        "label": "IT support / System and network administration",
        "title_patterns": [
            r"\b(it|technical|desktop|application|production|l1|l2|l3) support", r"\bsupport engineer",
            r"\bservice desk", r"\bhelp ?desk", r"\bsystems? administrator", r"\bsysadmin\b",
            r"\bnetwork (engineer|administrator|admin)", r"\bwindows (administrator|admin|engineer)",
            r"\bnoc engineer", r"\bit (administrator|admin|engineer|analyst|executive)",
            r"\bdatabase administrator", r"\bdba\b", r"\bvmware (engineer|administrator|admin)",
        ],
        "strong": r"support engineer|technical support|it support|desktop support|application support|"
                  r"production support|service desk|help ?desk|system administrator|systems administrator|"
                  r"sysadmin|network engineer|network administrator|\bdba\b|database administrator|noc engineer",
        "medium": r"\bit analyst|\bit executive|windows administrator|\bit engineer|vmware",
        "markers": ["desktop support", "service desk", "help desk", "helpdesk", "technical support", "it support",
                    "network engineer"],
        "target_roles": ["Technical Support Engineer", "Application Support Engineer", "System Administrator",
                         "Network Engineer", "IT Support Engineer"],
        "alert_keywords": "Technical Support Engineer, Application Support, System Administrator",
    },
    "security": {
        "label": "Cyber security",
        "title_patterns": [
            r"\bsecurity (engineer|analyst|consultant|specialist)", r"\bcyber ?security", r"\bsoc (analyst|engineer)",
            r"\bvapt\b", r"\bpenetration test", r"\bapplication security", r"\bcloud security",
            r"\biam (engineer|analyst)", r"\binformation security",
        ],
        "strong": r"security engineer|security analyst|cyber ?security|\bsoc\b|\bvapt\b|penetration test|appsec|"
                  r"application security|cloud security|information security",
        "medium": r"iam engineer|iam analyst|\bgrc\b|compliance analyst",
        "markers": ["security analyst", "soc analyst", "cyber security", "cybersecurity", "penetration test"],
        "target_roles": ["Security Engineer", "SOC Analyst", "Cloud Security Engineer", "Cybersecurity Analyst",
                         "Application Security Engineer"],
        "alert_keywords": "Security Engineer, SOC Analyst, Cyber Security",
    },
}

# Titles that are never technical job openings.
ALWAYS_EXCLUDED = ["sales engineer", "presales", "pre-sales", "account executive", "account manager",
                   "recruiter", "talent acquisition", "business development", "marketing"]
ENTRY_LEVEL_TITLES = ["intern", "trainee", "apprentice"]
SENIOR_TITLES = ["manager", "director", "principal", "architect", "head of", "vice president", "vp ",
                 "distinguished"]


def role_rules(job_types, extra_keywords=(), exclude_keywords=(), include_senior=False, include_entry=False):
    """Build config["roles"] from the selected presets."""
    import re
    selected = [PRESETS[t] for t in job_types]
    others = [p for name, p in PRESETS.items() if name not in job_types]
    patterns = [p for preset in selected for p in preset["title_patterns"]]
    patterns += [r"\b" + re.escape(k.lower().strip()) + r"\b" for k in extra_keywords if k.strip()]
    selected_markers = {m for preset in selected for m in preset["markers"]}
    excluded = [m for preset in others for m in preset["markers"] if m not in selected_markers]
    excluded += ALWAYS_EXCLUDED + [k.lower().strip() for k in exclude_keywords if k.strip()]
    if not include_entry:
        excluded += ENTRY_LEVEL_TITLES
    return {
        "target_patterns": list(dict.fromkeys(patterns)),
        "excluded_titles": list(dict.fromkeys(excluded)),
        "excluded_seniority": [] if include_senior else list(SENIOR_TITLES),
        "score_strong": "|".join(f"(?:{p['strong']})" for p in selected),
        "score_medium": "|".join(f"(?:{p['medium']})" for p in selected),
        "score_negative": "|".join(f"(?:{p['strong']})|(?:{p['medium']})" for p in others) or r"(?!x)x",
    }


def target_roles(job_types):
    return [r for t in job_types for r in PRESETS[t]["target_roles"]]


def alert_keywords(job_types):
    return "; ".join(PRESETS[t]["alert_keywords"] for t in job_types)
