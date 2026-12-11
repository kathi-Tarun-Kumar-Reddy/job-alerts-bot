"""Location extraction and normalisation for Indian job searches.

Statuses, best first for the user: PREFERRED_CITY (the city in my_settings.json),
REMOTE_INDIA, INDIA_CITY (any other Indian city), INDIA (country only), UNKNOWN,
FOREIGN. Never invents a location: if nothing recognisable is present the result
is UNKNOWN, which is different from an explicitly foreign posting.
"""
import re

PREFERRED_CITY = "PREFERRED_CITY"
INDIA_CITY = "INDIA_CITY"
REMOTE_INDIA = "REMOTE_INDIA"
INDIA = "INDIA"
FOREIGN = "FOREIGN"
UNKNOWN = "UNKNOWN"

ELIGIBLE_STATUSES = {PREFERRED_CITY, INDIA_CITY, REMOTE_INDIA, INDIA}

# canonical name -> aliases (lower case, matched on word boundaries)
CITY_ALIASES = {
    "Hyderabad": ["hyderabad", "secunderabad", "hitec city", "hitech city", "gachibowli",
                  "madhapur", "kondapur", "cyberabad", "nanakramguda", "hyd"],
    "Bengaluru": ["bengaluru", "bangalore", "bengalore", "blr"],
    "Pune": ["pune", "hinjewadi"],
    "Chennai": ["chennai", "madras"],
    "Mumbai": ["mumbai", "navi mumbai", "bombay", "thane"],
    "Delhi NCR": ["delhi ncr", "new delhi", "delhi", "ncr"],
    "Noida": ["noida", "greater noida"],
    "Gurugram": ["gurugram", "gurgaon"],
    "Kolkata": ["kolkata", "calcutta"],
    "Kochi": ["kochi", "cochin"],
    "Kerala": ["kerala"],
    "Coimbatore": ["coimbatore"],
    "Puducherry": ["puducherry", "pondicherry"],
    "Ahmedabad": ["ahmedabad", "gandhinagar"],
    "Jaipur": ["jaipur"],
    "Indore": ["indore"],
    "Chandigarh": ["chandigarh", "mohali", "panchkula"],
    "Thiruvananthapuram": ["thiruvananthapuram", "trivandrum", "technopark"],
    "Visakhapatnam": ["visakhapatnam", "vizag"],
    "Vijayawada": ["vijayawada"],
    "Bhubaneswar": ["bhubaneswar"],
    "Nagpur": ["nagpur"],
    "Mysuru": ["mysuru", "mysore"],
    "Mangaluru": ["mangaluru", "mangalore"],
    "Warangal": ["warangal"],
    "Lucknow": ["lucknow"],
    "Faridabad": ["faridabad"],
    "Ghaziabad": ["ghaziabad"],
    "Telangana": ["telangana"],
    "Karnataka": ["karnataka"],
    "Maharashtra": ["maharashtra"],
    "Tamil Nadu": ["tamil nadu"],
    "Vadodara": ["vadodara", "baroda"],
    "Surat": ["surat"],
    "Bhopal": ["bhopal"],
    "Nashik": ["nashik"],
    "Nagercoil": ["nagercoil"],
    "Madurai": ["madurai"],
    "Tiruchirappalli": ["tiruchirappalli", "trichy"],
    "Hubballi": ["hubballi", "hubli"],
    "Guwahati": ["guwahati"],
    "Patna": ["patna"],
    "Ranchi": ["ranchi"],
    "Dehradun": ["dehradun"],
    "Raipur": ["raipur"],
    "Goa": ["goa", "panaji"],
    "Kozhikode": ["kozhikode", "calicut"],
    "Guntur": ["guntur"],
    "Tirupati": ["tirupati"],
    "Kakinada": ["kakinada"],
}

CITIES = sorted(CITY_ALIASES)

FOREIGN_MARKERS = [
    "united states", "usa", "u.s.", "canada", "united kingdom", "england", "london",
    "germany", "berlin", "munich", "france", "paris", "australia", "sydney", "melbourne",
    "singapore", "poland", "warsaw", "netherlands", "amsterdam", "ireland", "dublin",
    "spain", "madrid", "barcelona", "portugal", "lisbon", "japan", "tokyo", "china",
    "shanghai", "beijing", "philippines", "manila", "vietnam", "brazil", "sao paulo",
    "mexico", "argentina", "colombia", "chile", "uae", "dubai", "abu dhabi", "saudi",
    "riyadh", "qatar", "israel", "tel aviv", "sweden", "stockholm", "denmark",
    "copenhagen", "norway", "finland", "switzerland", "zurich", "austria", "vienna",
    "belgium", "italy", "milan", "czech", "prague", "romania", "bucharest", "hungary",
    "budapest", "new zealand", "south africa", "malaysia", "kuala lumpur", "indonesia",
    "jakarta", "korea", "seoul", "hong kong", "taiwan", "pakistan", "bangladesh",
    "sri lanka", "nepal", "egypt", "turkey", "istanbul", "new york", "san francisco",
    "seattle", "austin", "boston", "chicago", "toronto", "vancouver", "europe", "emea",
    "latam", "americas", "north america", "costa rica", "serbia", "ukraine", "greece",
    "thailand", "bangkok", "cambodia", "uruguay", "peru", "washington", "d.c.", "maryland",
    "virginia", "california", "texas", "dallas", "new jersey", "florida", "colorado", "utah",
    "oregon", "north carolina", "massachusetts", "illinois", "ohio", "pennsylvania", "arizona",
    "minnesota", "michigan", "atlanta", "denver", "los angeles", "san jose", "ontario", "quebec",
    "montreal", "edinburgh", "manchester", "belfast", "krakow", "wroclaw", "lithuania", "estonia",
]

# Short tokens that are only reliable inside a short location field.
SHORT_FOREIGN_MARKERS = ["us", "uk", "ca", "de", "remote - us", "remote us"]

_REMOTE = re.compile(r"\b(remote|work from home|wfh|anywhere|distributed)\b")

_ALIAS_PATTERNS = [
    (canonical, re.compile(r"(?<![a-z])" + re.escape(alias) + r"(?![a-z])"))
    for canonical, aliases in CITY_ALIASES.items()
    for alias in sorted(aliases, key=len, reverse=True)
]
_FOREIGN_PATTERNS = [re.compile(r"(?<![a-z])" + re.escape(m) + r"(?![a-z])") for m in FOREIGN_MARKERS]
_SHORT_FOREIGN_PATTERNS = [re.compile(r"(?<![a-z])" + re.escape(m) + r"(?![a-z])")
                           for m in SHORT_FOREIGN_MARKERS]


def extract_cities(text):
    """Return canonical Indian city names in order of first appearance."""
    lower = (text or "").lower()
    found = []
    positions = {}
    for canonical, pattern in _ALIAS_PATTERNS:
        match = pattern.search(lower)
        if match and canonical not in positions:
            positions[canonical] = match.start()
    for canonical in sorted(positions, key=positions.get):
        found.append(canonical)
    # "hyd" and "ncr" are only trusted next to other location words; drop them if they
    # were the only evidence inside long free text.
    if len(lower) > 120:
        if "Hyderabad" in found and not re.search(r"hyderabad|secunderabad|hitec|gachibowli|madhapur|kondapur|cyberabad", lower):
            found.remove("Hyderabad")
    return found


def _configured_city():
    try:
        from jobbot.core.config_loader import get_config   # lazy: avoids an import cycle
        locations = get_config()["locations"]
        return locations.get("preferred_cities") or locations["preferred_city"]
    except Exception:          # no configuration available (e.g. a stand-alone tool)
        return None


def classify_location(text, india_source=False, preferred_city=None):
    """Classify a location string.

    india_source=True means the posting came from an India-only job board, so a bare
    "Remote" means remote within India. preferred_city (one city or a list) defaults to
    the configured city or cities.
    """
    raw = (text or "").strip()
    lower = raw.lower()
    if not lower:
        return {"status": UNKNOWN, "cities": [], "label": ""}

    cities = extract_cities(lower)
    mentions_india = bool(re.search(r"\bindia\b", lower)) or bool(re.search(r",\s*in\s*$", lower))
    foreign = any(p.search(lower) for p in _FOREIGN_PATTERNS)
    if len(lower) <= 80 and any(p.search(lower) for p in _SHORT_FOREIGN_PATTERNS):
        foreign = True
    remote = bool(_REMOTE.search(lower))

    # Hyderabad, Pakistan (Sindh) must not be confused with Hyderabad, India.
    if "pakistan" in lower and not mentions_india:
        return {"status": FOREIGN, "cities": [], "label": raw[:120]}

    if cities:
        preferred = preferred_city or _configured_city()
        preferred = [preferred] if isinstance(preferred, str) else (preferred or [])
        status = PREFERRED_CITY if any(c in cities for c in preferred) else INDIA_CITY
        label = ", ".join(cities)
        if remote:
            label += " (remote/hybrid mentioned)"
        return {"status": status, "cities": cities, "label": label}

    if remote and (mentions_india or (india_source and not foreign)):
        return {"status": REMOTE_INDIA, "cities": [], "label": "Remote (India)"}

    if mentions_india:
        return {"status": INDIA, "cities": [], "label": "India"}

    if foreign:
        return {"status": FOREIGN, "cities": [], "label": raw[:120]}

    return {"status": UNKNOWN, "cities": [], "label": raw[:120]}


def location_score(status):
    """0..1 preference used by the matcher (your city first)."""
    return {
        PREFERRED_CITY: 1.0,
        REMOTE_INDIA: 0.8,
        INDIA_CITY: 0.7,
        INDIA: 0.6,
        UNKNOWN: 0.4,
        FOREIGN: 0.0,
    }.get(status, 0.4)
