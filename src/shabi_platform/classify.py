"""Task and risk classification, driven entirely by conductor/task-taxonomy.yaml
and conductor/risk-rules.yaml -- no tag or keyword is hard-coded here."""
from __future__ import annotations
from .registry import RegistryBundle


def flatten_technology(data: dict) -> list[str]:
    out: list[str] = []
    for value in (data.get("technology") or {}).values():
        if isinstance(value, list):
            out.extend(str(v) for v in value)
        elif value:
            out.append(str(value))
    return sorted(set(out))


def enabled_map(data: dict, key: str) -> list[str]:
    block = data.get(key) or {}
    return sorted(k for k, v in block.items() if v is True or str(v).lower() == "required")


def _matches(padded_task: str, keywords: list[str]) -> bool:
    return any(str(word).lower() in padded_task for word in keywords)


def classify_task(task: str, project_data: dict, bundle: RegistryBundle) -> dict:
    padded = f" {task.lower()} "
    tags: set[str] = set()
    tag_defs = (bundle.task_taxonomy.get("tags") or {})
    for tag, spec in tag_defs.items():
        keywords = (spec.get("keywords_en") or []) + (spec.get("keywords_he") or [])
        if _matches(padded, keywords):
            tags.add(tag)

    tech_hints = bundle.task_taxonomy.get("technology_hints") or []
    tech = flatten_technology(project_data)
    tech_lower = " ".join(tech).lower()
    for hint in tech_hints:
        if hint.get("if_tag") in tags and any(sub.lower() in tech_lower for sub in hint.get("if_tech_contains") or []):
            tags.add(hint["then_add_tag"])

    if not tags:
        default_tag = next((tag for tag, spec in tag_defs.items() if spec.get("default")), "feature")
        tags.add(default_tag)

    return {"tags": sorted(tags)}


def classify_risk(task: str, tags: set[str], bundle: RegistryBundle) -> dict:
    padded = f" {task.lower()} "
    level = (bundle.risk_rules.get("default_level")) or "low"
    gates: set[str] = set()
    order = {"low": 0, "medium": 1, "high": 2}
    for rule in bundle.risk_rules.get("rules") or []:
        keyword_hit = _matches(padded, rule.get("when_any_keywords") or [])
        tag_hit = bool(tags & set(rule.get("when_any_tags") or []))
        if keyword_hit or tag_hit:
            rule_level = rule.get("risk", "low")
            if order.get(rule_level, 0) > order.get(level, 0):
                level = rule_level
            gates |= set(rule.get("require") or [])
    return {"level": level, "gates": sorted(gates)}
