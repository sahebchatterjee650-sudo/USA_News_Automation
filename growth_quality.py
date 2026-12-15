"""Deterministic editorial helpers for Digital Orbit growth reports."""
import re

RULES = [
    ("weather", ["weather", "storm", "hurricane", "flood", "rain", "snow", "heat", "power outage"], "আবহাওয়া ও প্রাকৃতিক পরিস্থিতি নিয়ে", "weather and its reported impact on communities"),
    ("geopolitics", ["ukraine", "russia", "zelensky", "putin", "iran", "israel", "gaza", "military", "warship", "drone attack", "nato"], "আন্তর্জাতিক সংঘাত ও ভূরাজনীতি নিয়ে", "international conflict, diplomacy and reported developments"),
    ("politics", ["trump", "biden", "white house", "congress", "senate", "democrat", "democrats", "republican", "republicans", "election", "campaign", "president", "governor", "political", "politics", "vance"], "মার্কিন রাজনীতি ও সরকারি সিদ্ধান্ত নিয়ে", "US politics, public officials and government decisions"),
    ("law", ["judge", "court", "lawsuit", "ruling", "ban", "legal", "indictment", "investigation", "prosecutor"], "আদালত ও আইনি সিদ্ধান্ত নিয়ে", "a court action, legal decision or investigation"),
    ("technology", ["technology", "tech", "artificial intelligence", " ai ", "cyber", "hacker", "data center", "nvidia", "software"], "প্রযুক্তি ও সাইবার নিরাপত্তা নিয়ে", "technology, cybersecurity and practical implications"),
    ("business", ["business", "economy", "market", "stock", "jobs", "inflation", "prices", "retail", "shopping", "black friday"], "ব্যবসা ও অর্থনীতির সাম্প্রতিক পরিবর্তন নিয়ে", "business, markets and consumer or worker impact"),
    ("public_safety", ["explosion", "detonation", "lead", "fire", "police", "safety", "emergency", "outage", "missing", "rescue"], "জননিরাপত্তা ও জরুরি পরিস্থিতি নিয়ে", "public safety, emergency response and confirmed local impact"),
    ("transport", ["airport", "airline", "plane", "flight", "rail", "road", "travel", "parade", "traffic"], "পরিবহন ও যাতায়াত সংক্রান্ত খবর নিয়ে", "transportation, travel disruptions and practical updates"),
    ("sports", ["cricket", "icc", "ipl", "wpl", "bcci", "football", "soccer", "fifa", "uefa", "tennis", "atp", "wta", "badminton", "bwf", "olympics", "formula 1", "f1", "motogp", "nba", "fiba", "basketball", "nfl", "mlb", "rugby", "golf", "athletics", "esports", "tournament", "championship", "playoff", "match", "team"], "বিশ্ব ক্রীড়া, ম্যাচের ফল ও খেলোয়াড়দের খবর নিয়ে", "global sports results, verified match developments and athlete stories"),
    ("gaming", ["esports", "gaming", "video game", "game release", "playstation", "xbox", "nintendo", "twitch", "steam"], "গেমিং ও ই-স্পোর্টসের খবর নিয়ে", "gaming, esports competitions and verified game industry updates"),
    ("youth", ["student", "students", "university", "college", "scholarship", "internship", "career", "skills training", "apprenticeship", "education"], "শিক্ষা, দক্ষতা ও তরুণদের সুযোগ নিয়ে", "education, skills, career opportunities and youth-relevant developments"),
    ("human_interest", ["dog show", "coonhound", "community", "deaf soccer", "school band", "charity", "volunteer", "family"], "মানুষ ও সমাজের গুরুত্বপূর্ণ ঘটনা নিয়ে", "a human-interest or community story"),
    ("science", ["science", "research", "study", "space", "nasa", "scientist"], "বিজ্ঞান ও গবেষণার নতুন তথ্য নিয়ে", "a science or research development and what findings mean"),
]

def _text(title, description=""):
    value = re.sub(r"https?://\S+", " ", f"{title or ''} {description or ''}".lower())
    return " " + re.sub(r"[^a-z0-9]+", " ", value).strip() + " "

def classify_topic(title, description=""):
    raw = f"{title or ''} {description or ''}".lower()
    normalized = _text(title, description)

    # Financial-market and macroeconomic headlines should not be mislabeled
    # as technology merely because an AI company or AI term is also mentioned.
    financial_signals = (
        "stock", "stocks", "share price", "market", "inflation", "interest rate",
        "rate hike", "federal reserve", "fed decision", "unemployment", "jobs report",
        "payroll", "wages", "mortgage", "consumer price", "economic growth",
    )
    if any(re.search(r"\b" + re.escape(term) + r"\b", normalized) for term in financial_signals):
        return "business", "ব্যবসা ও অর্থনীতির সাম্প্রতিক পরিবর্তন নিয়ে", "business, markets and consumer or worker impact"

    for category, keywords, bn, en in RULES:
        if any((key in raw if " " in key else f" {key} " in normalized) for key in keywords):
            return category, bn, en
    return "general", "যুক্তরাষ্ট্রের সাম্প্রতিক সাধারণ খবর নিয়ে", "a general US news update; verify the linked source for full details"

def is_low_value_broadcast_title(title):
    """Return a reason for skipping livestreams and routine roundup videos."""
    text = re.sub(r"\s+", " ", (title or "")).strip()
    patterns = [
        (r"^(?:live|watch live|watch: live|streaming live)\b", "livestream or live broadcast title"),
        (r"\b(?:live stream|live coverage|live blog|full broadcast|full episode|full show)\b", "full livestream/broadcast rather than a discrete news story"),
        (r"\b(?:abc|cbs|nbc|cnn|fox)\s+news\s+live\b", "continuous news channel stream"),
        (r"^(?:top stories (?:of the day|today)|daily news roundup|weekly news roundup|news recap)\b", "routine roundup/recap rather than a distinct story"),
    ]
    for pattern, reason in patterns:
        if re.search(pattern, text, re.IGNORECASE):
            return reason
    return ""

def discussion_prompt(title, description=""):
    category, _, _ = classify_topic(title, description)
    prompts = {
        "weather": "Which affected area or practical update should we verify next?",
        "geopolitics": "Which confirmed development or diplomatic response should we explain next?",
        "politics": "Which policy detail or official response deserves closer examination?",
        "law": "What part of the ruling or legal process should we explain next?",
        "technology": "Which security or real-world impact should we examine next?",
        "business": "Which verified figure or consumer impact should we break down next?",
        "public_safety": "Which confirmed safety update should viewers know next?",
        "transport": "Which route, airport or passenger impact needs a clearer update?",
        "sports": "Which result, fixture or athlete development should we verify next?",
        "gaming": "Which esports result or gaming industry update should we explain next?",
        "youth": "Which student opportunity, skill or career detail should we verify next?",
        "human_interest": "Which part of this community story would you like more context on?",
        "science": "What does the evidence show, and what remains uncertain?",
        "general": "Which confirmed detail would help make this story clearer?",
    }
    return prompts[category]

def _clip_words(value, limit):
    words = (value or "").split()
    if len(words) <= limit:
        return value
    return " ".join(words[:limit]).rstrip(" ,:;-") + "…"

def build_hooks_and_titles(title, description=""):
    """Create varied, topic-specific factual packaging drafts; never predict virality."""
    headline = re.sub(r"\s+", " ", (title or "This latest US update")).strip().rstrip(".")
    category, _, _ = classify_topic(headline, description)
    subject = _clip_words(headline, 10)

    angles = {
        "weather": ("the official forecast and alert details", "Which details in the latest forecast are confirmed?"),
        "geopolitics": ("the confirmed development and diplomatic response", "What has each side or official source confirmed?"),
        "politics": ("the decision, vote or official response", "What does the source say was decided?"),
        "law": ("the court action and what the ruling says", "What did the court actually decide?"),
        "technology": ("the technical claim and its reported impact", "What does the source actually say the technology does?"),
        "business": ("the numbers, policy or market move", "Which verified figure matters most in this report?"),
        "public_safety": ("the official update and confirmed safety information", "What have officials confirmed so far?"),
        "transport": ("the travel update and reported route impact", "Which routes or services does the source identify?"),
        "sports": ("the verified result, key moment and next fixture", "What is confirmed about the result, standings or next fixture?"),
        "gaming": ("the esports result or game-industry change", "What is confirmed, and why does it matter to players?"),
        "youth": ("the practical opportunity and eligibility details", "Who can apply, and what are the verified requirements?"),
        "human_interest": ("the people at the center of the story", "What detail best explains the people behind this headline?"),
        "science": ("the research finding and what the evidence supports", "What did the researchers actually report?"),
        "general": ("the specific development and confirmed details", "Which detail is directly supported by the source?"),
    }
    angle, question = angles[category]

    hooks = [
        f"{subject}: {angle}.",
        f"{question} Here are the source-backed details.",
        f"What is confirmed about {subject}—and what is still unknown?",
    ]

    decision_pattern = r"\b(votes?|voted|passes|passed|signs|signed|rules|ruled|orders?|ordered|approves|approved|rejects|rejected|announces|announced)\b"
    number_pattern = r"(?:\$\s?\d[\d,.]*|\b\d+(?:\.\d+)?\s?%|\b\d[\d,.]*\s?(?:million|billion|trillion))"
    if re.search(decision_pattern, headline, re.IGNORECASE):
        title_angle = "Decision & Official Response"
    elif re.search(number_pattern, headline, re.IGNORECASE):
        title_angle = "The Numbers Explained"
    else:
        title_angle = {
            "weather": "Forecast & Alerts",
            "geopolitics": "Confirmed Developments",
            "politics": "Policy & Government",
            "law": "What the Ruling Says",
            "technology": "Technology Explained",
            "business": "Markets & Economy",
            "public_safety": "Official Safety Update",
            "transport": "Travel Impact",
            "sports": "Result & Next Step",
            "gaming": "Esports & Gaming Update",
            "youth": "Student & Career Opportunity",
            "human_interest": "The People Behind the Story",
            "science": "What the Evidence Shows",
            "general": "The Key Facts",
        }[category]

    titles = [
        _clip_words(headline, 13),
        f"{_clip_words(headline, 9)}: {title_angle}",
        f"What the Source Confirms: {_clip_words(headline, 9)}",
    ]
    return hooks, titles
