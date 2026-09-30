import sys
import os
from datetime import datetime, timezone, timedelta

def run_tests():
    print("=== AI & Data Watch Test Suite ===")
    
    # 1. Config Test
    from aidwatch.config import load_config
    cfg = load_config("config.yaml")
    assert len(cfg.themes) > 0, "Themes list should not be empty"
    assert len(cfg.industries) > 0, "Industries list should not be empty"
    assert len(cfg.sources.rss) > 0, "RSS sources should be populated"
    print("✔ Config loaded successfully.")

    # 2. Canonical URL & Date Parser Test
    from aidwatch.parser import canonicalize_url, parse_date_to_utc, is_older_than_48h
    test_url = "https://example.com/article?utm_source=twitter&utm_medium=social&id=123#comments"
    clean_url = canonicalize_url(test_url)
    assert "utm_source" not in clean_url
    assert "id=123" in clean_url
    assert "#comments" not in clean_url
    print("✔ Canonicalization logic verified.")

    now = datetime.now(timezone.utc)
    old_date = now - timedelta(hours=50)
    recent_date = now - timedelta(hours=5)
    assert is_older_than_48h(old_date, now) is True
    assert is_older_than_48h(recent_date, now) is False
    print("✔ 48-hour recency filter verified.")

    # 3. Database & FTS5 Test
    test_db = "test_aidwatch.db"
    if os.path.exists(test_db):
        os.remove(test_db)

    from aidwatch.db import init_db, insert_item, get_items, is_url_ingested
    init_db(test_db)

    dummy_item = {
        "canonical_url": "https://example.com/ai-agent-v1",
        "title": "Autonomous Agent Breakthrough in Reasoning",
        "source_name": "Ars Technica",
        "published_at": now.isoformat(),
        "ingested_date": now.strftime("%Y-%m-%d"),
        "summary": "Researchers announced an autonomous agent architecture achieving high benchmark scores.",
        "theme": "Artificial Intelligence & ML",
        "industry": "Technology",
        "tier_score": 100.0,
        "relevance_score": 90.0,
        "recency_score": 95.0,
        "total_score": 94.0,
        "score_breakdown_json": '{"tier": {"contribution": 30.0}, "relevance": {"contribution": 45.0}, "recency": {"contribution": 19.0}}',
        "raw_text": "Sample text",
        "created_at": now.isoformat()
    }

    item_id = insert_item(dummy_item, test_db)
    assert item_id is not None
    assert is_url_ingested(dummy_item["canonical_url"], test_db) is True

    # Test FTS Query
    results = get_items(query="breakthrough", db_path=test_db)
    assert len(results) == 1
    assert results[0]["id"] == item_id
    print("✔ SQLite FTS5 full-text search verified.")

    # 4. Scorer Test
    from aidwatch.scorer import compute_item_score
    scores = compute_item_score(
        tier_name="tier_1",
        tier_weights_config=cfg.tiers,
        relevance_score=85,
        published_at_utc=now,
        weights_config=cfg.weights,
        now_utc=now
    )
    assert 0 <= scores["total_score"] <= 100
    assert "score_breakdown_json" in scores
    print(f"✔ Scorer verified. Total score: {scores['total_score']}/100")

    # Clean up test db
    if os.path.exists(test_db):
        os.remove(test_db)

    print("\nAll component tests passed successfully!")

if __name__ == "__main__":
    run_tests()

