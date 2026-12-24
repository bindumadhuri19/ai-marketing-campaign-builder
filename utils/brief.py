"""Campaign brief, demo generation, review history, and HubSpot-ready export.

This module is deliberately about *creating one campaign message* from a
brief. It does not inspect contact lists, duplicates, suppression, or UTM
dashboards -- that belongs to a separate data-integrity project.
"""

from __future__ import annotations

import html
import re
from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional

BRIEF_FIELDS = [
    "goal", "audience_segment", "pain_point", "offer", "proof_point",
    "tone", "sender_name", "sender_role", "cta", "landing_page",
    "send_date", "exclusions", "brand_do", "brand_dont",
    "personalization_tokens", "custom_message",
]

DEFAULT_BRIEF = {
    "goal": "Drive demo signups",
    "audience_segment": "marketing operations managers",
    "pain_point": "campaigns take too long to draft, review, and approve",
    "offer": "a guided walkthrough of an AI-assisted campaign workflow",
    "proof_point": "deterministic QA checks catch missing links and placeholders before approval",
    "tone": "Warm and practical",
    "sender_name": "Bindu Madhuri Chalasani",
    "sender_role": "Marketing Operations",
    "cta": "Book a walkthrough",
    "landing_page": "https://example.com/demo?utm_source=email&utm_medium=newsletter&utm_campaign=ai_campaign_builder",
    "send_date": "",
    "exclusions": "existing customers and anyone who already booked",
    "brand_do": "be clear, specific, and helpful",
    "brand_dont": "hype, pressure, guaranteed results",
    "personalization_tokens": "first_name|there, company|your team",
    "custom_message": "",
}

# Merge tokens that are intentional in a draft. Personalization tokens must
# carry a fallback: {{first_name|there}}. Compliance tokens are filled by the
# sending platform in production; here they are explicit placeholders.
COMPLIANCE_TOKENS = ("{{unsubscribe_url}}", "{{company_address}}")
TOKEN_RE = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*(?:\|([^}]*))?\}\}")

SPAMMY_WORDS = [
    "free money", "act now", "limited time only", "guaranteed",
    "risk-free", "winner", "cash bonus", "no obligation",
    "buy now", "urgent", "100% free", "miracle",
]


def _clean(value) -> str:
    return str(value or "").strip()


def normalize_brief(brief: Optional[Dict] = None, **overrides) -> Dict:
    """Merge defaults, a brief dict, and explicit overrides (old API names)."""
    merged = dict(DEFAULT_BRIEF)
    if brief:
        merged.update({k: v for k, v in brief.items() if v not in (None, "")})
    # Backwards-compatible names from the original generate_campaign() API.
    aliases = {"audience": "audience_segment", "destination_url": "landing_page"}
    for old, new in aliases.items():
        if overrides.get(old):
            merged[new] = overrides.pop(old)
    merged.update({k: v for k, v in overrides.items() if v not in (None, "")})
    return {field: _clean(merged.get(field, "")) for field in BRIEF_FIELDS}


def parse_personalization_tokens(spec: str) -> List[Dict[str, str]]:
    """Parse 'first_name|there, company|your team' into token dicts."""
    tokens = []
    for part in re.split(r"[,\n]", spec or ""):
        part = part.strip().strip("{}")
        if not part:
            continue
        name, _, fallback = part.partition("|")
        name = re.sub(r"[^a-zA-Z0-9_]", "_", name.strip().lower())
        if name:
            tokens.append({"name": name, "fallback": fallback.strip()})
    return tokens


def token_markup(token: Dict[str, str]) -> str:
    if token.get("fallback"):
        return "{{%s|%s}}" % (token["name"], token["fallback"])
    return "{{%s}}" % token["name"]


def find_tokens(text: str) -> List[Dict[str, str]]:
    return [
        {"name": m.group(1), "fallback": (m.group(2) or "").strip(),
         "raw": m.group(0)}
        for m in TOKEN_RE.finditer(text or "")
    ]


def is_allowed_token(raw: str) -> bool:
    """True for compliance tokens and personalization tokens with fallback."""
    if raw.strip() in COMPLIANCE_TOKENS:
        return True
    match = TOKEN_RE.fullmatch(raw.strip())
    return bool(match and (match.group(2) or "").strip())


def render_preview(text: str, sample_values: Optional[Dict[str, str]] = None) -> str:
    """Render merge tokens the way a recipient would see them."""
    sample_values = sample_values or {"first_name": "Alex", "company": "Acme"}
    def replace(match):
        name, fallback = match.group(1), (match.group(2) or "").strip()
        if name == "unsubscribe_url":
            return "Unsubscribe"
        if name == "company_address":
            return "Company address on file"
        return sample_values.get(name) or fallback or name.replace("_", " ")
    return TOKEN_RE.sub(replace, text or "")


def _truncate(text: str, limit: int = 78) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def _sentence(text: str) -> str:
    text = _clean(text).rstrip(".")
    return text[:1].upper() + text[1:] if text else ""


def subject_options(brief: Dict, variant: int = 0) -> List[str]:
    """Three distinct subject options built from the brief (demo mode)."""
    audience = brief["audience_segment"]
    pain = brief["pain_point"].rstrip(".")
    offer = brief["offer"].rstrip(".")
    goal = brief["goal"].rstrip(".")
    pools = [
        [f"A simpler way to {goal.lower()}",
         f"For {audience}: {offer}",
         f"Still dealing with this? {pain}"],
        [f"{_sentence(offer)} — built for {audience}",
         f"Less manual work, clearer campaigns",
         f"One email, reviewed and ready to approve"],
        [f"How {audience} can {goal.lower()}",
         f"From brief to approved email, faster",
         f"A practical next step: {offer}"],
    ]
    options, seen = [], set()
    for option in pools[variant % len(pools)]:
        option = _truncate(option)
        if option.lower() not in seen:
            seen.add(option.lower())
            options.append(option)
    return options


def preview_text(brief: Dict, variant: int = 0) -> str:
    options = [
        f"{_sentence(brief['offer'])} for {brief['audience_segment']}.",
        f"See how {brief['proof_point'].rstrip('.')}.",
        f"A short, practical look at {brief['goal'].lower()}.",
    ]
    return _truncate(options[variant % len(options)], 110)


def build_demo_email(brief: Dict, variant: int = 0) -> Dict:
    """Generate ONE email from the entered brief -- never a fixed sample."""
    tokens = parse_personalization_tokens(brief["personalization_tokens"])
    greeting_token = next((t for t in tokens if t["name"] == "first_name"), None)
    greeting = f"Hi {token_markup(greeting_token)}," if greeting_token else "Hi there,"
    company_token = next((t for t in tokens if t["name"] == "company"), None)
    company_phrase = f" at {token_markup(company_token)}" if company_token else ""

    openings = [
        f"If {brief['pain_point'].rstrip('.')} is slowing your team down{company_phrase}, this is for you.",
        f"Many {brief['audience_segment']} tell us the same thing: {brief['pain_point'].rstrip('.')}.",
        f"For {brief['audience_segment']}{company_phrase}, the hard part is rarely the idea — it is {brief['pain_point'].rstrip('.')}.",
    ]
    bodies = [
        (f"{openings[variant % 3]}\n\n"
         f"We would like to offer {brief['offer'].rstrip('.')}. "
         f"{_sentence(brief['proof_point'])}.\n\n"
         f"The goal is simple: {brief['goal'].lower()}, without adding more manual review work for your team."),
        (f"{openings[variant % 3]}\n\n"
         f"That is why we are offering {brief['offer'].rstrip('.')}. "
         f"In practice, {_clean(brief['proof_point']).rstrip('.').lower()}.\n\n"
         f"If that sounds useful, the next step takes just a moment."),
        (f"{openings[variant % 3]}\n\n"
         f"Here is a practical option: {brief['offer'].rstrip('.')}. "
         f"{_sentence(brief['proof_point'])}, so a human still approves every message before it goes out.\n\n"
         f"Interested in seeing it with your own campaign brief?"),
    ]
    sender = brief["sender_name"] or "The team"
    role = f"\n{brief['sender_role']}" if brief["sender_role"] else ""
    body = (
        f"{greeting}\n\n{bodies[variant % 3]}\n\n"
        f"{brief['cta']}: {brief['landing_page']}\n\n"
        f"Best regards,\n{sender}{role}\n\n"
        f"---\nYou are receiving this email because it may be relevant to your role. "
        f"Unsubscribe: {{{{unsubscribe_url}}}}\n{{{{company_address}}}}"
    )
    subjects = subject_options(brief, variant)
    return {
        "subject": subjects[0],
        "subject_options": subjects,
        "preview_text": preview_text(brief, variant),
        "body": body,
    }


def build_demo_sms(brief: Dict, variant: int = 0) -> Dict:
    text = (f"{_sentence(brief['offer'])} for {brief['audience_segment']}. "
            f"{brief['cta']}: {brief['landing_page']}")
    return {"subject": None, "subject_options": [], "preview_text": "",
            "body": text[:160]}


def strategy_summary(brief: Dict) -> str:
    lines = [
        f"Audience/message fit: speak to {brief['audience_segment']} about "
        f"\"{brief['pain_point'].rstrip('.')}\", then offer {brief['offer'].rstrip('.')}.",
        f"Tone: {brief['tone']}. Brand voice — do: {brief['brand_do']}; "
        f"don't: {brief['brand_dont']}.",
        f"Proof point to lean on: {brief['proof_point'].rstrip('.')}.",
        f"Exclude from this send: {brief['exclusions'] or 'not specified'}.",
    ]
    if brief.get("send_date"):
        lines.append(f"Planned send date: {brief['send_date']}.")
    if brief.get("custom_message"):
        lines.append(f"Additional context: {brief['custom_message']}")
    return "\n".join(lines)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def snapshot_version(campaign: Dict, note: str) -> Dict:
    """Append a version snapshot of the current subject/body to the campaign."""
    versions = campaign.setdefault("versions", [])
    version = {
        "version": len(versions) + 1,
        "note": note,
        "subject": campaign.get("subject"),
        "subject_options": list(campaign.get("subject_options") or []),
        "preview_text": campaign.get("preview_text", ""),
        "body": campaign.get("body", ""),
        "created_at": now_iso(),
    }
    versions.append(version)
    return version


def add_comment(campaign: Dict, author: str, text: str,
                status: str = "open") -> Optional[Dict]:
    text = _clean(text)
    if not text:
        return None
    comment = {
        "author": _clean(author) or "Reviewer",
        "text": text,
        "status": status,
        "created_at": now_iso(),
    }
    campaign.setdefault("comments", []).append(comment)
    return comment


def body_to_html(body: str) -> str:
    paragraphs = []
    for block in re.split(r"\n\s*\n", body or ""):
        block = block.strip()
        if block:
            paragraphs.append("<p>" + html.escape(block).replace("\n", "<br>") + "</p>")
    return "\n".join(paragraphs)


def hubspot_draft_payload(campaign: Dict) -> Dict:
    """A HubSpot-ready DRAFT payload. Simulation only: nothing is sent."""
    brief = campaign.get("brief") or {}
    name_bits = [campaign.get("goal") or brief.get("goal") or "Campaign",
                 campaign.get("channel", "Email")]
    return {
        "simulation": True,
        "note": ("Draft payload for review/import only. This app never sends "
                 "email and never connects to HubSpot."),
        "state": "DRAFT",
        "name": " — ".join(str(b) for b in name_bits),
        "subject": campaign.get("subject"),
        "subjectOptions": campaign.get("subject_options") or [],
        "previewText": campaign.get("preview_text", ""),
        "fromName": brief.get("sender_name", ""),
        "senderRole": brief.get("sender_role", ""),
        "audienceSegment": brief.get("audience_segment", ""),
        "exclusions": brief.get("exclusions", ""),
        "plannedSendDate": brief.get("send_date", ""),
        "callToAction": {"text": campaign.get("cta", ""),
                         "url": campaign.get("destination_url", "")},
        "content": {
            "textBody": campaign.get("body", ""),
            "htmlBody": body_to_html(campaign.get("body", "")),
        },
        "personalizationTokens": [
            {"name": t["name"], "fallback": t["fallback"]}
            for t in parse_personalization_tokens(brief.get("personalization_tokens", ""))
        ],
        "compliance": {
            "unsubscribeToken": "{{unsubscribe_url}}",
            "companyAddressToken": "{{company_address}}",
        },
        "approval": {
            "status": campaign.get("status", "draft"),
            "comments": campaign.get("comments", []),
            "versions": len(campaign.get("versions", [])),
        },
    }
