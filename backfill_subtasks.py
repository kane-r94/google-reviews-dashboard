"""
backfill_subtasks.py

One-off script: creates the four standard subtasks on all Asana tasks
that were synced before subtask creation was added to sync_reviews_asana.py.

Run once:  python backfill_subtasks.py
Requires:  ASANA_TOKEN environment variable
"""

import hashlib
import json
import os
import time
from pathlib import Path

import requests

ROOT         = Path(__file__).parent
REVIEWS_JSON = ROOT / "reviews_data.json"
SYNCED_JSON  = ROOT / "asana_synced.json"

ASANA_BASE    = "https://app.asana.com/api/1.0"
WORKSPACE_GID = "11321289793968"


def asana_headers(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def asana_post(token, path, body):
    resp = requests.post(f"{ASANA_BASE}{path}", headers=asana_headers(token),
                         json=body, timeout=15)
    if resp.status_code not in (200, 201):
        raise RuntimeError(f"Asana POST {path} failed {resp.status_code}: {resp.text[:300]}")
    return resp.json()


def asana_get(token, path, params=None):
    resp = requests.get(f"{ASANA_BASE}{path}", headers=asana_headers(token),
                        params=params, timeout=15)
    resp.raise_for_status()
    return resp.json()


def review_hash(property_name, reviewer, raw_date):
    key = f"{property_name}|{reviewer}|{raw_date}"
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def star_display(n):
    n = max(1, min(5, int(n)))
    return "★" * n + "☆" * (5 - n)


def draft_response(reviewer, stars):
    first_name = reviewer.split()[0] if reviewer else "there"
    if stars >= 5:
        return (
            f"Thanks for the great review, {first_name}! We're so glad you're enjoying "
            f"your home in [City]. Our team is always here if you need anything, so don't "
            f"hesitate to reach out. The Student Cribs Team"
        )
    if stars >= 4:
        return (
            f"Hi {first_name}, thank you for your review and for choosing Student Cribs. "
            f"We're glad you've had a positive experience overall. We're always looking to "
            f"improve, so if there's anything we could have done to make it a 5-star "
            f"experience, we'd love to hear from you at [email address]. "
            f"The Student Cribs Team"
        )
    return None


def get_existing_subtasks(token, task_gid):
    try:
        data = asana_get(token, f"/tasks/{task_gid}/subtasks", {"opt_fields": "name,gid"})
        return {t["name"]: t["gid"] for t in data.get("data", [])}
    except Exception:
        return {}


def create_subtasks(token, parent_gid, stars, reviewer=""):
    draft_name = (
        "Draft response to review (standard response applies)"
        if stars >= 4
        else "Draft response to review"
    )
    draft_notes = draft_response(reviewer, stars)

    subtasks = [
        {"name": "Confirm tenant and address"},
        {"name": draft_name, **({"notes": draft_notes} if draft_notes else {})},
        {"name": "Approved draft in weekly review"},
        {"name": "Draft posted"},
    ]

    existing = get_existing_subtasks(token, parent_gid)

    added = 0
    for subtask in subtasks:
        name = subtask["name"]
        if name in existing:
            # Subtask exists — patch notes onto the draft subtask if it has a draft
            if "notes" in subtask and existing[name]:
                try:
                    requests.patch(
                        f"{ASANA_BASE}/tasks/{existing[name]}",
                        headers=asana_headers(token),
                        json={"data": {"notes": subtask["notes"]}},
                        timeout=15,
                    ).raise_for_status()
                    added += 1
                except Exception as e:
                    print(f"    ⚠ Patch notes on '{name}' failed: {e}")
            continue
        try:
            asana_post(token, "/tasks", {"data": {
                **subtask,
                "parent":    parent_gid,
                "workspace": WORKSPACE_GID,
            }})
            added += 1
        except Exception as e:
            print(f"    ⚠ Subtask '{name}' failed: {e}")
        time.sleep(0.15)
    return added


def main():
    token = os.environ.get("ASANA_TOKEN")
    if not token:
        raise SystemExit("ERROR: ASANA_TOKEN environment variable not set.")

    synced  = json.loads(SYNCED_JSON.read_text(encoding="utf-8"))
    reviews_raw = json.loads(REVIEWS_JSON.read_text(encoding="utf-8"))

    # Build hash → (stars, reviewer) lookup from reviews_data.json
    hash_to_review = {}
    for prop in reviews_raw.get("properties", []):
        for r in prop.get("reviews", []):
            h = review_hash(prop["name"], r["reviewer"], r.get("raw_date", ""))
            hash_to_review[h] = {"stars": r["stars"], "reviewer": r["reviewer"]}

    synced_reviews = synced.get("synced_reviews", {})
    total = len(synced_reviews)
    print(f"=== Subtask Backfill ===\n{total} synced tasks to process.\n")

    done = 0
    skipped = 0

    for i, (h, task_gid) in enumerate(synced_reviews.items(), 1):
        review = hash_to_review.get(h, {"stars": 3, "reviewer": ""})
        stars    = review["stars"]
        reviewer = review["reviewer"]
        added = create_subtasks(token, task_gid, stars, reviewer)
        if added:
            print(f"  [{i}/{total}] {task_gid} — updated {added} ({star_display(stars)} {reviewer})")
            done += 1
        else:
            skipped += 1
        time.sleep(0.1)

    print(f"\nDone — {done} tasks updated, {skipped} already had subtasks.")


if __name__ == "__main__":
    main()
