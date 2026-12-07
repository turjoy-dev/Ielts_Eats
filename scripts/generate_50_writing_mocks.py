"""Resumable 50-Mock 2026 CD-IELTS Academic Writing Generator CLI.

Generates paired Academic Writing Mock Sets (Mock 01..Mock 50: 50 Academic Task 1 prompts
covering all 6 official visual types + 50 Academic Task 2 essays covering all 5 official
categories) using `llm_factory.py` and optional real numeric World Bank Open Data via
`open_sources.py` (`--ground-worldbank`).

Examples:
    .\\apps\\api\\.venv\\Scripts\\python.exe scripts\\generate_50_writing_mocks.py --start 1 --end 50 --dry-run
    .\\apps\\api\\.venv\\Scripts\\python.exe scripts\\generate_50_writing_mocks.py --start 16 --end 25 --ground-worldbank --provider gemini
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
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
    check_writing_numeric_authenticity,
    collect_existing_writing_fingerprints,
)

from app.infrastructure.content.writing_loader import (  # noqa: E402
    VALID_TASK1_VISUAL_TYPES,
    VALID_TASK2_CATEGORIES,
    WRITING_MOCKS_DIR,
    WRITING_PRACTICE_DIR,
    validate_task1_visual,
    validate_writing_mock,
)
from app.infrastructure.db import Base, SessionLocal, engine  # noqa: E402
from app.infrastructure.llm_factory import get_llm_factory  # noqa: E402
from app.infrastructure.open_sources import (  # noqa: E402
    OpenSourceFetchError,
    fetch_world_bank_dataset,
)
from app.infrastructure.question_bank_store import QuestionBankStore  # noqa: E402
from app.infrastructure.seed_data import seed_database  # noqa: E402


@dataclass(frozen=True)
class WritingSyllabusMock:
    number: int
    short_title: str
    task1_visual_type: str  # line_graph | bar_chart | pie_chart | table | process | map_comparison
    task1_topic: str
    task2_category: str     # 5 official IELTS Academic Task 2 categories
    task2_topic: str
    worldbank_query: str = ""


# Fixed 50-Mock 2026 CD-IELTS Academic Writing Syllabus (Zero Duplicates, Even 6-Visual & 5-Category Distribution)
WRITING_SYLLABUS_50: tuple[WritingSyllabusMock, ...] = (
    # Mocks 01–15 (Shipped verified baseline shards)
    WritingSyllabusMock(1, "Urban Commuting & Public Transport", "line_graph", "Daily commuter mode share in Metro Northfield (2000–2025)", "Opinion (Agree/Disagree)", "Investing exclusively in public rail and bus networks vs expanding highways"),
    WritingSyllabusMock(2, "Specialty Coffee Exports & AI Work", "bar_chart", "Annual specialty coffee exports by region (2010–2025)", "Discussion (Both Views)", "Artificial intelligence causing unemployment vs creating fulfilling careers"),
    WritingSyllabusMock(3, "Household Energy Mix & Remote Work", "pie_chart", "Residential energy sources in Nordhaven (2005 vs 2025)", "Advantages & Disadvantages", "Permanent remote work for knowledge workers at multinational firms"),
    WritingSyllabusMock(4, "Clean Electricity & Plastic Packaging", "table", "Clean electricity generation share across four countries (2015 vs 2025)", "Problem & Solution", "Rising single-use plastic packaging in global supply chains", "renewable energy electricity"),
    WritingSyllabusMock(5, "Solar Desalination & University Skills", "process", "Five-stage solar-powered coastal desalination unit workflow", "Two-Part Question", "Graduate unemployment causes and practical vs theoretical university curricula"),
    WritingSyllabusMock(6, "Westbay Harbor Map & Public Health Taxes", "map_comparison", "Redevelopment of Westbay Industrial Harbor (1995 vs 2025)", "Opinion (Agree/Disagree)", "Taxing sugary beverages and ultra-processed foods to curb obesity"),
    WritingSyllabusMock(7, "Library Digital Loans & School Smartphones", "line_graph", "Public library loans across print, e-books, and audiobooks (2016–2024)", "Discussion (Both Views)", "Prohibiting smartphones in secondary schools vs teaching responsible use"),
    WritingSyllabusMock(8, "Urban Water Use & Cashless Societies", "bar_chart", "Average daily per-capita household water usage across four cities", "Advantages & Disadvantages", "Transitioning from physical cash to completely cashless economies"),
    WritingSyllabusMock(9, "Municipal Spending & Aging Populations", "pie_chart", "Municipal budget allocation across six sectors in Silverton (2010 vs 2025)", "Problem & Solution", "Economic pressures and social adaptation for rapidly aging populations"),
    WritingSyllabusMock(10, "Graduate Salaries & Social Media News", "table", "University graduate employment rates and starting salaries by faculty", "Two-Part Question", "Young adults consuming news via short-form social media clips"),
    WritingSyllabusMock(11, "Glass Recycling Cycle & Space Funding", "process", "Six-stage closed-loop glass bottle recycling cycle", "Opinion (Agree/Disagree)", "Redirecting space exploration budgets entirely to domestic healthcare and poverty"),
    WritingSyllabusMock(12, "Riverside Campus Map & Minority Languages", "map_comparison", "Expansion of Ashbrook University Riverside Campus (2005 vs 2025)", "Discussion (Both Views)", "Public funding to preserve endangered minority languages vs fewer global languages"),
    WritingSyllabusMock(13, "Electric Vehicle Adoption & Autonomous Freight", "line_graph", "Battery-electric share of new passenger car registrations (2019–2025)", "Advantages & Disadvantages", "Replacing human-driven highway cargo trucks with autonomous freight vehicles"),
    WritingSyllabusMock(14, "Solar Grid Capacity & Urban Housing", "bar_chart", "Installed utility-scale solar electricity capacity across five regions (2018–2024)", "Problem & Solution", "Housing affordability crisis for young families in major metropolitan areas"),
    WritingSyllabusMock(15, "Global Broadband Access & Urban Green Spaces", "table", "Household fiber broadband access and speeds across five countries (2018 vs 2024)", "Two-Part Question", "Loss of urban parks to development and importance of green spaces for wellbeing", "internet broadband"),
    # Mocks 16–50 (35 additional unique non-overlapping blueprints cycling all 6 visual types & 5 Task 2 categories)
    WritingSyllabusMock(16, "Geothermal Power & Congestion Pricing", "process", "Closed-loop binary geothermal power plant electricity generation", "Opinion (Agree/Disagree)", "Charging private motorists daily congestion fees to enter city centers"),
    WritingSyllabusMock(17, "Historic Dockyard Map & Cultural Heritage", "map_comparison", "Transformation of Port Alder historic dockyard into an eco-district (1990 vs 2025)", "Discussion (Both Views)", "Demolishing historic buildings for modern high-rises vs strict architectural preservation"),
    WritingSyllabusMock(18, "Renewable Generation Trends & Carbon Taxes", "line_graph", "Renewable electricity share trajectories in five OECD economies (2010–2024)", "Advantages & Disadvantages", "Replacing voluntary corporate sustainability pledges with mandatory carbon border tariffs", "renewable energy"),
    WritingSyllabusMock(19, "Urban Air Quality & Four-Day Workweeks", "bar_chart", "Annual average PM2.5 air pollution across six global capitals (2015 vs 2024)", "Problem & Solution", "Chronic employee burnout in high-pressure knowledge industries"),
    WritingSyllabusMock(20, "Household Spending Mix & Financial Literacy", "pie_chart", "Average household expenditure breakdown by category in two income brackets (2025)", "Two-Part Question", "Rising personal debt among young adults and teaching financial literacy in schools"),
    WritingSyllabusMock(21, "Life Expectancy & Healthcare Investment", "table", "Life expectancy, physician density, and health expenditure across five nations", "Opinion (Agree/Disagree)", "Prioritizing preventive public health campaigns over high-tech hospital treatments", "life expectancy health"),
    WritingSyllabusMock(22, "Lithium Battery Recycling & Circular Economy", "process", "Hydrometallurgical recycling of spent electric-vehicle lithium-ion batteries", "Discussion (Both Views)", "Holding manufacturers vs consumers primarily responsible for electronic waste"),
    WritingSyllabusMock(23, "Airport Expansion Map & Short-Haul Flights", "map_comparison", "Layout changes at Meridian International Airport terminal complex (2000 vs 2026)", "Advantages & Disadvantages", "Banning domestic short-haul flights where high-speed rail alternatives exist"),
    WritingSyllabusMock(24, "Internet Penetration & Digital Divide", "line_graph", "Percentage of population using the internet across five emerging economies (2012–2024)", "Problem & Solution", "Persistent rural-urban digital divide limiting education and healthcare access", "internet users"),
    WritingSyllabusMock(25, "International Tourist Arrivals & Overtourism", "bar_chart", "Annual international tourist arrivals per resident in six heritage cities (2019 vs 2025)", "Two-Part Question", "Why mass overtourism strains historic cities and whether visitor caps are effective"),
    WritingSyllabusMock(26, "Global Waste Composition & Food Loss", "pie_chart", "Municipal solid waste composition in high-income vs middle-income cities", "Opinion (Agree/Disagree)", "Imposing fines on supermarkets and restaurants that discard edible surplus food"),
    WritingSyllabusMock(27, "CO2 Emissions Per Capita & Green Industry", "table", "CO2 emissions per capita, GDP growth, and industrial share in five nations (2010–2022)", "Discussion (Both Views)", "Economic growth vs strict environmental emission ceilings in developing economies", "co2 emissions"),
    WritingSyllabusMock(28, "Vertical Hydroponic Farming & Food Security", "process", "Controlled-environment vertical hydroponic leafy-green production cycle", "Advantages & Disadvantages", "Expanding indoor urban vertical farms compared to traditional rural agriculture"),
    WritingSyllabusMock(29, "National Park Visitor Center Map & Ecotourism", "map_comparison", "Redevelopment of Pinecrest National Park valley entrance (1985 vs 2025)", "Problem & Solution", "Habitat degradation caused by expanding highway networks through wilderness zones"),
    WritingSyllabusMock(30, "Urbanization Rates & Megacity Infrastructure", "line_graph", "Urban population share across five developing regions (1995–2025)", "Two-Part Question", "Drivers of rapid rural-to-urban migration and impacts on rural towns", "urbanization population"),
    WritingSyllabusMock(31, "R&D Investment Share & Public Science", "bar_chart", "National research and development spending as percentage of GDP across six nations", "Opinion (Agree/Disagree)", "Funding basic curiosity-driven scientific research vs commercially profitable technology"),
    WritingSyllabusMock(32, "Time Use by Age Group & Work-Life Balance", "pie_chart", "Average weekday time allocation for young adults (25–34) vs retirees (65+)", "Discussion (Both Views)", "Mandatory retirement ages vs allowing older professionals to work indefinitely"),
    WritingSyllabusMock(33, "Tertiary Education Enrollment & Student Debt", "table", "University completion rates, tuition share, and public subsidies across five countries", "Advantages & Disadvantages", "Making undergraduate university tuition completely free for all citizens", "education literacy"),
    WritingSyllabusMock(34, "Wastewater Biogas Recovery & Circular Cities", "process", "Anaerobic digestion of municipal wastewater sludge into biomethane fuel", "Problem & Solution", "Freshwater scarcity in rapidly growing arid metropolitan regions"),
    WritingSyllabusMock(35, "Town Center Pedestrianization Map & Retail", "map_comparison", "Pedestrianization of Oakridge historic town square (2005 vs 2025)", "Two-Part Question", "Decline of brick-and-mortar high streets and how towns can revitalize civic centers"),
    WritingSyllabusMock(36, "E-Commerce Retail Share & Supply Chains", "line_graph", "Online retail share of total consumer sales in four markets (2014–2024)", "Opinion (Agree/Disagree)", "Restricting next-day parcel delivery to cut urban freight emissions"),
    WritingSyllabusMock(37, "Public Transit Ridership & Commuter Subsidies", "bar_chart", "Annual per-capita public transit trips across six metropolitan areas (2018 vs 2024)", "Discussion (Both Views)", "Fare-free public transportation vs reinvesting ticket revenue into service frequency"),
    WritingSyllabusMock(38, "Protein Consumption Sources & Dietary Shifts", "pie_chart", "Dietary protein sources in Western Europe (1990 vs 2025)", "Advantages & Disadvantages", "Shifting national food policies toward plant-based and lab-cultivated proteins"),
    WritingSyllabusMock(39, "Renewable Grid Storage & Energy Transition", "table", "Grid-scale battery storage capacity, round-trip efficiency, and cost per MWh by technology", "Problem & Solution", "Intermittency challenges as national grids rely more heavily on wind and solar"),
    WritingSyllabusMock(40, "Carbon Capture Mineralization & Climate Tech", "process", "Direct air carbon capture and underground basalt mineralization workflow", "Two-Part Question", "Why global emissions remain high and whether technological solutions can replace lifestyle change"),
    WritingSyllabusMock(41, "Coastal Resort Town Map & Climate Resilience", "map_comparison", "Coastal flood defenses and land-use redesign in Bayview Town (2000 vs 2026)", "Opinion (Agree/Disagree)", "Relocating vulnerable coastal communities inland rather than building expensive seawalls"),
    WritingSyllabusMock(42, "Telemedicine Adoption & Healthcare Access", "line_graph", "Share of primary-care consultations conducted via video telemedicine (2018–2025)", "Discussion (Both Views)", "AI diagnostic tools assisting doctors vs concerns over human empathy and accountability"),
    WritingSyllabusMock(43, "Museum Attendance & Digital Exhibitions", "bar_chart", "Annual visitor numbers across five major national museums (2018, 2021, 2024)", "Advantages & Disadvantages", "Charging admission fees for national museums vs keeping public galleries free"),
    WritingSyllabusMock(44, "Freight Transport Modal Split & Decarbonization", "pie_chart", "Inland freight tonnage share by mode (Road, Rail, Waterway, Air) in 2010 vs 2025", "Problem & Solution", "Heavy road freight congestion and infrastructure wear on national motorways"),
    WritingSyllabusMock(45, "Global Youth Literacy & Digital Skills", "table", "Secondary school completion, STEM graduation share, and digital literacy across five nations", "Two-Part Question", "How generative AI tools affect student writing skills and how schools should assess learning"),
    WritingSyllabusMock(46, "Compostable Bioplastic Production & Packaging", "process", "Industrial fermentation of agricultural corn starch into compostable PLA bioplastic pellets", "Opinion (Agree/Disagree)", "Requiring all consumer electronics to carry a mandatory five-year repairability guarantee"),
    WritingSyllabusMock(47, "Former Railway Yard Map & Mixed-Use Housing", "map_comparison", "Conversion of Greystone railway freight yard into a mixed-use neighborhood (1998 vs 2025)", "Discussion (Both Views)", "High-density vertical apartment towers vs low-density suburban housing expansion"),
    WritingSyllabusMock(48, "Wind Turbine Offshore Growth & Marine Policy", "line_graph", "Cumulative offshore wind capacity in five coastal nations (2015–2025)", "Advantages & Disadvantages", "Large-scale offshore wind farms near coastal fishing and tourism zones"),
    WritingSyllabusMock(49, "Household Recycling Rates & Municipal Incentives", "bar_chart", "Municipal waste recycling rates across six countries by material stream (2024)", "Problem & Solution", "Low recycling participation in high-rise apartment districts"),
    WritingSyllabusMock(50, "Global Higher Education Mobility & Brain Drain", "pie_chart", "Distribution of international postgraduate students by field of study (2015 vs 2025)", "Two-Part Question", "Why skilled professionals emigrate from developing nations and how origin countries can benefit"),
)


# Completely Separate 50-Set Band 8.5-9.0 Hard-Mode Academic Writing Practice Syllabus (0 Overlap with Full Mocks)
WRITING_PRACTICE_SYLLABUS_50: tuple[WritingSyllabusMock, ...] = (
    WritingSyllabusMock(1, "Maritime Container Rates & Algorithmic Pricing", "line_graph", "Quarterly trans-oceanic container freight indices across four corridors with 2028 projections (2018–2028)", "Opinion (Agree/Disagree)", "Prohibiting dynamic algorithmic surge pricing on essential public utilities and groceries"),
    WritingSyllabusMock(2, "Doctoral STEM Attrition & Open Peer Review", "bar_chart", "Five-year doctoral completion vs attrition rates across six academic faculties by gender cohort (2025)", "Discussion (Both Views)", "Replacing anonymous blind peer review with fully open signed scientific peer review"),
    WritingSyllabusMock(3, "Sovereign Wealth Allocations & Intergenerational Equity", "pie_chart", "Asset-class distribution of a national sovereign wealth fund (2008 vs 2026)", "Advantages & Disadvantages", "Mandating sovereign wealth funds to divest completely from extractive industries"),
    WritingSyllabusMock(4, "Semiconductor Fab Yields & Industrial Subsidies", "table", "Wafer yield, water intensity, cleanroom energy draw, and lead time across five fabrication hubs (2025)", "Problem & Solution", "Geopolitical fragility of concentrated advanced semiconductor manufacturing supply chains"),
    WritingSyllabusMock(5, "Green Ammonia Haber-Bosch & Maritime Fuels", "process", "Seven-stage electrolytic green ammonia synthesis and catalytic maritime bunkering cycle", "Two-Part Question", "Why heavy maritime shipping remains difficult to decarbonize and which policies accelerate adoption"),
    WritingSyllabusMock(6, "Tidal Estuary Barrage Map & Wetland Rights", "map_comparison", "Ecological and hydrological transformation of Dunmouth Tidal Estuary (1992 vs 2026)", "Opinion (Agree/Disagree)", "Granting legally enforceable personhood rights to threatened rivers and wetland ecosystems"),
    WritingSyllabusMock(7, "Antimicrobial Resistance Curves & Pharma Incentives", "line_graph", "Clinical resistance prevalence across four priority bacterial pathogens with 2030 forecast (2012–2030)", "Discussion (Both Views)", "Publicly owned pharmaceutical R&D consortia vs patent-protected private drug discovery for new antibiotics"),
    WritingSyllabusMock(8, "Grid Curtailment Outliers & Cross-Border Interconnectors", "bar_chart", "Annual solar and wind electricity curtailment rates across five national grids by season (2025)", "Advantages & Disadvantages", "Linking regional national power grids into single continental supergrids"),
    WritingSyllabusMock(9, "Hospital Emergency Triage Mix & Preventive Care", "pie_chart", "Root causes of non-critical emergency department admissions across urban hospitals (2010 vs 2026)", "Problem & Solution", "Severe overcrowding in public hospital emergency departments driven by primary-care bottlenecks"),
    WritingSyllabusMock(10, "Deep-Sea Cable Latency & Digital Sovereignty", "table", "Subsea fiber capacity, outage frequency, repair latency, and ownership share across five oceanic corridors (2025)", "Two-Part Question", "Why subsea communication cables are strategically vulnerable and how states should govern data sovereignty"),
    WritingSyllabusMock(11, "Direct Lithium Brine Refining & Mining Ethics", "process", "Seven-stage closed-loop geothermal brine ion-sieve extraction and lithium carbonate crystallization", "Opinion (Agree/Disagree)", "Requiring mandatory mineral-origin passports for every consumer battery sold internationally"),
    WritingSyllabusMock(12, "Alpine Glacier Resort Map & Mountain Economies", "map_comparison", "Conversion of Valcrest high-altitude ski basin into a four-season ecological resort (1988 vs 2026)", "Discussion (Both Views)", "Subsidizing artificial snowmaking for mountain economies vs transitioning to non-winter tourism"),
    WritingSyllabusMock(13, "Precision Fermentation Costs & Agricultural Heritage", "line_graph", "Unit production cost trajectories of four alternative protein platforms with 2032 projections (2018–2032)", "Advantages & Disadvantages", "Replacing extensive livestock pasturelands with bioreactors producing fermented dairy and meat proteins"),
    WritingSyllabusMock(14, "Civic Trust Demographics & Deliberative Assemblies", "bar_chart", "Public confidence in four democratic institutions across five age cohorts (2025)", "Problem & Solution", "Declining civic trust in national legislatures and whether citizens' assemblies restore legitimacy"),
    WritingSyllabusMock(15, "University Patent Revenue & Commercialization", "pie_chart", "Sources of research commercialization income at public universities (2005 vs 2026)", "Two-Part Question", "Why universities increasingly rely on corporate licensing revenue and how this alters academic freedom"),
    WritingSyllabusMock(16, "Desalination Brine Economics & Coastal Salinity", "table", "Energy intensity, potable cost, brine salinity, and recovery ratio across five desalination technologies (2025)", "Opinion (Agree/Disagree)", "Pricing municipal water on steep progressive tiers rather than flat universal household rates"),
    WritingSyllabusMock(17, "Enzymatic Textile Depolymerization & Fast Fashion", "process", "Seven-stage biological enzymatic separation of blended polyester-cotton waste into virgin yarn", "Discussion (Both Views)", "Taxing ultra-fast-fashion imports heavily vs investing in automated textile recycling infrastructure"),
    WritingSyllabusMock(18, "Floodplain Rewilding Basin Map & Insurance Risk", "map_comparison", "Controlled river-meander restoration of Ashvale agricultural floodplain (1995 vs 2026)", "Advantages & Disadvantages", "Ending state-subsidized flood insurance for properties built on recurrent river floodplains"),
    WritingSyllabusMock(19, "Autonomous Port Cranes & Dockworker Retraining", "line_graph", "Container throughput per crane-hour across four automated vs conventional ports with 2029 projection (2015–2029)", "Problem & Solution", "Workforce displacement in logistics hubs adopting fully autonomous port and warehouse robotics"),
    WritingSyllabusMock(20, "Clinical Trial Diversity & Global Bioethics", "bar_chart", "Representation of four demographic cohorts across Phase III clinical trials by disease area (2025)", "Two-Part Question", "Why clinical trials historically under-represent older and diverse populations and how regulators should respond"),
    WritingSyllabusMock(21, "Household Debt Instruments & Micro-Lending", "pie_chart", "Composition of unsecured consumer debt among adults aged 20–35 (2012 vs 2026)", "Opinion (Agree/Disagree)", "Banning buy-now-pay-later credit plans for discretionary retail purchases"),
    WritingSyllabusMock(22, "High-Speed Rail Energy Metrics & Aviation", "table", "Passenger-km energy use, punctuality, capital cost per km, and load factor across five rail networks (2025)", "Discussion (Both Views)", "Investing public funds in flagship high-speed intercity rail vs upgrading local commuter bus and regional lines"),
    WritingSyllabusMock(23, "Mycelium Bio-Composite Manufacturing & Insulation", "process", "Seven-stage agricultural husk inoculation, mycelium growth molding, and thermal curing for building panels", "Advantages & Disadvantages", "Mandating bio-based timber and mycelium materials in new municipal building codes"),
    WritingSyllabusMock(24, "Former Coal Pit Eco-Park Map & Post-Industrial Regions", "map_comparison", "Reclamation of Blackridge opencast coal basin into a solar lake and heritage trail (1990 vs 2026)", "Problem & Solution", "Persistent regional inequality in former coal and steel towns after industrial closure"),
    WritingSyllabusMock(25, "Soil Organic Carbon Curves & Regenerative Farming", "line_graph", "Topsoil organic carbon accumulation across four tillage and cover-crop regimes with 2035 projection (2015–2035)", "Two-Part Question", "Why farmers hesitate to adopt regenerative agriculture and whether carbon-credit markets solve the gap"),
    WritingSyllabusMock(26, "Rural Tele-Specialist Wait Times & Health Equity", "bar_chart", "Median specialist consultation wait days across five medical fields in metro vs remote clinics (2025)", "Opinion (Agree/Disagree)", "Requiring publicly funded medical graduates to serve three years in underserved rural regions"),
    WritingSyllabusMock(27, "Municipal Water Loss Breakdown & Smart Metering", "pie_chart", "Sources of non-revenue municipal water loss before and after acoustic pipe-sensor deployment (2014 vs 2026)", "Discussion (Both Views)", "Universal smart-meter monitoring of household utilities vs resident privacy concerns"),
    WritingSyllabusMock(28, "Orbital Debris Density & Satellite Licensing", "table", "Tracked objects, collision avoidance maneuvers, altitude band, and deorbit compliance across five orbital shells (2025)", "Advantages & Disadvantages", "Rapid deployment of mega-constellations of low-Earth-orbit broadband satellites"),
    WritingSyllabusMock(29, "Plasma Gasification Waste-to-Hydrogen & Landfills", "process", "Seven-stage plasma-arc municipal refuse gasification, syngas scrubbing, and hydrogen purification", "Problem & Solution", "Toxic leachate and methane leakage from aging unlined municipal landfills"),
    WritingSyllabusMock(30, "Historic Quarry Botanical Dome Map & Civic Land", "map_comparison", "Transformation of Redstone limestone quarry into a tiered botanical conservatory and amphitheater (1994 vs 2026)", "Two-Part Question", "Why cities struggle to fund maintenance of flagship civic architecture and how public spaces stay inclusive"),
    WritingSyllabusMock(31, "Microplastic River Fluxes & Stormwater Filtration", "line_graph", "Seasonal microplastic particle concentrations across four urban watershed sampling stations with 2030 forecast (2016–2030)", "Opinion (Agree/Disagree)", "Holding tire and textile manufacturers financially liable for municipal stormwater filtration upgrades"),
    WritingSyllabusMock(32, "Bilingual Cognitive Benchmarks & Early Curriculum", "bar_chart", "Standardized executive-function and literacy percentiles across four language-immersion school models (2025)", "Discussion (Both Views)", "Mandatory dual-language immersion from primary school vs prioritizing core STEM and native literacy"),
    WritingSyllabusMock(33, "Museum Acquisition Funding & Cultural Repatriation", "pie_chart", "Funding breakdown of major national museum operating budgets (2005 vs 2026)", "Advantages & Disadvantages", "Accepting corporate philanthropic sponsorships to fund public arts and museum institutions"),
    WritingSyllabusMock(34, "District Heating Networks & Building Retrofits", "table", "Heat-loss ratio, upfront retrofit cost, payback years, and CO2 cut across five urban heating systems (2025)", "Problem & Solution", "Slow thermal-insulation retrofit rates in privately rented historic urban apartments"),
    WritingSyllabusMock(35, "Electrochemical Direct Ocean Carbon Removal", "process", "Seven-stage seawater acidification, vacuum CO2 stripping, mineral alkalinity restoration, and outfall monitoring", "Two-Part Question", "Why marine carbon-removal technologies remain controversial and what governance standards are required"),
    WritingSyllabusMock(36, "Suburban Mall Transit Village Map & Zoning Reform", "map_comparison", "Redevelopment of Crestview enclosed shopping mall and car parks into a transit-oriented village (2002 vs 2026)", "Opinion (Agree/Disagree)", "Abolishing single-family residential zoning near rail stations to expand housing supply"),
    WritingSyllabusMock(37, "Open-Source Software Maintainer Burnout & Digital Commons", "line_graph", "Critical security-patch response times across four open-source infrastructure ecosystems with 2029 projection (2017–2029)", "Discussion (Both Views)", "Governments directly funding critical open-source software maintainers vs leaving stewardship to tech firms"),
    WritingSyllabusMock(38, "Vocational Apprenticeship Earnings & University Prestige", "bar_chart", "Median cumulative ten-year net earnings of four vocational trades vs four bachelor degrees (2025)", "Advantages & Disadvantages", "Encouraging half of secondary-school leavers into paid technical apprenticeships rather than universities"),
    WritingSyllabusMock(39, "Global Cold-Chain Spoilage Mix & Rural Storage", "pie_chart", "Post-harvest perishable food losses by supply-chain stage in low- vs high-cold-chain regions (2025)", "Problem & Solution", "Severe post-harvest agricultural spoilage in tropical regions lacking reliable rural cold storage"),
    WritingSyllabusMock(40, "Grid-Forming Inverter Performance & Blackout Resilience", "table", "Inertia response time, fault ride-through, capital cost, and lifespan across five grid-stabilization assets (2025)", "Two-Part Question", "Why aging electricity transmission grids face rising blackout risk and who should bear modernization costs"),
    WritingSyllabusMock(41, "Bioremediation of Petroleum Soils & Brownfield Sites", "process", "Seven-stage hydrocarbon-degrading microbial bio-pile treatment, aeration, leachate capture, and soil certification", "Opinion (Agree/Disagree)", "Prioritizing brownfield industrial soil remediation over greenfield suburban development regardless of cost"),
    WritingSyllabusMock(42, "Canal Wharf Cultural Quarter Map & Gentrification", "map_comparison", "Regeneration of Lockbridge industrial canal basin into artisan studios and housing (1996 vs 2026)", "Discussion (Both Views)", "Urban waterfront regeneration reviving local economies vs displacing long-standing working-class residents"),
    WritingSyllabusMock(43, "Synthetic Biology Enzyme Costs & Bio-Manufacturing", "line_graph", "DNA synthesis error rates and per-kilobase costs across four sequencing platforms with 2030 forecast (2016–2030)", "Advantages & Disadvantages", "Decentralizing desktop biological synthesis equipment to university and community laboratories"),
    WritingSyllabusMock(44, "Older-Worker Retraining Outcomes & Longevity Economies", "bar_chart", "Twelve-month job-placement rates across five mid-career retraining tracks for workers aged 50–64 (2025)", "Problem & Solution", "Age discrimination against experienced professionals seeking mid-career transitions in technology sectors"),
    WritingSyllabusMock(45, "Disaster Relief Financing Mix & Parametric Insurance", "pie_chart", "Composition of climate-disaster recovery funding across developing island states (2010 vs 2026)", "Two-Part Question", "Why post-disaster aid often arrives too slowly and whether parametric insurance fills the resilience gap"),
    WritingSyllabusMock(46, "Urban Tree Canopy Microclimates & Heatwaves", "table", "Peak surface temperature drop, stormwater interception, maintenance cost, and survival rate across five urban cooling strategies (2025)", "Opinion (Agree/Disagree)", "Mandating green roofs and shaded tree canopies on every new commercial building in hot cities"),
    WritingSyllabusMock(47, "Closed-Loop Phosphorus Recovery & Eutrophication", "process", "Seven-stage struvite crystallization from agricultural runoff and wastewater into slow-release mineral fertilizer", "Discussion (Both Views)", "Strict statutory caps on synthetic agricultural fertilizers vs voluntary precision-agronomy incentives"),
    WritingSyllabusMock(48, "Decommissioned Airfield Solar Campus Map & Land Use", "map_comparison", "Conversion of Heathfield military airfield runways into a clean-tech test campus and meadow (1993 vs 2026)", "Advantages & Disadvantages", "Reclaiming decommissioned military and industrial tracts for utility-scale solar and battery parks"),
    WritingSyllabusMock(49, "Journalist Newsroom Employment & Local Democracy", "line_graph", "Full-time local investigative journalist staffing across four media formats with 2030 forecast (2012–2030)", "Problem & Solution", "Collapse of independent local newspapers creating civic news deserts in regional municipalities"),
    WritingSyllabusMock(50, "Cross-Border Academic Co-Authorship & Research Ethics", "bar_chart", "International co-authored publication share and citation impact across six research disciplines (2015 vs 2025)", "Two-Part Question", "Why cross-border scientific collaboration accelerates breakthroughs and how nations balance openness with security"),
)


def _slugify(text: str) -> str:
    clean = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return clean[:52] or "writing-topic"


def _visual_schema_instructions(visual_type: str, *, is_hard: bool = False) -> str:
    if visual_type == "line_graph":
        if is_hard:
            return (
                'chart_data_json MUST be: {"type":"line_graph","caption":"...","unit":"% or unit",'
                '"x_labels":["2018","2020","2022","2024","2026","2028 (proj.)"],'
                '"series":[{"name":"Series A","values":[...]},{"name":"Series B","values":[...]},{"name":"Series C","values":[...]}]}'
                " (HARD-MODE: >= 5 x_labels including a projected future period, >= 3 numeric series with at least one clear crossover & divergence)."
            )
        return (
            'chart_data_json MUST be: {"type":"line_graph","caption":"...","unit":"% or unit",'
            '"x_labels":["2010","2015","2020","2025"],'
            '"series":[{"name":"Series A","values":[12,18,26,34]},{"name":"Series B","values":[45,40,35,29]}]}'
            " (>= 3 x_labels, >= 2 numeric series matching x_labels length)."
        )
    if visual_type == "bar_chart":
        if is_hard:
            return (
                'chart_data_json MUST be: {"type":"bar_chart","caption":"...","unit":"unit",'
                '"categories":["Cat A","Cat B","Cat C","Cat D","Cat E"],'
                '"series":[{"name":"Cohort 1","values":[...]},{"name":"Cohort 2","values":[...]}]}'
                " (HARD-MODE: >= 4 categories, >= 2 grouped numeric series with a striking outlier and rank reversal)."
            )
        return (
            'chart_data_json MUST be: {"type":"bar_chart","caption":"...","unit":"unit",'
            '"categories":["Cat A","Cat B","Cat C","Cat D"],'
            '"series":[{"name":"2015","values":[10,20,30,40]},{"name":"2025","values":[15,28,36,48]}]}'
            " (>= 3 categories, >= 2 numeric series matching categories length)."
        )
    if visual_type == "pie_chart":
        return (
            'chart_data_json MUST be: {"type":"pie_chart","caption":"...",'
            '"charts":[{"title":"Period 1","slices":[{"label":"A","value":40},{"label":"B","value":30},{"label":"C","value":18},{"label":"D","value":12}]},'
            '{"title":"Period 2","slices":[{"label":"A","value":26},{"label":"B","value":38},{"label":"C","value":22},{"label":"D","value":14}]}]}'
            " (2 dual-period pie charts, each with >= 4 slices whose positive numeric values sum to EXACTLY 100)."
        )
    if visual_type == "table":
        return (
            'chart_data_json MUST be: {"type":"table","caption":"...",'
            '"columns":["Entity","Col 2","Col 3","Col 4","Col 5"],'
            '"rows":[["Row 1","12%","24%","36%","1.4"],["Row 2","18%","22%","29%","2.1"],["Row 3","9%","15%","31%","0.9"],["Row 4","25%","28%","33%","3.0"]]}'
            " (>= 4 columns, >= 4 rows, exact matching column widths with clear multi-dimensional trade-offs)."
        )
    if visual_type == "process":
        stage_req = "6 to 8 detailed sequential stages including a recycling/branching or quality-control feedback step" if is_hard else "5 to 7 detailed sequential stages"
        return (
            'chart_data_json MUST be: {"type":"process","caption":"...","is_cycle":false,'
            '"steps":["1. Stage Name: concise factual mechanism...", "2. ..."]}'
            f" ({stage_req})."
        )
    if visual_type == "map_comparison":
        zone_req = "5 to 6 distinct spatial zones" if is_hard else "5 distinct spatial zones"
        return (
            'chart_data_json MUST be: {"type":"map_comparison","caption":"...",'
            '"before_year":"1995","after_year":"2026",'
            '"zones":[{"position":"North Sector","before":"Old use","after":"New use","x":50,"y":18,'
            '"category_before":"industrial","category_after":"green"}]}'
            f" ({zone_req} with x,y in 15..85 and categories from industrial|residential|green|water|commercial|transport|academic)."
        )
    raise ValueError(f"Unsupported visual_type: {visual_type}")


def _build_llm_prompt(
    bp: WritingSyllabusMock,
    wb_context: dict[str, Any] | None,
    *,
    pool_type: str = "full_mock",
    difficulty_tier: str = "standard",
) -> str:
    is_practice = pool_type == "practice_bank"
    is_hard = difficulty_tier == "hard_band9"
    set_slug = f"writing-hard-practice-{bp.number:02d}" if is_practice else f"writing-academic-mock-{bp.number:02d}"
    set_title = (
        f"Hard Practice Writing {bp.number:02d}: {bp.short_title}"
        if is_practice
        else f"Academic Writing Mock {bp.number:02d}: {bp.short_title}"
    )
    t1_prefix = f"t1-p{bp.number:02d}-" if is_practice else f"t1-m{bp.number:02d}-"
    t2_prefix = f"t2-p{bp.number:02d}-" if is_practice else f"t2-m{bp.number:02d}-"

    wb_block = ""
    if wb_context:
        wb_block = (
            "\nGROUNDING DATA (World Bank Open Data — incorporate these real numbers accurately into Task 1):\n"
            f"Caption: {wb_context.get('caption')}\n"
            f"Columns: {json.dumps(wb_context.get('columns'))}\n"
            f"Rows: {json.dumps(wb_context.get('rows'))}\n"
            f"Source: {wb_context.get('attribution')}\n"
        )

    hard_clause = (
        "BAND 8.5-9.0 STRESS-TEST CALIBRATION: Design dense, non-trivial data patterns (multi-series crossovers, "
        "projected forecasts, demographic outliers, or multi-stage feedback branches) and a nuanced 2026 Task 2 "
        "prompt demanding concession, structural trade-offs, and precision (zero clichés)."
        if is_hard
        else "Official Cambridge 2026 CD-IELTS Academic difficulty."
    )

    return f"""You are an Official Cambridge 2026 Computer-Delivered IELTS Academic Writing Assessment Author.
Create ONE complete paired Academic Writing Set (#{bp.number:02d}, pool={pool_type}, difficulty={difficulty_tier}) as a single valid JSON object (no markdown fences).
{hard_clause}

SPECIFICATION:
- Set Number: {bp.number}
- Set Slug: {set_slug}
- Set Title: {set_title}
- Pool Type: {pool_type}
- Difficulty Tier: {difficulty_tier}
- Task 1 Visual Type (MANDATORY): {bp.task1_visual_type}
- Task 1 Topic: {bp.task1_topic}
- Task 2 Category (MANDATORY exact string): {bp.task2_category}
- Task 2 Topic: {bp.task2_topic}
{wb_block}
TASK 1 VISUAL SCHEMA REQUIREMENT:
{_visual_schema_instructions(bp.task1_visual_type, is_hard=is_hard)}

STRICT CAMBRIDGE AUTHENTICITY RULES:
1. ZERO placeholders (no TODO, TBD, lorem ipsum, "..."), ZERO <img> tags or image URLs.
2. Task 1 numeric charts/tables MUST display realistic trends, notable anomalies, and comparative crossovers worth summarizing (no flat/identical series).
3. Task 1 prompt_text MUST end with "Summarize the information by selecting and reporting the main features, and make comparisons where relevant.\\n\\nWrite at least 150 words."
4. Task 2 prompt_text MUST present a nuanced 2026 academic debate (zero generic clichés), match the exact official IELTS phrasing for "{bp.task2_category}", and end with "\\n\\nWrite at least 250 words."
5. Task 1 slug must start with "{t1_prefix}" and Task 2 slug must start with "{t2_prefix}".
6. Return ONLY JSON matching this exact top-level structure:
{{
  "mock_number": {bp.number},
  "slug": "{set_slug}",
  "title": "{set_title}",
  "exam_track": "Academic",
  "pool_type": "{pool_type}",
  "difficulty_tier": "{difficulty_tier}",
  "duration_minutes": 60,
  "task1": {{
    "slug": "{t1_prefix}{_slugify(bp.task1_topic)[:28]}",
    "task_type": "TASK_1",
    "exam_track": "Academic",
    "pool_type": "{pool_type}",
    "difficulty_tier": "{difficulty_tier}",
    "category": "{bp.task1_visual_type.replace('_', ' ').title()}",
    "title": "...",
    "prompt_text": "...",
    "chart_data_json": {{ ... }},
    "min_words": 150,
    "recommended_minutes": 20
  }},
  "task2": {{
    "slug": "{t2_prefix}{_slugify(bp.task2_topic)[:28]}",
    "task_type": "TASK_2",
    "exam_track": "Academic",
    "pool_type": "{pool_type}",
    "difficulty_tier": "{difficulty_tier}",
    "category": "{bp.task2_category}",
    "title": "...",
    "prompt_text": "...",
    "chart_data_json": null,
    "min_words": 250,
    "recommended_minutes": 40
  }}
}}"""


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("LLM response did not contain a JSON object")
    return json.loads(cleaned[start : end + 1])


async def generate_single_writing_mock(
    bp: WritingSyllabusMock,
    *,
    llm_call: Any,
    ground_worldbank: bool = False,
    max_retries: int = 2,
    existing_titles: set[str] | None = None,
    existing_prompts: set[str] | None = None,
    pool_type: str = "full_mock",
    difficulty_tier: str = "standard",
) -> dict[str, Any]:
    """Generate and strictly validate one paired Academic Writing set with 429 backoff, cross-pool dedup & auto-retry."""
    wb_context: dict[str, Any] | None = None
    if ground_worldbank and bp.task1_visual_type in {"line_graph", "bar_chart", "table"}:
        try:
            wb_context = await fetch_world_bank_dataset(bp.worldbank_query or bp.task1_topic)
        except OpenSourceFetchError:
            wb_context = None

    is_practice = pool_type == "practice_bank"
    set_slug = f"writing-hard-practice-{bp.number:02d}" if is_practice else f"writing-academic-mock-{bp.number:02d}"
    last_errors: list[str] = []
    prompt = _build_llm_prompt(bp, wb_context, pool_type=pool_type, difficulty_tier=difficulty_tier)

    for attempt in range(1, max_retries + 2):
        retry_note = ""
        if last_errors:
            retry_note = (
                "\n\nPREVIOUS ATTEMPT FAILED VALIDATION — FIX ALL ISSUES:\n- "
                + "\n- ".join(last_errors[:8])
            )
        raw_out = await call_with_rate_limit_backoff(
            lambda: llm_call(prompt + retry_note),
            label=f"Writing {pool_type} {bp.number:02d}",
        )
        parsed = raw_out if isinstance(raw_out, dict) else _extract_json_object(str(raw_out))

        # Enforce structural invariants cleanly
        parsed["mock_number"] = bp.number
        parsed["slug"] = set_slug
        parsed["exam_track"] = "Academic"
        parsed["pool_type"] = pool_type
        parsed["difficulty_tier"] = difficulty_tier
        parsed["duration_minutes"] = 60
        if isinstance(parsed.get("task1"), dict):
            parsed["task1"]["task_type"] = "TASK_1"
            parsed["task1"]["exam_track"] = "Academic"
            parsed["task1"]["pool_type"] = pool_type
            parsed["task1"]["difficulty_tier"] = difficulty_tier
            parsed["task1"]["min_words"] = 150
            parsed["task1"]["recommended_minutes"] = 20
        if isinstance(parsed.get("task2"), dict):
            parsed["task2"]["task_type"] = "TASK_2"
            parsed["task2"]["exam_track"] = "Academic"
            parsed["task2"]["pool_type"] = pool_type
            parsed["task2"]["difficulty_tier"] = difficulty_tier
            parsed["task2"]["category"] = bp.task2_category
            parsed["task2"]["min_words"] = 250
            parsed["task2"]["recommended_minutes"] = 40
            parsed["task2"]["chart_data_json"] = None

        errs = validate_writing_mock(parsed)
        actual_vtype = (
            str(((parsed.get("task1") or {}).get("chart_data_json") or {}).get("type", "")).strip().lower()
        )
        if actual_vtype != bp.task1_visual_type:
            errs.append(f"Expected Task 1 visual type '{bp.task1_visual_type}', got '{actual_vtype}'")
        if not errs:
            errs.extend(
                check_writing_numeric_authenticity(
                    (parsed.get("task1") or {}).get("chart_data_json") or {},
                    ctx=f"{set_slug}.task1",
                )
            )
        if not errs and (existing_titles or existing_prompts):
            for key in ("task1", "task2"):
                it = parsed.get(key) or {}
                t_norm = str(it.get("title", "")).strip().lower()
                p_norm = str(it.get("prompt_text", "")).strip().lower()
                if existing_titles and t_norm in existing_titles:
                    errs.append(f"{key}: title duplicates an existing Writing set ('{it.get('title')}')")
                if existing_prompts and p_norm in existing_prompts:
                    errs.append(f"{key}: prompt_text duplicates an existing Writing set")
        if not errs:
            if wb_context:
                parsed["source_attribution"] = wb_context.get("attribution")
                parsed["source_url"] = wb_context.get("url")
            return parsed
        last_errors = errs

    raise ValueError(
        f"{set_slug} failed validation after {max_retries + 1} attempts: {'; '.join(last_errors[:5])}"
    )


def sync_writing_shards_to_databases() -> dict[str, int]:
    """Sync all validated Writing shards into both `ielts_prep.db` and `question_bank.db`."""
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
            "writing_prompts_app_db": db.query(WritingPrompt).count(),
            "writing_prompts_qb": len(store.list_items("writing")["writing"]),
        }
    finally:
        db.close()


def _verify_syllabus_invariants(syllabus: tuple[WritingSyllabusMock, ...] = WRITING_SYLLABUS_50) -> None:
    if len(syllabus) != 50:
        raise ValueError(f"Expected 50 syllabus sets, got {len(syllabus)}")
    nums = [b.number for b in syllabus]
    if nums != list(range(1, 51)):
        raise ValueError("Syllabus numbers must be sequential 1..50")
    titles = [b.short_title.lower() for b in syllabus]
    if len(set(titles)) != 50:
        raise ValueError("Duplicate short titles detected in Writing syllabus")
    for bp in syllabus:
        if bp.task1_visual_type not in VALID_TASK1_VISUAL_TYPES:
            raise ValueError(f"Set {bp.number:02d}: invalid visual type {bp.task1_visual_type}")
        if bp.task2_category not in VALID_TASK2_CATEGORIES:
            raise ValueError(f"Set {bp.number:02d}: invalid task2 category {bp.task2_category}")
    # Verify strict zero short-title overlap between Full Mock and Practice Bank syllabi
    full_titles = {b.short_title.lower() for b in WRITING_SYLLABUS_50}
    prac_titles = {b.short_title.lower() for b in WRITING_PRACTICE_SYLLABUS_50}
    overlap = full_titles & prac_titles
    if overlap:
        raise ValueError(f"Cross-pool syllabus title overlap detected: {sorted(overlap)}")


async def _run_cli(args: argparse.Namespace) -> int:
    pool_type = args.pool
    is_practice = pool_type == "practice_bank"
    difficulty_tier = args.difficulty or ("hard_band9" if is_practice else "standard")
    syllabus = WRITING_PRACTICE_SYLLABUS_50 if is_practice else WRITING_SYLLABUS_50
    target_dir = WRITING_PRACTICE_DIR if is_practice else WRITING_MOCKS_DIR
    other_dir = WRITING_MOCKS_DIR if is_practice else WRITING_PRACTICE_DIR
    file_prefix = "practice" if is_practice else "mock"
    item_label = "Hard Practice" if is_practice else "Mock"

    _verify_syllabus_invariants(syllabus)
    start_num = args.start if args.start is not None else (1 if is_practice else 16)
    selected = [b for b in syllabus if start_num <= b.number <= args.end]
    if not selected:
        print(f"No blueprints matched range {start_num}..{args.end}.")
        return 1

    if args.dry_run:
        vis_counts: dict[str, int] = {}
        cat_counts: dict[str, int] = {}
        existing = 0
        print(f"\nPool: {pool_type} | Difficulty: {difficulty_tier} | Dir: {target_dir}")
        for bp in selected:
            vis_counts[bp.task1_visual_type] = vis_counts.get(bp.task1_visual_type, 0) + 1
            cat_counts[bp.task2_category] = cat_counts.get(bp.task2_category, 0) + 1
            shard_path = target_dir / f"{file_prefix}_{bp.number:02d}.json"
            status = "EXISTS" if shard_path.exists() else "PENDING"
            if shard_path.exists():
                existing += 1
            print(
                f"{item_label} {bp.number:02d} [{status:7}] | T1:{bp.task1_visual_type:14} | T2:{bp.task2_category:26} | {bp.short_title}"
            )
        print(f"\nSummary: {len(selected)} blueprints ({existing} existing on disk, {len(selected) - existing} pending)")
        print(f"Visual distribution: {json.dumps(vis_counts, sort_keys=True)}")
        print(f"Task 2 distribution: {json.dumps(cat_counts, sort_keys=True)}")
        return 0

    if args.provider:
        factory = get_llm_factory()
        resolved = factory.resolve(
            provider_override=args.provider,
            model_override=args.model or None,
        )
        print(f"Using explicit AI provider: {resolved.provider_label} ({resolved.model})", flush=True)

        async def _llm_call(prompt_text: str) -> dict[str, Any]:
            return await resolved.adapter.generate_json(
                model=resolved.model,
                system_prompt="You are a strict Cambridge IELTS Academic Writing Assessment Author. Return only valid JSON.",
                user_prompt=prompt_text,
            )
    else:
        from app.infrastructure.llm_factory import get_dynamic_grader

        grader = get_dynamic_grader()
        target = grader.current_target(model_override=args.model or None)
        print(
            f"Using active AI provider with Zero-Cost Auto-Failover: {target.provider_label} ({target.model})",
            flush=True,
        )

        async def _llm_call(prompt_text: str) -> dict[str, Any]:
            data, _meta = await grader.generate_json_with_meta(
                model=target.model,
                system_prompt="You are a strict Cambridge IELTS Academic Writing Assessment Author. Return only valid JSON.",
                user_prompt=prompt_text,
            )
            return data

    target_dir.mkdir(parents=True, exist_ok=True)
    existing_titles, existing_prompts = collect_existing_writing_fingerprints(
        target_dir,
        extra_dirs=(other_dir,),
    )
    generated = 0
    skipped = 0
    failed = 0
    for bp in selected:
        out_path = target_dir / f"{file_prefix}_{bp.number:02d}.json"
        if out_path.exists() and not args.overwrite:
            print(f"{item_label} {bp.number:02d}: SKIP (already exists at {out_path.name}; use --overwrite to regenerate)", flush=True)
            skipped += 1
            continue
        print(f"{item_label} {bp.number:02d}: Generating ({bp.task1_visual_type} + {bp.task2_category}, {difficulty_tier})...", flush=True)
        try:
            mock_obj = await generate_single_writing_mock(
                bp,
                llm_call=_llm_call,
                ground_worldbank=args.ground_worldbank,
                max_retries=args.retries,
                existing_titles=existing_titles,
                existing_prompts=existing_prompts,
                pool_type=pool_type,
                difficulty_tier=difficulty_tier,
            )
            tmp_path = out_path.with_suffix(".json.tmp")
            tmp_path.write_text(json.dumps(mock_obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            tmp_path.replace(out_path)
            for k in ("task1", "task2"):
                existing_titles.add(str(mock_obj[k]["title"]).strip().lower())
                existing_prompts.add(str(mock_obj[k]["prompt_text"]).strip().lower())
            generated += 1
            print(f"{item_label} {bp.number:02d}: SAVED & VALIDATED -> {out_path.name}", flush=True)
            if not args.no_sync:
                sync_writing_shards_to_databases()
        except Exception as exc:
            failed += 1
            print(f"{item_label} {bp.number:02d}: FAIL ({exc})", flush=True)
            if not args.continue_on_error:
                break

    if generated > 0 and not args.no_sync:
        summary = sync_writing_shards_to_databases()
        print(f"Synced Writing shards into SQLite databases: {summary}", flush=True)
    print(f"Finished writing ({pool_type}): generated={generated}, skipped={skipped}, failed={failed}", flush=True)
    return 0 if failed == 0 else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Resumable Dual-Pool 2026 CD-IELTS Academic Writing Generator (50 Full Mocks + 50 Hard Practice).")
    parser.add_argument(
        "--pool",
        choices=("full_mock", "practice_bank"),
        default="full_mock",
        help="Target pool: 'full_mock' (data/mocks/writing) or 'practice_bank' (data/practice/writing)",
    )
    parser.add_argument(
        "--difficulty",
        choices=("standard", "hard_band9"),
        default="",
        help="Difficulty calibration (default: 'hard_band9' for practice_bank, 'standard' for full_mock)",
    )
    parser.add_argument("--start", type=int, default=None, help="First set number (1..50)")
    parser.add_argument("--end", type=int, default=50, help="Last set number (1..50, default 50)")
    parser.add_argument("--dry-run", action="store_true", help="Print syllabus plan and coverage without calling LLM")
    parser.add_argument("--ground-worldbank", action="store_true", help="Fetch real World Bank Open Data for numeric Task 1 charts")
    parser.add_argument("--provider", type=str, default="", help="Override AI provider (gemini|groq|openrouter|ollama)")
    parser.add_argument("--model", type=str, default="", help="Override AI model name")
    parser.add_argument("--retries", type=int, default=2, help="Validation auto-retry count per set (default 2)")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing shard files")
    parser.add_argument("--continue-on-error", action="store_true", help="Continue to next set if one fails")
    parser.add_argument("--no-sync", action="store_true", help="Skip SQLite database sync after generation")
    args = parser.parse_args(argv)
    return asyncio.run(_run_cli(args))


if __name__ == "__main__":
    raise SystemExit(main())
