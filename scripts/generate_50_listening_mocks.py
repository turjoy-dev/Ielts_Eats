"""Resumable 50-Mock 2026 CD-IELTS Listening Generator CLI.

Generates authentic 40-question Listening Mock Tests (Mock 01..Mock 50) using the active
AI provider from `llm_factory.py` (Google Gemini, Groq, OpenRouter, or Local Ollama),
validates every Part programmatically against its transcript (grading.py), auto-retries
failed Parts, writes sharded `data/mocks/listening/mock_XX.json`, and syncs into both
`data/ielts_prep.db` and `data/question_bank.db`.

Examples:
    .\\apps\\api\\.venv\\Scripts\\python.exe scripts\\generate_50_listening_mocks.py --dry-run
    .\\apps\\api\\.venv\\Scripts\\python.exe scripts\\generate_50_listening_mocks.py --start 6 --end 10 --provider gemini
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[1]
API_DIR = ROOT_DIR / "apps" / "api"
SCRIPTS_DIR = ROOT_DIR / "scripts"
for _p in (str(API_DIR), str(SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from _mock_gen_common import (  # noqa: E402
    call_with_rate_limit_backoff,
    check_listening_authenticity,
    clear_checkpoint,
    collect_existing_listening_prompts,
    load_checkpoint,
    save_checkpoint,
)

from app.application.content_factory import ContentFactoryService  # noqa: E402
from app.infrastructure.content.listening_loader import (  # noqa: E402
    LISTENING_MOCKS_DIR,
    validate_listening_mock,
    validate_listening_part,
)
from app.infrastructure.db import Base, SessionLocal, engine  # noqa: E402
from app.infrastructure.llm_factory import get_llm_factory  # noqa: E402
from app.infrastructure.question_bank_store import QuestionBankStore  # noqa: E402
from app.infrastructure.seed_data import seed_database  # noqa: E402


@dataclass(frozen=True)
class MockBlueprint:
    number: int
    short_title: str
    part1_topic: str
    part2_topic: str
    part3_topic: str
    part4_topic: str


# 50 completely distinct, non-overlapping 2026 CD-IELTS Listening blueprints (200 unique Parts)
BLUEPRINTS_50: tuple[MockBlueprint, ...] = (
    MockBlueprint(1, "Greenfield Sports Centre, Botanical Conservatory & Vertical Farming",
                  "Community sports centre membership registration",
                  "Botanical conservatory visitor orientation tour",
                  "Coastal microplastics fieldwork report seminar",
                  "Urban vertical farming and energy economics"),
    MockBlueprint(2, "Harbourview Tenancy, Maritime Museum & Roman Concrete",
                  "Harbourview apartment tenancy and viewing enquiry",
                  "Maritime heritage museum orientation and floor plan",
                  "Biodegradable plant-based food packaging lab trials",
                  "Ancient Roman concrete chemistry and marine durability"),
    MockBlueprint(3, "Cotswold Cycle Tour, Volunteering Fair & Hydrothermal Vents",
                  "Guided Cotswold cycling group tour booking",
                  "Community volunteering fair briefing and stall map",
                  "Urban birdsong frequency shift field study",
                  "Deep-sea hydrothermal vents and chemosynthesis"),
    MockBlueprint(4, "Oakridge Dental Registration, Wildlife Sanctuary & Commuting Nudges",
                  "New patient registration at Oakridge dental clinic",
                  "Wildlife sanctuary orientation and trail plan",
                  "17th-century European natural textile dye dissertation",
                  "Behavioral economics of urban commuting nudges"),
    MockBlueprint(5, "Evening Course Enrollment, Civic Library & Arctic Permafrost",
                  "Adult evening pottery course enrollment",
                  "Refurbished civic library tour and wing map",
                  "Passive solar desalination prototype testing review",
                  "Permafrost thaw and Arctic infrastructure engineering"),
    MockBlueprint(6, "Ferry Freight Booking, Geothermal Spa & Mycelium Architecture",
                  "Booking a coastal car ferry crossing with pet cabin",
                  "Geothermal wellness park orientation and bathhouse map",
                  "Acoustic insulation trials using hemp and cork panels",
                  "Mycelium bio-composites in sustainable architecture"),
    MockBlueprint(7, "Lost Luggage Claim, Aviation Museum & Pollinator Corridors",
                  "Airline lost baggage claim and courier delivery",
                  "Regional aviation heritage hangar tour and map",
                  "Smartphone eye-tracking study on news reading habits",
                  "Urban wildflower pollinator corridors and bee diversity"),
    MockBlueprint(8, "Allotment Plot Rental, Canal Boat Festival & Tidal Lagoons",
                  "Municipal vegetable allotment plot application",
                  "Annual canal boat heritage festival map and schedule",
                  "Medieval glassmaking kiln reconstruction seminar",
                  "Tidal barrage and lagoon renewable power engineering"),
    MockBlueprint(9, "Music Studio Hire, Alpine Ski Resort & Circadian Lighting",
                  "Booking a rehearsal room at a community music studio",
                  "Alpine ski resort safety briefing and village map",
                  "Bilingual children's vocabulary acquisition research",
                  "Human circadian rhythms and architectural daylighting"),
    MockBlueprint(10, "Wedding Catering Quote, Railway Heritage Park & Coral Cryopreservation",
                  "Enquiring about vegetarian catering for a family banquet",
                  "Historic steam railway park orientation and map",
                  "Drone thermal imaging of roof heat loss project",
                  "Coral reef larval cryopreservation and assisted evolution"),
    MockBlueprint(11, "Co-Working Desk Pass, Science Discovery Centre & Saltwater Batteries",
                  "Applying for a flexible desk at a co-working hub",
                  "Interactive science discovery centre floor map briefing",
                  "Social media misinformation framing experiment review",
                  "Sodium-ion and saltwater grid storage batteries"),
    MockBlueprint(12, "Veterinary Surgery Visit, Sculpture Park & Ancient Navigation",
                  "Booking a microchip and vaccination visit at a vet clinic",
                  "Open-air modern sculpture park trail map orientation",
                  "Micro-algae wastewater nutrient recovery tutorial",
                  "Polynesian celestial and wave-piloting navigation"),
    MockBlueprint(13, "Summer Camp Registration, Historic Castle & Geothermal Heating",
                  "Enrolling two children in a summer robotics day camp",
                  "Hilltop medieval castle grounds orientation and map",
                  "Comparison of electric cargo bikes for urban parcel delivery",
                  "District geothermal heating networks in northern Europe"),
    MockBlueprint(14, "Home Solar Survey, National Aquarium & Biochar Soils",
                  "Scheduling a residential rooftop solar panel site survey",
                  "National aquarium gallery layout and feeding timetable",
                  "Consumer perceptions of imperfect ugly supermarket produce",
                  "Biochar carbon sequestration in degraded agricultural soils"),
    MockBlueprint(15, "Language School Placement, Coastal Lighthouse & Robotic Surgery",
                  "Enquiring about an intensive summer Spanish course",
                  "Clifftop coastal lighthouse museum tour and site plan",
                  "Evaluating public library teen maker-club engagement",
                  "Haptic feedback in minimally invasive robotic surgery"),
    MockBlueprint(16, "Moving Van Hire, Regional Food Market & Urban Cooling Trees",
                  "Hiring a self-drive removal van for a weekend house move",
                  "Covered regional farmers' market layout and stall map",
                  "Comparing biodegradable fishing nets in coastal trawlers",
                  "Species selection for heat-resilient urban street trees"),
    MockBlueprint(17, "Optician Eye Exam, Observatory Planetarium & Smart Irrigation",
                  "Booking a comprehensive eye exam and contact lens trial",
                  "Hilltop observatory and planetarium visitor site map",
                  "Impact of background instrumental music on coding accuracy",
                  "Precision drip irrigation and soil-moisture telemetry"),
    MockBlueprint(18, "Storage Unit Lease, Theatre Backstage Tour & Autonomous Ferries",
                  "Renting a climate-controlled self-storage locker",
                  "Civic repertory theatre backstage tour and layout",
                  "Analysis of historic rainwater cisterns in Mediterranean towns",
                  "Autonomous electric passenger ferries in urban waterways"),
    MockBlueprint(19, "Canoe Club Membership, Pottery Village & Rare Earth Recycling",
                  "Joining a riverside kayak and canoe club as a novice",
                  "Artisan pottery village heritage trail and map",
                  "Testing recycled rubber crumb in permeable playground tiles",
                  "Hydrometallurgical recycling of rare-earth magnets"),
    MockBlueprint(20, "Hostel Group Booking, Urban Wetland Park & Quantum Cryptography",
                  "Reserving dorm beds at an eco-hostel for a hiking club",
                  "Reclaimed urban wetland boardwalk orientation and map",
                  "Survey of commuter attitudes toward congestion pricing",
                  "Quantum key distribution and post-quantum encryption"),
    MockBlueprint(21, "Piano Tuning Service, Textile Mill Museum & Mangrove Shields",
                  "Booking a concert piano tuner and humidification check",
                  "Victorian cotton textile mill museum orientation and map",
                  "Evaluating gamified asthma inhalers for primary pupils",
                  "Coastal mangrove restoration as storm-surge infrastructure"),
    MockBlueprint(22, "Conference Venue Inquiry, Forest Canopy Park & Timber Skyscrapers",
                  "Reserving a seminar hall for a regional teachers' summit",
                  "Treetop forest adventure park safety briefing and map",
                  "Studying dialect shifts in local oral-history recordings",
                  "Cross-laminated mass timber engineering in tall buildings"),
    MockBlueprint(23, "Car Breakdown Cover, Archaeology Dig & Dark-Sky Tourism",
                  "Comparing roadside breakdown recovery membership tiers",
                  "Public Roman villa archaeological dig visitor site plan",
                  "Testing natural clay plasters for indoor humidity control",
                  "Light pollution mitigation and dark-sky reserve economics"),
    MockBlueprint(24, "Tailor Suit Alteration, Botanical Seed Bank & Lab-Grown Coffee",
                  "Arranging formal suit tailoring and express fitting",
                  "Millennium botanical seed bank visitor tour and layout",
                  "Comparing peer-tutoring formats in first-year calculus",
                  "Cellular agriculture and bioreactor-grown coffee beans"),
    MockBlueprint(25, "Charity Fun Run Entry, Glassblowing Studio & Floating Wind",
                  "Registering a corporate team for a 10K charity fun run",
                  "Coastal glassblowing heritage studio tour and floor plan",
                  "Assessing reusable coffee cup deposit schemes on campus",
                  "Deep-water floating offshore wind turbine moorings"),
    MockBlueprint(26, "Dog Grooming Booking, Underground Cavern & Swarm Robotics",
                  "Scheduling a grooming and nail-trim session for a terrier",
                  "Limestone show cavern guided route and chamber map",
                  "Acoustic monitoring of nocturnal bats near wind farms",
                  "Bio-inspired swarm robotics for search-and-rescue"),
    MockBlueprint(27, "Passport Photo & Courier, City Tram Museum & Ancient Metallurgy",
                  "Arranging urgent visa document courier collection",
                  "Historic electric tram depot museum layout and map",
                  "Designing accessible tactile maps for visually impaired visitors",
                  "Bronze Age tin trade routes and crucible metallurgy"),
    MockBlueprint(28, "Cooking Class Gift, Eco-Farm Open Day & Urban Heat Sensors",
                  "Buying a sourdough baking workshop voucher for two",
                  "Regenerative organic demonstration farm tour and map",
                  "Comparing e-ink tablets vs paper for legal case reading",
                  "Crowdsourced micro-climate sensors in dense megacities"),
    MockBlueprint(29, "Laptop Repair Intake, Planet Zoo Sanctuary & Blue Hydrogen",
                  "Logging a water-damaged laptop at an electronics repair shop",
                  "Endangered primate sanctuary orientation and enclosure map",
                  "Evaluating vertical moss walls for bus-shelter air filtration",
                  "Green vs blue hydrogen production and pipeline embrittlement"),
    MockBlueprint(30, "Sailing Lesson Signup, Windmill Heritage Site & Cognitive Offloading",
                  "Enrolling in a weekend dinghy sailing beginners' course",
                  "Restored coastal drainage windmill museum tour and map",
                  "Testing plant-based acoustic guitar soundboards vs spruce",
                  "Digital memory and cognitive offloading in modern learning"),
    MockBlueprint(31, "Local Newspaper Ad, Geothermal Greenhouse & Asteroid Mining",
                  "Placing a classified job advertisement in a regional paper",
                  "Geothermal tomato greenhouse visitor tour and zone map",
                  "Investigating pedestrian wayfinding signage in hospitals",
                  "Near-Earth asteroid spectroscopy and orbital propellant depots"),
    MockBlueprint(32, "Photography Club Join, Historic Prison Museum & Phage Therapy",
                  "Joining a weekend darkroom and street photography society",
                  "19th-century heritage courthouse museum layout and map",
                  "Comparing slow-release seaweed fertilizers on winter wheat",
                  "Bacteriophage therapy against antibiotic-resistant infections"),
    MockBlueprint(33, "Tree Surgeon Quote, Folk Music Festival & Seagrass Carbon",
                  "Requesting an arborist quote to prune storm-damaged oaks",
                  "Three-day coastal folk music festival site map briefing",
                  "Studying hand-gesture cues in remote video interpreting",
                  "Subtidal seagrass meadows as blue-carbon sinks"),
    MockBlueprint(34, "Baby Equipment Rental, Paper Mill Heritage & Direct Air Capture",
                  "Renting a travel cot and stroller for visiting relatives",
                  "Historic water-powered paper mill museum tour and map",
                  "Evaluating flexible school seating on classroom focus",
                  "Solid-sorbent direct air capture of atmospheric CO2"),
    MockBlueprint(35, "Choir Audition Info, Geothermal Canyon & Neuromorphic Chips",
                  "Enquiring about joining a civic symphony chorus",
                  "Volcanic geothermal canyon visitor centre and trail map",
                  "Comparing compostable coffee pods under home vs industrial heat",
                  "Brain-inspired neuromorphic computing architectures"),
    MockBlueprint(36, "Swimming Pool Party, Clockmaking Museum & Urban Rewilding",
                  "Booking a children's inflatable pool party package",
                  "Horological clockmaking museum gallery layout and map",
                  "Measuring cyclist stress levels on painted vs kerbed lanes",
                  "Urban rewilding corridors and native carnivore recovery"),
    MockBlueprint(37, "Carpet Cleaning Quote, Olive Oil Estate & Cryo-Electron Microscopy",
                  "Booking eco-friendly steam cleaning for a rented townhouse",
                  "Historic Mediterranean olive mill estate tour and map",
                  "Analyzing subtitle speed effects on second-language comprehension",
                  "Cryo-electron microscopy breakthroughs in structural biology"),
    MockBlueprint(38, "Bookshop Author Event, Coal Mining Heritage & Solid-State Batteries",
                  "Reserving signed-edition seats for a bookshop author talk",
                  "Converted colliery heritage park surface tour and map",
                  "Testing oyster-shell lime mortar in historic masonry repair",
                  "Ceramic electrolytes in solid-state electric vehicle batteries"),
    MockBlueprint(39, "Airport Lounge Pass, Salt Marsh Reserve & Algorithmic Fairness",
                  "Upgrading to a quiet terminal lounge pass for a layover",
                  "Estuary salt marsh bird reserve orientation and hide map",
                  "Comparing handwritten vs typed lecture notes on long-term recall",
                  "Auditing algorithmic bias in automated credit scoring"),
    MockBlueprint(40, "Driving Instructor Slot, Chocolate Factory Tour & Wave Energy",
                  "Booking intensive automatic driving lessons before a test",
                  "Artisanal bean-to-bar chocolate works visitor tour and map",
                  "Evaluating solar-reflective cool roofs on low-income housing",
                  "Oscillating water column wave-energy converters"),
    MockBlueprint(41, "Furniture Upcycling Class, Canal Lock Museum & Soil Microbiomes",
                  "Signing up for a weekend chair upholstery workshop",
                  "Historic flight-of-locks canal museum orientation and map",
                  "Measuring museum visitor dwell time with audio vs text labels",
                  "Rhizosphere soil microbiomes and drought-tolerant crops"),
    MockBlueprint(42, "Gym Personal Trainer, Astronomical Park & Desalination Brine",
                  "Booking a six-session injury-rehab personal training block",
                  "High-altitude dark-sky astronomy park orientation and map",
                  "Testing acoustic barriers made from recycled denim fibers",
                  "Zero-liquid-discharge mineral recovery from desalination brine"),
    MockBlueprint(43, "Art Framing Order, Historic Shipyard & Synthetic Aviation Fuel",
                  "Ordering archival museum-glass framing for three prints",
                  "Naval dockyard heritage precinct visitor guide and map",
                  "Comparing neighborhood tool-library borrowing patterns",
                  "Power-to-liquid sustainable aviation fuels from green CO2"),
    MockBlueprint(44, "Train Railcard Renewal, Butterfly Conservatory & Urban Noise Maps",
                  "Renewing an annual regional railcard with senior discount",
                  "Glasshouse tropical butterfly conservatory layout and map",
                  "Evaluating open-plan vs cellular offices on creative collaboration",
                  "Psychoacoustics and city-wide soundscape mapping"),
    MockBlueprint(45, "Archery Taster Session, Tea Plantation Tour & Glacier Albedo",
                  "Booking a beginner's outdoor archery taster afternoon",
                  "Highland terraced tea estate visitor trail and factory map",
                  "Testing natural antimicrobial beeswax wraps on cut fruit",
                  "Glacier surface darkening, black carbon, and melt albedo"),
    MockBlueprint(46, "Plumbing Leak Callout, Puppet Theatre Museum & Carbon Border Tax",
                  "Reporting a boiler pressure drop and scheduling a plumber",
                  "Historic marionette and puppet theatre museum tour and map",
                  "Analyzing commuter bike-share rebalancing algorithms",
                  "Carbon border adjustment mechanisms in international trade"),
    MockBlueprint(47, "Dog Training Class, Roman Baths Complex & Organ-on-a-Chip",
                  "Enrolling a rescue spaniel in an obedience foundation class",
                  "Excavated Roman thermal baths complex audio tour and map",
                  "Evaluating podcast summaries vs textbook chapters in revision",
                  "Microfluidic organ-on-a-chip platforms in drug toxicology"),
    MockBlueprint(48, "Garden Landscaping Visit, Cheese Dairy Tour & Lunar Regolith",
                  "Arranging a consultation to install a rainwater wildlife pond",
                  "Cooperative mountain cheese dairy visitor gallery and map",
                  "Testing biodegradable tree-planting tubes in upland forestry",
                  "Sintering lunar regolith into radiation-shielded habitats"),
    MockBlueprint(49, "Theatre Ticket Exchange, Lighthouse Island & AI Weather Models",
                  "Exchanging matinee drama tickets and booking wheelchair seats",
                  "Offshore tidal island nature reserve orientation and map",
                  "Studying persuasive framing in household water-saving letters",
                  "Graph neural networks in medium-range global weather forecasting"),
    MockBlueprint(50, "University Alumni Reunion, National Rail Archive & Fusion Magnets",
                  "Registering for a 10-year university alumni weekend dinner",
                  "National railway engineering archive exhibition floor plan",
                  "Comparing community solar microgrid billing models in villages",
                  "High-temperature superconducting magnets in tokamak fusion"),
)


def _build_part_prompts(bp: MockBlueprint, part_num: int) -> tuple[str, str]:
    q_start = (part_num - 1) * 10 + 1
    q_end = q_start + 9

    part_specs = {
        1: (
            bp.part1_topic,
            "Everyday social dialogue between exactly 2 distinct speakers (NO played example at the start). "
            "Use natural spoken contractions (I'm, don't, that's, we'll) across 10-12 turns with at least 2 authentic IELTS distractor & self-correction traps (speaker states an initial price/date/option, then corrects or rejects it before stating the final answer). "
            "Questions: mix 8-10 FILL_BLANK (every FILL_BLANK prompt MUST end with an explicit limit like '(ONE WORD ONLY)', '(WRITE A NUMBER)', or '(WRITE LETTERS AND NUMBERS)') and 0-2 MCQ.",
        ),
        2: (
            bp.part2_topic,
            "Everyday public orientation monologue by 1 speaker (Guide/Coordinator/Ranger) using natural spoken contractions and at least 1 schedule/location correction distractor. "
            "Include 6-8 rich turns. Questions Q11-Q15: mix FILL_BLANK (explicit word/number limits) and MCQ. "
            "Questions Q16-Q20: 5 MAP_LABEL questions referencing Zones/Points A, B, C, D, E clearly described in the script, each with 5 options ['A. ...', 'B. ...', 'C. ...', 'D. ...', 'E. ...'].",
        ),
        3: (
            bp.part3_topic,
            "Academic university tutorial discussion between 2-3 distinct speakers (tutor + 1-2 students) with natural spoken contractions, genuine academic disagreement, and tutor self-correction/redirection traps. "
            "Include 8-10 turns debating research methods, findings, and tutor corrections. "
            "Questions: mix 4 MATCHING questions (each with 4 lettered options A-D), 2 MCQ questions, and 4 FILL_BLANK questions (explicit word/number limits).",
        ),
        4: (
            bp.part4_topic,
            "Dense Band 8-9 academic university lecture delivered by 1 lecturer (Prof./Dr.) in 5-7 structured paragraphs with explicit academic signposting ('Firstly', 'Turning now to', 'However', 'Consequently', 'In conclusion'). "
            "Questions: mix 8 FILL_BLANK (explicit word/number limits like '(ONE WORD ONLY)' or '(WRITE A NUMBER)') and 2 MCQ questions.",
        ),
    }
    topic_desc, role_rules = part_specs[part_num]

    sys_prompt = (
        "You are a senior Cambridge 2026 Computer-Delivered IELTS Listening test author. "
        f"Write Part {part_num} (Questions {q_start} to {q_end}, exact 10 questions) on the specified topic.\n"
        f"PART {part_num} RULES:\n{role_rules}\n\n"
        "NON-NEGOTIABLE VALIDATION RULES:\n"
        f"- Question numbers MUST be exact integers {q_start} through {q_end} in ascending order.\n"
        "- Allowed types: FILL_BLANK, MCQ, MATCHING, MAP_LABEL.\n"
        "- EVERY FILL_BLANK prompt MUST include an explicit word/number limit such as (ONE WORD ONLY) or (WRITE A NUMBER).\n"
        "- EVERY FILL_BLANK accepted_answers[0] MUST appear VERBATIM inside script_turns text.\n"
        "- EVERY MCQ/MATCHING/MAP_LABEL question MUST have >=3 lettered options (e.g. 'A. ...') and accepted_answers including the letter and full option.\n"
        "- Zero placeholders (no TODO, TBD, '...'). Every explanation must quote/cite the speaker.\n"
        "Return ONLY valid JSON matching:\n"
        f'{{"part":{part_num},"title":"Part {part_num}: ... (Q{q_start}–{q_end})","context":"You will hear...",'
        '"script_turns":[{"speaker":"...","text":"..."}],'
        f'"questions":[{{"number":{q_start},"type":"FILL_BLANK","prompt":"... (ONE WORD ONLY)","options":[],'
        '"accepted_answers":["..."],"explanation":"..."}}]}}'
    )
    user_prompt = (
        f"Mock #{bp.number:02d} — Part {part_num} Topic: {topic_desc}\n"
        "Ensure all names, numbers, venues, and academic facts are 100% original and internally consistent."
    )
    return sys_prompt, user_prompt


async def generate_part(
    *,
    grader: Any,
    model: str,
    bp: MockBlueprint,
    part_num: int,
    max_retries: int = 3,
    existing_prompts: set[str] | None = None,
    enforce_authenticity: bool = False,
) -> dict[str, Any]:
    """Generate and strictly validate a single Listening Part with 429 backoff, dedup & error-guided retries."""
    sys_p, base_user_p = _build_part_prompts(bp, part_num)
    slug = f"listening-full-mock-{bp.number:02d}"
    prompt_to_send = base_user_p
    last_errors: list[str] = []

    for attempt in range(1, max_retries + 1):
        raw = await call_with_rate_limit_backoff(
            lambda: grader.generate_json(model=model, system_prompt=sys_p, user_prompt=prompt_to_send),
            label=f"{slug} Part {part_num}",
        )
        if not isinstance(raw, dict):
            last_errors = ["LLM returned non-object JSON."]
        else:
            raw["part"] = part_num
            errs = validate_listening_part(raw, expected_part=part_num, slug=slug)
            if enforce_authenticity and not errs:
                errs.extend(check_listening_authenticity(raw, part_num=part_num, ctx=f"{slug} Part {part_num}"))
            if existing_prompts and not errs:
                for q in raw.get("questions", []):
                    norm_p = str(q.get("prompt", "")).strip().lower()
                    if norm_p in existing_prompts:
                        errs.append(f"Q{q.get('number')}: prompt duplicates an existing Listening mock ('{q.get('prompt')}')")
            if not errs:
                return raw
            last_errors = errs
        prompt_to_send = (
            f"{base_user_p}\n\nATTEMPT {attempt} FAILED STRICT VALIDATION — FIX ALL ERRORS BELOW:\n"
            + "\n".join(f"- {e}" for e in last_errors[:12])
        )

    raise ValueError(f"{slug} Part {part_num} failed after {max_retries} attempts: {'; '.join(last_errors[:5])}")


async def generate_single_mock(
    *,
    grader: Any,
    model: str,
    bp: MockBlueprint,
    output_dir: Path = LISTENING_MOCKS_DIR,
    max_retries: int = 3,
    enforce_authenticity: bool = False,
) -> dict[str, Any]:
    """Generate a full 40-question Listening Mock (Parts 1-4) with per-Part checkpointing & dedup."""
    existing_prompts = collect_existing_listening_prompts(output_dir, exclude_mock=bp.number)
    cp_state = load_checkpoint(output_dir, bp.number)
    saved_parts: dict[str, dict[str, Any]] = cp_state.get("parts", {}) if isinstance(cp_state.get("parts"), dict) else {}

    parts: list[dict[str, Any]] = []
    for p_num in (1, 2, 3, 4):
        p_key = str(p_num)
        if p_key in saved_parts and not validate_listening_part(saved_parts[p_key], expected_part=p_num, slug=f"listening-full-mock-{bp.number:02d}"):
            part_data = saved_parts[p_key]
        else:
            part_data = await generate_part(
                grader=grader,
                model=model,
                bp=bp,
                part_num=p_num,
                max_retries=max_retries,
                existing_prompts=existing_prompts,
                enforce_authenticity=enforce_authenticity,
            )
            saved_parts[p_key] = part_data
            save_checkpoint(output_dir, bp.number, {"mock_number": bp.number, "parts": saved_parts})
        for q in part_data.get("questions", []):
            existing_prompts.add(str(q.get("prompt", "")).strip().lower())
        parts.append(part_data)

    mock_obj = {
        "mock_number": bp.number,
        "exam_standard": "2026 CD-IELTS",
        "slug": f"listening-full-mock-{bp.number:02d}",
        "title": f"Listening Mock {bp.number:02d} — {bp.short_title}",
        "duration_minutes": 30,
        "sections_json": parts,
    }
    full_errors = validate_listening_mock(mock_obj)
    if full_errors:
        raise ValueError(f"Mock {bp.number:02d} failed full validation: {'; '.join(full_errors[:6])}")

    output_dir.mkdir(parents=True, exist_ok=True)
    target_path = output_dir / f"mock_{bp.number:02d}.json"
    tmp_path = target_path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(mock_obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp_path.replace(target_path)
    clear_checkpoint(output_dir, bp.number)
    return mock_obj


def sync_mocks_to_databases(qb_path: Path | None = None) -> int:
    """Sync all validated `data/mocks/listening/mock_XX.json` into both ielts_prep.db & question_bank.db."""
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_database(db)
        qb = QuestionBankStore(db_path=qb_path) if qb_path else QuestionBankStore()
        qb.sync_builtin_banks()
        ContentFactoryService(qb_store=qb).sync_app_db_ids(db)
        return len(qb.list_items("listening").get("listening", []))
    finally:
        db.close()


async def _run_cli(args: argparse.Namespace) -> int:
    if len(BLUEPRINTS_50) != 50:
        print(f"[FAIL] Expected 50 blueprints, found {len(BLUEPRINTS_50)}")
        return 1

    bp_map = {bp.number: bp for bp in BLUEPRINTS_50}
    selected = [bp_map[n] for n in range(args.start, args.end + 1) if n in bp_map]

    if args.dry_run:
        existing = 0
        for bp in selected:
            fp = LISTENING_MOCKS_DIR / f"mock_{bp.number:02d}.json"
            status = "MISSING"
            if fp.exists():
                try:
                    errs = validate_listening_mock(json.loads(fp.read_text(encoding="utf-8")))
                    status = "VALID" if not errs else f"INVALID({len(errs)})"
                    if not errs:
                        existing += 1
                except Exception:
                    status = "CORRUPT"
            print(f"  Mock {bp.number:02d} [{status:<7}] {bp.short_title}")
        print(f"\nDry-run summary: {existing}/{len(selected)} valid mocks present in {LISTENING_MOCKS_DIR}")
        return 0

    factory = get_llm_factory()
    resolved = factory.resolve(provider_override=args.provider or None, model_override=args.model or None)
    print(f"Using AI provider: {resolved.provider_label} ({resolved.model})")

    generated = 0
    skipped = 0
    failed = 0

    for bp in selected:
        fp = LISTENING_MOCKS_DIR / f"mock_{bp.number:02d}.json"
        if fp.exists() and not args.overwrite:
            try:
                errs = validate_listening_mock(json.loads(fp.read_text(encoding="utf-8")))
                if not errs:
                    print(f"[SKIP] Mock {bp.number:02d} already valid at {fp.name}")
                    skipped += 1
                    continue
            except Exception:
                pass

        print(f"[GEN ] Generating Mock {bp.number:02d}: {bp.short_title} ...")
        try:
            await generate_single_mock(
                grader=resolved.adapter,
                model=resolved.model,
                bp=bp,
                output_dir=LISTENING_MOCKS_DIR,
                max_retries=args.max_retries,
                enforce_authenticity=True,
            )
            generated += 1
            total_synced = sync_mocks_to_databases()
            print(f"[OK  ] Saved mock_{bp.number:02d}.json & synced ({total_synced} listening tests in SQLite)")
        except Exception as exc:
            failed += 1
            print(f"[FAIL] Mock {bp.number:02d}: {exc}")
            if not args.continue_on_error:
                break

    print(f"\nFinished: generated={generated}, skipped={skipped}, failed={failed}")
    return 0 if failed == 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Resumable 50-Mock 2026 CD-IELTS Listening Generator")
    parser.add_argument("--start", type=int, default=6, help="First mock number to generate (1-50, default: 6)")
    parser.add_argument("--end", type=int, default=50, help="Last mock number to generate (1-50, default: 50)")
    parser.add_argument("--provider", type=str, default="", help="Override AI provider (gemini|groq|openrouter|ollama)")
    parser.add_argument("--model", type=str, default="", help="Override AI model name")
    parser.add_argument("--max-retries", type=int, default=3, help="Auto-retry count per Part on validation failure")
    parser.add_argument("--overwrite", action="store_true", help="Regenerate even if mock_XX.json is already valid")
    parser.add_argument("--continue-on-error", action="store_true", help="Continue to next mock if one fails")
    parser.add_argument("--dry-run", action="store_true", help="Inspect blueprints & existing validated shards without calling LLM")
    args = parser.parse_args()
    return asyncio.run(_run_cli(args))


if __name__ == "__main__":
    raise SystemExit(main())
