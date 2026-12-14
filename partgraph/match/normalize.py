"""Turn messy identifiers, materials, sizes and supplier names into one vocabulary.

Every function here is deterministic and returns None when it can't tell,
instead of guessing. 'Unknown' is a valid answer; matching treats it as
'no evidence either way'.
"""

import re
from dataclasses import dataclass

from rapidfuzz import fuzz

from partgraph.extract.units import UnitError, parse_length_mm

# ---------- Part numbers ----------

# Every way the data spells a part family -> one standard prefix.
PREFIX_ALIASES = {
    "BRK": "BRK", "BKT": "BRK", "BRKT": "BRK", "BRACKET": "BRK",
    "PNL": "PNL", "PANEL": "PNL",
    "HSG": "HSG", "HOUSING": "HSG",
    "SHF": "SHF", "SHFT": "SHF", "SHAFT": "SHF",
    "BSH": "BSH", "BUSH": "BSH", "BUSHING": "BSH",
    "FST": "FST", "BOLT": "FST", "FASTENER": "FST",
}
PREFIX_CATEGORY = {"BRK": "bracket", "PNL": "panel", "HSG": "housing",
                   "SHF": "shaft", "BSH": "bushing", "FST": "fastener"}

_REV_WORD = re.compile(r"\bREV\.?\s*([A-Z])\b")
_PREFIX_NUMBER = re.compile(r"^([A-Z]+)[\s\-_]*(\d+)(.*)$")


@dataclass(frozen=True)
class PartId:
    key: str               # e.g. 'BRK-42' or 'BRK-42-HD'
    revision: str | None   # e.g. 'B', or None if not stated

    @property
    def category(self) -> str:
        return PREFIX_CATEGORY[self.key.split("-")[0]]


def normalize_part_number(text: str | None) -> PartId | None:
    """'BRK-0042', 'brk42', 'BKT42-B', 'Bracket 42 Rev B' -> PartId('BRK-42', rev).

    A single trailing letter is read as a revision; longer suffixes (like 'HD')
    are kept as part of the key, because they usually mean a different part.
    """
    if not text:
        return None
    s = re.sub(r"\(.*?\)", " ", text.upper())       # drop parenthetical notes
    revision = None
    rev_match = _REV_WORD.search(s)
    if rev_match:
        revision = rev_match.group(1)
        s = _REV_WORD.sub(" ", s)
    match = _PREFIX_NUMBER.match(s.strip())
    if not match:
        return None
    prefix = PREFIX_ALIASES.get(match.group(1))
    if prefix is None:
        return None
    number = int(match.group(2))
    variant = []
    for token in re.split(r"[\s\-_]+", match.group(3).strip()):
        if not token:
            continue
        if len(token) == 1 and token.isalpha():
            revision = revision or token
        elif token.isalnum():
            variant.append(token)
    key = f"{prefix}-{number}" + "".join(f"-{v}" for v in variant)
    return PartId(key=key, revision=revision)


# ---------- Materials ----------

@dataclass(frozen=True)
class Material:
    family: str            # steel, stainless, aluminum, bronze, brass, nylon, plastic
    grade: str | None      # e.g. 'S275', '304'; None when the text doesn't say

    def conflicts_with(self, other: "Material") -> bool:
        """Different family, or both grades known and different. Unknown grade never conflicts."""
        if self.family != other.family:
            return True
        return self.grade is not None and other.grade is not None and self.grade != other.grade

    def __str__(self) -> str:
        return f"{self.family} {self.grade or '(grade unknown)'}"


def normalize_material(text: str | None) -> Material | None:
    if not text:
        return None
    t = text.upper()
    # Order matters: '304 stainless steel' also contains 'STEEL'.
    if "STAINLESS" in t or re.search(r"\bSS\s?\d*\b", t):
        return Material("stainless", "304" if "304" in t else None)
    if re.search(r"\b(ALUMINUM|ALUMINIUM|ALUM|AL)\b|AL\s?6061", t):
        return Material("aluminum", "6061" if "6061" in t else None)
    if re.search(r"\b(BRONZE|BRZ)\b", t):
        return Material("bronze", None)
    if re.search(r"\b(BRASS|BRS)\b", t):
        return Material("brass", None)
    if re.search(r"\b(NYLON|NYL|PA6)\b", t):
        return Material("nylon", None)
    if re.search(r"\bABS\b", t):
        return Material("plastic", "ABS")
    if re.search(r"\b(STEEL|STL)\b|S275|4140|(?<![\d.])8\.8(?![\d])", t):
        for grade in ("S275", "4140", "8.8"):
            if grade in t:
                return Material("steel", grade)
        return Material("steel", None)
    return None


# ---------- Descriptions ----------

CATEGORY_WORDS = {
    "bracket": r"\b(BRKT|BRACKET)\b", "panel": r"\b(PNL|PANEL)\b",
    "housing": r"\b(HSG|HOUSING|ENCLOSURE)\b", "shaft": r"\b(SHFT|SHAFT)\b",
    "bushing": r"\b(BUSH|BUSHING)\b", "fastener": r"\b(BOLT|FASTENER)\b",
}
_LEN = r"(\d+(?:\.\d+)?\s*(?:MM|IN))"


def _length(text: str | None) -> float | None:
    try:
        return parse_length_mm(text) if text else None
    except UnitError:
        return None


def parse_description(text: str) -> dict:
    """Pull category, material, sizes and hole count out of a free-text ERP description.

    Only labelled sizes are read (T=, OD, L=). A bare '3MM' is ignored, because
    we can't tell which dimension it is. Assumption, to confirm with the customer:
    'WxL' like '60x120' is in millimetres.
    """
    t = text.upper()
    found = {"category": None, "material": normalize_material(text), "revision": None}
    for category, pattern in CATEGORY_WORDS.items():
        if re.search(pattern, t):
            found["category"] = category
            break
    rev = _REV_WORD.search(t)
    if rev:
        found["revision"] = rev.group(1)
    patterns = {"thickness_mm": r"\bT\s*=\s*" + _LEN, "outer_diameter_mm": r"\bOD\s*" + _LEN,
                "length_mm": r"\bL\s*=\s*" + _LEN}
    for field, pattern in patterns.items():
        m = re.search(pattern, t)
        found[field] = _length(m.group(1)) if m else None
    wxl = re.search(r"\b(\d+(?:\.\d+)?)\s*X\s*(\d+(?:\.\d+)?)\b", t)
    if wxl:
        found["width_mm"], found["length_mm"] = float(wxl.group(1)), float(wxl.group(2))
    else:
        found["width_mm"] = None
    holes = re.search(r"\b(\d+)\s*HOLES?\b", t)
    found["hole_count"] = int(holes.group(1)) if holes else None
    return found


def clean_text(text: str) -> str:
    """Lowercase, punctuation to spaces: used for fuzzy description comparison."""
    return " ".join(re.sub(r"[^a-z0-9.]+", " ", text.lower()).split())


# ---------- Suppliers ----------

SUPPLIER_ABBREVIATIONS = {
    "stl": "steel", "wks": "works", "fab": "fabrication", "ind": "industrial",
    "prec": "precision", "comp": "components", "mach": "machining", "fast": "fasteners",
}
LEGAL_SUFFIXES = {"inc", "llc", "ltd", "co", "corp", "gmbh"}


def clean_supplier_name(name: str) -> str:
    """'Halvorsen Stl Wks' -> 'halvorsen steel works'; 'ULMER & FINCH' -> 'ulmer and finch'."""
    words = re.sub(r"[^a-z0-9 ]+", " ", name.lower().replace("&", " and ")).split()
    words = [SUPPLIER_ABBREVIATIONS.get(w, w) for w in words if w not in LEGAL_SUFFIXES]
    return " ".join(words)


def group_supplier_names(names: list[str], threshold: float = 90) -> dict[str, str]:
    """Map every raw supplier name to one standard name, using fuzzy matching.

    token_set_ratio scores 100 when one name's words are all inside the other's
    ('halvorsen steel' vs 'halvorsen steel works'). The longest variant in each
    group becomes the standard name.
    """
    cleaned = {n: clean_supplier_name(n) for n in names if n and n.strip()}
    groups: list[list[str]] = []
    for raw in sorted(cleaned, key=lambda n: (-len(cleaned[n]), n)):   # longest first
        for group in groups:
            if fuzz.token_set_ratio(cleaned[raw], cleaned[group[0]]) >= threshold:
                group.append(raw)
                break
        else:
            groups.append([raw])
    return {raw: cleaned[group[0]] for group in groups for raw in group}
