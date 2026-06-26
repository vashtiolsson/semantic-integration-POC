from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Optional


PROJECT_ROOT = Path(__file__).resolve().parents[2]
MAPPING_FILE = PROJECT_ROOT / "semantic_specification" / "mappings.json"

_COPY_SUFFIX_RE = re.compile(r"\s*\(\d+\)(?=\.csv$)", re.IGNORECASE)


def canonical_csv_name(filename: str) -> str:
    return _COPY_SUFFIX_RE.sub("", str(filename).strip()).lower()


def _field_key(source_file: str, source_field: str) -> tuple[str, str]:
    return (
        canonical_csv_name(source_file),
        str(source_field).strip().lower(),
    )


def load_support_type_mapping_rules(
    mapping_file: Path = MAPPING_FILE,
) -> list[dict[str, Any]]:
    if not mapping_file.exists():
        raise FileNotFoundError(f"Could not find mapping file: {mapping_file}")

    with open(mapping_file, encoding="utf-8") as f:
        mapping_spec = json.load(f)

    rules = mapping_spec.get("rules")
    if not isinstance(rules, list):
        raise ValueError(
            "Invalid support_type.json structure. Expected a top-level 'rules' list."
        )
    return rules


def _describe_resolution(rule: dict[str, Any]) -> str:
    scope = rule.get("value_scope", "unknown")
    group = rule.get("target_group", "?")
    if scope == "any":
        return (
            f"field → {group} (group); "
            f"any value → {rule.get('default_type')} (type)"
        )
    elif scope == "mapped":
        value_map = rule.get("value_map", {})
        pairs = ", ".join(f"{k} → {v}" for k, v in value_map.items())
        return f"field → {group} (group); value map: {pairs}"
    return "unknown resolution strategy"


def match_fields_to_rules(
    reasoner_fields: list[dict[str, Any]],
    mapping_rules: list[dict[str, Any]],
) -> dict[str, Any]:
    rule_index: dict[tuple[str, str], list[dict[str, Any]]] = {}

    for rule in mapping_rules:
        source_file = rule.get("source_file", "")
        source_field = rule.get("source_field", "")
        if not source_file or not source_field:
            continue
        key = _field_key(source_file, source_field)
        rule_index.setdefault(key, []).append(rule)

    matched: list[dict[str, Any]] = []
    unmatched: list[dict[str, Any]] = []

    for field in reasoner_fields:
        actual_source_file = str(
            field.get("file") or field.get("source_file") or ""
        ).strip()

        source_field = str(
            field.get("name") or field.get("field") or field.get("source_field") or ""
        ).strip()

        key = _field_key(actual_source_file, source_field)
        rules_for_field = rule_index.get(key, [])

        if rules_for_field:
            rules_for_transformer = []

            for original_rule in rules_for_field:
                rule_copy = dict(original_rule)
                rule_copy["actual_source_file"] = actual_source_file
                rules_for_transformer.append(rule_copy)

            matched.append(
                {
                    "id": f"{actual_source_file}::{source_field}",
                    "source_file": actual_source_file,
                    "canonical_source_file": canonical_csv_name(actual_source_file),
                    "source_field": source_field,
                    "target_concept": "SupportType",
                    "status": "matched",
                    "reasoner_confidence": field.get("confidence"),
                    "reasoner_rationale": field.get("rationale", ""),
                    "reasoner_field": field,
                    "rules": rules_for_transformer,
                    "rule_ids": [r.get("id", "unknown") for r in rules_for_transformer],
                    "matched_rule_count": len(rules_for_transformer),
                    "resolution_strategies": [
                        {
                            "rule_id": r.get("id"),
                            "target_group": r.get("target_group"),
                            "value_scope": r.get("value_scope"),
                            "default_type": r.get("default_type"),
                            "value_map": r.get("value_map"),
                        }
                        for r in rules_for_transformer
                    ],
                }
            )

        else:
            unmatched.append(
                {
                    "id": f"{actual_source_file}::{source_field}",
                    "source_file": actual_source_file,
                    "canonical_source_file": canonical_csv_name(actual_source_file),
                    "source_field": source_field,
                    "target_concept": "SupportType",
                    "status": "manual_review",
                    "reasoner_confidence": field.get("confidence"),
                    "reasoner_rationale": field.get("rationale", ""),
                    "reasoner_field": field,
                    "reason": (
                        "Reasoner identified this field as a SupportType candidate, "
                        "but no approved mapping rule exists for it. Add a rule to "
                        "mappings/support_type.json to enable transformation."
                    ),
                }
            )

    return {
        "fields": matched,
        "matched": matched,
        "unmatched": unmatched,
        "summary": {
            "total_reasoner_fields": len(reasoner_fields),
            "matched_count": len(matched),
            "unmatched_count": len(unmatched),
            "mapping_rules_checked": len(mapping_rules),
        },
    }


def run_support_type_matcher(
    person_id: str = "20000421-1234",
    data_dir: Optional[Path] = None,
    mapping_file: Path = MAPPING_FILE,
) -> dict[str, Any]:
    from src.integration_pipeline.reasoner import run_support_type_reasoner

    print("[MATCHER] Running SupportType Reasoner first...", flush=True)
    reasoner_output = run_support_type_reasoner(person_id=person_id, data_dir=data_dir)
    reasoner_fields = reasoner_output.get("fields", [])

    print(f"[MATCHER] Reasoner accepted fields: {len(reasoner_fields)}", flush=True)

    mapping_rules = load_support_type_mapping_rules(mapping_file)
    print(f"[MATCHER] Mapping rules loaded: {len(mapping_rules)}", flush=True)

    return match_fields_to_rules(
        reasoner_fields=reasoner_fields,
        mapping_rules=mapping_rules,
    )


def print_results(result: dict[str, Any]) -> None:
    summary = result["summary"]

    print("=" * 64)
    print("SupportType matcher")
    print("=" * 64)
    print()
    print("Summary:")
    print(f"  Reasoner fields:       {summary['total_reasoner_fields']}")
    print(f"  Matched fields:        {summary['matched_count']}")
    print(f"  Unmatched fields:      {summary['unmatched_count']}")
    print(f"  Mapping rules checked: {summary['mapping_rules_checked']}")

    print()
    print("Matched fields:")
    if not result["matched"]:
        print("  No matched fields found.")

    for field in result["matched"]:
        print(
            f"  - {field['source_file']}.{field['source_field']} "
            f"→ SupportType "
            f"rules={field['matched_rule_count']} "
            f"confidence={field['reasoner_confidence']}"
        )
        for strategy in field["resolution_strategies"]:
            print(f"    {_describe_resolution(strategy)}")

    print()
    print("Unmatched fields:")
    if not result["unmatched"]:
        print("  No unmatched fields found.")

    for field in result["unmatched"]:
        print(
            f"  - {field['source_file']}.{field['source_field']} "
            f"confidence={field['reasoner_confidence']}"
        )
        print(f"    reason: {field['reason']}")


if __name__ == "__main__":
    result = run_support_type_matcher()
    print_results(result)