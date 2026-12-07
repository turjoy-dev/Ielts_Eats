"""Resumable 5,000-Word Band 8-9 IELTS Vocabulary Shard Generator CLI.

Populates the 19 remaining Band 8-9 Academic & Spoken Vocabulary topic shards
(250 unique words each = 4,750 words, alongside existing `education_academia.json`
= 5,000 total words + 250 phrases) at $0 cost using configured free AI providers
(`llm_factory.py` + Zero-Cost Auto-Failover) and `Retry-After`-aware backoff.

Examples:
    .\\apps\\api\\.venv\\Scripts\\python.exe scripts\\generate_vocab_shards.py --dry-run
    .\\apps\\api\\.venv\\Scripts\\python.exe scripts\\generate_vocab_shards.py --topics technology_ai environment_climate
    .\\apps\\api\\.venv\\Scripts\\python.exe scripts\\generate_vocab_shards.py --all-remaining --provider gemini
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[1]
API_DIR = ROOT_DIR / "apps" / "api"
SCRIPTS_DIR = ROOT_DIR / "scripts"
for _p in (str(API_DIR), str(SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from _mock_gen_common import call_with_rate_limit_backoff  # noqa: E402
from validate_vocab_db import (  # noqa: E402
    validate_and_compile,
    validate_entry,
)

from app.infrastructure.content.vocab_bank import (  # noqa: E402
    TOPICS_20,
    VOCAB_DB_PATH,
    VOCAB_SHARDS_DIR,
)
from app.infrastructure.llm_factory import (  # noqa: E402
    SUPPORTED_PROVIDERS,
    get_dynamic_grader,
    get_llm_factory,
)

DEFAULT_TARGET_PER_TOPIC = 250
DEFAULT_BATCH_SIZE = 50
LOCAL_OLLAMA_DEFAULT_BATCH_SIZE = 10
DEFAULT_CHECKPOINTS_DIR = VOCAB_SHARDS_DIR / ".checkpoints"

# Basic A1-B2 words excluded to guarantee genuine C1/C2 Band 8-9 lexical sophistication
BASIC_A1_B2_BLOCKLIST: frozenset[str] = frozenset(
    {
        "good", "bad", "big", "small", "happy", "sad", "fast", "slow", "old", "new",
        "easy", "hard", "nice", "great", "important", "different", "same", "many", "much",
        "people", "person", "man", "woman", "child", "family", "friend", "teacher", "student",
        "school", "book", "study", "learn", "work", "job", "money", "time", "day", "year",
        "life", "world", "city", "country", "house", "home", "food", "water", "health",
        "doctor", "hospital", "computer", "internet", "phone", "car", "bus", "train", "road",
        "problem", "solution", "idea", "thing", "place", "way", "part", "group", "number",
        "make", "take", "give", "get", "use", "find", "tell", "ask", "seem", "feel", "try",
        "leave", "call", "keep", "let", "begin", "help", "show", "hear", "play", "run",
        "move", "live", "believe", "bring", "happen", "write", "provide", "sit", "stand",
        "lose", "pay", "meet", "include", "continue", "set", "change", "lead", "understand",
        "watch", "follow", "stop", "create", "speak", "read", "allow", "add", "spend", "grow",
        "open", "walk", "win", "offer", "remember", "love", "consider", "appear", "buy",
        "wait", "serve", "die", "send", "expect", "build", "stay", "fall", "cut", "reach",
        "kill", "remain", "very", "really", "actually", "basically", "stuff", "interesting",
        "modern", "traditional", "beautiful", "dangerous", "expensive", "cheap", "popular",
        "famous", "useful", "helpful", "healthy", "natural", "social", "local", "global",
        "public", "private", "economic", "political", "cultural", "environmental", "digital",
    }
)


@dataclass(frozen=True)
class TopicBlueprint:
    topic_id: str
    title: str
    subclusters: tuple[str, str, str, str, str]


TOPIC_BLUEPRINTS: dict[str, TopicBlueprint] = {
    "education_academia": TopicBlueprint(
        "education_academia",
        "Education, Pedagogy & Higher Academia",
        (
            "pedagogy, curriculum design, and classroom cognition",
            "university research, peer review, and scholarly rigour",
            "educational equity, meritocracy, and lifelong learning",
            "assessment, academic integrity, and critical thinking",
            "vocational training, literacy, and digital learning",
        ),
    ),
    "technology_ai": TopicBlueprint(
        "technology_ai",
        "Technology, Artificial Intelligence & Cybersecurity",
        (
            "algorithmic reasoning, machine learning, and automation",
            "cybersecurity, encryption, surveillance, and data privacy",
            "digital disruption, obsolescence, and platform monopolies",
            "human-computer interaction, virtual reality, and connectivity",
            "AI governance, alignment, bias, and technological ethics",
        ),
    ),
    "environment_climate": TopicBlueprint(
        "environment_climate",
        "Environment, Climate Science & Ecological Conservation",
        (
            "decarbonization, renewable grids, and energy transition",
            "biodiversity loss, habitat fragmentation, and rewilding",
            "hydrology, extreme weather, desertification, and permafrost",
            "circular economy, waste remediation, and sustainable agriculture",
            "climate diplomacy, carbon pricing, and ecological resilience",
        ),
    ),
    "health_medicine": TopicBlueprint(
        "health_medicine",
        "Health, Public Medicine & Biomedical Science",
        (
            "epidemiology, preventive medicine, and vaccination",
            "chronic illness, nutrition, metabolism, and sedentary lifestyles",
            "mental health, neuroscience, burnout, and psychological resilience",
            "pharmacology, genomics, diagnostics, and clinical trials",
            "healthcare funding, triage, longevity, and health disparities",
        ),
    ),
    "economy_finance": TopicBlueprint(
        "economy_finance",
        "Economy, Macroeconomics & Financial Markets",
        (
            "inflation, monetary policy, central banking, and interest rates",
            "fiscal austerity, sovereign debt, taxation, and public budgets",
            "wealth inequality, capital accumulation, and social mobility",
            "entrepreneurship, venture capital, productivity, and recessions",
            "consumer behaviour, financial literacy, credit, and market volatility",
        ),
    ),
    "government_policy": TopicBlueprint(
        "government_policy",
        "Government, Public Policy & Civic Governance",
        (
            "legislation, bureaucracy, devolution, and constitutional accountability",
            "public expenditure, subsidies, welfare states, and privatization",
            "civic participation, consensus, polarization, and transparency",
            "regulatory oversight, antitrust enforcement, and institutional trust",
            "international diplomacy, multilateral treaties, and foreign aid",
        ),
    ),
    "society_demographics": TopicBlueprint(
        "society_demographics",
        "Society, Demographics & Social Cohesion",
        (
            "ageing populations, fertility decline, and pension strain",
            "social cohesion, marginalization, and civic solidarity",
            "generational shifts, individualism, and community networks",
            "poverty alleviation, homelessness, and structural inequality",
            "volunteering, philanthropy, and demographic transitions",
        ),
    ),
    "work_career": TopicBlueprint(
        "work_career",
        "Work, Labour Markets & Modern Careers",
        (
            "remote work, flexible schedules, and work-life boundaries",
            "automation displacement, reskilling, and precarious gig labour",
            "workplace hierarchy, leadership, mentorship, and meritocracy",
            "employee burnout, remuneration, job satisfaction, and retention",
            "vocational specialisation, unions, and organizational culture",
        ),
    ),
    "culture_tradition": TopicBlueprint(
        "culture_tradition",
        "Culture, Heritage & Living Traditions",
        (
            "intangible heritage, rituals, folklore, and ancestral crafts",
            "cultural assimilation, syncretism, and homogenization",
            "museums, artefact repatriation, and historical preservation",
            "customs, etiquette, culinary identity, and generational continuity",
            "multiculturalism, diaspora identity, and cultural revival",
        ),
    ),
    "media_communication": TopicBlueprint(
        "media_communication",
        "Media, Journalism & Digital Communication",
        (
            "investigative journalism, editorial independence, and press ethics",
            "misinformation, echo chambers, and algorithmic amplification",
            "advertising persuasion, branding, and consumer manipulation",
            "public discourse, rhetoric, framing, and media literacy",
            "broadcasting evolution, attention economics, and censorship",
        ),
    ),
    "crime_law": TopicBlueprint(
        "crime_law",
        "Crime, Justice Systems & Rule of Law",
        (
            "rehabilitation, recidivism, deterrence, and restorative justice",
            "judicial impartiality, due process, and statutory reform",
            "cybercrime, fraud, white-collar offences, and compliance",
            "policing accountability, surveillance, and civil liberties",
            "forensics, sentencing proportionality, and youth delinquency",
        ),
    ),
    "urbanization_housing": TopicBlueprint(
        "urbanization_housing",
        "Urbanization, Architecture & Housing Policy",
        (
            "gentrification, housing affordability, and zoning reform",
            "urban sprawl, density, mixed-use design, and green corridors",
            "vernacular architecture, adaptive reuse, and civic plazas",
            "informal settlements, municipal sanitation, and urban heat islands",
            "smart cities, participatory planning, and livable neighbourhoods",
        ),
    ),
    "globalization_trade": TopicBlueprint(
        "globalization_trade",
        "Globalization, Trade & Supply Chains",
        (
            "tariffs, protectionism, comparative advantage, and free trade",
            "global supply chains, offshoring, reshoring, and logistics",
            "multinational corporations, labour standards, and tax havens",
            "cultural exchange, economic interdependence, and sovereignty",
            "developing economies, fair trade, and commodity dependence",
        ),
    ),
    "science_innovation": TopicBlueprint(
        "science_innovation",
        "Science, Discovery & Research Innovation",
        (
            "empirical methodology, falsifiability, and reproducibility",
            "space exploration, astrophysics, and planetary engineering",
            "materials science, nanotechnology, and biotechnology breakthroughs",
            "interdisciplinary collaboration, patents, and open-access science",
            "scientific scepticism, paradigm shifts, and funding priorities",
        ),
    ),
    "transport_infrastructure": TopicBlueprint(
        "transport_infrastructure",
        "Transport, Mobility & Public Infrastructure",
        (
            "high-speed rail, multimodal transit, and congestion pricing",
            "electrification, autonomous vehicles, and micromobility",
            "aviation emissions, maritime freight, and port bottlenecks",
            "bridge longevity, grid modernization, and civil engineering",
            "pedestrianization, accessibility, and rural transport equity",
        ),
    ),
    "family_relationships": TopicBlueprint(
        "family_relationships",
        "Family Dynamics, Parenting & Interpersonal Bonds",
        (
            "nuclear vs extended families, caregiving, and intergenerational support",
            "parenting styles, child autonomy, and early emotional attachment",
            "companionship, empathy, conflict resolution, and social isolation",
            "changing marriage norms, cohabitation, and gender roles",
            "eldercare, filial responsibility, and domestic balance",
        ),
    ),
    "arts_literature": TopicBlueprint(
        "arts_literature",
        "Arts, Literature & Aesthetic Criticism",
        (
            "literary symbolism, narrative voice, satire, and allegory",
            "visual arts, curation, patronage, and public arts funding",
            "musicology, cinema, theatre, and performative expression",
            "aesthetic judgement, avant-garde movements, and originality",
            "creative freedom, copyright, and AI-assisted artistry",
        ),
    ),
    "tourism_migration": TopicBlueprint(
        "tourism_migration",
        "Tourism, Global Mobility & Human Migration",
        (
            "overtourism, heritage degradation, and ecotourism stewardship",
            "skilled migration, brain drain, and diaspora remittances",
            "refugee asylum, humanitarian integration, and border policy",
            "seasonal hospitality economies, authenticity, and cultural exchange",
            "digital nomads, urban displacement, and sustainable travel",
        ),
    ),
    "ethics_philosophy": TopicBlueprint(
        "ethics_philosophy",
        "Ethics, Moral Philosophy & Critical Reasoning",
        (
            "utilitarianism, deontology, virtue ethics, and moral dilemmas",
            "bioethics, animal welfare, and intergenerational justice",
            "free will, determinism, epistemic humility, and rationalism",
            "corporate social responsibility, whistleblowing, and integrity",
            "human rights, fairness, consent, and ethical trade-offs",
        ),
    ),
    "language_psychology": TopicBlueprint(
        "language_psychology",
        "Language, Cognition & Behavioural Psychology",
        (
            "bilingualism, language extinction, pragmatics, and semantics",
            "cognitive biases, heuristics, framing effects, and decision fatigue",
            "memory consolidation, attention span, and neuroplasticity",
            "intrinsic motivation, habit formation, and behavioural nudges",
            "emotional intelligence, persuasion, and perception psychology",
        ),
    ),
}

REMAINING_19_TOPICS: tuple[str, ...] = tuple(t for t in TOPICS_20 if t != "education_academia")


def checkpoint_file(checkpoints_dir: Path, topic: str) -> Path:
    return checkpoints_dir / f".checkpoint_{topic}.json"


def load_topic_checkpoint(checkpoints_dir: Path, topic: str) -> list[dict[str, Any]]:
    cp = checkpoint_file(checkpoints_dir, topic)
    if not cp.exists():
        return []
    try:
        raw = json.loads(cp.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and isinstance(raw.get("items"), list):
            return raw["items"]
        if isinstance(raw, list):
            return raw
    except Exception:
        return []
    return []


def save_topic_checkpoint(checkpoints_dir: Path, topic: str, items: list[dict[str, Any]]) -> None:
    checkpoints_dir.mkdir(parents=True, exist_ok=True)
    cp = checkpoint_file(checkpoints_dir, topic)
    tmp = cp.with_suffix(".json.tmp")
    payload = {"topic": topic, "count": len(items), "items": items}
    try:
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(cp)
    except Exception:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise


def clear_topic_checkpoint(checkpoints_dir: Path, topic: str) -> None:
    cp = checkpoint_file(checkpoints_dir, topic)
    if cp.exists():
        try:
            cp.unlink()
        except OSError:
            pass


def collect_global_seen_terms(
    shards_dir: Path = VOCAB_SHARDS_DIR,
    checkpoints_dir: Path = DEFAULT_CHECKPOINTS_DIR,
    *,
    exclude_topic: str | None = None,
) -> set[str]:
    """Load every existing term_normalized across all topics, phrases, and partial checkpoints."""
    seen: set[str] = set()
    for folder in (shards_dir / "topics", shards_dir / "phrases"):
        if not folder.exists():
            continue
        for fp in sorted(folder.glob("*.json")):
            if fp.name.startswith("."):
                continue
            if exclude_topic and folder.name == "topics" and fp.stem == exclude_topic:
                continue
            try:
                data = json.loads(fp.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    for item in data:
                        if isinstance(item, dict) and item.get("term"):
                            seen.add(str(item["term"]).strip().lower())
            except Exception:
                continue

    if checkpoints_dir.exists():
        for cp in sorted(checkpoints_dir.glob(".checkpoint_*.json")):
            cp_topic = cp.stem.removeprefix(".checkpoint_")
            if exclude_topic and cp_topic == exclude_topic:
                continue
            for item in load_topic_checkpoint(checkpoints_dir, cp_topic):
                if isinstance(item, dict) and item.get("term"):
                    seen.add(str(item["term"]).strip().lower())
    return seen


def validate_generated_word_item(
    item: Any,
    *,
    topic: str,
    seen_terms: set[str],
    index: int = 0,
) -> tuple[dict[str, Any] | None, list[str]]:
    """Strictly validate one generated word against validate_vocab_db + C1/C2 + dedup rules."""
    if not isinstance(item, dict):
        return None, [f"{topic}[{index}]: item is not a JSON object"]

    normalized = dict(item)
    normalized["entry_type"] = "word"
    normalized["topic"] = topic
    for str_key in (
        "term",
        "ipa",
        "pos",
        "band_level",
        "module_focus",
        "en_meaning",
        "bn_meaning",
        "band6_equivalent",
        "writing_example",
        "speaking_example",
        "cloze_sentence",
    ):
        if isinstance(normalized.get(str_key), str):
            normalized[str_key] = normalized[str_key].strip()
    if isinstance(normalized.get("pos"), str):
        normalized["pos"] = normalized["pos"].lower()
    if isinstance(normalized.get("module_focus"), str):
        normalized["module_focus"] = normalized["module_focus"].lower()
    if isinstance(normalized.get("band_level"), str):
        bl = normalized["band_level"].strip().lower()
        band_map = {
            "8": "Band 8",
            "8.0": "Band 8",
            "band 8": "Band 8",
            "band 8.0": "Band 8",
            "8.5": "Band 8.5",
            "band 8.5": "Band 8.5",
            "9": "Band 9",
            "9.0": "Band 9",
            "band 9": "Band 9",
            "band 9.0": "Band 9",
        }
        if bl in band_map:
            normalized["band_level"] = band_map[bl]
    if isinstance(normalized.get("cloze_sentence"), str):
        normalized["cloze_sentence"] = re.sub(r"_{3,}", "____", normalized["cloze_sentence"])

    if isinstance(normalized.get("collocations"), str):
        normalized["collocations"] = [p.strip() for p in normalized["collocations"].split(",") if p.strip()]
    if isinstance(normalized.get("collocations"), list):
        dedup_colls: list[str] = []
        seen_c: set[str] = set()
        for c in normalized["collocations"]:
            s = str(c).strip()
            if s and s.lower() not in seen_c:
                seen_c.add(s.lower())
                dedup_colls.append(s)
        normalized["collocations"] = dedup_colls[:4]
    if isinstance(normalized.get("distractors"), str):
        normalized["distractors"] = [p.strip() for p in normalized["distractors"].split(",") if p.strip()]
    if isinstance(normalized.get("distractors"), list):
        term_lc = str(normalized.get("term", "")).strip().lower()
        dedup_dists: list[str] = []
        seen_d: set[str] = set()
        for d in normalized["distractors"]:
            s = str(d).strip()
            if s and s.lower() != term_lc and s.lower() not in seen_d:
                seen_d.add(s.lower())
                dedup_dists.append(s)
        normalized["distractors"] = dedup_dists[:3]

    errs = validate_entry(normalized, f"{topic}.json", index)
    if errs:
        return None, errs

    term_norm = normalized["term"].lower()
    if term_norm in seen_terms:
        return None, [f"{topic}[{index}]: duplicate term '{normalized['term']}' already exists globally"]

    if term_norm in BASIC_A1_B2_BLOCKLIST:
        return None, [f"{topic}[{index}]: term '{normalized['term']}' rejected as basic A1-B2 vocabulary"]

    # Reject multi-sentence or overly long phrases masquerading as single words
    if len(term_norm.split()) > 2:
        return None, [f"{topic}[{index}]: word shard term '{normalized['term']}' exceeds 2 words"]

    # Cloze sentence must not leak the target word itself
    cloze_lower = normalized["cloze_sentence"].lower()
    if re.search(rf"\b{re.escape(term_norm)}\b", cloze_lower):
        return None, [f"{topic}[{index}]: cloze_sentence leaks target term '{normalized['term']}'"]

    return normalized, []


def build_batch_prompts(
    *,
    bp: TopicBlueprint,
    needed_count: int,
    subcluster: str,
    avoid_sample: list[str],
    letter_hint: str = "",
) -> tuple[str, str]:
    system_prompt = (
        "You are a Chief IELTS Lexicographer and native Bengali-English academic editor. "
        "Generate authentic CEFR C1/C2 (IELTS Band 8, Band 8.5, and Band 9) vocabulary entries. "
        "Return ONLY valid JSON matching this exact object shape:\n"
        '{"items": [{"entry_type": "word", "term": "...", "ipa": "/.../", "pos": "noun|verb|adjective|adverb", '
        '"band_level": "Band 8|Band 8.5|Band 9", "module_focus": "writing|speaking|both", '
        f'"topic": "{bp.topic_id}", '
        '"en_meaning": "Concise 8-15 word academic English definition.", '
        '"bn_meaning": "Concise 2-7 word natural Bengali meaning in Unicode Bangla (no Banglish).", '
        '"band6_equivalent": "simpler Band 6 word or phrase", '
        '"collocations": ["natural collocation 1", "natural collocation 2", "natural collocation 3"], '
        '"writing_example": "Concise Band 8-9 IELTS Academic Task 2 sentence using the term.", '
        '"speaking_example": "Natural Band 8-9 IELTS Speaking Part 2/3 sentence using the term.", '
        '"cloze_sentence": "Grammatical sentence with ____ replacing the term (NEVER include the term itself).", '
        '"distractors": ["same-pos distractor 1", "same-pos distractor 2", "same-pos distractor 3", "same-pos distractor 4"]}]}\n\n'
        "STRICT RULES:\n"
        "1. NEVER use basic A1-B2 words (good, bad, important, modern, problem, solution, etc.) or placeholders (TODO, TBD, word_1).\n"
        "2. Every `bn_meaning` MUST contain concise, natural Bengali Unicode (\\u0980-\\u09FF), NEVER transliterated Banglish.\n"
        "3. Every `cloze_sentence` MUST contain `____` and MUST NOT contain or leak the target `term`.\n"
        "4. Every `distractors` array MUST have 3 or 4 distinct same-POS real words (NEVER fewer than 3, NEVER include `term`).\n"
        "5. Every `collocations` list MUST have 2 to 4 natural strings.\n"
        "6. NEVER use ellipsis ('...') anywhere in any sentence, example, or meaning.\n"
        "7. Output strictly valid JSON with NO markdown prose outside the JSON object."
    )

    avoid_block = ""
    if avoid_sample:
        avoid_block = (
            "\nALREADY USED TERMS (DO NOT REPEAT ANY OF THESE):\n"
            + ", ".join(avoid_sample[-220:])
            + "\n"
        )

    letter_block = f"Starting Letter Constraint: {letter_hint}\n" if letter_hint else ""
    user_prompt = (
        f"Topic ID: {bp.topic_id} ({bp.title})\n"
        f"Current Semantic Sub-Cluster Focus: {subcluster}\n"
        f"{letter_block}"
        f"Exact Number of Unique C1/C2 Words to Generate: {needed_count}\n"
        f"{avoid_block}"
        f"Return a JSON object `{{\"items\": [...]}}` containing {needed_count} distinct Band 8-9 words."
    )
    return system_prompt, user_prompt


async def generate_topic_shard(
    *,
    topic: str,
    grader: Any,
    model: str = "",
    shards_dir: Path = VOCAB_SHARDS_DIR,
    checkpoints_dir: Path = DEFAULT_CHECKPOINTS_DIR,
    db_path: Path = VOCAB_DB_PATH,
    target_count: int = DEFAULT_TARGET_PER_TOPIC,
    batch_size: int = DEFAULT_BATCH_SIZE,
    max_batches: int = 12,
    compile_db: bool = True,
) -> Path:
    """Generate (or resume) a complete 250-word topic shard atomically and compile into vocab.db."""
    if topic not in TOPIC_BLUEPRINTS:
        raise ValueError(f"Unknown vocab topic '{topic}'. Expected one of: {', '.join(TOPICS_20)}")

    bp = TOPIC_BLUEPRINTS[topic]
    global_seen = collect_global_seen_terms(shards_dir, checkpoints_dir, exclude_topic=topic)

    # Resume any valid checkpoint entries first
    collected: list[dict[str, Any]] = []
    topic_seen: set[str] = set()
    for idx, raw_item in enumerate(load_topic_checkpoint(checkpoints_dir, topic)):
        clean, _errs = validate_generated_word_item(
            raw_item,
            topic=topic,
            seen_terms=global_seen | topic_seen,
            index=idx,
        )
        if clean is not None:
            collected.append(clean)
            topic_seen.add(clean["term"].lower())

    if collected:
        print(f"[RESUME] {topic}: loaded {len(collected)}/{target_count} verified words from checkpoint.")

    effective_max_batches = max(max_batches, math.ceil(target_count / max(1, batch_size)) * 4)
    global_word_terms = sorted(t for t in global_seen if len(t.split()) <= 2)
    recent_rejected_dups: set[str] = set()
    # Alphabetical buckets guarantee balanced A-Z coverage and shrink avoid lists to ~15-30 words per batch
    letter_buckets: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("ALL generated words MUST start with the letter A", ("a",)),
        ("ALL generated words MUST start with the letter B", ("b",)),
        ("ALL generated words MUST start with the letter C", ("c",)),
        ("ALL generated words MUST start with the letter D", ("d",)),
        ("ALL generated words MUST start with the letter E", ("e",)),
        ("ALL generated words MUST start with the letter F or G", ("f", "g")),
        ("ALL generated words MUST start with the letter H or I", ("h", "i")),
        ("ALL generated words MUST start with the letter J, K, or L", ("j", "k", "l")),
        ("ALL generated words MUST start with the letter M", ("m",)),
        ("ALL generated words MUST start with the letter N or O", ("n", "o")),
        ("ALL generated words MUST start with the letter P", ("p",)),
        ("ALL generated words MUST start with the letter Q or R", ("q", "r")),
        ("ALL generated words MUST start with the letter S", ("s",)),
        ("ALL generated words MUST start with the letter T", ("t",)),
        ("ALL generated words MUST start with the letter U, V, W, X, Y, or Z", ("u", "v", "w", "x", "y", "z")),
    )
    diversity_angles = (
        "precise academic verbs and action processes",
        "specialized domain nouns and institutional concepts",
        "nuanced evaluative adjectives and technical descriptors",
        "formal adverbs and analytical modifiers",
        "rare C2 policy, ethical, and structural terminology",
        "emerging systems, mechanisms, and causal terminology",
    )
    # Start rotation at the least-populated letter bucket when resuming a checkpoint
    def _bucket_fill(prefixes: tuple[str, ...]) -> int:
        return sum(1 for t in topic_seen if t[:1] in prefixes)

    bucket_attempts: list[int] = [0] * len(letter_buckets)
    batch_num = 0
    while len(collected) < target_count and batch_num < effective_max_batches:
        remaining = target_count - len(collected)
        req_count = min(batch_size, remaining)
        # Round-robin across least-attempted, least-populated buckets so zero-yield buckets never stall the loop
        scored_buckets = sorted(
            enumerate(letter_buckets),
            key=lambda pair: (bucket_attempts[pair[0]], _bucket_fill(pair[1][1]), pair[0]),
        )
        chosen_idx, (letter_hint, prefixes) = scored_buckets[0]
        bucket_attempts[chosen_idx] += 1
        subcluster = (
            f"{bp.subclusters[batch_num % len(bp.subclusters)]} "
            f"(lexical angle: {diversity_angles[batch_num % len(diversity_angles)]}; batch #{batch_num + 1})"
        )
        # Only pass already-used terms starting with the active bucket's letters (+ any recent collisions)
        all_used_in_bucket = sorted(
            t for t in (set(global_word_terms) | topic_seen) if t[:1] in prefixes
        )
        avoid_list = list(dict.fromkeys(all_used_in_bucket + sorted(recent_rejected_dups)))
        sys_prompt, usr_prompt = build_batch_prompts(
            bp=bp,
            needed_count=req_count,
            subcluster=subcluster,
            avoid_sample=avoid_list,
            letter_hint=letter_hint,
        )

        async def _call_llm() -> dict[str, Any]:
            if hasattr(grader, "generate_json_with_meta"):
                data, meta = await grader.generate_json_with_meta(
                    model=model,
                    system_prompt=sys_prompt,
                    user_prompt=usr_prompt,
                )
                hops = meta.get("failover_events") or []
                if hops:
                    print(f"  [FAILOVER] {topic} batch {batch_num + 1}: {', '.join(hops)}", flush=True)
                return data
            return await grader.generate_json(
                model=model,
                system_prompt=sys_prompt,
                user_prompt=usr_prompt,
            )

        t0 = time.perf_counter()
        raw_resp = await call_with_rate_limit_backoff(
            _call_llm,
            label=f"Vocab {topic} batch {batch_num + 1}",
        )
        elapsed_s = time.perf_counter() - t0
        raw_items = raw_resp.get("items") if isinstance(raw_resp, dict) else (raw_resp if isinstance(raw_resp, list) else [])
        if not isinstance(raw_items, list):
            raw_items = []

        accepted_now = 0
        rejected_now = 0
        sample_rejections: list[str] = []
        for idx, candidate in enumerate(raw_items):
            if len(collected) >= target_count:
                break
            clean, errs = validate_generated_word_item(
                candidate,
                topic=topic,
                seen_terms=global_seen | topic_seen,
                index=idx,
            )
            if clean is not None:
                collected.append(clean)
                topic_seen.add(clean["term"].lower())
                accepted_now += 1
            else:
                rejected_now += 1
                if isinstance(candidate, dict) and candidate.get("term"):
                    cand_norm = str(candidate["term"]).strip().lower()
                    if cand_norm in global_seen or cand_norm in topic_seen:
                        recent_rejected_dups.add(cand_norm)
                if len(sample_rejections) < 2 and errs:
                    sample_rejections.append(errs[0])

        batch_num += 1
        save_topic_checkpoint(checkpoints_dir, topic, collected)
        print(
            f"  [BATCH {batch_num:02d}] {topic}: +{accepted_now} valid, {rejected_now} rejected -> "
            f"{len(collected)}/{target_count} saved to checkpoint ({elapsed_s:.1f}s).",
            flush=True,
        )
        for reason in sample_rejections:
            print(f"    [REJECT] {reason}", flush=True)

    if len(collected) < target_count:
        raise RuntimeError(
            f"Topic '{topic}' reached {len(collected)}/{target_count} valid unique words after {effective_max_batches} batches. "
            f"Progress is safely checkpointed—re-run to resume."
        )

    final_items = collected[:target_count]
    topics_dir = shards_dir / "topics"
    topics_dir.mkdir(parents=True, exist_ok=True)
    target_path = topics_dir / f"{topic}.json"
    tmp_path = target_path.with_suffix(".json.tmp")
    try:
        tmp_path.write_text(json.dumps(final_items, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp_path.replace(target_path)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise

    clear_topic_checkpoint(checkpoints_dir, topic)
    print(f"[SAVED ] {target_path.name} ({len(final_items)} unique Band 8-9 words)")

    if compile_db:
        rc = validate_and_compile(shards_dir=shards_dir, db_path=db_path)
        if rc != 0:
            raise RuntimeError(f"validate_vocab_db.py reported validation errors after writing {target_path.name}")

    return target_path


def inspect_topics_status(
    shards_dir: Path = VOCAB_SHARDS_DIR,
    checkpoints_dir: Path = DEFAULT_CHECKPOINTS_DIR,
    target_per_topic: int = DEFAULT_TARGET_PER_TOPIC,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    topics_dir = shards_dir / "topics"
    for topic_id in TOPICS_20:
        fp = topics_dir / f"{topic_id}.json"
        verified = 0
        errors = 0
        if fp.exists():
            try:
                data = json.loads(fp.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    for idx, entry in enumerate(data):
                        if not validate_entry(entry, fp.name, idx):
                            verified += 1
                        else:
                            errors += 1
            except Exception:
                errors += 1
        cp_items = load_topic_checkpoint(checkpoints_dir, topic_id)
        remaining = max(0, target_per_topic - verified)
        status = "COMPLETE" if verified >= target_per_topic and errors == 0 else ("CHECKPOINT" if cp_items else "PENDING")
        rows.append(
            {
                "topic": topic_id,
                "verified": verified,
                "checkpoint": len(cp_items),
                "remaining": remaining,
                "errors": errors,
                "status": status,
            }
        )
    return rows


def print_dry_run_report(
    shards_dir: Path = VOCAB_SHARDS_DIR,
    checkpoints_dir: Path = DEFAULT_CHECKPOINTS_DIR,
    target_per_topic: int = DEFAULT_TARGET_PER_TOPIC,
) -> int:
    rows = inspect_topics_status(shards_dir, checkpoints_dir, target_per_topic)
    print("\n" + "=" * 86)
    print("IELTS BAND 8-9 VOCABULARY 20-TOPIC SHARD STATUS (TARGET: 5,000 WORDS)")
    print("=" * 86)
    print(f"{'Topic Shard':<28} | {'Status':<10} | {'Verified':>8} | {'Ckpt':>6} | {'Remaining':>9}")
    print("-" * 86)
    total_verified = 0
    total_ckpt = 0
    total_remaining = 0
    for r in rows:
        total_verified += r["verified"]
        total_ckpt += r["checkpoint"]
        total_remaining += r["remaining"]
        print(
            f"{r['topic']:<28} | {r['status']:<10} | {r['verified']:>8} | {r['checkpoint']:>6} | {r['remaining']:>9}"
        )
    print("-" * 86)
    print(
        f"{'TOTAL (20 TOPICS)':<28} | {'PROGRESS':<10} | {total_verified:>8} | {total_ckpt:>6} | {total_remaining:>9}"
    )
    print("=" * 86 + "\n")
    return 0


async def _run_cli(args: argparse.Namespace) -> int:
    if args.dry_run:
        return print_dry_run_report(target_per_topic=args.target_per_topic)

    if args.all_remaining:
        selected = [
            r["topic"]
            for r in inspect_topics_status(target_per_topic=args.target_per_topic)
            if r["remaining"] > 0 or args.overwrite
        ]
    elif args.topics:
        invalid = [t for t in args.topics if t not in TOPIC_BLUEPRINTS]
        if invalid:
            print(f"[ERROR] Unknown topic(s): {', '.join(invalid)}")
            print(f"        Valid topics: {', '.join(TOPICS_20)}")
            return 1
        selected = list(dict.fromkeys(args.topics))
    else:
        print("[ERROR] Specify --dry-run, --topics <t1> <t2>..., or --all-remaining.")
        return 1

    if not selected:
        print("[OK] All 20 vocabulary topic shards are already complete (5,000 words)!")
        return 0

    if args.provider:
        prov = args.provider.strip().lower()
        if prov not in SUPPORTED_PROVIDERS:
            print(f"[ERROR] Unsupported provider '{args.provider}'. Choose: {', '.join(SUPPORTED_PROVIDERS)}")
            return 1
        resolved = get_llm_factory().resolve(provider_override=prov, model_override=args.model or None)
        grader = resolved.adapter
        model = resolved.model
        resolved_provider = resolved.provider
        print(f"[AI   ] Using explicit provider override: {resolved.provider_label} ({model})", flush=True)
    else:
        grader = get_dynamic_grader()
        target = grader.current_target(model_override=args.model or None)
        model = target.model
        resolved_provider = target.provider
        print(f"[AI   ] Using active provider with Zero-Cost Auto-Failover: {target.provider_label} ({model})", flush=True)

    effective_batch_size = (
        args.batch_size
        if args.batch_size is not None
        else (LOCAL_OLLAMA_DEFAULT_BATCH_SIZE if resolved_provider == "ollama" else DEFAULT_BATCH_SIZE)
    )
    print(f"[CONF ] target_per_topic={args.target_per_topic}, batch_size={effective_batch_size}", flush=True)

    completed = 0
    skipped = 0
    failed = 0
    status_by_topic = {r["topic"]: r for r in inspect_topics_status(target_per_topic=args.target_per_topic)}

    for topic in selected:
        st = status_by_topic[topic]
        if st["remaining"] == 0 and not args.overwrite:
            print(f"[SKIP ] {topic} already has {st['verified']}/{args.target_per_topic} verified words.", flush=True)
            skipped += 1
            continue

        print(f"\n[START] Generating {topic} ({TOPIC_BLUEPRINTS[topic].title}) -> target {args.target_per_topic} words", flush=True)
        try:
            await generate_topic_shard(
                topic=topic,
                grader=grader,
                model=model,
                target_count=args.target_per_topic,
                batch_size=effective_batch_size,
                compile_db=True,
            )
            completed += 1
        except KeyboardInterrupt:
            print(f"\n[PAUSE] Interrupted during {topic}. Completed batches are safely saved in checkpoint.")
            return 130
        except Exception as exc:
            failed += 1
            print(f"[FAIL ] {topic}: {exc}")
            if not args.continue_on_error:
                break

    print(f"\nSummary: completed={completed}, skipped={skipped}, failed={failed}")
    return 0 if failed == 0 else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Resumable 5,000-Word Band 8-9 IELTS Vocabulary Shard Generator CLI"
    )
    parser.add_argument(
        "--topics",
        nargs="+",
        default=[],
        help="One or more topic IDs to generate (e.g. --topics technology_ai environment_climate)",
    )
    parser.add_argument(
        "--all-remaining",
        action="store_true",
        help="Generate all remaining incomplete topics among the 20 IELTS vocabulary domains",
    )
    parser.add_argument(
        "--provider",
        type=str,
        default="",
        help="Optional provider override (gemini|groq|openrouter|ollama). Omit to use Zero-Cost Auto-Failover.",
    )
    parser.add_argument(
        "--model",
        type=str,
        default="",
        help="Optional model ID override.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=None,
        help="Words requested per LLM batch (default: 10 for local Ollama, 50 for cloud providers).",
    )
    parser.add_argument(
        "--target-per-topic",
        type=int,
        default=DEFAULT_TARGET_PER_TOPIC,
        help="Target verified unique words per topic shard (default: 250).",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Regenerate even if a topic shard already has 250 verified words.",
    )
    parser.add_argument(
        "--continue-on-error",
        action="store_true",
        help="Continue to subsequent topics if one topic fails.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print exact verification status for all 20 vocabulary topic shards without calling any LLM.",
    )
    args = parser.parse_args(argv)
    return asyncio.run(_run_cli(args))


if __name__ == "__main__":
    raise SystemExit(main())
