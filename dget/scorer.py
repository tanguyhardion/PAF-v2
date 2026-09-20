import json
from datetime import datetime, timezone
from typing import Dict, Any, Optional

def compute_recency_score(published_at_utc: Optional[datetime], now_utc: Optional[datetime] = None) -> float:
    """
    Recency score from 0 to 100 within a 48-hour window.
    - 0 hours old: 100
    - 24 hours old: 50
    - 48 hours old: 0
    - > 48 hours old: 0
    If published date is unknown, defaults to 70.
    """
    if not published_at_utc:
        return 70.0

    if now_utc is None:
        now_utc = datetime.now(timezone.utc)

    age_hours = (now_utc - published_at_utc).total_seconds() / 3600.0

    if age_hours <= 0:
        return 100.0
    if age_hours >= 48.0:
        return 0.0

    # Linear decay: 100 * (1 - age / 48)
    return round(100.0 * (1.0 - (age_hours / 48.0)), 1)

def compute_item_score(
    tier_name: str,
    tier_weights_config: Dict[str, int],
    relevance_score: float,
    published_at_utc: Optional[datetime],
    weights_config: Any,
    now_utc: Optional[datetime] = None
) -> Dict[str, Any]:
    """
    Computes total score (0 - 100) and stores the exact weight breakdown:
    Score = (W_tier * TierScore) + (W_rel * RelevanceScore) + (W_rec * RecencyScore)
    Weights are normalized if their sum != 1.0.
    """
    # 1. Tier score (0 - 100)
    tier_score = float(tier_weights_config.get(tier_name.lower(), 70))

    # 2. Relevance score (0 - 100)
    rel_score = float(relevance_score)

    # 3. Recency score (0 - 100)
    rec_score = compute_recency_score(published_at_utc, now_utc)

    # Weights
    w_tier = getattr(weights_config, "tier", 0.30)
    w_rel = getattr(weights_config, "relevance", 0.50)
    w_rec = getattr(weights_config, "recency", 0.20)

    total_w = w_tier + w_rel + w_rec
    if total_w > 0:
        w_tier /= total_w
        w_rel /= total_w
        w_rec /= total_w

    contrib_tier = round(w_tier * tier_score, 1)
    contrib_rel = round(w_rel * rel_score, 1)
    contrib_rec = round(w_rec * rec_score, 1)
    total = round(contrib_tier + contrib_rel + contrib_rec, 1)

    breakdown = {
        "tier": {
            "tier_name": tier_name,
            "raw_score": tier_score,
            "weight": round(w_tier, 2),
            "contribution": contrib_tier
        },
        "relevance": {
            "raw_score": rel_score,
            "weight": round(w_rel, 2),
            "contribution": contrib_rel
        },
        "recency": {
            "raw_score": rec_score,
            "weight": round(w_rec, 2),
            "contribution": contrib_rec
        },
        "total_score": total
    }

    return {
        "tier_score": tier_score,
        "relevance_score": rel_score,
        "recency_score": rec_score,
        "total_score": total,
        "score_breakdown_json": json.dumps(breakdown)
    }

