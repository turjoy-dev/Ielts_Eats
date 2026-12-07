"""Resumable 50-Set Band 8.5-9.0 Hard-Mode IELTS Speaking Practice Generator CLI.

Generates `data/practice/speaking/practice_01.json..practice_50.json` (`pool_type="practice_bank"`,
`difficulty_tier="hard_band9"`) using `llm_factory.py` + Zero-Cost Auto-Failover + strict global
100-set deduplication against all 50 existing `data/mocks/speaking/mock_01..50.json` sets.

Examples:
    .\\apps\\api\\.venv\\Scripts\\python.exe scripts\\generate_50_speaking_practice.py --start 1 --end 50 --dry-run
    .\\apps\\api\\.venv\\Scripts\\python.exe scripts\\generate_50_speaking_practice.py --start 16 --end 50 --continue-on-error
"""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass
import json
from pathlib import Path
import re
import sys
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[1]
API_DIR = ROOT_DIR / "apps" / "api"
SCRIPTS_DIR = ROOT_DIR / "scripts"
for _p in (str(API_DIR), str(SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from _mock_gen_common import call_with_rate_limit_backoff  # noqa: E402
from app.infrastructure.content.speaking_loader import (  # noqa: E402
    SPEAKING_MOCKS_DIR,
    SPEAKING_PRACTICE_DIR,
    validate_speaking_mock,
)
from app.infrastructure.db import Base, SessionLocal, engine  # noqa: E402
from app.infrastructure.llm_factory import get_dynamic_grader, get_llm_factory  # noqa: E402
from app.infrastructure.question_bank_store import QuestionBankStore  # noqa: E402
from app.infrastructure.seed_data import seed_database  # noqa: E402


@dataclass(frozen=True)
class SpeakingPracticeBlueprint:
    number: int
    title: str
    category: str
    part1_frames: str
    part2_theme: str
    part3_focus: str


# 50 Brand-New Band 8.5-9.0 Hard-Mode Speaking Practice Blueprints (0 Overlap with Full Mocks 01..50)
SPEAKING_PRACTICE_BLUEPRINTS_50: tuple[SpeakingPracticeBlueprint, ...] = (
    SpeakingPracticeBlueprint(1, "Cognitive Biases & Skeptical Inquiry", "Psychology & Epistemology", "Everyday assumptions & changing your mind", "An occasion when compelling evidence forced you to overturn a deeply held assumption", "Confirmation bias in institutional decision-making, scientific humility, and public persuasion"),
    SpeakingPracticeBlueprint(2, "Urban Acoustics, Noise & Silence", "Urban Studies", "Background sounds & quiet sanctuaries", "A place where the absence or quality of sound profoundly shaped your concentration or mood", "Acoustic urban planning, noise inequality across neighborhoods, and auditory wellbeing"),
    SpeakingPracticeBlueprint(3, "Algorithmic Fairness & Automated Justice", "Law & Ethics", "Automated customer decisions & rules", "A situation in which a rigid rule or automated decision failed to account for human nuance", "Predictive algorithms in courts and hiring, human accountability, and procedural fairness"),
    SpeakingPracticeBlueprint(4, "Endangered Crafts & Tactile Mastery", "Culture & Heritage", "Handmade objects & patience", "A traditional craftsperson or handmade artifact whose precision left a lasting impression", "Master-apprentice pedagogy, industrialization of craft, and intangible cultural value"),
    SpeakingPracticeBlueprint(5, "Diplomatic Translation & Linguistic Nuance", "Language & Diplomacy", "Untranslatable expressions & idioms", "A conversation where a subtle nuance or translation gap shifted the entire meaning", "AI interpretation in diplomacy, cultural frames in language, and loss of semantic subtlety"),
    SpeakingPracticeBlueprint(6, "Bioethics, Longevity & Genetic Intervention", "Science & Bioethics", "Preventive habits & medical breakthroughs", "A scientific or medical advancement whose ethical boundaries you find genuinely ambiguous", "Germline editing equity, radical lifespan extension, and intergenerational resource allocation"),
    SpeakingPracticeBlueprint(7, "Maritime Trade, Ports & Invisible Logistics", "Global Economy", "Imported everyday goods & harbors", "A visit to a port, rail hub, or logistics center that revealed how complex supply chains are", "Chokepoint vulnerability, maritime labor invisibility, and trade interdependence"),
    SpeakingPracticeBlueprint(8, "Collective Memory, Monuments & Revisionism", "History & Society", "Public statues & commemorative days", "A historical site or monument whose interpretation changed as you learned more context", "Contested civic memorials, state curation of history, and generational historical memory"),
    SpeakingPracticeBlueprint(9, "Attention Architecture & Deep Focus", "Cognitive Science", "Interruptions & uninterrupted afternoons", "A complex intellectual or creative task that demanded prolonged, distraction-free immersion", "Persuasive interface design, cognitive fragmentation in schools, and economic incentives for attention"),
    SpeakingPracticeBlueprint(10, "Disaster Preparedness & Civic Solidarity", "Public Policy", "Emergency alerts & weather readiness", "An unexpected disruption or severe weather event that revealed how a community responds under stress", "Institutional versus grassroots crisis response, risk perception, and climate adaptation equity"),
    SpeakingPracticeBlueprint(11, "Public Libraries as Democratic Commons", "Civic Infrastructure", "Borrowing items & free civic spaces", "A free public institution or civic space that significantly broadened your perspective", "Commercialization of third places, digital lending rights, and civic equity"),
    SpeakingPracticeBlueprint(12, "Failure, Risk Tolerance & Innovation", "Economics & Leadership", "Small mistakes & experimenting", "A well-intentioned project or experiment that failed yet yielded an unexpectedly valuable insight", "Cultural stigma around failure, risk aversion in public bureaucracies, and venture ethics"),
    SpeakingPracticeBlueprint(13, "Night-Time Economies & Shift Labor", "Sociology & Work", "Late-night routines & nocturnal cities", "A memorable experience traveling or working through a city late at night", "Health costs of shift work, nocturnal urban safety, and invisibility of night-shift infrastructure"),
    SpeakingPracticeBlueprint(14, "Water Rights, Rivers & Upstream Diplomacy", "Environmental Policy", "Rivers, lakes & household conservation", "A river, coastline, or reservoir that plays a vital cultural or practical role in your region", "Transboundary river treaties, water commodification, and drought governance"),
    SpeakingPracticeBlueprint(15, "Satire, Humor & Free Expression", "Media & Culture", "Wit, irony & playful banter", "A satirical speech, essay, or performance that illuminated a serious social contradiction", "Satire as democratic critique, cross-cultural humor boundaries, and platform moderation"),
    SpeakingPracticeBlueprint(16, "Architectural Acoustics & Sacred Geometry", "Architecture", "Ceiling heights & natural daylight", "A civic hall, temple, or gallery whose spatial proportions altered how people behaved inside", "Psychological effects of civic architecture, cost-engineered buildings, and public beauty"),
    SpeakingPracticeBlueprint(17, "Whistleblowing & Institutional Loyalty", "Ethics & Governance", "Speaking up in groups & trust", "A moment when voicing an unpopular concern required balancing personal loyalty with principle", "Legal protection for whistleblowers, organizational silence, and corporate governance"),
    SpeakingPracticeBlueprint(18, "Indigenous Knowledge & Ecological Stewardship", "Ecology & Anthropology", "Local folk remedies & seasonal signs", "A traditional local practice or ecological technique that turned out to be scientifically sound", "Integrating indigenous land management with modern conservation and intellectual property"),
    SpeakingPracticeBlueprint(19, "Boredom, Solitude & Unstructured Thought", "Psychology", "Waiting in queues & quiet walks", "A period of unexpected solitude or stillness that sparked an original realization", "Fear of idle time, constant digital stimulation, and unstructured play in childhood"),
    SpeakingPracticeBlueprint(20, "Forensic Evidence & Eyewitness Fallibility", "Law & Psychology", "Remembering details & puzzles", "A time when two people remembered the exact same shared event in strikingly different ways", "Reliability of eyewitness testimony, DNA exonerations, and media influence on juries"),
    SpeakingPracticeBlueprint(21, "Borderlands, Migration & Hybrid Identities", "Global Studies", "Local dialects & cross-border cuisine", "A person or neighborhood shaped by the blending of two distinct cultural traditions", "Cosmopolitan identity versus regional belonging, diaspora remittances, and cultural hybridity"),
    SpeakingPracticeBlueprint(22, "Cartography, Navigation & Spatial Intuition", "Geography & Tech", "Paper maps & sense of direction", "A journey where getting temporarily lost led to an illuminating discovery", "GPS atrophy of spatial memory, political distortion in maps, and surveillance mapping"),
    SpeakingPracticeBlueprint(23, "Philanthropy, Patronage & Tax Fairness", "Economics & Society", "Charitable giving & local fundraisers", "A community initiative funded through collective grassroots contributions rather than large donors", "Billionaire philanthropy versus progressive taxation, donor influence on policy, and civic autonomy"),
    SpeakingPracticeBlueprint(24, "Micro-Habits, Rituals & Behavioral Design", "Behavioral Economics", "Morning rituals & symbolic gestures", "A small personal ritual or constraint that noticeably transformed how you approached a goal", "Nudge theory ethics, habit architecture in public health, and individual versus structural change"),
    SpeakingPracticeBlueprint(25, "Botanical Gardens, Seed Vaults & Agro-Biodiversity", "Biology & Food", "Houseplants & heirloom produce", "An unusual plant, heirloom crop, or botanical collection that caught your curiosity", "Monoculture vulnerability, sovereign seed banks, and patenting of plant genetics"),
    SpeakingPracticeBlueprint(26, "Public Transit Etiquette & Shared Civility", "Urban Sociology", "Commuter courtesies & shared queues", "An unspoken social norm you observed in another city or transport system that impressed you", "Design of pro-social public infrastructure, anonymity in megacities, and civic trust"),
    SpeakingPracticeBlueprint(27, "Statistical Literacy & Misleading Visuals", "Data & Media", "Surveys, polls & percentages", "An instance when examining raw numbers changed how you interpreted a dramatic headline", "Chart manipulation in politics, numeracy in secondary curricula, and algorithmic ranking opacity"),
    SpeakingPracticeBlueprint(28, "Dark Skies, Light Pollution & Nocturnal Ecology", "Astronomy & Environment", "Stargazing & city streetlights", "A night under an unusually clear or dark sky that shifted your sense of scale", "Circadian disruption from urban LEDs, dark-sky preservation laws, and wildlife navigation"),
    SpeakingPracticeBlueprint(29, "Apprenticeship, Mentorship & Tacit Knowledge", "Education & Work", "Learning by watching & feedback", "A mentor or skilled practitioner who taught you something textbooks could never convey", "Tacit knowledge loss in automated workplaces, reverse mentoring, and vocational prestige"),
    SpeakingPracticeBlueprint(30, "Synthetic Media, Authenticity & Provenance", "Technology & Arts", "Photo editing & digital art", "A creative work whose human backstory mattered far more to you than its technical polish", "Cryptographic provenance for journalism, synthetic voice ethics, and valuing human imperfection"),
    SpeakingPracticeBlueprint(31, "Subterranean Infrastructure & Hidden Engineering", "Civil Engineering", "Tunnels, metros & bridges", "A piece of everyday civic infrastructure whose engineering complexity you only appreciated later", "Underfunding of invisible maintenance, mega-project prestige bias, and resilient design"),
    SpeakingPracticeBlueprint(32, "Negotiation, Compromise & Diplomatic Deadlock", "Politics & Communication", "Everyday bargaining & resolving disputes", "A delicate disagreement where reframing the shared goal broke a stubborn stalemate", "Polarization in public discourse, zero-sum framing, and mediation in civic conflicts"),
    SpeakingPracticeBlueprint(33, "Sensory Memory, Scent & Nostalgia", "Neuroscience & Culture", "Familiar smells & childhood sounds", "A specific scent, taste, or sound that instantaneously transported you back to an earlier chapter", "Commercialization of nostalgia, sensory design in retail, and memory reliability"),
    SpeakingPracticeBlueprint(34, "Open-Source Collaboration & Digital Commons", "Technology & Economics", "Sharing notes & free online tools", "A freely shared community resource or collaborative project that solved a real problem for you", "Incentives for unpaid digital stewardship, public digital goods, and corporate free-riding"),
    SpeakingPracticeBlueprint(35, "Extreme Weather Architecture & Passive Cooling", "Design & Climate", "Shaded courtyards & summer comfort", "A traditional building feature designed to keep interiors comfortable without heavy machinery", "Vernacular climate architecture versus glass towers, urban heat mitigation, and retrofitting"),
    SpeakingPracticeBlueprint(36, "Citizen Science & Amateur Discovery", "Science & Society", "Birdwatching, weather logs & curiosity", "An amateur enthusiast or volunteer project whose meticulous observations contributed real knowledge", "Crowdsourced ecological data, trust between experts and citizens, and democratization of tools"),
    SpeakingPracticeBlueprint(37, "Legal Ambiguity & Unintended Consequences", "Public Policy", "School rules & unintended loopholes", "A well-meaning rule or policy that produced an ironic or counterproductive side effect", "Goodhart's Law in metrics-driven schools, regulatory lag, and adaptive legislation"),
    SpeakingPracticeBlueprint(38, "Postal Networks, Epistolary Culture & Slow Media", "Communication & History", "Handwritten cards & physical mail", "A handwritten letter, postcard, or physical note you have kept for years", "Permanence of paper versus ephemeral messaging, universal postal mandates, and slow journalism"),
    SpeakingPracticeBlueprint(39, "Fair Pricing, Tipping Norms & Service Dignity", "Economics & Culture", "Tipping habits & local service workers", "A service encounter in which thoughtful professionalism stood out unexpectedly", "Wage transparency versus tipping culture, gig-economy precarity, and dignity of care work"),
    SpeakingPracticeBlueprint(40, "Coastal Erosion, Managed Retreat & Belonging", "Geography & Ethics", "Seaside towns & coastal storms", "A coastal or riverside community whose physical landscape has noticeably altered over time", "Funding seawalls versus managed inland retreat, climate insurance, and place attachment"),
    SpeakingPracticeBlueprint(41, "Musical Improvisation & Collaborative Risk", "Arts & Psychology", "Live spontaneity & ensemble play", "A live performance or improvised moment where an unexpected error became the highlight", "Over-scripted cultural production, spontaneity in education, and ensemble listening"),
    SpeakingPracticeBlueprint(42, "Pharmaceutical Access & Clinical Trial Ethics", "Global Health", "Local pharmacies & health information", "A public health campaign or medical initiative that effectively reached skeptical communities", "Patent waivers during pandemics, vaccine hesitancy, and equitable clinical research"),
    SpeakingPracticeBlueprint(43, "Urban Markets, Informal Trade & Civic Vitality", "Economics & Urbanism", "Street markets & neighborhood stalls", "A bustling open-air market or bazaar that functions as far more than a shopping venue", "Formalizing informal street economies, supermarket consolidation, and neighborhood vitality"),
    SpeakingPracticeBlueprint(44, "Generational Debt, Pensions & Long-Termism", "Economics & Philosophy", "Long-term saving & future planning", "A long-horizon commitment you made whose payoff required years of patience", "Short electoral cycles versus multi-decade infrastructure, intergenerational fairness, and pension design"),
    SpeakingPracticeBlueprint(45, "Wildlife Corridors & Human-Animal Coexistence", "Conservation Biology", "Urban birds & neighborhood wildlife", "An unexpected encounter with wildlife adapting cleverly to a human-built environment", "Designing wildlife overpasses, human-wildlife conflict compensation, and urban ecology"),
    SpeakingPracticeBlueprint(46, "Academic Integrity, Authorship & Original Voice", "Education & Ethics", "Citations, drafting & original ideas", "A challenging essay or research presentation where finding your own analytical voice took struggle", "Redefining authorship in the AI era, oral defense assessments, and intellectual honesty"),
    SpeakingPracticeBlueprint(47, "Fermentation, Preservation & Culinary Science", "Food Science & Heritage", "Pickles, yogurt & seasonal storage", "A traditional preserved or fermented food whose preparation involves patience and craft", "Ultra-processed convenience foods versus traditional preservation, microbiome research, and food waste"),
    SpeakingPracticeBlueprint(48, "Civic Data Dashboards & Radical Transparency", "Governance & Tech", "Public ratings & city apps", "A moment when open access to public data helped citizens uncover or fix a local issue", "Benefits and limits of government transparency, privacy trade-offs, and civic data literacy"),
    SpeakingPracticeBlueprint(49, "Restorative Justice & Community Mediation", "Law & Sociology", "Apologizing & repairing trust", "A conflict where direct dialogue repaired a relationship far better than formal punishment could", "Punitive versus restorative criminal justice, recidivism, and community accountability"),
    SpeakingPracticeBlueprint(50, "Horizon Thinking, Speculative Fiction & Policy", "Literature & Futures", "Thought experiments & future scenarios", "A speculative novel, film, or essay that predicted a modern social dilemma with eerie accuracy", "Role of imaginative literature in policy foresight, technological determinism, and moral imagination"),
)


def _slugify(text: str) -> str:
    clean = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return clean[:48] or "speaking-practice"


def collect_all_speaking_questions(
    *,
    mocks_dir: Path = SPEAKING_MOCKS_DIR,
    practice_dir: Path = SPEAKING_PRACTICE_DIR,
    exclude_file: Path | None = None,
) -> set[str]:
    """Collect every normalized Speaking question across BOTH Full Mock & Hard Practice pools."""
    seen: set[str] = set()
    resolved_excl = exclude_file.resolve() if exclude_file else None
    for folder, pat in ((mocks_dir, "mock_*.json"), (practice_dir, "practice_*.json")):
        if not folder or not folder.exists():
            continue
        for path in folder.glob(pat):
            if resolved_excl is not None and path.resolve() == resolved_excl:
                continue
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            p2 = raw.get("part2_cue_card_json") or {}
            qs = [
                *(raw.get("part1_questions_json") or []),
                p2.get("prompt", ""),
                *(p2.get("rounding_off_questions") or []),
                *(raw.get("part3_questions_json") or []),
            ]
            for q in qs:
                norm = str(q).strip().lower()
                if norm:
                    seen.add(norm)
    return seen


def _build_prompts(bp: SpeakingPracticeBlueprint, avoid_sample: list[str]) -> tuple[str, str]:
    sys_prompt = (
        "You are a Chief Cambridge 2026 IELTS Speaking Examiner authoring a HARD-MODE Band 8.5-9.0 Stress-Test Speaking set.\n"
        "Return ONLY valid JSON matching this exact schema:\n"
        '{\n'
        f'  "mock_number": {bp.number},\n'
        f'  "slug": "speaking-hard-practice-{bp.number:02d}-{_slugify(bp.title)[:24]}",\n'
        f'  "title": "{bp.title}",\n'
        f'  "category": "{bp.category}",\n'
        '  "difficulty": "Band 8.5-9.0",\n'
        '  "pool_type": "practice_bank",\n'
        '  "difficulty_tier": "hard_band9",\n'
        '  "part1_questions_json": ["Q1...", "Q2...", "Q3...", "Q4...", "Q5..."],\n'
        '  "part2_cue_card_json": {\n'
        '    "prompt": "Describe ...",\n'
        '    "bullets": ["bullet 1", "bullet 2", "bullet 3", "and explain ..."],\n'
        '    "prep_seconds": 60,\n'
        '    "speak_seconds": 120,\n'
        '    "rounding_off_questions": ["Brief follow-up 1?", "Brief follow-up 2?"]\n'
        '  },\n'
        '  "part3_questions_json": ["Deep analytical Q1?", "Q2?", "Q3?", "Q4?", "Q5?"]\n'
        '}\n\n'
        "HARD-MODE RULES (NON-NEGOTIABLE):\n"
        "1. Part 1: EXACTLY 5 brisk, natural interview questions spanning 2 distinct familiar frames (zero clichés).\n"
        "2. Part 2: 1 abstract, high-rigour Cue Card prompt with EXACTLY 4 bullets (4th bullet demands evaluation/explanation), prep_seconds=60, speak_seconds=120, and EXACTLY 2 brief rounding_off_questions.\n"
        "3. Part 3: EXACTLY 5 deep analytical, ethical, or policy discussion questions (each >= 18 chars) probing structural trade-offs, power, and long-term consequences.\n"
        "4. ZERO placeholders (no TODO, TBD, '...'), and ZERO overlap with any existing question.\n"
    )
    avoid_block = ""
    if avoid_sample:
        avoid_block = "\nDO NOT REUSE ANY EXISTING QUESTION WORDING:\n- " + "\n- ".join(avoid_sample[-40:]) + "\n"
    user_prompt = (
        f"Hard Practice Set #{bp.number:02d}: {bp.title} ({bp.category})\n"
        f"Part 1 Two Frames: {bp.part1_frames}\n"
        f"Part 2 Abstract Cue Card Theme: {bp.part2_theme}\n"
        f"Part 3 Deep Policy/Ethical Focus: {bp.part3_focus}\n"
        f"{avoid_block}"
        "Output strictly valid JSON."
    )
    return sys_prompt, user_prompt


async def generate_single_speaking_practice(
    bp: SpeakingPracticeBlueprint,
    *,
    grader: Any,
    model: str,
    existing_questions: set[str],
    max_retries: int = 3,
) -> dict[str, Any]:
    """Generate and strictly validate one Band 8.5-9.0 Hard Speaking Practice set with global dedup."""
    sys_p, base_usr_p = _build_prompts(bp, sorted(existing_questions))
    usr_p = base_usr_p
    last_errors: list[str] = []

    async def _call() -> Any:
        if hasattr(grader, "generate_json_with_meta"):
            data, _meta = await grader.generate_json_with_meta(
                model=model,
                system_prompt=sys_p,
                user_prompt=usr_p,
            )
            return data
        return await grader.generate_json(model=model, system_prompt=sys_p, user_prompt=usr_p)

    for attempt in range(1, max_retries + 1):
        raw = await call_with_rate_limit_backoff(_call, label=f"Speaking Hard Practice {bp.number:02d}")
        if not isinstance(raw, dict):
            last_errors = ["LLM returned non-object JSON."]
        else:
            raw["mock_number"] = bp.number
            raw["slug"] = f"speaking-hard-practice-{bp.number:02d}-{_slugify(bp.title)[:24]}"
            raw["title"] = bp.title
            raw["category"] = bp.category
            raw["difficulty"] = "Band 8.5-9.0"
            raw["pool_type"] = "practice_bank"
            raw["difficulty_tier"] = "hard_band9"
            if isinstance(raw.get("part2_cue_card_json"), dict):
                raw["part2_cue_card_json"]["prep_seconds"] = 60
                raw["part2_cue_card_json"]["speak_seconds"] = 120

            errs = validate_speaking_mock(raw)
            if not errs:
                p2 = raw["part2_cue_card_json"]
                all_qs = [
                    *raw["part1_questions_json"],
                    p2["prompt"],
                    *(p2.get("rounding_off_questions") or []),
                    *raw["part3_questions_json"],
                ]
                local_seen: set[str] = set()
                for q in all_qs:
                    norm = str(q).strip().lower()
                    if norm in existing_questions or norm in local_seen:
                        errs.append(f"Duplicate speaking question detected: '{q}'")
                    local_seen.add(norm)
            if not errs:
                return raw
            last_errors = errs

        usr_p = (
            f"{base_usr_p}\n\nATTEMPT {attempt} FAILED VALIDATION — FIX ALL ISSUES:\n- "
            + "\n- ".join(last_errors[:8])
        )

    raise ValueError(
        f"Speaking Hard Practice {bp.number:02d} failed after {max_retries} attempts: {'; '.join(last_errors[:5])}"
    )


def sync_speaking_shards_to_databases() -> dict[str, int]:
    """Sync all validated Speaking shards (both pools) into `ielts_prep.db` and `question_bank.db`."""
    from app.infrastructure.models import ListeningTest, ReadingTest, SpeakingTopic, WritingPrompt

    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_database(db)
        store = QuestionBankStore()
        store.sync_builtin_banks()
        store.attach_app_db_ids(
            {
                "reading": {r.slug: r.id for r in db.query(ReadingTest).all()},
                "listening": {l.slug: l.id for l in db.query(ListeningTest).all()},
                "writing": {w.slug: w.id for w in db.query(WritingPrompt).all()},
                "speaking": {s.slug: s.id for s in db.query(SpeakingTopic).all()},
            }
        )
        return {
            "speaking_topics_app_db": db.query(SpeakingTopic).count(),
            "speaking_sets_qb": len(store.list_items("speaking")["speaking"]),
        }
    finally:
        db.close()


def _verify_blueprints_invariants() -> None:
    if len(SPEAKING_PRACTICE_BLUEPRINTS_50) != 50:
        raise ValueError(f"Expected 50 Speaking practice blueprints, got {len(SPEAKING_PRACTICE_BLUEPRINTS_50)}")
    nums = [b.number for b in SPEAKING_PRACTICE_BLUEPRINTS_50]
    if nums != list(range(1, 51)):
        raise ValueError("Speaking practice blueprint numbers must be sequential 1..50")
    prac_titles = [b.title.strip().lower() for b in SPEAKING_PRACTICE_BLUEPRINTS_50]
    if len(set(prac_titles)) != 50:
        raise ValueError("Duplicate titles in SPEAKING_PRACTICE_BLUEPRINTS_50")
    if SPEAKING_MOCKS_DIR.exists():
        mock_titles = {
            str(json.loads(p.read_text(encoding="utf-8")).get("title", "")).strip().lower()
            for p in SPEAKING_MOCKS_DIR.glob("mock_*.json")
        }
        overlap = mock_titles & set(prac_titles)
        if overlap:
            raise ValueError(f"Cross-pool Speaking blueprint title overlap: {sorted(overlap)}")


async def _run_cli(args: argparse.Namespace) -> int:
    _verify_blueprints_invariants()
    selected = [b for b in SPEAKING_PRACTICE_BLUEPRINTS_50 if args.start <= b.number <= args.end]
    if not selected:
        print(f"No Speaking practice blueprints matched range {args.start}..{args.end}.")
        return 1

    if args.dry_run:
        existing = 0
        print(f"\nPool: practice_bank | Difficulty: hard_band9 | Dir: {SPEAKING_PRACTICE_DIR}")
        for bp in selected:
            fp = SPEAKING_PRACTICE_DIR / f"practice_{bp.number:02d}.json"
            status = "MISSING"
            if fp.exists():
                try:
                    errs = validate_speaking_mock(json.loads(fp.read_text(encoding="utf-8")))
                    status = "VALID" if not errs else f"INVALID({len(errs)})"
                    if not errs:
                        existing += 1
                except Exception:
                    status = "CORRUPT"
            print(f"  Hard Practice {bp.number:02d} [{status:<7}] | {bp.category:<26} | {bp.title}")
        print(f"\nDry-run summary: {existing}/{len(selected)} valid practice_bank sets present in {SPEAKING_PRACTICE_DIR}")
        return 0

    if args.provider:
        resolved = get_llm_factory().resolve(provider_override=args.provider, model_override=args.model or None)
        grader = resolved.adapter
        model = resolved.model
        print(f"Using explicit AI provider: {resolved.provider_label} ({model})", flush=True)
    else:
        grader = get_dynamic_grader()
        target = grader.current_target(model_override=args.model or None)
        model = target.model
        print(f"Using active AI provider with Zero-Cost Auto-Failover: {target.provider_label} ({model})", flush=True)

    SPEAKING_PRACTICE_DIR.mkdir(parents=True, exist_ok=True)
    existing_questions = collect_all_speaking_questions()

    generated = 0
    skipped = 0
    failed = 0
    for bp in selected:
        fp = SPEAKING_PRACTICE_DIR / f"practice_{bp.number:02d}.json"
        if fp.exists() and not args.overwrite:
            try:
                if not validate_speaking_mock(json.loads(fp.read_text(encoding="utf-8"))):
                    print(f"[SKIP] Hard Practice {bp.number:02d} already valid at {fp.name}", flush=True)
                    skipped += 1
                    continue
            except Exception:
                pass

        print(f"[GEN ] Generating Hard Practice {bp.number:02d}: {bp.title} ...", flush=True)
        try:
            obj = await generate_single_speaking_practice(
                bp,
                grader=grader,
                model=model,
                existing_questions=existing_questions,
                max_retries=args.max_retries,
            )
            tmp_path = fp.with_suffix(".json.tmp")
            tmp_path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            tmp_path.replace(fp)
            p2 = obj["part2_cue_card_json"]
            for q in [*obj["part1_questions_json"], p2["prompt"], *p2["rounding_off_questions"], *obj["part3_questions_json"]]:
                existing_questions.add(str(q).strip().lower())
            generated += 1
            if not args.no_sync:
                sync_speaking_shards_to_databases()
            print(f"[OK  ] Saved {fp.name} & synced to SQLite", flush=True)
        except Exception as exc:
            failed += 1
            print(f"[FAIL] Hard Practice {bp.number:02d}: {exc}", flush=True)
            if not args.continue_on_error:
                break

    if generated > 0 and not args.no_sync:
        summary = sync_speaking_shards_to_databases()
        print(f"Synced Speaking shards: {summary}", flush=True)
    print(f"\nFinished (speaking practice_bank): generated={generated}, skipped={skipped}, failed={failed}", flush=True)
    return 0 if failed == 0 else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Resumable 50-Set Band 8.5-9.0 Hard-Mode Speaking Practice Generator")
    parser.add_argument("--start", type=int, default=1, help="First practice set number (1..50)")
    parser.add_argument("--end", type=int, default=50, help="Last practice set number (1..50)")
    parser.add_argument("--provider", type=str, default="", help="Override AI provider (gemini|groq|openrouter|ollama)")
    parser.add_argument("--model", type=str, default="", help="Override AI model name")
    parser.add_argument("--max-retries", type=int, default=3, help="Auto-retry count on validation failure")
    parser.add_argument("--overwrite", action="store_true", help="Regenerate even if target shard is valid")
    parser.add_argument("--continue-on-error", action="store_true", help="Continue to next set if one fails")
    parser.add_argument("--no-sync", action="store_true", help="Skip SQLite sync")
    parser.add_argument("--dry-run", action="store_true", help="Inspect all 50 blueprints & existing shards without calling LLM")
    args = parser.parse_args(argv)
    return asyncio.run(_run_cli(args))


if __name__ == "__main__":
    raise SystemExit(main())
