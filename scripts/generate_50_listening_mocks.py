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
    LISTENING_PRACTICE_DIR,
    validate_listening_mock,
    validate_listening_part,
)
from app.infrastructure.db import Base, SessionLocal, engine  # noqa: E402
from app.infrastructure.llm_factory import get_dynamic_grader, get_llm_factory  # noqa: E402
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

# 50 completely separate, non-overlapping Hard-Mode Practice blueprints (Pool B: practice_01..practice_50)
PRACTICE_BLUEPRINTS_50: tuple[MockBlueprint, ...] = (
    MockBlueprint(1, "Bespoke Violin Insurance, Tidal Observatory & Bio-Mineralised Concrete",
                  "Insuring a restored 19th-century concert violin for an overseas orchestral tour",
                  "Estuarine tidal research station visitor walkway and laboratory map",
                  "Postgraduate seminar debating adaptive dynamic pricing in municipal transit",
                  "Bacterial calcite precipitation and self-healing bio-mineralised concrete"),
    MockBlueprint(2, "Rare Manuscript Conservation, Geothermal Botanical Dome & Paleoclimate Ice Cores",
                  "Commissioning archival paper restoration for water-damaged family atlases",
                  "Sub-arctic geothermal botanical glasshouse complex orientation and zone map",
                  "Economics tutorial dissecting behavioral rebound effects in domestic smart meters",
                  "Trapped atmospheric isotopes in Antarctic deep ice-core paleoclimatology"),
    MockBlueprint(3, "Expedition Kayak Freight, Acoustic Concert Hall & Synthetic Enzyme Recycling",
                  "Arranging customs clearance and air-freight crating for tandem expedition kayaks",
                  "Newly renovated symphony hall architectural orientation and acoustic map",
                  "Urban geography tutorial contesting walkability indices in polycentric suburbs",
                  "Engineered PET-hydrolase enzymes for closed-loop polymer depolymerisation"),
    MockBlueprint(4, "Clinical Sleep Lab Intake, Subterranean Aqueduct & Ferroelectric Memory",
                  "Scheduling a three-night diagnostic polysomnography stay at a sleep institute",
                  "Restored Byzantine subterranean aqueduct museum route and cistern floor plan",
                  "Sociolinguistics seminar critiquing courtroom interpreter cognitive load studies",
                  "Non-volatile ferroelectric tunnel junctions in ultra-low-power edge computing"),
    MockBlueprint(5, "Commercial Apiary Inspection, Historic Observatory Dome & Ocean Alkalinity",
                  "Registering urban rooftop beehives and scheduling a seasonal brood inspection",
                  "Hillside Victorian meteorological observatory compound orientation and map",
                  "Architectural engineering tutorial debating phase-change drywall thermal lag",
                  "Enhanced marine weathering and coastal ocean alkalinity carbon drawdown"),
    MockBlueprint(6, "Antiquarian Map Appraisal, Salt-Mine Sanatorium & Magnetoreception",
                  "Booking a provenance verification and auction valuation for maritime charts",
                  "Converted subterranean rock-salt mine visitor gallery and lift map",
                  "Cognitive ergonomics tutorial analyzing cockpit alert fatigue in regional aviation",
                  "Cryptochrome quantum spin dynamics in migratory avian magnetoreception"),
    MockBlueprint(7, "Hydroponic Lease Negotiation, Lighthouse Foghorn Station & Thermoelectric Fabrics",
                  "Leasing a disused warehouse bay for commercial culinary mushroom cultivation",
                  "Heritage headland fog-signal station guided briefing and compound plan",
                  "Public health tutorial debating sugar-tax pass-through elasticity across regions",
                  "Wearable bismuth-telluride thermoelectric textiles for body-heat harvesting"),
    MockBlueprint(8, "Ceramic Kiln Relocation, Floating Harbour Dockyard & Atmospheric Rivers",
                  "Contracting specialist riggers to relocate a three-phase electric pottery kiln",
                  "Historic floating drydock maritime engineering park orientation and plan",
                  "Educational psychology seminar contesting spaced-interleaving transfer in physics",
                  "Orographic precipitation extremes driven by Pacific atmospheric rivers"),
    MockBlueprint(9, "Precision Watch Servicing, Monastic Herb Garden & Piezoelectric Roadways",
                  "Booking a mechanical chronograph overhaul with pressure-seal testing",
                  "Walled medieval monastic apothecary garden orientation and plot map",
                  "Transport planning tutorial debating night-time autonomous freight consolidation",
                  "Embedded piezoelectric ceramics for highway structural health monitoring"),
    MockBlueprint(10, "Glacier Trek Permit, Wind-Tunnel Facility & Mycorrhizal Carbon Trade",
                  "Applying for an alpine glacier-crossing permit and avalanche beacon hire",
                  "Historic aerodynamic wind-tunnel research heritage centre tour and floor plan",
                  "Media ethics tutorial debating synthetic voice cloning disclosure standards",
                  "Subterranean ectomycorrhizal fungal networks and reciprocal phosphorus exchange"),
    MockBlueprint(11, "Custom Wheelchair Fitting, Tidal Mill Complex & Perovskite Tandem Cells",
                  "Scheduling a biomechanical seating assessment for a lightweight sports wheelchair",
                  "Restored 18th-century estuarine tidal grain mill orientation and millrace map",
                  "Development studies seminar critiquing micro-insurance uptake among pastoralists",
                  "Moisture-encapsulation barriers in perovskite-silicon tandem photovoltaics"),
    MockBlueprint(12, "Import Quarantine Booking, Alpine Railway Viaduct & Bioluminescent Forestry",
                  "Arranging animal-health quarantine clearance for relocating two rescue greyhounds",
                  "High-altitude stone railway viaduct engineering visitor trail and map",
                  "Industrial design tutorial debating right-to-repair modularity in hearing aids",
                  "Luciferin metabolic engineering and bioluminescent street-canopy trials"),
    MockBlueprint(13, "Pipe Organ Restoration, Limestone Quarry Park & Deep-Ocean Nodules",
                  "Coordinating bellows and reed-pipe tuning for a civic hall pipe organ",
                  "Reclaimed limestone quarry geological amphitheatre orientation and map",
                  "Environmental law seminar contesting precautionary moratoria on seabed mining",
                  "Polymetallic abyssal manganese nodules and benthic plume persistence"),
    MockBlueprint(14, "Documentary Film Permit, Historic Mint Building & Photonic Interconnects",
                  "Securing municipal street-closure and drone filming permits for a documentary",
                  "Former royal coinage mint heritage gallery orientation and vault map",
                  "Operations research tutorial debating emergency ambulance dynamic staging",
                  "Silicon-photonic optical waveguides for low-latency data-centre interconnects"),
    MockBlueprint(15, "Bespoke Orthotics Clinic, Coastal Radar Bunker & Glacial Isostatic Rebound",
                  "Booking a 3D gait-analysis consultation for custom marathon orthotic insoles",
                  "Decommissioned coastal cliffside radar bunker museum orientation and plan",
                  "Agricultural economics seminar debating parametric drought triggers in lending",
                  "Post-glacial isostatic rebound and relative sea-level divergence in Scandinavia"),
    MockBlueprint(16, "Sailcloth Loft Repair, Botanical Dye Works & Acoustic Metamaterials",
                  "Ordering storm-jib recutting and UV-stitch reinforcement at a marine sail loft",
                  "Restored Victorian indigo and madder textile dye-works museum floor plan",
                  "Urban acoustics tutorial debating porous asphalt longevity in freeze-thaw climates",
                  "Sub-wavelength Helmholtz acoustic metamaterials for low-frequency noise shielding"),
    MockBlueprint(17, "Genealogy Archive Access, Cable-Car Depot & Epigenetic Stress Inheritance",
                  "Reserving microfilm readers and parish-register vaults at a county archive",
                  "Mountain funicular railway heritage winding-house tour and station map",
                  "Bioethics seminar debating informed consent in longitudinal biobank cohorts",
                  "Transgenerational DNA methylation signatures in plant abiotic stress memory"),
    MockBlueprint(18, "Commercial Espresso Setup, Fenland Pumping Station & Aerogel Insulation",
                  "Scheduling water-filtration plumbing and pressure calibration for a roastery bar",
                  "Steam-driven fenland land-drainage pumping station museum layout and map",
                  "Supply-chain seminar critiquing dual-sourcing resilience in semiconductor fabs",
                  "Hydrophobic silica-cellulose hybrid aerogels for cryogenic industrial piping"),
    MockBlueprint(19, "Equine Physiotherapy Visit, Volcanic Crater Rim & CRISPR Gene Drives",
                  "Booking post-operative hydrotherapy sessions for a retired eventing horse",
                  "Dormant volcanic caldera national geopark visitor centre and rim trail map",
                  "Conservation biology tutorial debating island rodent-eradication gene drives",
                  "Homing-endonuclease split gene drives and resistance-allele dynamics"),
    MockBlueprint(20, "Bookbinding Commission, Historic Dry-Stone Village & Supercritical CO2 Turbines",
                  "Commissioning linen-board thesis binding and foil lettering for five volumes",
                  "Upland limestone pastoral heritage hamlet walking route and courtyard map",
                  "Energy policy seminar debating capacity-market auctions for long-duration storage",
                  "Closed-loop supercritical carbon-dioxide Brayton cycles in compact turbines"),
    MockBlueprint(21, "Scuba Compressor Service, Maritime Signal Tower & Urban Micro-Hydro",
                  "Arranging statutory hydrostatic cylinder testing at a commercial dive centre",
                  "19th-century harbour semaphore signal tower museum orientation and map",
                  "Civil engineering tutorial debating in-pipe pressure-reducing hydro turbines",
                  "Conduit micro-hydropower energy recovery in municipal gravity water mains"),
    MockBlueprint(22, "Artisan Cheese Export, Peatland Bog Reserve & Organic Redox Flow Batteries",
                  "Completing cold-chain veterinary export certificates for farmhouse aged cheeses",
                  "Raised lowland peatland boardwalk nature reserve orientation and hide map",
                  "Sustainability accounting seminar debating Scope-3 supplier verification audits",
                  "Aqueous quinone-based organic redox flow batteries for seasonal grid balancing"),
    MockBlueprint(23, "Acoustic Piano Removals, Ironworks Blast Furnace & Synthetic Aperture Radar",
                  "Booking crane-assisted second-floor delivery for a baby grand piano",
                  "Preserved 19th-century ironworks blast-furnace heritage park layout and map",
                  "Remote-sensing tutorial debating radar speckle filtering over tropical wetlands",
                  "Interferometric synthetic aperture radar for millimetre-scale urban subsidence"),
    MockBlueprint(24, "Custom Eyewear Dispensing, River Weir Fish Pass & Paleogenomic Diets",
                  "Ordering high-index prism lenses with anti-reflective coating at a specialist optician",
                  "Restored river navigation weir and salmon fish-ladder viewing gallery map",
                  "Archaeology seminar contesting dental-calculus starch bias in prehistoric diets",
                  "Ancient shotgun metagenomics and Neolithic pastoralist lactase persistence"),
    MockBlueprint(25, "Theatre Costume Hire, Granite Lighthouse Pier & Magnetocaloric Cooling",
                  "Hiring 18th-century period military uniforms for an amateur opera production",
                  "Exposed granite breakwater and lighthouse keeper's quay visitor map",
                  "Mechanical engineering tutorial debating refrigerant GWP phase-down bottlenecks",
                  "Solid-state gadolinium-free magnetocaloric heat pumps for commercial cold storage"),
    MockBlueprint(26, "Soil Contamination Assay, Historic Rope Walk & Swarm Satellite Interferometry",
                  "Submitting urban brownfield soil cores for heavy-metal laboratory screening",
                  "Covered Georgian naval rope-making gallery orientation and workshop map",
                  "Space-policy seminar debating orbital debris active-removal liability treaties",
                  "Formation-flying CubeSat interferometry for exoplanet atmospheric spectroscopy"),
    MockBlueprint(27, "Solar Inverter Warranty, Chalk Escarpment Reserve & Circadian Chronopharmacology",
                  "Filing a warranty replacement claim for a fault-tripping hybrid solar inverter",
                  "Chalk downland orchid reserve orientation centre and ridge footpath map",
                  "Clinical pharmacy tutorial debating evening vs morning antihypertensive dosing",
                  "Hepatic clock-gene oscillations and time-dependent oncology chronopharmacology"),
    MockBlueprint(28, "Vintage Typewriter Repair, Historic Wool Exchange & Graphene Desalination",
                  "Booking escapement calibration and platen resurfacing for a mechanical typewriter",
                  "Victorian wool-merchant exchange hall architectural tour and mezzanine map",
                  "Chemical engineering tutorial debating biofouling flux decline in reverse osmosis",
                  "Sub-nanometre nanoporous graphene membranes for low-pressure brackish desalination"),
    MockBlueprint(29, "Marine Hull Survey, Estuary Oyster Hatchery & Cognitive Load in Subtitling",
                  "Commissioning an ultrasonic osmosis hull survey prior to buying a timber yacht",
                  "Intertidal native-oyster restoration hatchery boardwalk orientation and map",
                  "Translation studies seminar debating eye-fixation latency in live respoken captions",
                  "Working-memory bottleneck models in simultaneous multilingual broadcast subtitling"),
    MockBlueprint(30, "Emergency Generator Hire, Coastal Salt Pans & Engineered Wood Adhesives",
                  "Hiring a silenced three-phase backup generator for a rural festival medical tent",
                  "Traditional solar-evaporation coastal salt-pan heritage trail and sluice map",
                  "Materials chemistry tutorial debating formaldehyde-free lignin plywood resins",
                  "Bio-inspired catechol-tannin adhesives for structural moisture-resistant timber"),
    MockBlueprint(31, "Choral Score Licensing, Historic Grain Silo & Urban Subsurface Heat Islands",
                  "Clearing orchestral performance royalties and part rentals with a music publisher",
                  "Converted waterfront concrete grain-silo contemporary gallery layout and map",
                  "Hydrogeology seminar debating shallow geothermal borehole thermal interference",
                  "Anthropogenic subsurface urban heat islands and aquifer biogeochemical shifts"),
    MockBlueprint(32, "Taxidermy Museum Loan, Slate Cavern Tramway & Bio-Electrochemical Sensors",
                  "Arranging climate-crated inter-museum courier insurance for botanical specimens",
                  "Historic underground Welsh slate-cavern incline tramway tour and level map",
                  "Analytical chemistry tutorial debating enzyme drift in continuous sweat biosensors",
                  "Microbial fuel-cell bio-electrochemical sensors for real-time river toxicity telemetry"),
    MockBlueprint(33, "Commercial Laundry Lease, Tidal Barrage Visitor Hub & Haptic Prosthetics",
                  "Negotiating an ozone-wash commercial linen contract for a boutique coastal hotel",
                  "Estuarine tidal-gate engineering visitor pavilion orientation and gallery map",
                  "Biomedical design tutorial debating phantom-limb sensory encoding bandwidth",
                  "Bidirectional peripheral-nerve interfaces in closed-loop bionic hand prosthetics"),
    MockBlueprint(34, "Specialist Tree Nursery, Historic Watermill Forge & Atmospheric Methane Sinks",
                  "Ordering bare-root heritage cider apple saplings with deer-guard stakes",
                  "Water-powered tilt-hammer iron forge heritage museum layout and millpond map",
                  "Atmospheric chemistry seminar debating iron-salt aerosol methane oxidation",
                  "Tropospheric hydroxyl radical variability and wetland methane feedback loops"),
    MockBlueprint(35, "Archival Digitisation Quote, Mountain Weather Station & Programmable Matter",
                  "Requesting overhead flatbed scanning for fragile glass-plate photographic negatives",
                  "Summit alpine meteorological research station heritage trail and compound map",
                  "Robotics seminar critiquing actuation energy density in soft-pneumatic grippers",
                  "Shape-memory alloy lattice metamaterials for deployable aerospace structures"),
    MockBlueprint(36, "Private Mooring Permit, Historic Linen Bleachfield & Neuro-Symbolic AI",
                  "Applying for a winter swinging-mooring permit and dinghy rack in a tidal creek",
                  "Restored 18th-century riverside linen bleachfield heritage trail and weir map",
                  "Computer science tutorial debating hallucination bounds in hybrid theorem provers",
                  "Differentiable neuro-symbolic reasoning architectures for clinical triage auditing"),
    MockBlueprint(37, "Catering Cold-Van Lease, Chalk-Stream Hatchery & Marine Soundscape Ecology",
                  "Leasing a dual-compartment refrigerated van for a regional farm-shop cooperative",
                  "Spring-fed chalk-stream trout conservation visitor centre and channel map",
                  "Marine biology seminar debating shipping-lane speed limits on whale masking",
                  "Anthropogenic low-frequency shipping noise and larval reef-fish phonotaxis"),
    MockBlueprint(38, "Stone Masonry Quotation, Historic Lead-Mining Moor & Solid-Oxide Electrolysers",
                  "Commissioning hydraulic lime repointing for a listed sandstone garden retaining wall",
                  "Upland historic lead-smelting flue heritage trail and moorland map",
                  "Electrochemistry tutorial debating thermal-cycling degradation in ceramic stacks",
                  "High-temperature solid-oxide co-electrolysis of steam and captured industrial CO2"),
    MockBlueprint(39, "Custom Tent Waterproofing, Harbour Lifeboat Slipway & Precision Fermentation",
                  "Booking canvas reproofing and brass-eyelet repairs for a heritage bell tent",
                  "Coastal all-weather lifeboat station visitor gallery and slipway plan",
                  "Food-systems seminar debating whey-protein parity in microbial fermentation",
                  "Downstream chromatography bottlenecks in precision-fermented dairy casein"),
    MockBlueprint(40, "Industrial Chimney Sweep, Historic Silk Loom Mill & Cryogenic Wind Tunnels",
                  "Scheduling annual flue-liner camera inspection for a biomass community boiler",
                  "Water-powered silk-throwing heritage mill multi-floor orientation and map",
                  "Aerospace engineering tutorial debating laminar-flow wing dust contamination",
                  "Liquid-nitrogen cryogenic wind tunnels for full-scale Reynolds-number testing"),
    MockBlueprint(41, "Acoustic Studio Calibration, Coastal Martello Tower & Urban Sponge Parks",
                  "Booking room-mode bass-trap measurement for a voice-over mastering booth",
                  "Napoleonic coastal Martello defensive tower heritage tour and casemate map",
                  "Urban hydrology seminar debating bioswale heavy-metal retention saturation",
                  "Distributed urban sponge-city infiltration basins and flash-flood attenuation"),
    MockBlueprint(42, "Heritage Clock Servicing, River Dredger Museum & Spintronic Logic Gates",
                  "Arranging escapement oiling and pendulum regulation for a town-hall turret clock",
                  "Restored steam-bucket harbour dredger floating museum deck orientation map",
                  "Physics tutorial debating Joule-heating limits in sub-two-nanometre transistors",
                  "Spin-orbit torque magnetic tunnel junctions for non-volatile spintronic logic"),
    MockBlueprint(43, "Veterinary Dental Referral, Limestone Gorge Railway & Bio-Cement Dust Control",
                  "Booking a specialist feline endodontic consultation and pre-anaesthetic blood panel",
                  "Narrow-gauge limestone gorge heritage steam line station layout and trail map",
                  "Geotechnical seminar debating urease-induced crust durability on mine tailings",
                  "Enzymatic carbonate bio-cementation for arid-zone fugitive dust suppression"),
    MockBlueprint(44, "Mobile Sauna Booking, Historic Brickworks Kiln & Federated Clinical Learning",
                  "Reserving a wood-fired coastal barrel sauna with cold-plunge tubs for a club",
                  "Preserved Hoffmann continuous brickmaking kiln heritage park orientation map",
                  "Health informatics tutorial debating differential-privacy utility loss in radiology",
                  "Cross-silo federated learning protocols for rare-disease multimodal diagnostics"),
    MockBlueprint(45, "Specialist Bicycle Fit, Estuary Bird-Ringing Lab & Direct Lithium Extraction",
                  "Booking a dynamic motion-capture saddle and cleat alignment for touring endurance",
                  "Coastal headland ornithological ringing observatory orientation and hide map",
                  "Resource-geology seminar debating brine reinjection subsidence in Andean salars",
                  "Ion-sieve adsorption membranes for direct lithium extraction from geothermal brines"),
    MockBlueprint(46, "Commercial Awning Repair, Historic Tanning Yard & Synthetic Myelin Repair",
                  "Replacing motorised wind-sensor fabric on a street-front bakery awning",
                  "Restored medieval oak-bark leather tanning yard archaeological site map",
                  "Neuroscience tutorial debating oligodendrocyte remyelination biomarkers in MRI",
                  "Small-molecule remyelinating therapeutics and axonal metabolic support"),
    MockBlueprint(47, "Glasshouse Glazing Quote, Coastal Cable Station & Urban Freight Cableways",
                  "Ordering toughened horticultural panes and vent-opener pistons for a conservatory",
                  "Victorian transatlantic submarine-telegraph cable station museum layout map",
                  "Logistics engineering tutorial debating aerial ropeways for steep hillside cities",
                  "Grade-separated urban aerial cableways and multimodal last-mile freight transfer"),
    MockBlueprint(48, "Bespoke Carpet Restoration, Historic Alum Quarry & Quantum Gravimetry",
                  "Arranging vegetable-dye pile reweaving for an heirloom Persian hallway runner",
                  "Coastal cliffside historic alum-shale extraction heritage trail and quarry map",
                  "Geophysics seminar debating atom-interferometer drift in mobile survey trucks",
                  "Cold-atom quantum gravimeters for non-invasive subterranean void detection"),
    MockBlueprint(49, "Ferry Group Charter, Alpine Cheese Cellar & Enzymatic Carbon Fixation",
                  "Chartering a hybrid catamaran for a 45-delegate coastal geology field excursion",
                  "High-valley cooperative rock-cut cheese maturing cave orientation and map",
                  "Synthetic biology tutorial debating ATP efficiency in artificial Calvin-cycle loops",
                  "Cell-free CETCH enzymatic cascades for accelerated synthetic carbon fixation"),
    MockBlueprint(50, "Museum Lighting Retrofit, Historic Tin Smelter & Adaptive Thermal Facades",
                  "Specifying low-UV track spotlights for light-sensitive watercolour galleries",
                  "Restored Cornish coastal tin-smelting house heritage site orientation and map",
                  "Building-physics seminar debating glare overrides in electrochromic office glazing",
                  "Thermochromic vanadium-dioxide smart glazing for passive seasonal solar modulation"),
)


def _build_part_prompts(
    bp: MockBlueprint,
    part_num: int,
    *,
    difficulty_tier: str = "standard",
    pool_type: str = "full_mock",
) -> tuple[str, str]:
    q_start = (part_num - 1) * 10 + 1
    q_end = q_start + 9
    is_hard = str(difficulty_tier).strip().lower() == "hard_band9"

    hard_part1 = (
        "HARD-MODE BAND 8.5-9.0 STRESS-TEST: Everyday transaction dialogue between exactly 2 distinct speakers (NO played example). "
        "Embed AT LEAST 4 TRIPLE-DISTRACTOR & SELF-CORRECTION TRAPS across 12-14 brisk turns: speakers state a plausible decoy price/date/postcode/surname/option, "
        "revise or negate it naturally ('actually', 'wait', 'originally', 'rather than', 'sorry, that was last quarter'), and sometimes introduce a second decoy before confirming the true final answer. "
        "Include fast phonetic spelling of an uncommon surname/code and dense numerical data. "
        "Questions: mix 8-9 FILL_BLANK (strict word/number limits like '(ONE WORD ONLY)', '(WRITE A NUMBER)', or '(WRITE LETTERS AND NUMBERS)') and 1-2 nuanced MCQ."
    )
    hard_part2 = (
        "HARD-MODE BAND 8.5-9.0 STRESS-TEST: Fast-paced public/institutional orientation monologue by 1 speaker (7-9 rich turns) packed with at least 3 schedule/relocation self-correction traps. "
        "Questions Q11-Q15: mix challenging FILL_BLANK (paraphrased stems, strict word/number limits) and attitude/detail MCQ with closely competing distractors. "
        "Questions Q16-Q20: 5 challenging MAP_LABEL questions referencing Zones/Points A, B, C, D, E using multi-step relative landmark navigation ('directly opposite the former...', 'just past...', 'relocated from... to...'), each with 5 options ['A. ...', 'B. ...', 'C. ...', 'D. ...', 'E. ...']."
    )
    hard_part3 = (
        "HARD-MODE BAND 8.5-9.0 STRESS-TEST: Fast, dense academic university tutorial debate between 2-3 distinct speakers (tutor + 1-2 postgraduate students, 10-12 turns) featuring implicit agreement/disagreement, hedged reservations, shifting stances, and tutor redirection traps. "
        "Questions: 4 challenging MATCHING questions (4 lettered options A-D testing subtle attribution/method critiques), 3 inference/attitude MCQ questions, and 3 heavily paraphrased FILL_BLANK questions (explicit word/number limits)."
    )
    hard_part4 = (
        "HARD-MODE BAND 8.5-9.0 STRESS-TEST: Dense C2 university lecture delivered by 1 lecturer (Prof./Dr.) across 6-8 substantive paragraphs with rich academic signposting ('Firstly', 'However', 'Nevertheless', 'Consequently', 'Turning now to', 'In conclusion') and ZERO obvious copy-paste wording between script and question stems (heavy synonym/structural paraphrasing required). "
        "Questions: 8 heavily paraphrased FILL_BLANK (explicit word/number limits where accepted_answers[0] appears verbatim in the script) and 2 C2 inference MCQ questions."
    )

    part_specs = {
        1: (
            bp.part1_topic,
            hard_part1 if is_hard else (
                "Everyday social dialogue between exactly 2 distinct speakers (NO played example at the start). "
                "Use natural spoken contractions (I'm, don't, that's, we'll) across 10-12 turns with at least 2 authentic IELTS distractor & self-correction traps (speaker states an initial price/date/option, then corrects or rejects it before stating the final answer). "
                "Questions: mix 8-10 FILL_BLANK (every FILL_BLANK prompt MUST end with an explicit limit like '(ONE WORD ONLY)', '(WRITE A NUMBER)', or '(WRITE LETTERS AND NUMBERS)') and 0-2 MCQ."
            ),
        ),
        2: (
            bp.part2_topic,
            hard_part2 if is_hard else (
                "Everyday public orientation monologue by 1 speaker (Guide/Coordinator/Ranger) using natural spoken contractions and at least 1 schedule/location correction distractor. "
                "Include 6-8 rich turns. Questions Q11-Q15: mix FILL_BLANK (explicit word/number limits) and MCQ. "
                "Questions Q16-Q20: 5 MAP_LABEL questions referencing Zones/Points A, B, C, D, E clearly described in the script, each with 5 options ['A. ...', 'B. ...', 'C. ...', 'D. ...', 'E. ...']."
            ),
        ),
        3: (
            bp.part3_topic,
            hard_part3 if is_hard else (
                "Academic university tutorial discussion between 2-3 distinct speakers (tutor + 1-2 students) with natural spoken contractions, genuine academic disagreement, and tutor self-correction/redirection traps. "
                "Include 8-10 turns debating research methods, findings, and tutor corrections. "
                "Questions: mix 4 MATCHING questions (each with 4 lettered options A-D), 2 MCQ questions, and 4 FILL_BLANK questions (explicit word/number limits)."
            ),
        ),
        4: (
            bp.part4_topic,
            hard_part4 if is_hard else (
                "Dense Band 8-9 academic university lecture delivered by 1 lecturer (Prof./Dr.) in 5-7 structured paragraphs with explicit academic signposting ('Firstly', 'Turning now to', 'However', 'Consequently', 'In conclusion'). "
                "Questions: mix 8 FILL_BLANK (explicit word/number limits like '(ONE WORD ONLY)' or '(WRITE A NUMBER)') and 2 MCQ questions."
            ),
        ),
    }
    topic_desc, role_rules = part_specs[part_num]
    pool_label = "Hard Practice Bank" if pool_type == "practice_bank" else "Full Mock Pool"

    sys_prompt = (
        "You are a Chief Cambridge 2026 Computer-Delivered IELTS Listening Examiner. "
        f"Write Part {part_num} (Questions {q_start} to {q_end}, exact 10 questions) for the {pool_label} ({difficulty_tier}).\n"
        f"PART {part_num} RULES:\n{role_rules}\n\n"
        "NON-NEGOTIABLE VALIDATION RULES:\n"
        f"- Question numbers MUST be exact integers {q_start} through {q_end} in ascending order.\n"
        "- Allowed types: FILL_BLANK, MCQ, MATCHING, MAP_LABEL.\n"
        "- EVERY FILL_BLANK prompt MUST include an explicit word/number limit such as (ONE WORD ONLY) or (WRITE A NUMBER).\n"
        "- EVERY FILL_BLANK accepted_answers[0] MUST appear VERBATIM inside script_turns text.\n"
        "- EVERY MCQ/MATCHING/MAP_LABEL question MUST have >=3 lettered options (e.g. 'A. ...') and accepted_answers including the letter and full option.\n"
        "- Zero placeholders (no TODO, TBD, '...'). Every explanation must quote/cite the speaker and identify the distractor trap where applicable.\n"
        "Return ONLY valid JSON matching:\n"
        f'{{"part":{part_num},"title":"Part {part_num}: ... (Q{q_start}–{q_end})","context":"You will hear...",'
        '"script_turns":[{"speaker":"...","text":"..."}],'
        f'"questions":[{{"number":{q_start},"type":"FILL_BLANK","prompt":"... (ONE WORD ONLY)","options":[],'
        '"accepted_answers":["..."],"explanation":"..."}}]}}'
    )
    user_prompt = (
        f"{pool_label} #{bp.number:02d} ({difficulty_tier}) — Part {part_num} Topic: {topic_desc}\n"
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
    pool_type: str = "full_mock",
    difficulty_tier: str = "standard",
) -> dict[str, Any]:
    """Generate and strictly validate a single Listening Part with 429 backoff, cross-pool dedup & error-guided retries."""
    sys_p, base_user_p = _build_part_prompts(bp, part_num, difficulty_tier=difficulty_tier, pool_type=pool_type)
    slug = (
        f"listening-hard-practice-{bp.number:02d}"
        if pool_type == "practice_bank"
        else f"listening-full-mock-{bp.number:02d}"
    )
    prompt_to_send = base_user_p
    last_errors: list[str] = []

    async def _call_llm() -> Any:
        if hasattr(grader, "generate_json_with_meta"):
            data, _meta = await grader.generate_json_with_meta(
                model=model,
                system_prompt=sys_p,
                user_prompt=prompt_to_send,
            )
            return data
        return await grader.generate_json(model=model, system_prompt=sys_p, user_prompt=prompt_to_send)

    for attempt in range(1, max_retries + 1):
        raw = await call_with_rate_limit_backoff(
            _call_llm,
            label=f"{slug} Part {part_num}",
        )
        if not isinstance(raw, dict):
            last_errors = ["LLM returned non-object JSON."]
        else:
            raw["part"] = part_num
            errs = validate_listening_part(raw, expected_part=part_num, slug=slug)
            if enforce_authenticity and not errs:
                errs.extend(
                    check_listening_authenticity(
                        raw,
                        part_num=part_num,
                        ctx=f"{slug} Part {part_num}",
                        difficulty_tier=difficulty_tier,
                    )
                )
            if existing_prompts and not errs:
                for q in raw.get("questions", []):
                    norm_p = str(q.get("prompt", "")).strip().lower()
                    if norm_p in existing_prompts:
                        errs.append(f"Q{q.get('number')}: prompt duplicates an existing Listening test ('{q.get('prompt')}')")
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
    output_dir: Path | None = None,
    max_retries: int = 3,
    enforce_authenticity: bool = False,
    pool_type: str = "full_mock",
    difficulty_tier: str = "standard",
    cross_pool_dirs: tuple[Path, ...] | None = None,
) -> dict[str, Any]:
    """Generate a full 40-question Listening test (Parts 1-4) with per-Part checkpointing & cross-pool dedup."""
    is_practice = pool_type == "practice_bank"
    resolved_out_dir = output_dir or (LISTENING_PRACTICE_DIR if is_practice else LISTENING_MOCKS_DIR)
    file_prefix = "practice" if is_practice else "mock"
    slug = f"listening-hard-practice-{bp.number:02d}" if is_practice else f"listening-full-mock-{bp.number:02d}"
    title = (
        f"Hard Practice {bp.number:02d} — {bp.short_title}"
        if is_practice
        else f"Listening Mock {bp.number:02d} — {bp.short_title}"
    )
    target_path = resolved_out_dir / f"{file_prefix}_{bp.number:02d}.json"
    other_dirs = (
        cross_pool_dirs
        if cross_pool_dirs is not None
        else ((LISTENING_MOCKS_DIR,) if is_practice else (LISTENING_PRACTICE_DIR,))
    )
    existing_prompts = collect_existing_listening_prompts(
        resolved_out_dir,
        extra_dirs=other_dirs,
        exclude_file=target_path,
    )
    cp_state = load_checkpoint(resolved_out_dir, bp.number)
    saved_parts: dict[str, dict[str, Any]] = cp_state.get("parts", {}) if isinstance(cp_state.get("parts"), dict) else {}

    parts: list[dict[str, Any]] = []
    for p_num in (1, 2, 3, 4):
        p_key = str(p_num)
        if p_key in saved_parts and not validate_listening_part(saved_parts[p_key], expected_part=p_num, slug=slug):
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
                pool_type=pool_type,
                difficulty_tier=difficulty_tier,
            )
            saved_parts[p_key] = part_data
            save_checkpoint(
                resolved_out_dir,
                bp.number,
                {"mock_number": bp.number, "pool_type": pool_type, "difficulty_tier": difficulty_tier, "parts": saved_parts},
            )
        for q in part_data.get("questions", []):
            existing_prompts.add(str(q.get("prompt", "")).strip().lower())
        parts.append(part_data)

    mock_obj = {
        "mock_number": bp.number,
        "exam_standard": "2026 CD-IELTS",
        "pool_type": pool_type,
        "difficulty_tier": difficulty_tier,
        "slug": slug,
        "title": title,
        "duration_minutes": 30,
        "sections_json": parts,
    }
    full_errors = validate_listening_mock(mock_obj)
    if full_errors:
        raise ValueError(f"{slug} failed full validation: {'; '.join(full_errors[:6])}")

    resolved_out_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(mock_obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp_path.replace(target_path)
    clear_checkpoint(resolved_out_dir, bp.number)
    return mock_obj


def sync_mocks_to_databases(qb_path: Path | None = None) -> int:
    """Sync all validated Listening full mocks & practice tests into both ielts_prep.db & question_bank.db."""
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_database(db, force=True)
        qb = QuestionBankStore(db_path=qb_path) if qb_path else QuestionBankStore()
        qb.sync_builtin_banks(force=True)
        ContentFactoryService(qb_store=qb).sync_app_db_ids(db)
        return len(qb.list_items("listening").get("listening", []))
    finally:
        db.close()


async def _run_cli(args: argparse.Namespace) -> int:
    pool_type = args.pool
    is_practice = pool_type == "practice_bank"
    difficulty_tier = args.difficulty or ("hard_band9" if is_practice else "standard")
    blueprints = PRACTICE_BLUEPRINTS_50 if is_practice else BLUEPRINTS_50
    target_dir = LISTENING_PRACTICE_DIR if is_practice else LISTENING_MOCKS_DIR
    file_prefix = "practice" if is_practice else "mock"
    item_label = "Hard Practice" if is_practice else "Mock"

    if len(blueprints) != 50:
        print(f"[FAIL] Expected 50 blueprints for {pool_type}, found {len(blueprints)}")
        return 1

    bp_map = {bp.number: bp for bp in blueprints}
    start_num = args.start if args.start is not None else (1 if is_practice else 6)
    selected = [bp_map[n] for n in range(start_num, args.end + 1) if n in bp_map]

    if args.dry_run:
        existing = 0
        print(f"\nPool: {pool_type} | Difficulty: {difficulty_tier} | Dir: {target_dir}")
        for bp in selected:
            fp = target_dir / f"{file_prefix}_{bp.number:02d}.json"
            status = "MISSING"
            if fp.exists():
                try:
                    errs = validate_listening_mock(json.loads(fp.read_text(encoding="utf-8")))
                    status = "VALID" if not errs else f"INVALID({len(errs)})"
                    if not errs:
                        existing += 1
                except Exception:
                    status = "CORRUPT"
            print(f"  {item_label} {bp.number:02d} [{status:<7}] {bp.short_title}")
        print(f"\nDry-run summary: {existing}/{len(selected)} valid {pool_type} tests present in {target_dir}")
        return 0

    if args.provider:
        factory = get_llm_factory()
        resolved = factory.resolve(provider_override=args.provider, model_override=args.model or None)
        grader = resolved.adapter
        model = resolved.model
        print(f"Using explicit AI provider: {resolved.provider_label} ({model})")
    else:
        grader = get_dynamic_grader()
        target = grader.current_target(model_override=args.model or None)
        model = target.model
        print(f"Using active AI provider with Zero-Cost Auto-Failover: {target.provider_label} ({model})")

    generated = 0
    skipped = 0
    failed = 0

    for bp in selected:
        fp = target_dir / f"{file_prefix}_{bp.number:02d}.json"
        if fp.exists() and not args.overwrite:
            try:
                errs = validate_listening_mock(json.loads(fp.read_text(encoding="utf-8")))
                if not errs:
                    print(f"[SKIP] {item_label} {bp.number:02d} already valid at {fp.name}")
                    skipped += 1
                    continue
            except Exception:
                pass

        print(f"[GEN ] Generating {item_label} {bp.number:02d} ({difficulty_tier}): {bp.short_title} ...", flush=True)
        try:
            await generate_single_mock(
                grader=grader,
                model=model,
                bp=bp,
                output_dir=target_dir,
                max_retries=args.max_retries,
                enforce_authenticity=True,
                pool_type=pool_type,
                difficulty_tier=difficulty_tier,
            )
            generated += 1
            total_synced = sync_mocks_to_databases()
            print(f"[OK  ] Saved {fp.name} & synced ({total_synced} total listening tests in SQLite)", flush=True)
        except Exception as exc:
            failed += 1
            print(f"[FAIL] {item_label} {bp.number:02d}: {exc}", flush=True)
            if not args.continue_on_error:
                break

    print(f"\nFinished ({pool_type}): generated={generated}, skipped={skipped}, failed={failed}")
    return 0 if failed == 0 else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Resumable Dual-Pool 2026 CD-IELTS Listening Generator (50 Mocks + 50 Hard Practice)")
    parser.add_argument(
        "--pool",
        choices=("full_mock", "practice_bank"),
        default="full_mock",
        help="Target pool: 'full_mock' (data/mocks/listening) or 'practice_bank' (data/practice/listening)",
    )
    parser.add_argument(
        "--difficulty",
        choices=("standard", "hard_band9"),
        default="",
        help="Difficulty calibration (default: 'hard_band9' for practice_bank, 'standard' for full_mock)",
    )
    parser.add_argument("--start", type=int, default=None, help="First test number to generate (1-50)")
    parser.add_argument("--end", type=int, default=50, help="Last test number to generate (1-50, default: 50)")
    parser.add_argument("--provider", type=str, default="", help="Override AI provider (gemini|groq|openrouter|ollama)")
    parser.add_argument("--model", type=str, default="", help="Override AI model name")
    parser.add_argument("--max-retries", type=int, default=3, help="Auto-retry count per Part on validation failure")
    parser.add_argument("--overwrite", action="store_true", help="Regenerate even if target shard is already valid")
    parser.add_argument("--continue-on-error", action="store_true", help="Continue to next test if one fails")
    parser.add_argument("--dry-run", action="store_true", help="Inspect blueprints & existing validated shards without calling LLM")
    args = parser.parse_args(argv)
    return asyncio.run(_run_cli(args))


if __name__ == "__main__":
    raise SystemExit(main())
