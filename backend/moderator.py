"""
Auto-moderator for blog articles.

Every generated article goes through two stages before it can be published:
  1. Rule checks (fast, no LLM): length, structure, profanity, spam links,
     leftover prompt artifacts, repeated sentences, and that it is about pool.
  2. LLM review: the model reads the article and returns a JSON verdict.

The article is published only if both stages approve it. If the LLM review
cannot be reached or its answer cannot be read, the article is rejected
(fail closed), so nothing unreviewed goes live.
"""

import json
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from urllib.parse import urlparse

import llm

SITE_URL = os.getenv("SITE_DOMAIN", "https://overcomerpoolcue.com")
SITE_HOST = (urlparse(SITE_URL).hostname or "overcomerpoolcue.com").removeprefix("www.")

MIN_WORDS = 900
MIN_H2_HEADINGS = 2
MIN_POOL_TERMS = 10

# Whole-word matches only; mild words like "hell" or "stupid" are left out
# because they show up in ordinary writing ("a hell of a shot").
PROFANITY = [
    "fuck", "fucking", "shit", "bullshit", "bitch", "bastard", "asshole",
    "dick", "cock", "pussy", "cunt", "whore", "slut", "retard", "retarded",
    "fag", "faggot", "nigger", "nigga", "spic", "chink", "kike",
]
_PROFANITY_RE = re.compile(r"\b(" + "|".join(PROFANITY) + r")\b", re.IGNORECASE)

SPAM_PHRASES = [
    "click here", "buy now", "limited time", "act now", "promo code",
    "coupon code", "discount code", "dm me", "whatsapp", "telegram",
    "bitcoin", "crypto", "casino", "sportsbook", "betting site",
    "make money fast", "guaranteed returns",
]

# Text that means the model leaked its instructions or refused.
ARTIFACTS = [
    "as an ai", "language model", "meta:", "slug:", "word count:",
    "[insert", "lorem ipsum", "```",
]

POOL_TERMS = re.compile(
    r"\b(pool|billiards?|cue|cues|rack|racks|pocket|pockets|cushion|rails?|"
    r"8-ball|9-ball|10-ball|snooker|break|shot|shots|stroke|table|chalk|bridge)\b",
    re.IGNORECASE,
)
_URL_RE = re.compile(r"https?://[^\s)\]>\"']+", re.IGNORECASE)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


@dataclass
class Verdict:
    approved: bool
    reasons: list[str] = field(default_factory=list)
    stage: str = "rules"  # "rules" or "llm"

    def summary(self) -> str:
        status = "APPROVED" if self.approved else f"REJECTED ({self.stage})"
        return status + (": " + "; ".join(self.reasons) if self.reasons else "")


def _normalize_sentence(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", s.lower()).strip()


def rule_check(title: str, body: str, meta_description: str = "") -> list[str]:
    """Return a list of problems; an empty list means the article passed."""
    problems: list[str] = []
    text = f"{title}\n{meta_description}\n{body}"
    lower = text.lower()

    words = len(body.split())
    if words < MIN_WORDS:
        problems.append(f"too short ({words} words, need {MIN_WORDS})")

    h2 = len(re.findall(r"^##\s+\S", body, re.MULTILINE))
    if h2 < MIN_H2_HEADINGS:
        problems.append(f"only {h2} section headings")

    bad_words = sorted({m.lower() for m in _PROFANITY_RE.findall(text)})
    if bad_words:
        problems.append("profanity: " + ", ".join(bad_words))

    spam = [p for p in SPAM_PHRASES if p in lower]
    if spam:
        problems.append("spam phrases: " + ", ".join(spam))

    artifacts = [a for a in ARTIFACTS if a in body.lower()]
    if artifacts:
        problems.append("prompt artifacts: " + ", ".join(artifacts))

    foreign = []
    for url in _URL_RE.findall(body):
        host = (urlparse(url).hostname or "").lower().removeprefix("www.")
        if host != SITE_HOST:
            foreign.append(host or url[:40])
    if foreign:
        problems.append("outside links: " + ", ".join(sorted(set(foreign))))

    # Same sentence (8+ words) used more than once: a known failure mode of
    # LLM articles that reads badly and hurts SEO.
    sentences = [
        _normalize_sentence(s)
        for s in _SENTENCE_SPLIT.split(re.sub(r"^#+.*$", "", body, flags=re.MULTILINE))
    ]
    repeats = [s for s, n in Counter(s for s in sentences if len(s.split()) >= 8).items() if n > 1]
    if repeats:
        problems.append(f"{len(repeats)} repeated sentence(s), e.g. \"{repeats[0][:80]}\"")

    pool_hits = len(POOL_TERMS.findall(body))
    if pool_hits < MIN_POOL_TERMS:
        problems.append(f"off-topic (only {pool_hits} pool terms)")

    if meta_description and not (50 <= len(meta_description) <= 320):
        problems.append(f"meta description is {len(meta_description)} characters")

    return problems


REVIEW_SYSTEM = (
    "You are the strict content moderator for overcomerpoolcue.com, a family-friendly "
    "website that sells pool cues and publishes articles about pool and billiards. "
    "You decide whether an article may be published. Reply with JSON only."
)


def _review_prompt(title: str, body: str) -> str:
    return f"""Review this article and decide whether it may be published.

REJECT it (approved = false) if ANY of these are true:
- It contains profanity, hate, harassment, sexual content, or anything not family-friendly
- It promotes gambling sites, betting, or anything illegal or unsafe
- It is not mainly about pool, billiards, snooker, cue sports, or pool equipment
- It states clearly wrong pool rules or physics
- It cites statistics, studies, or quotes and attributes them to real, named people or organizations
- It repeats itself, rambles, contradicts itself, or reads as incoherent filler
- It contains leftover instructions, placeholders, or comments about being an AI
- It is spammy or a hard sell rather than a helpful article

Otherwise approve it. First-person stories and illustrative examples are fine.
Minor style issues are not a reason to reject.

TITLE: {title}

ARTICLE:
{body}

Reply with ONLY this JSON:
{{"approved": true or false, "reason": "one sentence", "issues": ["each problem found"]}}"""


def parse_review(raw: str) -> Verdict:
    match = re.search(r"\{.*\}", raw or "", re.DOTALL)
    if not match:
        return Verdict(False, ["moderator reply was not JSON"], "llm")
    try:
        data = json.loads(match.group())
    except ValueError:
        return Verdict(False, ["moderator reply was not valid JSON"], "llm")

    approved = data.get("approved")
    if isinstance(approved, str):
        approved = approved.strip().lower() in ("true", "yes")
    approved = approved is True

    reason = str(data.get("reason") or "").strip()
    issues = [str(i).strip() for i in (data.get("issues") or []) if str(i).strip()]
    reasons = ([reason] if reason else []) + issues
    return Verdict(approved, reasons, "llm")


async def moderate_article(title: str, body: str, meta_description: str = "",
                           use_llm: bool = True) -> Verdict:
    problems = rule_check(title, body, meta_description)
    if problems:
        return Verdict(False, problems, "rules")
    if not use_llm:
        return Verdict(True, [], "rules")

    raw = await llm.generate(
        _review_prompt(title, body),
        system=REVIEW_SYSTEM,
        temperature=0.0,
        max_tokens=800,
        json_mode=True,
    )
    if raw is None:
        return Verdict(False, ["moderator LLM unavailable"], "llm")
    return parse_review(raw)
