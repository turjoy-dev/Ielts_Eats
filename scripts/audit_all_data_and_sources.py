"""Agent 01 Master Data & Online Source Authentication Audit Script.

Audits ALL 3 live SQLite databases (data/ielts_prep.db, data/question_bank.db, data/vocab.db),
static content banks, cross-DB mock_exam_bundles integrity, open-source fetchers (Wikipedia,
arXiv, World Bank), and AI provider authentication & secret-leak guards.

Exits with code 0 ONLY if every dataset and authentication check passes with zero errors.
"""

from __future__ import annotations

import asyncio
import json
import re
import sqlite3
import sys
import tempfile
from pathlib import Path
from typing import Any

import httpx

ROOT_DIR = Path(__file__).resolve().parents[1]
API_DIR = ROOT_DIR / "apps" / "api"
DATA_DIR = ROOT_DIR / "data"

if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from app.application.ports import (  # noqa: E402
    AIProviderAuthError,
    AIProviderRateLimitError,
    AIProviderUnavailableError,
)
from app.domain.grading import normalize_answer  # noqa: E402
from app.infrastructure.content.listening_bank import LISTENING_BANK  # noqa: E402
from app.infrastructure.content.reading_bank import READING_BANK  # noqa: E402
from app.infrastructure.content.speaking_bank import SPEAKING_BANK  # noqa: E402
from app.infrastructure.content.writing_bank import WRITING_BANK  # noqa: E402
from app.infrastructure.gemini_adapter import GeminiGraderAdapter  # noqa: E402
from app.infrastructure.llm_factory import AISettingsStore  # noqa: E402
from app.infrastructure.ollama_adapter import OllamaGraderAdapter  # noqa: E402
from app.infrastructure.open_sources import (  # noqa: E402
    USER_AGENT,
    OpenSourceFetchError,
    fetch_arxiv_abstracts,
    fetch_wikipedia_article,
    fetch_world_bank_dataset,
)
from app.infrastructure.openai_compat_adapter import OpenAICompatGraderAdapter  # noqa: E402

PLACEHOLDER_RE = re.compile(r"\b(TODO|TBD|FIXME|lorem ipsum|placeholder)\b|\.\.\.\s*$", re.IGNORECASE)
BANGLA_RE = re.compile(r"[\u0980-\u09FF]")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
WORD_LIMIT_RE = re.compile(
    r"(ONE WORD|TWO WORDS|THREE WORDS|NO MORE THAN|A NUMBER|ONE NUMBER|ONE LETTER|LETTERS|DIGITS)",
    re.IGNORECASE,
)


def _has_placeholder(text: str) -> bool:
    return bool(PLACEHOLDER_RE.search(text or ""))


def _audit_reading(ap: sqlite3.Connection) -> tuple[int, list[str]]:
    errors: list[str] = []
    rows = ap.execute("SELECT id, slug, title, passages_json FROM reading_tests ORDER BY id").fetchall()
    if len(rows) < len(READING_BANK):
        errors.append(f"ielts_prep.db has {len(rows)} reading_tests, expected >= {len(READING_BANK)}")

    total_questions = 0
    for row_id, slug, title, p_json in rows:
        passages = json.loads(p_json)
        if not passages:
            errors.append(f"Reading test {row_id} ({slug}) has no passages")
            continue
        q_numbers: list[int] = []
        seen_prompts: set[str] = set()
        for p in passages:
            paragraphs = p.get("paragraphs") or []
            labels = [str(par.get("label", "")).strip() for par in paragraphs]
            if slug == "academic-full-mock-01" and len(labels) < 6:
                errors.append(f"Reading {slug} passage {p.get('id')} has <6 paragraphs (labels={labels})")
            full_text = " ".join(str(par.get("text", "")) for par in paragraphs)
            norm_text = normalize_answer(full_text)
            if _has_placeholder(full_text):
                errors.append(f"Reading {slug} passage {p.get('id')} contains placeholder text")

            for q in p.get("questions", []):
                total_questions += 1
                num = q.get("number")
                q_numbers.append(num)
                prompt = str(q.get("prompt", "")).strip()
                qtype = str(q.get("type", "")).strip()
                accepted = q.get("accepted_answers") or []
                expl = str(q.get("explanation", "")).strip()

                if not prompt or _has_placeholder(prompt):
                    errors.append(f"Reading {slug} Q{num}: empty or placeholder prompt")
                pkey = f"{p.get('id')}:{prompt.lower()}"
                if pkey in seen_prompts:
                    errors.append(f"Reading {slug} Q{num}: duplicate prompt")
                seen_prompts.add(pkey)

                if not accepted or any(not str(a).strip() for a in accepted):
                    errors.append(f"Reading {slug} Q{num}: empty accepted_answers")
                if not expl or _has_placeholder(expl) or "paragraph" not in expl.lower():
                    errors.append(f"Reading {slug} Q{num}: explanation missing paragraph reference")
                if qtype == "FILL_BLANK":
                    low_text = full_text.lower()
                    if not any(
                        str(a).strip().lower() in low_text or normalize_answer(str(a)) in norm_text
                        for a in accepted
                    ):
                        errors.append(
                            f"Reading {slug} Q{num}: FILL_BLANK answer {accepted} not verbatim in passage"
                        )
        expected_seq = list(range(1, len(q_numbers) + 1))
        if q_numbers != expected_seq:
            errors.append(f"Reading {slug}: question numbers {q_numbers[:5]}.. != 1..{len(q_numbers)}")
    return total_questions, errors


def _audit_listening(ap: sqlite3.Connection) -> tuple[int, list[str]]:
    errors: list[str] = []
    rows = ap.execute("SELECT id, slug, title, sections_json FROM listening_tests ORDER BY id").fetchall()
    if len(rows) < len(LISTENING_BANK):
        errors.append(f"ielts_prep.db has {len(rows)} listening_tests, expected >= {len(LISTENING_BANK)}")

    total_questions = 0
    for row_id, slug, title, s_json in rows:
        sections = json.loads(s_json)
        if slug == "listening-full-mock-01" and len(sections) != 4:
            errors.append(f"Listening {slug}: expected 4 sections, got {len(sections)}")
        q_numbers: list[int] = []
        seen_prompts: set[str] = set()
        for sec in sections:
            turns = sec.get("script_turns") or []
            if len(turns) < 3:
                errors.append(f"Listening {slug} Section {sec.get('part')}: <3 script turns")
            transcript = " ".join(str(t.get("text", "")) for t in turns)
            norm_transcript = normalize_answer(transcript)
            if _has_placeholder(transcript):
                errors.append(f"Listening {slug} Section {sec.get('part')}: placeholder in transcript")

            for q in sec.get("questions", []):
                total_questions += 1
                num = q.get("number")
                q_numbers.append(num)
                prompt = str(q.get("prompt", "")).strip()
                qtype = str(q.get("type", "")).strip()
                accepted = q.get("accepted_answers") or []
                expl = str(q.get("explanation", "")).strip()

                if not prompt or _has_placeholder(prompt):
                    errors.append(f"Listening {slug} Q{num}: empty or placeholder prompt")
                pkey = f"{sec.get('part')}:{prompt.lower()}"
                if pkey in seen_prompts:
                    errors.append(f"Listening {slug} Q{num}: duplicate prompt")
                seen_prompts.add(pkey)

                if not accepted or any(not str(a).strip() for a in accepted):
                    errors.append(f"Listening {slug} Q{num}: empty accepted_answers")
                if not expl or _has_placeholder(expl):
                    errors.append(f"Listening {slug} Q{num}: missing/placeholder explanation")
                if qtype == "FILL_BLANK":
                    if not WORD_LIMIT_RE.search(prompt):
                        errors.append(f"Listening {slug} Q{num}: FILL_BLANK missing explicit word/number limit")
                    low_tr = transcript.lower()
                    if not any(
                        str(a).strip().lower() in low_tr or normalize_answer(str(a)) in norm_transcript
                        for a in accepted
                    ):
                        errors.append(
                            f"Listening {slug} Q{num}: FILL_BLANK answer {accepted} not verbatim in transcript"
                        )
        expected_seq = list(range(1, len(q_numbers) + 1))
        if q_numbers != expected_seq:
            errors.append(f"Listening {slug}: question numbers mismatch")
    return total_questions, errors


def _audit_writing(ap: sqlite3.Connection) -> tuple[int, list[str]]:
    from app.infrastructure.content.writing_loader import validate_task1_visual

    errors: list[str] = []
    rows = ap.execute(
        "SELECT id, slug, task_type, exam_track, category, title, prompt_text, chart_data_json FROM writing_prompts ORDER BY id"
    ).fetchall()
    if len(rows) < len(WRITING_BANK):
        errors.append(f"ielts_prep.db has {len(rows)} writing_prompts, expected >= {len(WRITING_BANK)}")

    t2_categories: set[str] = set()
    for row_id, slug, task_type, track, category, title, prompt_text, chart_json in rows:
        if _has_placeholder(title) or _has_placeholder(prompt_text):
            errors.append(f"Writing {slug}: contains placeholder text")
        if "<img" in (prompt_text or "").lower():
            errors.append(f"Writing {slug}: raw <img> tag found in prompt_text")
        chart_data = json.loads(chart_json) if chart_json else None
        if task_type == "TASK_1" and track == "Academic":
            errors.extend(validate_task1_visual(chart_data, ctx=f"Writing Academic Task 1 {slug}"))
        if task_type == "TASK_2":
            t2_categories.add(category.lower())

    required_buckets = ("opinion", "discussion", "advantage", "problem", "two-part")
    for bucket in required_buckets:
        if not any(bucket in c for c in t2_categories):
            errors.append(f"Writing Task 2 missing required IELTS category bucket: {bucket}")
    return len(rows), errors


def _audit_speaking(ap: sqlite3.Connection) -> tuple[int, list[str]]:
    errors: list[str] = []
    rows = ap.execute(
        "SELECT id, slug, title, part1_questions_json, part2_cue_card_json, part3_questions_json FROM speaking_topics ORDER BY id"
    ).fetchall()
    if len(rows) < 50:
        errors.append(f"Speaking topics count {len(rows)} < 50")

    seen_questions: set[str] = set()
    total_qs = 0
    for row_id, slug, title, p1_j, p2_j, p3_j in rows:
        p1 = json.loads(p1_j)
        p2 = json.loads(p2_j)
        p3 = json.loads(p3_j)
        if len(p1) < 4:
            errors.append(f"Speaking {slug}: Part 1 has {len(p1)} questions (expected 4-5)")
        if not isinstance(p2, dict) or not str(p2.get("prompt", "")).strip():
            errors.append(f"Speaking {slug}: Part 2 cue card missing prompt")
        bullets = p2.get("bullets") or []
        if len(bullets) != 4 or any(not str(b).strip() for b in bullets):
            errors.append(f"Speaking {slug}: Part 2 cue card must have exactly 4 non-empty bullets")
        rounding = p2.get("rounding_off_questions") or []
        if not (1 <= len(rounding) <= 2):
            errors.append(f"Speaking {slug}: Part 2 cue card must have 1-2 rounding_off_questions")
        if len(p3) < 4:
            errors.append(f"Speaking {slug}: Part 3 has {len(p3)} questions (expected 4-5)")

        for q_text in [*p1, str(p2.get("prompt", "")), *rounding, *p3]:
            total_qs += 1
            clean = str(q_text).strip()
            if not clean or _has_placeholder(clean):
                errors.append(f"Speaking {slug}: empty/placeholder question")
            norm = clean.lower()
            if norm in seen_questions:
                errors.append(f"Speaking {slug}: duplicate question '{clean[:60]}'")
            seen_questions.add(norm)
    return total_qs, errors


def _audit_vocab(vb: sqlite3.Connection) -> tuple[int, list[str]]:
    errors: list[str] = []
    rows = vb.execute(
        "SELECT id, term, term_normalized, en_meaning, bn_meaning, cloze_sentence, distractors_json FROM vocab_items"
    ).fetchall()
    if len(rows) < 500:
        errors.append(f"vocab_items has {len(rows)} rows (expected >=500)")

    seen_terms: set[str] = set()
    for vid, term, norm, en_m, bn_m, cloze, dist_j in rows:
        if not norm or norm in seen_terms:
            errors.append(f"Vocab id={vid}: duplicate or empty term_normalized '{norm}'")
        seen_terms.add(norm)
        if not BANGLA_RE.search(bn_m or ""):
            errors.append(f"Vocab id={vid} ({term}): bn_meaning missing Bangla Unicode")
        if "____" not in (cloze or ""):
            errors.append(f"Vocab id={vid} ({term}): cloze_sentence missing '____'")
        if _has_placeholder(en_m) or _has_placeholder(cloze):
            errors.append(f"Vocab id={vid} ({term}): contains placeholder")
        try:
            distractors = json.loads(dist_j)
        except Exception:
            errors.append(f"Vocab id={vid} ({term}): malformed distractors_json")
            continue
        norm_d = {str(d).strip().lower() for d in distractors if str(d).strip()}
        if len(distractors) != 3 or len(norm_d) != 3 or (term or "").strip().lower() in norm_d:
            errors.append(f"Vocab id={vid} ({term}): must have 3 unique distractors distinct from term")
    return len(rows), errors


def _audit_cross_db_and_bundles(ap: sqlite3.Connection, qb: sqlite3.Connection) -> tuple[int, list[str]]:
    errors: list[str] = []
    table_pairs = [
        ("reading_tests", "reading_tests"),
        ("listening_tests", "listening_tests"),
        ("writing_prompts", "writing_prompts"),
        ("speaking_sets", "speaking_topics"),
    ]
    total_qb_rows = 0
    for qb_tbl, ap_tbl in table_pairs:
        qb_rows = qb.execute(
            f"SELECT id, slug, app_db_id, source_type, source_attribution, source_url, fetched_at, content_sha256, validated FROM {qb_tbl}"
        ).fetchall()
        ap_by_id = {r[0]: r[1] for r in ap.execute(f"SELECT id, slug FROM {ap_tbl}").fetchall()}
        for qid, slug, app_id, s_type, s_attr, s_url, fetched_at, sha, validated in qb_rows:
            total_qb_rows += 1
            if app_id is None or app_id not in ap_by_id or ap_by_id[app_id] != slug:
                errors.append(f"question_bank.{qb_tbl} id={qid} ({slug}): orphaned/mismatched app_db_id={app_id}")
            if not validated:
                errors.append(f"question_bank.{qb_tbl} id={qid} ({slug}): validated != 1")
            if not s_type or not s_attr or not s_url or not fetched_at:
                errors.append(f"question_bank.{qb_tbl} id={qid} ({slug}): missing source auth metadata")
            if not SHA256_RE.match(sha or ""):
                errors.append(f"question_bank.{qb_tbl} id={qid} ({slug}): invalid content_sha256 '{sha}'")

    # Verify required Sprint 1 tables exist in live ielts_prep.db
    ap_tables = {r[0] for r in ap.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    for required_tbl in ("study_profile", "planner_tasks", "user_profiles", "full_mock_exams"):
        if required_tbl not in ap_tables:
            errors.append(f"ielts_prep.db missing required table '{required_tbl}'")

    # Verify every mock_exam_bundles row resolves in BOTH DBs
    bundles = qb.execute(
        "SELECT id, bundle_number, title, listening_test_id, reading_test_id, writing_prompt_id, speaking_set_id FROM mock_exam_bundles"
    ).fetchall()
    if not bundles:
        errors.append("mock_exam_bundles has 0 bundles (expected >=1)")
    for bid, bnum, title, lid, rid, wid, sid in bundles:
        refs = [
            ("listening_tests", "listening_tests", lid),
            ("reading_tests", "reading_tests", rid),
            ("writing_prompts", "writing_prompts", wid),
            ("speaking_sets", "speaking_topics", sid),
        ]
        for qb_tbl, ap_tbl, ref_id in refs:
            if ref_id is None:
                errors.append(f"Bundle #{bnum} ({title}): NULL reference for {qb_tbl}")
                continue
            qb_row = qb.execute(
                f"SELECT id, app_db_id, slug, pool_type FROM {qb_tbl} WHERE id = ?",
                (ref_id,),
            ).fetchone()
            if not qb_row or qb_row[1] is None:
                errors.append(f"Bundle #{bnum} ({title}): broken {qb_tbl} ref {ref_id}")
                continue
            if (qb_row[3] or "full_mock") != "full_mock":
                errors.append(
                    f"Bundle #{bnum} ({title}): {qb_tbl} ref {ref_id} ({qb_row[2]}) leaks non-full_mock pool '{qb_row[3]}'"
                )
            ap_row = ap.execute(f"SELECT id FROM {ap_tbl} WHERE id = ? AND slug = ?", (qb_row[1], qb_row[2])).fetchone()
            if not ap_row:
                errors.append(f"Bundle #{bnum} ({title}): app_db_id {qb_row[1]} missing in ielts_prep.{ap_tbl}")

    # Global cross-pool zero-overlap audit across all 4 modules in live ielts_prep.db
    for tbl, col, extractor in (
        (
            "listening_tests",
            "sections_json",
            lambda j: [str(q.get("prompt", "")).strip().lower() for s in json.loads(j) for q in s.get("questions", [])],
        ),
        (
            "reading_tests",
            "passages_json",
            lambda j: [str(q.get("prompt", "")).strip().lower() for p in json.loads(j) for q in p.get("questions", [])],
        ),
    ):
        pool_items: dict[str, set[str]] = {"full_mock": set(), "practice_bank": set()}
        for pool_t, payload_j in ap.execute(f"SELECT pool_type, {col} FROM {tbl}").fetchall():
            bucket = "practice_bank" if pool_t == "practice_bank" else "full_mock"
            pool_items[bucket].update(x for x in extractor(payload_j) if x)
        overlap = pool_items["full_mock"] & pool_items["practice_bank"]
        if overlap:
            errors.append(f"Cross-pool prompt overlap in {tbl}: {len(overlap)} shared prompt(s)")

    w_full = {
        str(p).strip().lower()
        for (p,) in ap.execute("SELECT prompt_text FROM writing_prompts WHERE pool_type = 'full_mock'").fetchall()
    }
    w_prac = {
        str(p).strip().lower()
        for (p,) in ap.execute("SELECT prompt_text FROM writing_prompts WHERE pool_type = 'practice_bank'").fetchall()
    }
    if w_full & w_prac:
        errors.append(f"Cross-pool prompt overlap in writing_prompts: {len(w_full & w_prac)} shared prompt(s)")

    s_full: set[str] = set()
    s_prac: set[str] = set()
    for pool_t, p1_j, p2_j, p3_j in ap.execute(
        "SELECT pool_type, part1_questions_json, part2_cue_card_json, part3_questions_json FROM speaking_topics"
    ).fetchall():
        p2_obj = json.loads(p2_j)
        qs = [
            *json.loads(p1_j),
            p2_obj.get("prompt", ""),
            *(p2_obj.get("rounding_off_questions") or []),
            *json.loads(p3_j),
        ]
        target_set = s_prac if pool_t == "practice_bank" else s_full
        target_set.update(str(q).strip().lower() for q in qs if str(q).strip())
    if s_full & s_prac:
        errors.append(f"Cross-pool question overlap in speaking_topics: {len(s_full & s_prac)} shared question(s)")

    return len(bundles), errors


async def _audit_online_sources_and_ai_auth() -> tuple[int, list[str]]:
    errors: list[str] = []
    checks_passed = 0
    seen_ua: list[str] = []

    def good_handler(request: httpx.Request) -> httpx.Response:
        seen_ua.append(request.headers.get("user-agent", ""))
        url = str(request.url)
        if "en.wikipedia.org/api/rest_v1/page/summary" in url:
            return httpx.Response(
                200,
                json={
                    "title": "Circular economy",
                    "extract": "A circular economy is an economic system aimed at eliminating waste and the continual use of resources across industrial supply chains.",
                    "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Circular_economy"}},
                },
            )
        if "en.wikipedia.org/w/api.php" in url:
            return httpx.Response(
                200,
                json={
                    "query": {
                        "pages": {
                            "1": {
                                "title": "Circular economy",
                                "extract": "A circular economy designs out waste and pollution while keeping products and materials in productive circulation across global markets and urban ecosystems."
                                * 3,
                            }
                        }
                    }
                },
            )
        if "export.arxiv.org/api/query" in url:
            xml_body = """<?xml version="1.0" encoding="UTF-8"?>
            <feed xmlns="http://www.w3.org/2005/Atom">
              <entry>
                <id>http://arxiv.org/abs/2502.12345</id>
                <title>Battery Grid Storage Optimization</title>
                <summary>Utility-scale lithium-iron-phosphate storage smooths intermittent solar generation across national grids.</summary>
              </entry>
            </feed>"""
            return httpx.Response(200, text=xml_body)
        if "api.worldbank.org/v2/country" in url:
            rows = []
            for cname, base in [("Denmark", 25.0), ("Germany", 15.0), ("Brazil", 44.0), ("Japan", 8.0), ("India", 33.0)]:
                for idx, yr in enumerate(["2010", "2014", "2018", "2022"]):
                    rows.append({"country": {"value": cname}, "date": yr, "value": base + idx * 2.5})
            return httpx.Response(200, json=[{"page": 1}, rows])
        return httpx.Response(404)

    transport = httpx.MockTransport(good_handler)

    # 1. Wikipedia contract
    wiki = await fetch_wikipedia_article("Circular economy", transport=transport)
    if not (wiki["url"].startswith("https://en.wikipedia.org/") and "CC BY-SA 4.0" in wiki["attribution"] and SHA256_RE.match(wiki["content_sha256"]) and wiki["fetched_at"]):
        errors.append("Wikipedia source auth metadata incomplete")
    else:
        checks_passed += 1

    # 2. arXiv contract (including http -> https normalization)
    arxiv = await fetch_arxiv_abstracts("Battery storage", transport=transport)
    if not (arxiv["url"].startswith("https://arxiv.org/") and "arXiv Open Access" in arxiv["attribution"] and SHA256_RE.match(arxiv["content_sha256"]) and arxiv["fetched_at"]):
        errors.append("arXiv source auth metadata or HTTPS upgrade failed")
    else:
        checks_passed += 1

    # 3. World Bank contract
    wb = await fetch_world_bank_dataset("Renewable energy", transport=transport)
    if not (wb["url"].startswith("https://data.worldbank.org/") and "CC BY 4.0" in wb["attribution"] and SHA256_RE.match(wb["content_sha256"]) and wb["fetched_at"]):
        errors.append("World Bank source auth metadata incomplete")
    else:
        checks_passed += 1

    if not seen_ua or not all(ua == USER_AGENT for ua in seen_ua):
        errors.append("Open-source requests missing expected User-Agent header")
    else:
        checks_passed += 1

    # 4. Malformed / empty online payloads MUST raise OpenSourceFetchError
    bad_transport = httpx.MockTransport(lambda req: httpx.Response(200, text="not valid json or xml <<<"))
    for label, coro in [
        ("wiki-malformed", fetch_wikipedia_article("Test", transport=bad_transport)),
        ("arxiv-malformed", fetch_arxiv_abstracts("Test", transport=bad_transport)),
        ("worldbank-malformed", fetch_world_bank_dataset("Energy", transport=bad_transport)),
    ]:
        try:
            await coro
            errors.append(f"{label} failed to reject corrupt online payload")
        except OpenSourceFetchError:
            checks_passed += 1

    # 5. AI provider authentication & zero secret leak checks
    secret_key = "AIzaSySUPERSECRETKEY1234567890"
    with tempfile.TemporaryDirectory() as td:
        store = AISettingsStore(settings_path=Path(td) / "ai_settings.json")
        pub = store.update_settings(provider="gemini", model="gemini-2.5-flash", api_key=secret_key)
        pub_dump = json.dumps(pub)
        if secret_key in pub_dump or pub["providers"]["gemini"]["masked_api_key"] != "AIza...7890":
            errors.append("AISettingsStore leaked raw API key or failed masking")
        else:
            checks_passed += 1

    # Missing key -> 401
    try:
        await GeminiGraderAdapter(api_key="").generate_json(model="gemini-2.5-flash", system_prompt="s", user_prompt="u")
        errors.append("Gemini missing key did not raise AIProviderAuthError")
    except AIProviderAuthError as exc:
        if exc.status_code == 401:
            checks_passed += 1
        else:
            errors.append(f"Gemini missing key status={exc.status_code} != 401")

    # Echoed secret in 401 upstream response MUST be redacted
    echo_401 = httpx.MockTransport(
        lambda req: httpx.Response(401, json={"error": {"message": f"Invalid key {secret_key}"}})
    )
    try:
        await GeminiGraderAdapter(api_key=secret_key, transport=echo_401).generate_json(
            model="gemini-2.5-flash", system_prompt="s", user_prompt="u"
        )
        errors.append("Gemini 401 did not raise AIProviderAuthError")
    except AIProviderAuthError as exc:
        if secret_key in str(exc) or exc.status_code != 401:
            errors.append("Gemini 401 leaked secret or wrong status code")
        else:
            checks_passed += 1

    # Rate limit 429 -> AIProviderRateLimitError (429)
    rl_429 = httpx.MockTransport(lambda req: httpx.Response(429, json={"error": {"message": "Rate limit exceeded"}}))
    try:
        await OpenAICompatGraderAdapter(provider="groq", api_key="gsk_test123456", transport=rl_429).generate_json(
            model="llama-3.3-70b-versatile", system_prompt="s", user_prompt="u"
        )
        errors.append("Groq 429 did not raise AIProviderRateLimitError")
    except AIProviderRateLimitError as exc:
        if exc.status_code == 429:
            checks_passed += 1
        else:
            errors.append(f"Groq 429 status={exc.status_code} != 429")

    # Unreachable Ollama -> 503
    def _conn_err(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=req)

    try:
        await OllamaGraderAdapter(base_url="http://127.0.0.1:19999", transport=httpx.MockTransport(_conn_err)).generate_json(
            model="gemma4:e4b", system_prompt="s", user_prompt="u"
        )
        errors.append("Unreachable Ollama did not raise AIProviderUnavailableError")
    except AIProviderUnavailableError as exc:
        if exc.status_code == 503:
            checks_passed += 1
        else:
            errors.append(f"Ollama unreachable status={exc.status_code} != 503")

    return checks_passed, errors


def main() -> int:
    ap_path = DATA_DIR / "ielts_prep.db"
    qb_path = DATA_DIR / "question_bank.db"
    vb_path = DATA_DIR / "vocab.db"

    for p in (ap_path, qb_path, vb_path):
        if not p.exists():
            print(f"[FAIL] Required database missing: {p}")
            return 1

    ap = sqlite3.connect(f"file:{ap_path.as_posix()}?mode=ro", uri=True)
    qb = sqlite3.connect(f"file:{qb_path.as_posix()}?mode=ro", uri=True)
    vb = sqlite3.connect(f"file:{vb_path.as_posix()}?mode=ro", uri=True)

    try:
        results: list[tuple[str, str, list[str]]] = []

        r_cnt, r_err = _audit_reading(ap)
        results.append(("Reading Tests & Questions", f"{r_cnt} questions", r_err))

        l_cnt, l_err = _audit_listening(ap)
        results.append(("Listening Tests & Questions", f"{l_cnt} questions", l_err))

        w_cnt, w_err = _audit_writing(ap)
        results.append(("Writing Prompts (Task 1 & 2)", f"{w_cnt} prompts", w_err))

        s_cnt, s_err = _audit_speaking(ap)
        results.append(("Speaking Topics & Questions", f"{s_cnt} unique questions", s_err))

        v_cnt, v_err = _audit_vocab(vb)
        results.append(("Band 8-9 Vocabulary DB", f"{v_cnt} items", v_err))

        b_cnt, b_err = _audit_cross_db_and_bundles(ap, qb)
        qb_total = sum(
            qb.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
            for tbl in ("reading_tests", "listening_tests", "writing_prompts", "speaking_sets")
        )
        results.append(("Cross-DB Integrity & Mock Bundles", f"{b_cnt} bundle(s) + {qb_total} bank rows", b_err))

        auth_cnt, auth_err = asyncio.run(_audit_online_sources_and_ai_auth())
        results.append(("Online Sources & AI Provider Auth", f"{auth_cnt} contract assertions", auth_err))

        print("=" * 78)
        print("AGENT 01 — MASTER DATA & SOURCE AUTHENTICATION AUDIT")
        print("=" * 78)
        total_errors = 0
        for name, verified, errs in results:
            status = "PASS" if not errs else "FAIL"
            print(f"[{status}] {name:<38} | {verified:<28} | errors={len(errs)}")
            for e in errs:
                print(f"       - {e}")
            total_errors += len(errs)
        print("=" * 78)
        if total_errors == 0:
            print("RESULT: ALL DATASETS & SOURCE AUTHENTICATION CHECKS PASSED (0 ERRORS)")
            return 0
        print(f"RESULT: AUDIT FAILED WITH {total_errors} ERROR(S)")
        return 1
    finally:
        ap.close()
        qb.close()
        vb.close()


if __name__ == "__main__":
    raise SystemExit(main())
