"""Summarize independent ordinal and numeric ratings supplied by a human reviewer."""
import argparse
import csv
import json
import math
from collections import Counter


def summarize(rows, levels):
    if levels < 2:
        raise ValueError("Provide at least two ordinal levels")
    human = Counter()
    model = Counter()
    ids = set()
    observed = 0
    absolute_error = 0
    unsupported = 0
    claims = 0
    for row in rows:
        try:
            identifier = row["sample_id"].strip()
            h, m = (int(row[name]) for name in ("human_ordinal", "model_ordinal"))
            hs, ms = (float(row[name]) for name in ("human_score", "model_score"))
            misses, reviewed = (int(row[name]) for name in ("unsupported_claims", "claims_reviewed"))
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise ValueError("Every row requires a sample ID, paired ratings, and claim counts") from exc
        if not identifier or identifier in ids:
            raise ValueError("Sample IDs must be unique and nonempty")
        if not 0 <= h < levels or not 0 <= m < levels:
            raise ValueError("Ordinal ratings are out of range")
        if not all(math.isfinite(value) and 0 <= value <= 100 for value in (hs, ms)):
            raise ValueError("Numeric scores must be between 0 and 100")
        if not 0 <= misses <= reviewed:
            raise ValueError("Unsupported claims must be within the number reviewed")
        ids.add(identifier)
        human[h] += 1
        model[m] += 1
        observed += (h - m) ** 2
        absolute_error += abs(hs - ms)
        unsupported += misses
        claims += reviewed
    n = len(ids)
    if n < 2:
        raise ValueError("At least two independent paired ratings are required")
    expected = sum((h - m) ** 2 * h_count * m_count for h, h_count in human.items()
                   for m, m_count in model.items()) / n
    return {
        "paired_samples": n,
        "ordinal_levels": levels,
        "quadratic_weighted_kappa": round(1 - observed / expected, 6) if expected else None,
        "mae_points_of_100": round(absolute_error / n, 6),
        "claims_reviewed": claims,
        "unsupported_claims": unsupported,
        "unsupported_claim_rate": round(unsupported / claims, 6) if claims else None,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ratings_csv")
    parser.add_argument("--levels", type=int, default=5)
    options = parser.parse_args()
    with open(options.ratings_csv, encoding="utf-8-sig", newline="") as stream:
        print(json.dumps(summarize(csv.DictReader(stream), options.levels), indent=2))
