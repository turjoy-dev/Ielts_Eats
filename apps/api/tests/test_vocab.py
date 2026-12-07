"""Unit & integration tests for IELTS Band 8-9 Vocabulary, SM-2 & 4-Mode Testing."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.domain.sm2 import compute_sm2, deterministic_active_check, estimate_vocab_band
from app.infrastructure.content.vocab_bank import VocabBank
from app.main import app
from app.presentation.routers.vocab import get_vocab_bank, get_vocab_ollama


SAMPLE_ITEMS = [
    {
        "entry_type": "word",
        "term": "pedagogical",
        "ipa": "/ˌped.əˈɡɒdʒ.ɪ.kəl/",
        "pos": "adjective",
        "band_level": "Band 8.5",
        "module_focus": "writing",
        "topic": "education_academia",
        "en_meaning": "Relating to teaching methods and educational practice.",
        "bn_meaning": "শিক্ষাদান পদ্ধতি সম্পর্কিত",
        "band6_equivalent": "teaching-related",
        "collocations": ["pedagogical framework", "pedagogical innovation", "pedagogical approach"],
        "writing_example": "Universities must modernize their pedagogical framework to prepare graduates for interdisciplinary research.",
        "speaking_example": "The most inspiring teacher I had used a very interactive pedagogical approach instead of rote lectures.",
        "cloze_sentence": "Adopting an evidence-based ____ approach significantly improves student engagement in secondary schools.",
        "distractors": ["fiscal", "arbitrary", "ephemeral"],
    },
    {
        "entry_type": "word",
        "term": "mitigate",
        "ipa": "/ˈmɪt.ɪ.ɡeɪt/",
        "pos": "verb",
        "band_level": "Band 8",
        "module_focus": "both",
        "topic": "environment_climate",
        "en_meaning": "To make something less severe, harmful, or painful.",
        "bn_meaning": "তীব্রতা কমানো বা প্রশমিত করা",
        "band6_equivalent": "reduce",
        "collocations": ["mitigate climate risks", "mitigate the impact", "mitigate adverse effects"],
        "writing_example": "Coastal cities must invest in wetland restoration to mitigate the impact of rising storm surges.",
        "speaking_example": "Planting shade trees along urban streets can really help mitigate extreme summer heat.",
        "cloze_sentence": "Targeted subsidies for solar microgrids can ____ the economic burden of transitioning away from coal.",
        "distractors": ["exacerbate", "fabricate", "proliferate"],
    },
    {
        "entry_type": "phrase",
        "term": "a double-edged sword",
        "ipa": "/ə ˌdʌb.əl edʒd ˈsɔːd/",
        "pos": "idiom",
        "band_level": "Band 8",
        "module_focus": "both",
        "topic": "writing_task2_arguments",
        "en_meaning": "A situation or innovation that brings both significant benefits and serious drawbacks.",
        "bn_meaning": "দুই দিকেই ধারালো তলোয়ার (সুবিধা ও অসুবিধা উভয়ই আছে এমন বিষয়)",
        "band6_equivalent": "has both good and bad sides",
        "collocations": ["prove to be a double-edged sword", "act as a double-edged sword"],
        "writing_example": "Generative automation has proved to be a double-edged sword for white-collar labor markets.",
        "speaking_example": "Honestly, constant smartphone connectivity is a double-edged sword because it helps me study yet steals my focus.",
        "cloze_sentence": "Rapid tourism growth often proves to be ____ for fragile coastal ecosystems.",
        "distractors": ["a foregone conclusion", "a silver lining", "the tip of the iceberg"],
    },
]


class _OfflineOllama:
    async def check_health(self) -> dict:
        return {"online": False, "models": [], "error": "offline in test"}


def test_sm2_progression_and_lapse():
    now = datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)
    r1 = compute_sm2(quality=4, now=now)
    assert r1.interval_days == 1
    assert r1.repetitions == 1
    assert r1.status == "learning"

    r2 = compute_sm2(quality=4, ease_factor=r1.ease_factor, interval_days=r1.interval_days, repetitions=r1.repetitions, now=now)
    assert r2.interval_days == 6
    assert r2.repetitions == 2
    assert r2.status == "review"

    r3 = compute_sm2(quality=5, ease_factor=r2.ease_factor, interval_days=r2.interval_days, repetitions=r2.repetitions, now=now)
    assert r3.interval_days >= 14
    assert r3.repetitions == 3

    lapse = compute_sm2(quality=1, ease_factor=r3.ease_factor, interval_days=r3.interval_days, repetitions=r3.repetitions, lapses=0, now=now)
    assert lapse.repetitions == 0
    assert lapse.lapses == 1
    assert lapse.interval_days == 1
    assert lapse.status == "learning"


def test_deterministic_active_check():
    res = deterministic_active_check(
        term="mitigate",
        pos="verb",
        collocations=["mitigate the impact", "mitigate climate risks"],
        writing_example="Wetlands help mitigate the impact of coastal storms.",
        bn_meaning="প্রশমিত করা",
        user_sentence="Governments should expand urban tree canopies to mitigate the impact of heatwaves.",
    )
    assert res["evaluation_mode"] == "deterministic_fallback"
    assert res["term_used"] is True
    assert "mitigate the impact" in res["matched_collocations"]
    assert res["estimated_usage_band"] >= 8.0
    assert estimate_vocab_band(9, 10) == 8.5


def test_vocab_api_end_to_end(tmp_path: Path):
    db_file = tmp_path / "test_vocab.db"
    bank = VocabBank(db_path=db_file)
    bank.upsert_items(SAMPLE_ITEMS)

    app.dependency_overrides[get_vocab_bank] = lambda: bank
    app.dependency_overrides[get_vocab_ollama] = lambda: _OfflineOllama()
    client = TestClient(app)

    try:
        # 1. Stats reflect exact DB contents
        stats = client.get("/api/vocab/stats").json()
        assert stats["words_count"] == 2
        assert stats["phrases_count"] == 1
        assert stats["total_items"] == 3

        # 2. Search in Bangla & English
        bn_search = client.get("/api/vocab/items", params={"q": "শিক্ষাদান"}).json()
        assert bn_search["total"] == 1
        assert bn_search["items"][0]["term"] == "pedagogical"

        # 3. Due queue + SM-2 review
        due = client.get("/api/vocab/due").json()
        assert due["count"] == 3
        vid = due["items"][0]["id"]
        rev = client.post("/api/vocab/review", json={"vocab_id": vid, "quality": 4}).json()
        assert rev["repetitions"] == 1
        assert rev["interval_days"] == 1

        # 4. Generate 4-mode test + submit server-side
        gen = client.post("/api/vocab/test/generate", json={"mode": "mixed", "count": 3}).json()
        assert gen["total_questions"] == 3
        answers = [
            {"vocab_id": q["vocab_id"], "selected_answer": q["options"][0]}
            for q in gen["questions"]
        ]
        sub = client.post(
            "/api/vocab/test/submit",
            json={"mode": "mixed", "topic": "all", "answers": answers},
        ).json()
        assert sub["total_questions"] == 3
        assert len(sub["results"]) == 3
        assert sub["session_id"].startswith("vs_")

        # 5. Active production check (transparent deterministic fallback)
        chk = client.post(
            "/api/vocab/active-check",
            json={
                "vocab_id": vid,
                "user_sentence": "Universities need a stronger pedagogical framework to engage modern students effectively.",
            },
        ).json()
        assert chk["evaluation_mode"] == "deterministic_fallback"
        assert chk["term_used"] is True
    finally:
        app.dependency_overrides.clear()


def test_vocab_shard_generator_dedup_validation_checkpoint_resume_and_dry_run(tmp_path: Path):
    """Mocked-LLM tests for scripts/generate_vocab_shards.py (zero live API quota burned)."""
    import asyncio
    import json
    import sys

    scripts_dir = Path(__file__).resolve().parents[3] / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    import generate_vocab_shards as gvs

    assert len(gvs.REMAINING_19_TOPICS) == 19
    assert "education_academia" not in gvs.REMAINING_19_TOPICS
    assert len(gvs.TOPIC_BLUEPRINTS) == 20

    # Prepare isolated shards dir with 1 existing topic word + 1 existing phrase
    shards_dir = tmp_path / "vocab"
    (shards_dir / "topics").mkdir(parents=True)
    (shards_dir / "phrases").mkdir(parents=True)
    checkpoints_dir = shards_dir / ".checkpoints"
    db_file = tmp_path / "compiled_vocab.db"

    (shards_dir / "topics" / "education_academia.json").write_text(
        json.dumps([SAMPLE_ITEMS[0]], ensure_ascii=False), encoding="utf-8"
    )
    (shards_dir / "phrases" / "writing_task2_arguments.json").write_text(
        json.dumps([SAMPLE_ITEMS[2]], ensure_ascii=False), encoding="utf-8"
    )

    def _make_valid(term: str, bn: str) -> dict:
        return {
            "entry_type": "word",
            "term": term,
            "ipa": f"/{term}/",
            "pos": "adjective",
            "band_level": "Band 8.5",
            "module_focus": "both",
            "topic": "technology_ai",
            "en_meaning": f"Advanced C1/C2 academic quality expressed by {term}.",
            "bn_meaning": bn,
            "band6_equivalent": "advanced",
            "collocations": [f"{term} architecture", f"highly {term} design"],
            "writing_example": f"Modern research labs rely on {term} systems to accelerate discovery.",
            "speaking_example": f"I find this new software remarkably {term} in everyday workflows.",
            "cloze_sentence": "Engineers designed an ____ architecture capable of adapting to real-time traffic.",
            "distractors": ["ephemeral", "ambivalent", "rudimentary"],
        }

    # Pre-seed a checkpoint with 1 already-verified word to test seamless resume
    gvs.save_topic_checkpoint(checkpoints_dir, "technology_ai", [_make_valid("algorithmic", "অ্যালগরিদম-ভিত্তিক")])

    # Mock LLM: Batch 1 mixes bad items (global dup, Banglish, missing ____, leaked term, A1-B2 word) + 1 valid word;
    # Batch 2 tops up the remaining 1 valid word to hit target_count=3!
    class _MockVocabGrader:
        def __init__(self) -> None:
            self.calls = 0

        async def generate_json_with_meta(self, *, model: str, system_prompt: str, user_prompt: str):
            self.calls += 1
            if self.calls == 1:
                bad_banglish = _make_valid("ubiquitous", "sarbotro uposthit")  # lacks Bengali Unicode
                bad_cloze = _make_valid("obsolete", "অচল বা পুরনো")
                bad_cloze["cloze_sentence"] = "Old hardware quickly becomes outdated in modern firms."  # missing ____
                bad_leak = _make_valid("autonomous", "স্বয়ংক্রিয়")
                bad_leak["cloze_sentence"] = "Fully autonomous ____ vehicles require strict safety audits."  # leaks term
                bad_basic = _make_valid("important", "গুরুত্বপূর্ণ")  # A1-B2 blocklist
                dup_global = _make_valid("pedagogical", "শিক্ষাদান সম্পর্কিত")  # already in education_academia.json
                good_1 = _make_valid("interoperable", "আন্তঃকার্যকরী")
                return (
                    {"items": [dup_global, bad_banglish, bad_cloze, bad_leak, bad_basic, good_1]},
                    {"provider_used": "gemini", "provider_label": "Google Gemini", "model_used": "gemini-2.5-flash", "failover_events": []},
                )
            good_2 = _make_valid("cryptographic", "গুপ্তলিপি-সংক্রান্ত")
            return (
                {"items": [good_2]},
                {"provider_used": "groq", "provider_label": "Groq", "model_used": "llama-3.3-70b-versatile", "failover_events": ["gemini:429 -> groq:200"]},
            )

    mock_grader = _MockVocabGrader()
    out_path = asyncio.run(
        gvs.generate_topic_shard(
            topic="technology_ai",
            grader=mock_grader,
            shards_dir=shards_dir,
            checkpoints_dir=checkpoints_dir,
            db_path=db_file,
            target_count=3,
            batch_size=2,
            max_batches=5,
            compile_db=True,
        )
    )

    assert mock_grader.calls == 2
    assert out_path.exists()
    # Checkpoint MUST be cleared upon shard completion
    assert not gvs.checkpoint_file(checkpoints_dir, "technology_ai").exists()

    written = json.loads(out_path.read_text(encoding="utf-8"))
    terms = [w["term"] for w in written]
    assert terms == ["algorithmic", "interoperable", "cryptographic"]

    # Compiled isolated SQLite DB must contain 1 existing word + 1 phrase + 3 new words = 5 globally unique items
    compiled_bank = VocabBank(db_path=db_file)
    stats = compiled_bank.get_stats()
    assert stats["total_items"] == 5
    assert stats["words_count"] == 4
    assert stats["phrases_count"] == 1

    # CLI --dry-run must exit 0 with zero LLM calls
    assert gvs.main(["--dry-run"]) == 0

