"""Coarse provider families, to compare LEIE's free-text GENERAL/SPECIALTY with NPI taxonomies.

LEIE describes a person with two short, truncated labels ("PHYSICIAN (MD, DO)", "NURSE/NURSES
AIDE"). The NPI Registry gives NUCC taxonomy codes ("207R00000X" Internal Medicine). Both are
mapped to the same small set of families; a shared family corroborates a match and disjoint
families count against it. Labels that say nothing about the profession ("BUS OWNER/EXEC",
"NO KNOWN AFFILIATION") map to no family and are neutral.
"""

from __future__ import annotations

import re

# NUCC taxonomy code prefixes -> family. Longest prefix wins.
TAXONOMY_PREFIX_FAMILIES: dict[str, str] = {
    "20": "physician",  # 202-209: allopathic and osteopathic physicians
    "363L": "nurse_practitioner",
    "363A": "physician_assistant",
    "364S": "nurse",  # clinical nurse specialist
    "367": "nurse",  # CRNA, midwife
    "163W": "nurse",  # registered nurse
    "164": "nurse",  # LPN / LVN
    "3747": "aide",  # technicians, attendant care, personal care
    "3746": "aide",  # home health aide
    "376": "aide",  # nursing service related (nurse's aide, homemaker)
    "372": "aide",  # chore, companion, personal care attendant
    "111N": "chiropractor",
    "122": "dentist",
    "1223": "dentist",
    "1224": "dentist",
    "1225": "dentist",
    "126": "dentist",  # dental assistants, hygienists
    "213E": "podiatrist",
    "152W": "optometrist",
    "156": "optometrist",  # opticians
    "1835": "pharmacist",
    "183": "pharmacist",
    "3747P": "pharmacist",  # pharmacy technician
    "2251": "therapist",  # physical therapist
    "2252": "therapist",  # physical therapy assistant
    "225X": "therapist",  # occupational therapist
    "2255": "therapist",
    "2257": "therapist",
    "2258": "therapist",
    "235": "therapist",  # speech, language and hearing
    "231": "therapist",  # audiologist
    "101Y": "behavioral",  # counselor
    "103": "behavioral",  # psychologist, behavior analyst
    "104": "behavioral",  # social worker
    "106": "behavioral",  # marriage and family, behavior technician
    "1041": "behavioral",
    "146": "ems",  # emergency medical technicians
    "1711": "acupuncturist",
    "171M": "aide",  # case manager / care coordinator
    "3336": "pharmacist",  # pharmacy (organization taxonomy, rare on NPI-1)
    "332B": "dme",
    "335": "dme",
    "1325": "dietitian",
    "133": "dietitian",
    "2471": "radiology_tech",
    "2472": "radiology_tech",
    "246": "lab_tech",
}

# Keyword rules for LEIE labels, checked in order; the first rule that matches each label wins.
# More specific phrases come first ("PHYSICIAN ASSISTANT" before "PHYSICIAN").
_LEIE_RULES: list[tuple[str, str]] = [
    (r"PHYSICIAN ASS|\bPA\b", "physician_assistant"),
    (r"NURSE PRACT|NURSE ANES|\bCRNA\b|MIDWIFE|\bAPRN\b|\bARNP\b", "nurse_practitioner"),
    (r"AIDE|PERSONAL CARE|HOME HEALTH ATT|CAREGIVER|ATTENDANT|COMPANION|HOMEMAKER", "aide"),
    (r"PHARMACY TECH|PHARMACIST|PHARMACY|DRUG STORE", "pharmacist"),
    (
        r"PHYSICAL THERA|PHYS THERAPY|OCCUPATIONAL|SPEECH|AUDIOLOG|THERAPIST|RESPIRATORY",
        "therapist",
    ),
    (r"CHIROPRACT", "chiropractor"),
    (r"DENT|ORTHODONT|ORAL SURG", "dentist"),
    (r"PODIATR", "podiatrist"),
    (r"OPTOMETR|OPTICAL|OPTICIAN", "optometrist"),
    (r"PSYCHOLOG|COUNSEL|SOCIAL WORK|MENTAL|BEHAVIORAL|SUBSTANCE ABUSE|MARRIAGE", "behavioral"),
    (r"EMERGENCY MED TECH|\bEMT\b|PARAMEDIC|AMBULANCE", "ems"),
    (r"ACUPUNC", "acupuncturist"),
    (r"DIETITIAN|NUTRITION", "dietitian"),
    (r"NURS|\bRN\b|\bLPN\b|\bLVN\b", "nurse"),
    (r"DME|DURABLE MED|PROSTHET|ORTHOTIC|POWER VEHICLE|MEDICAL SUPPL|OXYGEN", "dme"),
    (
        r"PHYSICIAN|\bMD\b|\bM\.D|OSTEOPATH|MEDICINE|FAMILY PRAC|GENERAL PRAC|INTERNAL|SURGERY|"
        r"SURGEON|PSYCHIATR|ANESTHESIOL|GYN|OBSTET|PEDIATR|CARDIOL|NEUROL|ONCOL|RADIOL|UROLOG|"
        r"DERMATOL|OPHTHALM|GASTRO|PATHOLOG|NEPHROL|PULMON|ENDOCRIN|RHEUMAT|ALLERG|HEMATOL|"
        r"OTOLARYN|ORTHOPED|PAIN MANAGEMENT|HOSPITALIST|PLASTIC",
        "physician",
    ),
]
_LEIE_COMPILED = [(re.compile(p), fam) for p, fam in _LEIE_RULES]


def taxonomy_family(code: str | None) -> str | None:
    if not code:
        return None
    code = code.strip().upper()
    best: tuple[int, str] | None = None
    for prefix, family in TAXONOMY_PREFIX_FAMILIES.items():
        if code.startswith(prefix) and (best is None or len(prefix) > best[0]):
            best = (len(prefix), family)
    return best[1] if best else None


def leie_label_family(label: str | None) -> str | None:
    if not label:
        return None
    text = label.upper()
    for pattern, family in _LEIE_COMPILED:
        if pattern.search(text):
            return family
    return None


def leie_families(general: str | None, specialty: str | None) -> frozenset[str]:
    """Families implied by an LEIE record. SPECIALTY is more specific, but both are used."""
    found = {leie_label_family(general), leie_label_family(specialty)}
    found.discard(None)
    return frozenset(f for f in found if f)


_BUSINESS_ROLE = re.compile(r"BUS OWNER|OWNER/OPERATOR|\bOWNER\b|EMPLOYEE|MANAGER|ADMINISTRAT")


def is_business_role(general: str | None, specialty: str | None) -> bool:
    """LEIE describes the person's business, not their profession ("BUS OWNER/EXEC" + "PHARMACY").

    Then a profession that differs from the business type is not evidence against a match.
    """
    return any(_BUSINESS_ROLE.search((x or "").upper()) for x in (general, specialty))


def taxonomy_families(codes: list[str] | tuple[str, ...]) -> frozenset[str]:
    return frozenset(f for f in (taxonomy_family(c) for c in codes) if f)


def compare_families(leie: frozenset[str], candidate: frozenset[str]) -> str:
    """'match' if they share a family, 'conflict' if both are known and disjoint, else 'unknown'."""
    if not leie or not candidate:
        return "unknown"
    if leie & candidate:
        return "match"
    # Nurse practitioners are nurses too; physician assistants work under physicians.
    related = {
        frozenset({"nurse", "nurse_practitioner"}),
        frozenset({"aide", "nurse"}),
    }
    for a in leie:
        for b in candidate:
            if frozenset({a, b}) in related:
                return "match"
    return "conflict"
