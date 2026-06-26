from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any, Optional


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data" / "synthetic"

MAX_REASONER_CONFIDENCE = 0.95
ACCEPTANCE_THRESHOLD = 0.65

_COPY_SUFFIX_RE = re.compile(r"\s*\(\d+\)(?=\.csv$)", re.IGNORECASE)


def canonical_csv_name(filename: str) -> str:
    return _COPY_SUFFIX_RE.sub("", str(filename).strip()).lower()


SUPPORT_TYPE_FIELD_PATTERNS = {
    "support_type": 0.82,
    "benefit_type": 0.80,
    "benefit_group_code": 0.78,
    "amount_type_code": 0.76,
    "grant_code": 0.74,
    "payment_benefit_type": 0.82,
    "period_benefit_type": 0.80,
    "benefit_group": 0.55,
    "amount_type": 0.55,
    "support_form_code": 0.50,
    "support_form": 0.45,
    "decision_type": 0.42,
}

PRIMARY_SOURCE_FIELD_NAMES = {
    "support_type",
    "benefit_type",
    "benefit_group_code",
    "amount_type_code",
    "grant_code",
    "payment_benefit_type",
    "period_benefit_type",
}

CONTEXT_EXACT_FIELDS = {
    "support_form_code",
    "support_form",
    "loan_applied",
    "grant_applied",
    "application_type",
    "measure_code",
    "measure_description",
}

EVIDENCE_EXACT_FIELDS = {
    "decision_type",
    "decision_status",
    "case_status",
    "status",
}

NEGATIVE_EXACT_FIELDS = {
    "personal_id",
    "person_id",
    "pnr",
    "case_id",
    "decision_id",
    "payment_id",
    "period_id",
    "activity_id",
    "date",
    "start_date",
    "end_date",
    "week",
    "month",
    "amount",
    "amount_sek",
    "total_amount",
    "total_amount_sek",
    "gross_amount_sek",
    "net_amount_sek",
    "tax_withheld_sek",
    "currency",
    "sek",
    "pct",
    "scope",
}

DESCRIPTION_OR_LABEL_KEYWORDS = [
    "description",
    "label",
    "text",
    "name",
]

KNOWN_SUPPORT_VALUES = {
    "activity support",
    "activity_support",
    "activitysupport",
    "fk:as",
    "as",
    "student_grant",
    "study_grant",
    "student_loan",
    "study_loan",
    "studygrant",
    "studyloan",
    "grant",
    "loan",
    "grund",
    "grundb",
    "grundl",
}


def _read_csv(file_path: Path) -> list[dict[str, Any]]:
    with open(file_path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        return list(reader)


def read_csv_samples(file_path: Path, sample_size: int = 30) -> dict[str, list[str]]:
    with open(file_path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)

        if reader.fieldnames is None:
            raise ValueError(f"No columns found in {file_path}")

        samples = {column: [] for column in reader.fieldnames}

        for index, row in enumerate(reader):
            if index >= sample_size:
                break

            for column in reader.fieldnames:
                samples[column].append(row.get(column, ""))

    return samples


def normalize_text(value: Any) -> str:
    return str(value).strip().lower()


def is_description_or_label_field(column_name: str) -> bool:
    column_text = column_name.lower()
    return any(keyword in column_text for keyword in DESCRIPTION_OR_LABEL_KEYWORDS)


def detect_support_type_values(values: list[Any]) -> tuple[bool, float, list[str]]:
    checked = 0
    matches = 0
    matched_values: list[str] = []

    for value in values:
        if value is None or value == "":
            continue

        text = normalize_text(value)

        if text == "nan":
            continue

        checked += 1

        if text in KNOWN_SUPPORT_VALUES:
            matches += 1

            if text not in matched_values:
                matched_values.append(text)

    if checked == 0:
        return False, 0.0, []

    ratio = matches / checked
    return ratio >= 0.30, ratio, matched_values


def score_column_name(column_name: str) -> tuple[float, list[str]]:
    column_text = column_name.lower()

    score = 0.0
    reasons: list[str] = []

    best_pattern = None
    best_weight = 0.0

    for pattern, weight in SUPPORT_TYPE_FIELD_PATTERNS.items():
        if pattern in column_text and weight > best_weight:
            best_pattern = pattern
            best_weight = weight

    if best_pattern is not None:
        score += best_weight
        reasons.append(
            f"column name matches SupportType pattern '{best_pattern}' "
            f"(weight={best_weight})"
        )

    if column_text in NEGATIVE_EXACT_FIELDS:
        score -= 0.55
        reasons.append("column name is known non-support metadata")

    if is_description_or_label_field(column_name):
        score -= 0.40
        reasons.append("column appears to be descriptive text rather than the source value")

    return score, reasons


def classify_field_role(
    column_name: str,
    confidence: float,
    matched_values: list[str],
) -> tuple[str, str]:
    column_text = column_name.lower()
    has_value_evidence = len(matched_values) > 0

    if column_text in NEGATIVE_EXACT_FIELDS:
        return "rejected_field", "field is known metadata or non-SupportType data"

    if is_description_or_label_field(column_name):
        return "descriptor_field", "field looks like a label or description field"

    if column_text in CONTEXT_EXACT_FIELDS:
        return "context_field", "field is useful context, but too broad for final SupportType mapping"

    if column_text in EVIDENCE_EXACT_FIELDS:
        return "evidence_field", "field may support interpretation, but should not drive final SupportType mapping"

    if (
        column_text in PRIMARY_SOURCE_FIELD_NAMES
        and confidence >= ACCEPTANCE_THRESHOLD
    ):
        return (
            "primary_mapping_field",
            "field is an approved primary SupportType source field; "
            "value resolution is handled by approved mapping rules",
        )

    if confidence >= ACCEPTANCE_THRESHOLD and has_value_evidence:
        return "review_field", "field has SupportType evidence but is not an approved primary source field"

    if has_value_evidence:
        return "review_field", "field contains SupportType-like values but confidence is below automatic threshold"

    return "rejected_field", "no strong SupportType evidence"


def status_from_role(field_role: str) -> str:
    if field_role == "primary_mapping_field":
        return "accepted"

    if field_role in {"context_field", "evidence_field", "descriptor_field"}:
        return "context"

    if field_role == "review_field":
        return "review"

    return "rejected"


def color_from_role(field_role: str) -> str:
    return {
        "primary_mapping_field": "teal",
        "review_field": "amber",
        "descriptor_field": "blue",
        "context_field": "slate",
        "evidence_field": "purple",
        "rejected_field": "gray",
    }.get(field_role, "gray")


def infer_description_field(
    source_field: str,
    all_columns: list[str],
) -> str | None:
    source_lower = source_field.lower()
    columns_by_lower = {column.lower(): column for column in all_columns}

    candidates: list[str] = []

    specific_candidates = {
        "amount_type_code": [
            "amount_type_label",
            "amount_type_description",
        ],
        "support_form_code": [
            "support_form_description",
            "support_form_label",
        ],
        "benefit_group_code": [
            "benefit_group_description",
            "benefit_group_label",
        ],
        "grant_code": [
            "grant_description",
            "grant_label",
        ],
        "benefit_type": [
            "benefit_type_description",
            "benefit_type_label",
        ],
        "support_type": [
            "support_type_description",
            "support_type_label",
            "support_form_description",
        ],
        "payment_benefit_type": [
            "payment_benefit_type_description",
            "payment_benefit_type_label",
        ],
        "period_benefit_type": [
            "period_benefit_type_description",
            "period_benefit_type_label",
        ],
    }

    candidates.extend(specific_candidates.get(source_lower, []))

    if source_lower.endswith("_code"):
        stem = source_lower.removesuffix("_code")
        candidates.extend(
            [
                f"{stem}_label",
                f"{stem}_description",
                f"{stem}_text",
                f"{stem}_name",
            ]
        )

    if source_lower.endswith("_type"):
        candidates.extend(
            [
                f"{source_lower}_label",
                f"{source_lower}_description",
            ]
        )

    for candidate in candidates:
        if candidate in columns_by_lower:
            return columns_by_lower[candidate]

    return None


def suggest_support_type_value_map(sample_values: list[Any]) -> dict[str, str]:
    suggestions: dict[str, str] = {}

    known_values = {
        "grundb": "StudyGrant",
        "grundl": "StudyLoan",
        "as": "ActivitySupport",
        "fk:as": "ActivitySupport",
        "activity support": "ActivitySupport",
        "activity_support": "ActivitySupport",
        "activitysupport": "ActivitySupport",
        "study grant": "StudyGrant",
        "study loan": "StudyLoan",
        "student_grant": "StudyGrant",
        "student_loan": "StudyLoan",
        "study_grant": "StudyGrant",
        "study_loan": "StudyLoan",
        "studygrant": "StudyGrant",
        "studyloan": "StudyLoan",
        "grant": "StudyGrant",
        "loan": "StudyLoan",
        "grund": "UnknownNeedsReview",
    }

    for value in sample_values:
        if value is None or value == "":
            continue

        text_value = str(value).strip()
        normalized_value = text_value.lower()

        if text_value in suggestions:
            continue

        suggestions[text_value] = known_values.get(
            normalized_value,
            "UnknownNeedsReview",
        )

    return suggestions


def classify_support_type_field(
    source_file: str,
    column_name: str,
    sample_values: list[Any],
    all_columns: list[str],
) -> dict[str, Any]:
    score, reasons = score_column_name(column_name)

    is_support_like, ratio, matched_values = detect_support_type_values(sample_values)

    if is_support_like:
        value_score = min(0.18, ratio * 0.25)
        score += value_score
        reasons.append(
            f"sample values match known SupportType values "
            f"(ratio={round(ratio, 2)}, value_score={round(value_score, 2)})"
        )

    unique_values = {
        str(value).strip().lower()
        for value in sample_values
        if value is not None and str(value).strip() != ""
    }

    if 0 < len(unique_values) <= 5:
        score += 0.04
        reasons.append("values appear low-cardinality/categorical")

    confidence = round(
        max(min(score, MAX_REASONER_CONFIDENCE), 0.0),
        2,
    )

    field_role, role_reason = classify_field_role(
        column_name=column_name,
        confidence=confidence,
        matched_values=matched_values,
    )

    is_main_source_value_field = field_role == "primary_mapping_field"

    source_description_field = None

    if is_main_source_value_field:
        source_description_field = infer_description_field(
            source_field=column_name,
            all_columns=all_columns,
        )

    reasons.append(f"role={field_role}: {role_reason}")

    return {
        "source_file": source_file,
        "source_field": column_name,
        "target_concept": "SupportType" if is_main_source_value_field else None,
        "target_model_field": "source_value" if is_main_source_value_field else None,
        "ontology_class": "SupportType" if is_main_source_value_field else None,
        "source_description_field": source_description_field,
        "confidence": confidence,
        "threshold": ACCEPTANCE_THRESHOLD,
        "matched_values": matched_values,
        "reason": "; ".join(reasons),
        "reasons": reasons,
        "field_role": field_role,
        "role_reason": role_reason,
        "status": status_from_role(field_role),
        "color": color_from_role(field_role),
        "scoring": [
            {
                "type": "field_name_value_and_role_classification",
                "score": confidence,
                "field_role": field_role,
                "explanation": "; ".join(reasons),
            }
        ],
        "is_main_source_value_field": is_main_source_value_field,
    }


def _base_field_payload(
    csv_file_name: str,
    column_name: str,
    sample_values: list[Any],
    classification: dict[str, Any],
) -> dict[str, Any]:
    value_map = suggest_support_type_value_map(sample_values)

    return {
        "id": f"{csv_file_name}::{column_name}",
        "name": column_name,
        "field": column_name,
        "file": csv_file_name,
        "canonical_file": canonical_csv_name(csv_file_name),
        "type": "categorical",
        "status": classification.get("status"),
        "color": classification.get("color"),
        "concept": "SupportType" if classification.get("is_main_source_value_field") else None,
        "target_concept": classification.get("target_concept"),
        "target_model_field": classification.get("target_model_field"),
        "ontology_class": classification.get("ontology_class"),
        "matching_role": (
            "candidate_source_value_field"
            if classification.get("is_main_source_value_field")
            else None
        ),
        "field_role": classification.get("field_role"),
        "role_reason": classification.get("role_reason"),
        "confidence": classification.get("confidence"),
        "threshold": classification.get("threshold", ACCEPTANCE_THRESHOLD),
        "samples": sample_values[:10],
        "source_values": sorted(set(str(v) for v in sample_values)),
        "matched_values": classification.get("matched_values", []),
        "suggested_target_value_map": value_map,
        "has_unknown_suggestions": any(
            value == "UnknownNeedsReview" for value in value_map.values()
        ),
        "rationale": classification.get("reason", ""),
        "scoring": classification.get("scoring", []),
        "source_description_field": classification.get("source_description_field"),
        "mapping_rule_id": (
            f"{Path(csv_file_name).stem}_{column_name}_to_support_type"
        ),
    }


def run_support_type_reasoner(
    person_id: str = "20000421-1234",
    data_dir: Optional[Path] = None,
) -> dict[str, Any]:
    if data_dir is None:
        data_dir = DATA_DIR

    print(f"[REASONER] Scanning folder: {data_dir}", flush=True)
    print(f"[REASONER] Looking for person_id: {person_id}", flush=True)

    fields: list[dict[str, Any]] = []
    considered_fields: list[dict[str, Any]] = []
    other_fields: list[dict[str, Any]] = []

    review_fields: list[dict[str, Any]] = []
    context_fields: list[dict[str, Any]] = []
    rejected_fields: list[dict[str, Any]] = []
    empty_fields: list[dict[str, Any]] = []

    csv_files = sorted(data_dir.glob("*.csv"))

    print(f"[REASONER] CSV files found: {len(csv_files)}", flush=True)

    for csv_file in csv_files:
        print(f"[REASONER] Reading file: {csv_file.name}", flush=True)

        rows = _read_csv(csv_file)

        if not rows:
            print(f"[REASONER] Skipped empty file: {csv_file.name}", flush=True)
            continue

        all_columns = list(rows[0].keys())

        person_rows = [
            row for row in rows
            if row.get("personal_id") == person_id
            or row.get("person_id") == person_id
            or row.get("pnr") == person_id
        ]

        print(
            f"[REASONER] Rows for person in {csv_file.name}: {len(person_rows)}",
            flush=True,
        )

        sample_rows = person_rows if person_rows else rows

        for column_name in all_columns:
            sample_values = [
                row.get(column_name)
                for row in sample_rows
                if row.get(column_name) not in [None, ""]
            ]

            if not sample_values:
                empty_payload = {
                    "id": f"{csv_file.name}::{column_name}",
                    "file": csv_file.name,
                    "field": column_name,
                    "name": column_name,
                    "status": "empty",
                    "field_role": "empty_field",
                    "confidence": 0.0,
                    "whySkipped": "Column has no non-empty values for this person or fallback sample.",
                }
                empty_fields.append(empty_payload)
                other_fields.append(empty_payload)
                continue

            classification = classify_support_type_field(
                source_file=csv_file.name,
                column_name=column_name,
                sample_values=sample_values[:30],
                all_columns=all_columns,
            )

            payload = _base_field_payload(
                csv_file_name=csv_file.name,
                column_name=column_name,
                sample_values=sample_values,
                classification=classification,
            )

            confidence = payload.get("confidence", 0)
            field_role = payload.get("field_role")

            if field_role == "primary_mapping_field":
                print(
                    f"[REASONER] ACCEPTED: {csv_file.name}.{column_name} "
                    f"confidence={confidence} role={field_role}",
                    flush=True,
                )
                fields.append(payload)

            else:
                considered_payload = {
                    **payload,
                    "whyRejected": payload.get("role_reason"),
                }
                considered_fields.append(considered_payload)

                if field_role == "review_field":
                    review_fields.append(considered_payload)
                    print(
                        f"[REASONER] REVIEW: {csv_file.name}.{column_name} "
                        f"confidence={confidence} role={field_role}",
                        flush=True,
                    )

                elif field_role in {"context_field", "evidence_field", "descriptor_field"}:
                    context_fields.append(considered_payload)
                    print(
                        f"[REASONER] CONTEXT: {csv_file.name}.{column_name} "
                        f"confidence={confidence} role={field_role}",
                        flush=True,
                    )

                else:
                    rejected_fields.append(considered_payload)

    print(f"[REASONER] Finished. Accepted fields: {len(fields)}", flush=True)
    print(f"[REASONER] Review fields: {len(review_fields)}", flush=True)
    print(f"[REASONER] Context/evidence fields: {len(context_fields)}", flush=True)
    print(f"[REASONER] Rejected fields: {len(rejected_fields)}", flush=True)

    return {
        "fields": fields,
        "considered_fields": considered_fields,
        "other_fields": other_fields,
        "review_fields": review_fields,
        "context_fields": context_fields,
        "rejected_fields": rejected_fields,
        "empty_fields": empty_fields,
        "summary": {
            "accepted_primary_mapping_fields": len(fields),
            "review_fields": len(review_fields),
            "context_or_evidence_fields": len(context_fields),
            "rejected_fields": len(rejected_fields),
            "empty_fields": len(empty_fields),
            "total_fields_checked": (
                len(fields)
                + len(review_fields)
                + len(context_fields)
                + len(rejected_fields)
                + len(empty_fields)
            ),
        },
        "scoring_model": {
            "type": "field_name_value_and_role_classification",
            "max_confidence": MAX_REASONER_CONFIDENCE,
            "acceptance_threshold": ACCEPTANCE_THRESHOLD,
            "primary_source_field_names": sorted(PRIMARY_SOURCE_FIELD_NAMES),
            "context_exact_fields": sorted(CONTEXT_EXACT_FIELDS),
            "evidence_exact_fields": sorted(EVIDENCE_EXACT_FIELDS),
        },
    }


def run_support_type_reasoner_on_csv(file_path: Path) -> dict[str, Any]:
    samples = read_csv_samples(file_path)
    all_columns = list(samples.keys())

    accepted_fields: list[dict[str, Any]] = []
    considered_fields: list[dict[str, Any]] = []
    review_fields: list[dict[str, Any]] = []
    context_fields: list[dict[str, Any]] = []
    rejected_fields: list[dict[str, Any]] = []
    empty_fields: list[dict[str, Any]] = []

    for column_name, values in samples.items():
        sample_values = [
            value
            for value in values
            if value is not None and str(value).strip() != ""
        ]

        if not sample_values:
            empty_fields.append(
                {
                    "id": f"{file_path.name}::{column_name}",
                    "file": file_path.name,
                    "field": column_name,
                    "name": column_name,
                    "status": "empty",
                    "field_role": "empty_field",
                    "confidence": 0.0,
                    "whySkipped": "Column has no non-empty sample values.",
                }
            )
            continue

        classification = classify_support_type_field(
            source_file=file_path.name,
            column_name=column_name,
            sample_values=sample_values,
            all_columns=all_columns,
        )

        payload = _base_field_payload(
            csv_file_name=file_path.name,
            column_name=column_name,
            sample_values=sample_values,
            classification=classification,
        )

        if payload["field_role"] == "primary_mapping_field":
            accepted_fields.append(payload)
        else:
            considered_payload = {
                **payload,
                "whyRejected": payload.get("role_reason"),
            }
            considered_fields.append(considered_payload)

            if payload["field_role"] == "review_field":
                review_fields.append(considered_payload)
            elif payload["field_role"] in {"context_field", "evidence_field", "descriptor_field"}:
                context_fields.append(considered_payload)
            else:
                rejected_fields.append(considered_payload)

    return {
        "source_file": file_path.name,
        "support_type_fields": accepted_fields,
        "fields": accepted_fields,
        "considered_fields": considered_fields,
        "other_fields": empty_fields,
        "review_fields": review_fields,
        "context_fields": context_fields,
        "rejected_fields": rejected_fields,
        "empty_fields": empty_fields,
        "summary": {
            "accepted_primary_mapping_fields": len(accepted_fields),
            "review_fields": len(review_fields),
            "context_or_evidence_fields": len(context_fields),
            "rejected_fields": len(rejected_fields),
            "empty_fields": len(empty_fields),
            "total_fields_checked": (
                len(accepted_fields)
                + len(review_fields)
                + len(context_fields)
                + len(rejected_fields)
                + len(empty_fields)
            ),
        },
    }


def run_support_type_reasoner_on_all_csvs(
    data_dir: Path = DATA_DIR,
) -> list[dict[str, Any]]:
    results = []

    for file_path in sorted(data_dir.glob("*.csv")):
        results.append(run_support_type_reasoner_on_csv(file_path))

    return results


def print_results(results: list[dict[str, Any]]) -> None:
    print("=" * 64)
    print("SupportType field mapping reasoner")
    print("=" * 64)

    for file_result in results:
        print()
        print(f"File: {file_result['source_file']}")

        if not file_result["support_type_fields"]:
            print("  No primary SupportType fields found.")

        else:
            print("  Primary SupportType mapping fields:")

            for field in file_result["support_type_fields"]:
                print(
                    f"    - {field['name']} "
                    f"→ target=SupportType.{field['target_model_field']}, "
                    f"confidence={field['confidence']}, "
                    f"role={field['field_role']}"
                )

                if field["source_description_field"]:
                    print(
                        f"      description field: "
                        f"{field['source_description_field']}"
                    )

                if field["matched_values"]:
                    print(
                        f"      matched values: "
                        f"{', '.join(field['matched_values'])}"
                    )

                if field["rationale"]:
                    print(f"      reason: {field['rationale']}")

        context_fields = file_result.get("context_fields", [])
        review_fields = file_result.get("review_fields", [])

        if review_fields:
            print("  Review fields:")
            for field in review_fields:
                print(
                    f"    - {field['name']} "
                    f"confidence={field['confidence']}, "
                    f"role={field['field_role']}, "
                    f"why={field['role_reason']}"
                )

        if context_fields:
            print("  Context/evidence fields:")
            for field in context_fields:
                print(
                    f"    - {field['name']} "
                    f"confidence={field['confidence']}, "
                    f"role={field['field_role']}, "
                    f"why={field['role_reason']}"
                )


if __name__ == "__main__":
    results = run_support_type_reasoner_on_all_csvs()
    print_results(results)