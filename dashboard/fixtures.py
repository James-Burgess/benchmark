"""Builders for small valid score reports, shared by the dashboard tests."""

import copy


def item(label, points, ok=True):
    earned = points if ok else 0
    return {
        "label": label,
        "points": points,
        "earned": earned,
        "evidence": f"src/app.js:1 `{label}`" if ok else "",
    }


def category(cid, weight, items, tier=1):
    earned = sum(i["earned"] for i in items)
    top = sum(i["points"] for i in items)
    return {
        "id": cid,
        "name": cid.replace("_", " "),
        "tier": tier,
        "weight": weight,
        "earned": earned,
        "max": top,
        "points": round(weight * earned / top, 2),
        "items": items,
    }


def fits_ask(ok=True):
    return category(
        "fits_ask",
        10,
        [item("web app", 4, ok), item("talks to ollama", 6, ok)],
        tier=1,
    )


def no_mistakes(stop=True, retry=True):
    return category(
        "no_mistakes",
        90,
        [item("stop a reply", 5, stop), item("retry", 5, retry)],
        tier=2,
    )


def smoke(**fields):
    data = {
        "boot_ok": True,
        "models_ok": True,
        "chat_ok": True,
        "reload_ok": True,
        "offline_ok": True,
        "console_errors": [],
        "page_errors": [],
        "tests_ran": False,
        "tests_passed": None,
        "tests_detail": "no scripts.test",
    }
    data.update(fields)
    return data


def report(categories=None, **fields):
    categories = categories or [fits_ask(), no_mistakes()]
    data = {
        "score": round(
            sum(c["weight"] * c["earned"] / c["max"] for c in categories), 1
        ),
        "max": 100,
        "categories": categories,
        "bench": "simple",
        "source": "results/example",
        "metrics": {"code_files": 2, "total_loc": 40},
        "adherence": [],
        "smoke": smoke(),
    }
    data.update(fields)
    return data


def ledger_entry(**fields):
    data = {
        "entrant": "model-a (harness)",
        "total_tokens": 1_000_000,
        "uncached_input_tokens": 200_000,
        "cached_input_tokens": 700_000,
        "output_tokens": 100_000,
        "cache_hit_pct": 77.8,
        "wall_time": "10m",
        "human_nudges": 0,
        "notes": "",
    }
    data.update(fields)
    return data


def fresh(data):
    return copy.deepcopy(data)
