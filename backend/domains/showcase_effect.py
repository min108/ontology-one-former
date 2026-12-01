"""Read only aggregate figures from a completed, matching live synthetic comparison."""

import hashlib
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACK = ROOT / "demo/packs/group-demo"
PERCENTAGES = ("correct_pct", "numeric_pct", "basis_pct", "unverified_pct", "fabrication_pct")


def publication(report: dict) -> dict | None:
    if report.get("runtime") != "live" or not report.get("model") or set(report.get("metrics", {})) != {"A", "B", "C"}:
        return None
    result = {
        k: report.get(k)
        for k in (
            "runtime",
            "model",
            "profile",
            "pack",
            "pack_sha256",
            "questions_sha256",
            "source_commit",
            "finished_at",
        )
    }
    if "retained_sources" in report:
        result["retained_sources"] = report["retained_sources"]
    if "basis_policy_sha256" in report:
        result["basis_policy_sha256"] = report["basis_policy_sha256"]
    metrics = report["metrics"]
    if any(group.get("all", {}).get("questions") != 40 for group in metrics.values()):
        return None
    a = metrics["A"]["all"]
    result["A"] = {k: a.get(k) for k in ("median_steps", "estimated_median_minutes")}
    review = report.get("review") or {}
    if (
        review.get("role") in {"implementation", "independent"}
        and isinstance(review.get("run_sha256"), str)
        and len(review["run_sha256"]) == 64
    ):
        result["review"] = {k: review.get(k) for k in ("role", "reviewer", "run_sha256")}
    for arm in ("B", "C"):
        values = metrics[arm]["all"]
        if not values.get("answered"):
            return None
        result[arm] = {
            k: values.get(k)
            for k in (
                "questions",
                "answered",
                *PERCENTAGES,
                "median_seconds",
                "median_user_actions",
                "candidate_questions",
                "reviewed_questions",
            )
        }
        if "review" not in result or values.get("reviewed_questions") != 40:
            result[arm]["fabrication_pct"] = None
    return result


def read(pack: Path = PACK, registered: Path = ROOT / "data/effect/latest.json") -> dict | None:
    def file_hash(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    try:
        manifest = file_hash(pack / "manifest.json")
        questions = file_hash(pack / "effect/questions.yaml")
    except OSError:
        return None
    valid = []
    for candidate in (registered, pack / "effect/latest-live.json"):
        try:
            if not candidate.is_file() or candidate.stat().st_size > 16384:
                continue
            result = json.loads(candidate.read_text(encoding="utf-8"))
            if (
                result.get("runtime") != "live"
                or result.get("pack_sha256") != manifest
                or result.get("questions_sha256") != questions
                or not isinstance(result.get("model"), str)
                or not isinstance(result.get("finished_at"), str)
            ):
                continue
            if "retained_sources" in result:
                from backend.demo_blueprints import RETAINED_MATERIALS

                if result["retained_sources"] != {file: digest for _, file, digest in RETAINED_MATERIALS.values()}:
                    continue
            if "basis_policy_sha256" in result:
                from backend.agent.effect_basis import POLICY

                if result["basis_policy_sha256"] != file_hash(pack / POLICY):
                    continue
            if not all(
                type(result[a].get("answered")) is int
                and 0 < result[a]["answered"] <= 40
                and result[a]["questions"] == 40
                for a in ("B", "C")
            ):
                continue
            for a in ("B", "C"):
                for key in PERCENTAGES:
                    n = result[a][key]
                    if n is not None and (type(n) not in (int, float) or not math.isfinite(n) or not 0 <= n <= 100):
                        raise ValueError("invalid percentage")
            result = publication(
                {**result, "metrics": {arm: {"all": {"questions": 40, **result[arm]}} for arm in ("A", "B", "C")}}
            )
            if result:
                valid.append(result)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return max(valid, key=lambda r: r["finished_at"], default=None)
