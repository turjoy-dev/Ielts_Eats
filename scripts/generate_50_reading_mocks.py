"""Resumable 50-Mock 2026 CD-IELTS Academic Reading Generator CLI (150-Topic Syllabus).

Generates authentic 40-question Academic Reading Mock Tests (Mock 01..Mock 50, 3 passages
per mock, 2,150-2,750 total words, paragraphs A-F, increasing difficulty) using `llm_factory.py`
and optional open-license factual grounding via `open_sources.py` (Wikipedia CC BY-SA 4.0 / arXiv OA).

Examples:
    .\\apps\\api\\.venv\\Scripts\\python.exe scripts\\generate_50_reading_mocks.py --start 1 --end 50 --dry-run
    .\\apps\\api\\.venv\\Scripts\\python.exe scripts\\generate_50_reading_mocks.py --start 6 --end 10 --ground-open-source --provider gemini
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

ROOT_DIR = Path(__file__).resolve().parents[1]
API_DIR = ROOT_DIR / "apps" / "api"
SCRIPTS_DIR = ROOT_DIR / "scripts"
for _p in (str(API_DIR), str(SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from _mock_gen_common import (  # noqa: E402
    call_with_rate_limit_backoff,
    check_reading_paraphrase_authenticity,
    clear_checkpoint,
    collect_existing_reading_prompts,
    load_checkpoint,
    save_checkpoint,
)

from app.application.content_factory import ContentFactoryService  # noqa: E402
from app.infrastructure.content.reading_loader import (  # noqa: E402
    READING_MOCKS_DIR,
    mock_word_count,
    validate_reading_mock,
    validate_reading_passage,
)
from app.infrastructure.db import Base, SessionLocal, engine  # noqa: E402
from app.infrastructure.llm_factory import get_llm_factory  # noqa: E402
from app.infrastructure.open_sources import (  # noqa: E402
    OpenSourceFetchError,
    fetch_arxiv_abstracts,
    fetch_wikipedia_article,
)
from app.infrastructure.question_bank_store import QuestionBankStore  # noqa: E402
from app.infrastructure.seed_data import seed_database  # noqa: E402


@dataclass(frozen=True)
class ReadingSyllabusMock:
    number: int
    short_title: str
    passage1_topic: str  # Descriptive / Historical / Architectural (Q1-13)
    passage2_topic: str  # Empirical Science / Ecology / Engineering (Q14-26)
    passage3_topic: str  # Analytical Psychology / Economics / Policy (Q27-40)


# Fixed 150-topic Academic Reading Syllabus (50 mocks x 3 completely distinct academic fields)
SYLLABUS_50: tuple[ReadingSyllabusMock, ...] = (
    ReadingSyllabusMock(1, "Sponge Cities, Sleep Memory Consolidation & Concert Hall Acoustics",
                        "Urban Sponge Cities and Flood Adaptation",
                        "How Sleep Consolidates Human Memory and Insight",
                        "The Lost Craft of Concert Hall Acoustics"),
    ReadingSyllabusMock(2, "The Amber Road, Mycorrhizal Networks & The Paradox of Choice",
                        "The Amber Road: Prehistoric Baltic-to-Mediterranean Trade Networks",
                        "Mycorrhizal Networks and Fungal Symbiosis in Temperate Forests",
                        "The Paradox of Choice and Decision Fatigue in Digital Markets"),
    ReadingSyllabusMock(3, "Vernacular Windcatchers, Kelp Forest Cascades & Congestion Pricing",
                        "Vernacular Windcatchers and Passive Desert Cooling",
                        "Kelp Forest Collapse and Sea Otter Trophic Cascades",
                        "Congestion Pricing vs Public Transit Subsidies in Europe"),
    ReadingSyllabusMock(4, "Marine Chronometers, Atmospheric Rivers & Bilingual Executive Control",
                        "Marine Chronometers and the Eighteenth-Century Race for Longitude",
                        "Atmospheric Rivers Shaping Coastal Floods and Droughts",
                        "Bilingual Executive Control and Cognitive Reserve Across the Lifespan"),
    ReadingSyllabusMock(5, "Japanese Washi Paper, Enhanced Geothermal Systems & The Fifteen-Minute City",
                        "Japanese Washi Paper and Mulberry Fiber Archival Resilience",
                        "Enhanced Geothermal Systems in Hot Dry Basement Rock",
                        "The Fifteen-Minute City: Proximity Planning and Housing Equity"),
    ReadingSyllabusMock(6, "Inca Suspension Bridges, Bioluminescent Plankton & Algorithmic Pricing",
                        "Inca Grass-Fiber Suspension Bridges Across Andean Gorges",
                        "Bioluminescent Marine Dinoflagellates and Predatory Defense",
                        "Dynamic Algorithmic Pricing and Consumer Fairness in Retail"),
    ReadingSyllabusMock(7, "Phoenician Tyrian Purple, Cryovolcanism & Attention Economics",
                        "Phoenician Tyrian Purple Dye Manufacture in Antiquity",
                        "Cryovolcanism on Icy Outer Solar System Moons",
                        "Attention Economics and Cognitive Fragmentation in Knowledge Work"),
    ReadingSyllabusMock(8, "Medieval Watermills, Peatland Carbon & Universal Basic Services",
                        "Medieval Tidal and River Watermills in European Industry",
                        "Northern Peatland Restoration and Methane-Carbon Trade-offs",
                        "Universal Basic Services vs Cash Transfers in Welfare Policy"),
    ReadingSyllabusMock(9, "Roman Aqueduct Engineering, Octopus Camouflage & Moral Licensing",
                        "Hydraulic Gradients and Lime Mortar in Roman Aqueducts",
                        "Cephalopod Chromatophores and Neural Camouflage Control",
                        "Moral Licensing and Behavioral Rebound in Green Consumption"),
    ReadingSyllabusMock(10, "Dutch Polder Drainage, Extremophile Archaea & Open-Plan Offices",
                        "Wind-Powered Polder Reclamation in the Early Modern Netherlands",
                        "Thermophilic Archaea Enzymes in Industrial Biotechnology",
                        "Open-Plan Office Acoustics and Knowledge Worker Collaboration"),
    ReadingSyllabusMock(11, "Silk Road Caravanserais, Glacier Microbes & Rebound Effects",
                        "Architectural Design and Security of Silk Road Caravanserais",
                        "Cryoconite Microbial Communities Accelerating Glacier Melt",
                        "Jevons Paradox and Energy-Efficiency Rebound in Industry"),
    ReadingSyllabusMock(12, "Polynesian Wayfinding, Coral Bleaching Memory & Peer Review Reform",
                        "Star Compasses and Ocean Swell Reading in Polynesian Navigation",
                        "Thermal Priming and Epigenetic Resilience in Reef Corals",
                        "Registered Reports and Preprint Critique in Scientific Publishing"),
    ReadingSyllabusMock(13, "Venetian Glassmaking, Urban Heat Islands & Microfinance Evidence",
                        "Murano Soda-Lime Cristallo Glassmaking in Renaissance Venice",
                        "Reflective Cool Roofs and Urban Canopy Mitigation Physics",
                        "Randomized Field Evaluations of Microcredit in Rural Economies"),
    ReadingSyllabusMock(14, "Mayan Forest Gardens, Bio-Concrete Bacteria & Spatial Memory",
                        "Milpa Agroforestry and Soil Enrichment in Classic Maya Cities",
                        "Calcite-Precipitating Bacteria in Self-Healing Structural Concrete",
                        "GPS Navigation Dependence and Hippocampal Spatial Mapping"),
    ReadingSyllabusMock(15, "Gutenberg Movable Type, Cloud Seeding Physics & Trust in Automation",
                        "Metal Alloys and Oil-Based Inks in Early European Printing",
                        "Silver Iodide Glaciogenic Cloud Seeding and Precipitation Attribution",
                        "Automation Bias and Over-Reliance in Aviation and Clinical Decisions"),
    ReadingSyllabusMock(16, "Ancient Persian Ice Houses, Monarch Migration & Patent Thickets",
                        "Yakhchal Adobe Ice Houses and Desert Radiative Night Cooling",
                        "Circadian Sun Compasses in Long-Distance Monarch Butterfly Migration",
                        "Patent Thickets and Cumulative Innovation in Pharmaceutical R&D"),
    ReadingSyllabusMock(17, "Bronze Age Tin Trade, Perovskite Solar Cells & Reading on Paper",
                        "Isotopic Tracing of Bronze Age Tin Sources Across Eurasia",
                        "Tandem Silicon-Perovskite Photovoltaics and Stability Engineering",
                        "Screen Inferiority Effect in Deep Academic Reading Comprehension"),
    ReadingSyllabusMock(18, "Victorian London Sewers, Tree-Ring Climatology & Gig Work Flexibility",
                        "Joseph Bazalgette's Brick Embankment Sewers and Cholera Control",
                        "Dendrochronology Reconstructing Pre-Instrumental Megadroughts",
                        "Algorithmic Dispatch and Income Volatility in Platform Gig Economies"),
    ReadingSyllabusMock(19, "Norse Turf Architecture, CRISPR Gene Drives & Placebo Neurobiology",
                        "Insulating Turf-and-Driftwood Longhouses of Medieval Iceland",
                        "CRISPR Gene Drives for Malaria Mosquito Vector Suppression",
                        "Neurochemical Pathways of Open-Label Placebo Analgesia"),
    ReadingSyllabusMock(20, "Andean Terraced Farming, Ocean Deoxygenation & Sovereign Wealth Funds",
                        "Pre-Columbian Agricultural Terraces and Microclimate Frost Control",
                        "Expanding Marine Oxygen Minimum Zones and Pelagic Fisheries",
                        "Resource Curse Mitigation via Sovereign Wealth Stabilization Funds"),
    ReadingSyllabusMock(21, "Islamic Geometric Tilings, Quantum Sensing & Childhood Play Risk",
                        "Quasi-Crystalline Girih Tile Mathematics in Medieval Architecture",
                        "Atom Interferometry Gravity Sensors for Underground Mapping",
                        "Risky Outdoor Play and Emotional Resilience in Early Childhood"),
    ReadingSyllabusMock(22, "Historic Lighthouse Optics, Soil Biochar & Antitrust in Digital Platforms",
                        "Augustin-Jean Fresnel's Stepped Catadioptric Lighthouse Lenses",
                        "Pyrolysis Biochar Pore Chemistry and Long-Term Soil Carbon",
                        "Network Effects and Two-Sided Market Regulation in Tech Antitrust"),
    ReadingSyllabusMock(23, "Korean Ondol Heating, Whale Fall Ecosystems & Deliberative Polls",
                        "Subfloor Flue Radiant Heating in Traditional Korean Ondol Homes",
                        "Deep-Sea Whale Fall Ecological Succession Across Decades",
                        "Citizens' Assemblies and Deliberative Democracy in Climate Policy"),
    ReadingSyllabusMock(24, "Canal Lock Engineering, Plant Acoustic Emissions & Four-Day Workweeks",
                        "Miter-Gate Pound Locks and Early Industrial Inland Canals",
                        "Ultrasonic Cavitation Clicks Emitted by Drought-Stressed Crops",
                        "Productivity and Burnout Outcomes in Four-Day Workweek Trials"),
    ReadingSyllabusMock(25, "Indian Stepwells, Sodium-Ion Batteries & Nostalgia Psychology",
                        "Subterranean Vav Stepwells and Monsoon Water Harvesting in Gujarat",
                        "Hard-Carbon Anodes in Cobalt-Free Sodium-Ion Grid Batteries",
                        "Psychological Functions of Nostalgia During Life Transitions"),
    ReadingSyllabusMock(26, "Medieval Illuminated Pigments, Vertical Wind Turbines & Carbon Tariffs",
                        "Lapis Lazuli Ultramarine Trade and Manuscript Illumination",
                        "Counter-Rotating Vertical-Axis Wind Farms and Wake Recovery",
                        "Carbon Border Adjustments and Global Industrial Decarbonization"),
    ReadingSyllabusMock(27, "Pacific Northwest Cedar Canoes, Gut-Brain Axis & Sunk-Cost Fallacy",
                        "Steam-Bent Red Cedar Dugout Canoes of the Pacific Northwest",
                        "Microbial Metabolites and Vagus-Nerve Gut-Brain Signaling",
                        "Escalation of Commitment and Sunk-Cost Bias in Megaprojects"),
    ReadingSyllabusMock(28, "Ottoman Acoustic Domes, Aerogel Insulation & Remittance Economics",
                        "Resonator Clay Jars Embedded in Classical Ottoman Mosque Domes",
                        "Silica and Cellulose Aerogels for Super-Insulating Windows",
                        "Diaspora Remittances and Household Resilience in Developing Nations"),
    ReadingSyllabusMock(29, "Submarine Telegraph Cables, Mangrove Carbon & Music and Memory",
                        "Gutta-Percha Insulation and the 1866 Transatlantic Telegraph Cable",
                        "Anaerobic Sediment Carbon Burial in Tropical Mangrove Estuaries",
                        "Autobiographical Memory Retrieval Triggered by Familiar Music"),
    ReadingSyllabusMock(30, "Chinese Grand Canal Locks, Lab-Grown Meat & Urban Zoning Reform",
                        "Double-Slipway Canal Engineering Along the Song-Dynasty Grand Canal",
                        "Bioreactor Scaffolding and Cost Bottlenecks in Cultivated Meat",
                        "Upzoning Transit Corridors and Empirical Housing Rent Elasticity"),
    ReadingSyllabusMock(31, "Dry-Stone Wall Craft, Boreal Wildfire Feedbacks & Algorithmic Hiring",
                        "Mortarless Interlocking Dry-Stone Field Walls in Upland Britain",
                        "Thawing Boreal Peat Fires and Black-Carbon Albedo Feedbacks",
                        "Validity and Disparate Impact Audits in Automated Resume Screening"),
    ReadingSyllabusMock(32, "Ancient Egyptian Faience, Precision Fermentation & Metacognition",
                        "Self-Glazing Quartz Faience Ceramic Chemistry in Ancient Egypt",
                        "Microbial Precision Fermentation for Animal-Free Dairy Proteins",
                        "Metacognitive Calibration and Overconfidence in Student Self-Testing"),
    ReadingSyllabusMock(33, "Swiss Mountain Railways, Magnetoreception & Circular Fashion Models",
                        "Rack-and-Pinion Adhesion Engineering on Alpine Mountain Railways",
                        "Cryptochrome Radical-Pair Magnetoreception in Migratory Songbirds",
                        "Garment Resale, Fiber-to-Fiber Recycling, and Fast-Fashion Volume"),
    ReadingSyllabusMock(34, "Prehistoric Cave Pigments, Direct Lithium Brines & Tax Compliance Nudges",
                        "Iron-Oxide Ochre Processing and Paleolithic Cave Art Longevity",
                        "Direct Lithium Extraction Membranes for Geothermal Brine Fields",
                        "Social-Norm Messaging and Behavioral Tax Compliance Experiments"),
    ReadingSyllabusMock(35, "Japanese Joinery Carpentry, Seagrass Restoration & Sleep Chronotypes",
                        "Nail-Free Kigumi Timber Joinery and Seismic Flexibility in Temples",
                        "Mechanical Seed Injection for Large-Scale Subtidal Seagrass Recovery",
                        "Evening Chronotypes, Social Jetlag, and Workplace Flexibility"),
    ReadingSyllabusMock(36, "Roman Fish Sauce Trade, Photonic Computing & Participatory Budgeting",
                        "Industrial Garum Fermentation Vats Along the Strait of Gibraltar",
                        "Silicon Photonics Optical Interconnects for Low-Energy Data Centers",
                        "Civic Engagement and Equity Outcomes in Participatory Budgeting"),
    ReadingSyllabusMock(37, "Arctic Kayak Hydrodynamics, Phage Cocktails & Multilingual Archives",
                        "Skin-on-Frame Inuit Qajaq Hydrodynamics and Structural Flex",
                        "Personalized Bacteriophage Cocktails Against Multidrug-Resistant Biofilms",
                        "Community Digitization and Endangered Language Revitalization"),
    ReadingSyllabusMock(38, "Renaissance Perspective Optics, Tidal Kites & Dark Patterns in UX",
                        "Linear Perspective Geometry and Camera Obscura Optics in Painting",
                        "Tethered Subsea Tidal Kites Harvesting Low-Velocity Ocean Currents",
                        "Deceptive Dark-Pattern Interfaces and Digital Consumer Protection Law"),
    ReadingSyllabusMock(39, "Sri Lankan Tank Cascades, Atmospheric Methane & Remote Team Trust",
                        "Interconnected Ellanga Village Reservoir Cascades in Ancient Sri Lanka",
                        "Satellite Plume Attribution of Fugitive Industrial Methane Leaks",
                        "Psychological Safety and Asynchronous Coordination in Remote Teams"),
    ReadingSyllabusMock(40, "Stradivarius Violin Varnish, Artificial Leaves & Congestion Freight",
                        "Mineral Wood Treatments and Varnish Acoustics in Cremonese Violins",
                        "Photoelectrochemical Artificial Leaves Synthesizing Liquid Syngas",
                        "Off-Hour Night Freight Delivery and Urban Curbside Management"),
    ReadingSyllabusMock(41, "Hanseatic Cog Shipwrights, Urban Pollinator Roofs & Anchoring Bias",
                        "Clinker-Built Baltic Cog Hulls and Medieval Bulk Maritime Trade",
                        "Biodiverse Native Sedum Green Roofs Supporting Wild Solitary Bees",
                        "Numerical Anchoring Effects in Judicial Sentencing and Real Estate"),
    ReadingSyllabusMock(42, "Nabataean Flash-Flood Dams, Solid-State Cooling & Public Libraries",
                        "Sandstone Cisterns and Flash-Flood Diversion Channels in Ancient Petra",
                        "Electrocaloric and Elastocaloric Solid-State Heat Pumps",
                        "Public Libraries as Social Infrastructure in Digitally Divided Cities"),
    ReadingSyllabusMock(43, "Clockwork Automata, Deep-Ocean Carbon Pump & Sovereign Debt Swaps",
                        "Eighteenth-Century Cam-Driven Mechanical Automata and Early Computing",
                        "Mesopelagic Twilight-Zone Fish Driving the Biological Carbon Pump",
                        "Debt-for-Nature Swaps Financing Marine Protected Areas"),
    ReadingSyllabusMock(44, "Mesoamerican Rubber Vulcanization, Smart Windows & Visual Literacy",
                        "Morning-Glory Juice Cross-Linking in Pre-Columbian Natural Rubber",
                        "Electrochromic Thermally Adaptive Smart Glazing in Skyscrapers",
                        "Data Visualization Literacy and Misleading Chart Framing Effects"),
    ReadingSyllabusMock(45, "Historic Ice Harvesting, Rewilding Beavers & Central Bank Currencies",
                        "Sawdust-Insulated New England Lake Ice Shipping in the 1800s",
                        "Eurasian Beaver Dams Attenuating Downstream River Flood Peaks",
                        "Retail Central Bank Digital Currencies and Commercial Bank Liquidity"),
    ReadingSyllabusMock(46, "Minoan Seismic Masonry, Bio-Inspired Adhesives & Intergenerational Equity",
                        "Timber-Laced Ashlar Masonry Against Earthquakes in Bronze Age Crete",
                        "Gecko Setae Van der Waals Micro-Adhesives for Space Robotics",
                        "Social Discount Rates and Intergenerational Ethics in Climate Economics"),
    ReadingSyllabusMock(47, "Historic Salt Pans, Agrivoltaic Microclimates & Eyewitness Memory",
                        "Solar Evaporation Salt Pans and Coastal Bird Habitat Co-Evolution",
                        "Dual-Use Agrivoltaic Solar Arrays Reducing Crop Evapotranspiration",
                        "Post-Event Misinformation and Malleability of Eyewitness Testimony"),
    ReadingSyllabusMock(48, "Venetian Arsenal Assembly, Ocean Alkalinity & Healthcare Triage AI",
                        "Standardized Modular Galley Assembly at the Renaissance Venetian Arsenal",
                        "Enhanced Coastal Mineral Weathering for Marine Carbon Dioxide Removal",
                        "Clinical Accountability and Calibration in AI Emergency Triage Systems"),
    ReadingSyllabusMock(49, "Peruvian Quipu Knots, Acoustic Metamaterials & Right-to-Repair Laws",
                        "Decimal Positional Coding and Cotton Fiber Color in Inca Quipu Records",
                        "Sub-Wavelength Acoustic Metamaterials Canceling Industrial Low-Frequency Hum",
                        "Right-to-Repair Legislation and Modular Electronics Longevity"),
    ReadingSyllabusMock(50, "Antikythera Mechanism, Fusion Tritium Breeding & Longevity Economics",
                        "Epicyclic Bronze Gear Trains Inside the Ancient Antikythera Mechanism",
                        "Lithium-Blanket Tritium Breeding Cycles in Commercial Fusion Reactors",
                        "Demographic Aging, Lifelong Learning, and Pension Sustainability"),
)


def _build_passage_prompts(
    bp: ReadingSyllabusMock,
    passage_idx: int,
    q_start: int,
    q_count: int,
    grounding_extract: str | None = None,
) -> tuple[str, str]:
    topics = (bp.passage1_topic, bp.passage2_topic, bp.passage3_topic)
    topic = topics[passage_idx - 1]
    q_end = q_start + q_count - 1

    difficulty_spec = {
        1: ("Band 7.0–7.5 Descriptive/Historical", "Mix 5 TFNG, 5 FILL_BLANK (explicit word/number limits), and 3 MCQ."),
        2: ("Band 7.5–8.5 Empirical/Scientific", "Mix 4 MATCHING_HEADINGS (referencing passage topic in prompt), 5 FILL_BLANK, 3 TFNG, and 1 MCQ."),
        3: ("Band 8.0–9.0 Analytical/Argumentative", "Mix 5 YNNG, 5 FILL_BLANK (explicit word/number limits), and 4 MCQ."),
    }[passage_idx]

    sys_prompt = (
        f"You are a senior Cambridge 2026 Computer-Delivered IELTS Academic Reading author ({difficulty_spec[0]}).\n"
        f"Write Passage {passage_idx} (id='p{passage_idx}', Questions {q_start}–{q_end}, exact {q_count} questions).\n"
        "NON-NEGOTIABLE CAMBRIDGE AUTHENTICITY RULES:\n"
        "- Write 6 dense, Band 8-9 publication-grade academic paragraphs labeled A, B, C, D, E, F totaling 730–860 words (~125–145 words per paragraph) with complex syntax, academic hedging, and nuanced counter-arguments.\n"
        f"- Question distribution: {difficulty_spec[1]}\n"
        "- TFNG and YNNG prompts MUST test genuine paraphrasing and inference—NEVER copy exact 8+ word phrases verbatim from the passage; every NOT GIVEN item must be genuinely unstated rather than contradicted.\n"
        f"- Exact contiguous integer question numbers {q_start} through {q_end}.\n"
        "- EVERY FILL_BLANK prompt MUST end with an explicit IELTS word/number limit like '(ONE WORD ONLY)' or '(WRITE A NUMBER OR WORD)'.\n"
        "- EVERY FILL_BLANK accepted_answers[0] MUST appear VERBATIM inside the passage paragraphs.\n"
        "- EVERY explanation MUST explicitly cite 'Paragraph A'..'Paragraph F'.\n"
        "- Zero placeholders (no TODO, TBD, '...').\n"
        "Return ONLY valid JSON:\n"
        f'{{"id":"p{passage_idx}","title":"Passage {passage_idx}: {topic} (Q{q_start}–{q_end})",'
        '"paragraphs":[{"label":"A","text":"..."},{"label":"B","text":"..."},{"label":"C","text":"..."},'
        '{"label":"D","text":"..."},{"label":"E","text":"..."},{"label":"F","text":"..."}],'
        f'"questions":[{{"number":{q_start},"type":"TFNG","prompt":"...","options":["TRUE","FALSE","NOT GIVEN"],'
        '"accepted_answers":["TRUE"],"explanation":"Paragraph A states..."}}]}}'
    )
    user_prompt = f"Mock #{bp.number:02d} — Passage {passage_idx} Topic: {topic}\n"
    if grounding_extract:
        user_prompt += f"\nOPEN-LICENSE FACTUAL GROUNDING:\n{grounding_extract[:3500]}\n"
    user_prompt += "\nWrite completely original academic prose with rigorous evidence and unambiguous IELTS keys."
    return sys_prompt, user_prompt


async def _fetch_grounding(topic: str, transport: httpx.AsyncBaseTransport | None = None) -> tuple[str | None, str | None]:
    try:
        doc = await fetch_wikipedia_article(topic, transport=transport)
        return doc["extract"], doc["attribution"]
    except OpenSourceFetchError:
        try:
            doc = await fetch_arxiv_abstracts(topic, transport=transport)
            return doc["extract"], doc["attribution"]
        except OpenSourceFetchError:
            return None, None


async def generate_passage(
    *,
    grader: Any,
    model: str,
    bp: ReadingSyllabusMock,
    passage_idx: int,
    q_start: int,
    q_count: int,
    grounding_extract: str | None = None,
    max_retries: int = 3,
    existing_prompts: set[str] | None = None,
    enforce_authenticity: bool = False,
) -> dict[str, Any]:
    """Generate and strictly validate one 730-860 word Academic Reading passage with 429 backoff & dedup."""
    sys_p, base_user_p = _build_passage_prompts(bp, passage_idx, q_start, q_count, grounding_extract)
    slug = f"academic-full-mock-{bp.number:02d}"
    prompt_to_send = base_user_p
    last_errors: list[str] = []

    for attempt in range(1, max_retries + 1):
        raw = await call_with_rate_limit_backoff(
            lambda: grader.generate_json(model=model, system_prompt=sys_p, user_prompt=prompt_to_send),
            label=f"{slug} p{passage_idx}",
        )
        if not isinstance(raw, dict):
            last_errors = ["LLM returned non-object JSON."]
        else:
            raw["id"] = f"p{passage_idx}"
            errs = validate_reading_passage(
                raw,
                expected_start=q_start,
                expected_count=q_count,
                min_words=680,
                max_words=960,
                slug=slug,
            )
            if enforce_authenticity and not errs:
                errs.extend(check_reading_paraphrase_authenticity(raw, ctx=f"{slug} p{passage_idx}"))
            if existing_prompts and not errs:
                for q in raw.get("questions", []):
                    norm_p = str(q.get("prompt", "")).strip().lower()
                    if norm_p in existing_prompts:
                        errs.append(f"Q{q.get('number')}: prompt duplicates an existing Reading mock ('{q.get('prompt')}')")
            if not errs:
                return raw
            last_errors = errs
        prompt_to_send = (
            f"{base_user_p}\n\nATTEMPT {attempt} FAILED STRICT VALIDATION — FIX ALL ERRORS BELOW:\n"
            + "\n".join(f"- {e}" for e in last_errors[:12])
        )

    raise ValueError(f"{slug} p{passage_idx} failed after {max_retries} attempts: {'; '.join(last_errors[:5])}")


async def generate_single_reading_mock(
    *,
    grader: Any,
    model: str,
    bp: ReadingSyllabusMock,
    output_dir: Path = READING_MOCKS_DIR,
    ground_open_source: bool = False,
    http_transport: httpx.AsyncBaseTransport | None = None,
    max_retries: int = 3,
    enforce_authenticity: bool = False,
) -> dict[str, Any]:
    """Generate a full 40-Q (2,150-2,750 word) Academic Reading Mock with per-passage checkpointing & dedup."""
    existing_prompts = collect_existing_reading_prompts(output_dir, exclude_mock=bp.number)
    cp_state = load_checkpoint(output_dir, bp.number)
    saved_passages: dict[str, dict[str, Any]] = (
        cp_state.get("passages", {}) if isinstance(cp_state.get("passages"), dict) else {}
    )
    attributions: list[str] = list(cp_state.get("attributions", [])) if isinstance(cp_state.get("attributions"), list) else []

    passages: list[dict[str, Any]] = []
    topics = (bp.passage1_topic, bp.passage2_topic, bp.passage3_topic)
    splits = ((1, 1, 13), (2, 14, 13), (3, 27, 14))
    slug = f"academic-full-mock-{bp.number:02d}"

    for p_idx, q_start, q_count in splits:
        p_key = str(p_idx)
        if p_key in saved_passages and not validate_reading_passage(
            saved_passages[p_key], expected_start=q_start, expected_count=q_count, min_words=680, max_words=960, slug=slug
        ):
            p_obj = saved_passages[p_key]
        else:
            extract = None
            if ground_open_source:
                extract, attr = await _fetch_grounding(topics[p_idx - 1], transport=http_transport)
                if attr and attr not in attributions:
                    attributions.append(attr)
            p_obj = await generate_passage(
                grader=grader,
                model=model,
                bp=bp,
                passage_idx=p_idx,
                q_start=q_start,
                q_count=q_count,
                grounding_extract=extract,
                max_retries=max_retries,
                existing_prompts=existing_prompts,
                enforce_authenticity=enforce_authenticity,
            )
            saved_passages[p_key] = p_obj
            save_checkpoint(
                output_dir,
                bp.number,
                {"mock_number": bp.number, "passages": saved_passages, "attributions": attributions},
            )
        for q in p_obj.get("questions", []):
            existing_prompts.add(str(q.get("prompt", "")).strip().lower())
        passages.append(p_obj)

    mock_obj = {
        "mock_number": bp.number,
        "exam_standard": "2026 CD-IELTS",
        "slug": slug,
        "title": f"Reading Mock {bp.number:02d} — {bp.short_title}",
        "exam_track": "Academic",
        "duration_minutes": 60,
        "passages_json": passages,
        **({"source_attributions": attributions} if attributions else {}),
    }
    full_errors = validate_reading_mock(mock_obj, enforce_2026_word_range=True)
    if full_errors:
        raise ValueError(f"Reading Mock {bp.number:02d} failed validation: {'; '.join(full_errors[:6])}")

    output_dir.mkdir(parents=True, exist_ok=True)
    target_path = output_dir / f"mock_{bp.number:02d}.json"
    tmp_path = target_path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(mock_obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp_path.replace(target_path)
    clear_checkpoint(output_dir, bp.number)
    return mock_obj


def sync_reading_mocks_to_databases(qb_path: Path | None = None) -> int:
    """Sync all validated `data/mocks/reading/mock_XX.json` into both ielts_prep.db & question_bank.db."""
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_database(db)
        qb = QuestionBankStore(db_path=qb_path) if qb_path else QuestionBankStore()
        qb.sync_builtin_banks()
        ContentFactoryService(qb_store=qb).sync_app_db_ids(db)
        return len(qb.list_items("reading").get("reading", []))
    finally:
        db.close()


async def _run_cli(args: argparse.Namespace) -> int:
    if len(SYLLABUS_50) != 50:
        print(f"[FAIL] Expected 50 syllabus mocks (150 topics), found {len(SYLLABUS_50)}")
        return 1

    bp_map = {bp.number: bp for bp in SYLLABUS_50}
    selected = [bp_map[n] for n in range(args.start, args.end + 1) if n in bp_map]

    if args.dry_run:
        existing = 0
        for bp in selected:
            fp = READING_MOCKS_DIR / f"mock_{bp.number:02d}.json"
            status = "MISSING"
            wc_note = ""
            if fp.exists():
                try:
                    raw = json.loads(fp.read_text(encoding="utf-8"))
                    errs = validate_reading_mock(raw)
                    status = "VALID" if not errs else f"INVALID({len(errs)})"
                    wc_note = f" ({mock_word_count(raw)}w)"
                    if not errs:
                        existing += 1
                except Exception:
                    status = "CORRUPT"
            print(f"  Mock {bp.number:02d} [{status:<7}]{wc_note:<9} {bp.short_title}")
        print(f"\nDry-run summary: {existing}/{len(selected)} valid mocks present in {READING_MOCKS_DIR}")
        return 0

    factory = get_llm_factory()
    resolved = factory.resolve(provider_override=args.provider or None, model_override=args.model or None)
    print(f"Using AI provider: {resolved.provider_label} ({resolved.model}) | open_source_grounding={args.ground_open_source}")

    generated = 0
    skipped = 0
    failed = 0

    for bp in selected:
        fp = READING_MOCKS_DIR / f"mock_{bp.number:02d}.json"
        if fp.exists() and not args.overwrite:
            try:
                errs = validate_reading_mock(json.loads(fp.read_text(encoding="utf-8")))
                if not errs:
                    print(f"[SKIP] Reading Mock {bp.number:02d} already valid at {fp.name}")
                    skipped += 1
                    continue
            except Exception:
                pass

        print(f"[GEN ] Generating Reading Mock {bp.number:02d}: {bp.short_title} ...")
        try:
            mock_obj = await generate_single_reading_mock(
                grader=resolved.adapter,
                model=resolved.model,
                bp=bp,
                output_dir=READING_MOCKS_DIR,
                ground_open_source=args.ground_open_source,
                max_retries=args.max_retries,
                enforce_authenticity=True,
            )
            generated += 1
            total_synced = sync_reading_mocks_to_databases()
            print(f"[OK  ] Saved mock_{bp.number:02d}.json ({mock_word_count(mock_obj)}w) & synced ({total_synced} reading tests in SQLite)")
        except Exception as exc:
            failed += 1
            print(f"[FAIL] Reading Mock {bp.number:02d}: {exc}")
            if not args.continue_on_error:
                break

    print(f"\nFinished: generated={generated}, skipped={skipped}, failed={failed}")
    return 0 if failed == 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Resumable 50-Mock 2026 CD-IELTS Academic Reading Generator")
    parser.add_argument("--start", type=int, default=6, help="First mock number (1-50, default: 6)")
    parser.add_argument("--end", type=int, default=50, help="Last mock number (1-50, default: 50)")
    parser.add_argument("--provider", type=str, default="", help="Override AI provider (gemini|groq|openrouter|ollama)")
    parser.add_argument("--model", type=str, default="", help="Override AI model name")
    parser.add_argument("--ground-open-source", action="store_true", help="Pull Wikipedia/arXiv open-license factual grounding")
    parser.add_argument("--max-retries", type=int, default=3, help="Auto-retry count per passage on validation failure")
    parser.add_argument("--overwrite", action="store_true", help="Regenerate even if mock_XX.json is already valid")
    parser.add_argument("--continue-on-error", action="store_true", help="Continue on individual mock errors")
    parser.add_argument("--dry-run", action="store_true", help="Inspect 150-topic syllabus & existing validated shards")
    args = parser.parse_args()
    return asyncio.run(_run_cli(args))


if __name__ == "__main__":
    raise SystemExit(main())
