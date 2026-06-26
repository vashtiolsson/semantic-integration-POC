from __future__ import annotations

import csv
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Optional

from pydantic import ValidationError

from src.models.support_type import (
    SupportGroupValue,
    SupportType,
    SupportTypeValue,
)


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data" / "synthetic"
MAPPINGS_FILE = PROJECT_ROOT / "semantic_specification" / "mappings.json"
JANE_PNR = "20000421-1234"

SUPPORT_GROUP_BY_TYPE = {
    "StudyGrant": "StudySupport",
    "StudyLoan": "StudySupport",
    "ActivitySupport": "WorkSupport",
}

PERSON_ID_FIELDS = ["personal_id", "person_id", "pnr"]

RECORD_ID_FIELDS = [
    "record_id",
    "decision_id",
    "case_id",
    "payment_id",
    "period_id",
    "activity_id",
]

_COPY_SUFFIX_RE = re.compile(r"\s*\(\d+\)(?=\.csv$)", re.IGNORECASE)


def canonical_csv_name(filename: str) -> str:
    name = str(filename).strip().lower()
    name = _COPY_SUFFIX_RE.sub("", name)
    name = name.replace(" copy.csv", ".csv")
    return name


def load_mappings(path: Path = MAPPINGS_FILE) -> list[dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8"))["rules"]


def _safe_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    if text == "":
        return None
    return text


def _normalize_key(value: Any) -> Optional[str]:
    text = _safe_text(value)
    if text is None:
        return None
    return text.lower()


def _normalize_value_map(value_map: dict[str, str]) -> dict[str, str]:
    return {
        str(source_key).strip().lower(): target_value
        for source_key, target_value in value_map.items()
    }


def _unwrap_rule(item: dict[str, Any]) -> dict[str, Any]:
    if "rule" in item and isinstance(item["rule"], dict):
        rule = dict(item["rule"])
        if item.get("source_file"):
            rule.setdefault("actual_source_file", item["source_file"])
        return rule
    return dict(item)


def _get_source_value_field(rule: dict[str, Any]) -> str:
    return rule.get("source_value_field") or rule["source_field"]


def _get_source_description_field(rule: dict[str, Any]) -> Optional[str]:
    return rule.get("source_description_field") or rule.get("description_field")


def _get_mapping_rule_id(rule: dict[str, Any]) -> str:
    if rule.get("id"):
        return rule["id"]
    source_file = rule["source_file"].replace(".csv", "")
    source_field = rule["source_field"]
    return f"support.{source_file}.{source_field}"


def _row_belongs_to_person(row: dict[str, Any], personal_id: str) -> bool:
    return any(
        _safe_text(row.get(field)) == personal_id
        for field in PERSON_ID_FIELDS
    )


def _infer_source_record_id(row: dict[str, Any], row_idx: int) -> str:
    for field in RECORD_ID_FIELDS:
        value = _safe_text(row.get(field))
        if value is not None:
            return f"{field}:{value}"
    return f"row{row_idx}"


def _resolve_csv_path(data_dir: Path, source_file: str) -> Optional[Path]:
    exact_path = data_dir / source_file
    if exact_path.exists():
        return exact_path
    expected = canonical_csv_name(source_file)
    for candidate in sorted(data_dir.glob("*.csv")):
        if canonical_csv_name(candidate.name) == expected:
            return candidate
    return None


def _resolve_target_support_type(
    rule: dict[str, Any],
    source_key: str,
) -> Optional[str]:
    value_scope = rule.get("value_scope")
    if value_scope == "any":
        return rule.get("default_type")
    if value_scope == "mapped":
        value_map = _normalize_value_map(rule.get("value_map") or {})
        return value_map.get(source_key)
    if "target_value_map" in rule:
        return _normalize_value_map(rule["target_value_map"]).get(source_key)
    if "target_value" in rule:
        return rule["target_value"]
    return None


def _resolve_target_support_group(
    rule: dict[str, Any],
    source_key: str,
    target_support_type: str,
) -> Optional[str]:
    if "target_group" in rule:
        return rule["target_group"]
    if "target_group_map" in rule:
        group_map = _normalize_value_map(rule["target_group_map"])
        mapped = group_map.get(source_key)
        if mapped is not None:
            return mapped
    return SUPPORT_GROUP_BY_TYPE.get(target_support_type)


def transform_support_type(
    personal_id: str = JANE_PNR,
    mappings: Optional[list[dict[str, Any]]] = None,
    data_dir: Optional[Path] = None,
) -> list[SupportType]:
    if data_dir is None:
        data_dir = DATA_DIR

    print("\n[TRANSFORMER] Starting SupportType transformation", flush=True)
    print(f"[TRANSFORMER] Person ID: {personal_id}", flush=True)
    print(f"[TRANSFORMER] Data directory: {data_dir}", flush=True)

    if mappings is None:
        print(
            f"[TRANSFORMER] No mappings passed in. Loading mapping file: {MAPPINGS_FILE}",
            flush=True,
        )
        mappings = load_mappings()
    else:
        print("[TRANSFORMER] Using matcher-approved mappings", flush=True)

    rules: list[dict[str, Any]] = []

    for item in mappings:
        rule = _unwrap_rule(item)
        target_class = rule.get("target_class") or rule.get("target_concept")
        if target_class is not None and target_class != "SupportType":
            continue
        if not rule.get("source_file") or not rule.get("source_field"):
            continue
        rules.append(rule)

    print(f"[TRANSFORMER] SupportType rules received: {len(rules)}", flush=True)

    rules_by_path: dict[Path, list[dict[str, Any]]] = defaultdict(list)

    for rule in rules:
        requested_file = rule.get("actual_source_file") or rule["source_file"]
        path = _resolve_csv_path(data_dir, requested_file)
        if path is None:
            print(
                f"[TRANSFORMER] ⚠ {requested_file} not found in {data_dir} "
                f"— skipping rule {rule.get('id')}",
                flush=True,
            )
            continue
        rules_by_path[path].append(rule)

    print(
        f"[TRANSFORMER] Source files to transform: {len(rules_by_path)}",
        flush=True,
    )

    support_types: list[SupportType] = []
    seen_support_type_keys: set[tuple[str, str, str, str]] = set()

    for path, file_rules in sorted(rules_by_path.items(), key=lambda item: item[0].name):
        print(f"[TRANSFORMER] Reading file: {path.name}", flush=True)

        with path.open(encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)

            for row_idx, row in enumerate(reader):
                if not _row_belongs_to_person(row, personal_id):
                    continue

                print(
                    f"[TRANSFORMER] Found row for person in {path.name}, row {row_idx}",
                    flush=True,
                )

                for rule in file_rules:
                    source_field = rule["source_field"]
                    source_value_field = _get_source_value_field(rule)
                    source_description_field = _get_source_description_field(rule)

                    source_value = _safe_text(row.get(source_value_field))
                    source_key = _normalize_key(source_value)

                    if source_value is None or source_key is None:
                        print(
                            f"[TRANSFORMER] Skipping empty source value in "
                            f"{path.name}.{source_value_field}",
                            flush=True,
                        )
                        continue

                    target_support_type = _resolve_target_support_type(
                        rule=rule,
                        source_key=source_key,
                    )

                    if target_support_type is None:
                        print(
                            f"[TRANSFORMER] No target mapping for "
                            f"{path.name}.{source_field}={source_value!r} — skipping",
                            flush=True,
                        )
                        continue

                    target_support_group = _resolve_target_support_group(
                        rule=rule,
                        source_key=source_key,
                        target_support_type=target_support_type,
                    )

                    if target_support_group is None:
                        print(
                            f"[TRANSFORMER] ⚠ No support group found for "
                            f"{path.name}.{source_field}={source_value!r} — skipping",
                            flush=True,
                        )
                        continue

                    deduplication_key = (
                        canonical_csv_name(path.name),
                        source_field.strip().lower(),
                        source_key,
                        target_support_type,
                    )

                    if deduplication_key in seen_support_type_keys:
                        print(
                            f"[TRANSFORMER] Duplicate resolved SupportType skipped: "
                            f"{path.name}.{source_field}={source_value!r} "
                            f"-> {target_support_type}",
                            flush=True,
                        )
                        continue

                    seen_support_type_keys.add(deduplication_key)

                    source_description = (
                        _safe_text(row.get(source_description_field))
                        if source_description_field
                        else None
                    )

                    try:
                        support_type = SupportType(
                            support_type=SupportTypeValue(target_support_type),
                            support_group=SupportGroupValue(target_support_group),
                            source_value=source_value,
                            source_description=source_description,
                            source_file=path.name,
                            source_field=source_field,
                            source_record_id=_infer_source_record_id(row, row_idx),
                            mapping_rule_id=_get_mapping_rule_id(rule),
                            mapping_rationale=rule.get("rationale"),
                        )

                    except (ValueError, ValidationError) as error:
                        print(
                            f"[TRANSFORMER] ⚠ Invalid SupportType skipped: "
                            f"{path.name}.{source_field}={source_value!r}",
                            flush=True,
                        )
                        print(f"[TRANSFORMER] Reason: {error}", flush=True)
                        continue

                    support_types.append(support_type)

                    print(
                        f"[TRANSFORMER] Created SupportType: "
                        f"{source_value!r} -> {target_support_type}",
                        flush=True,
                    )

    print(
        f"[TRANSFORMER] Finished. Created {len(support_types)} SupportType object(s).",
        flush=True,
    )

    return support_types


def _support_type_to_dict(st: SupportType) -> dict[str, Any]:
    if hasattr(st, "to_pipeline_json"):
        return st.to_pipeline_json()
    return {
        "support_type": st.support_type.value,
        "support_group": st.support_group.value,
        "source_value": st.source_value,
        "source_description": st.source_description,
        "source_field": st.source_field,
        "source_file": st.source_file,
        "source_record_id": st.source_record_id,
        "mapping_rule_id": st.mapping_rule_id,
        "mapping_rationale": st.mapping_rationale,
    }


def serialise_results(support_types: list[SupportType]) -> dict[str, Any]:
    return {
        "concept": "SupportType",
        "resolved_count": len(support_types),
        "support_types": [_support_type_to_dict(st) for st in support_types],
    }


def demo_jane() -> None:
    print("=" * 64)
    print(f"  SupportType transformer — {JANE_PNR} (Jane Doe)")
    print("=" * 64)

    support_types = transform_support_type(JANE_PNR)

    if not support_types:
        print("  No support types found.")
        print(f"  Expected CSVs in: {DATA_DIR}")
        return

    result = serialise_results(support_types)

    print("\n  Transformer JSON output:")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    demo_jane()