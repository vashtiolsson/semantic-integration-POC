from __future__ import annotations

import json
import textwrap
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data" / "synthetic"

PERSON_ID = "20000421-1234"

DIVIDER = "=" * 72
THIN = "-" * 72


def _header(title: str) -> None:
    print()
    print(DIVIDER)
    print(f"  {title}")
    print(DIVIDER)


def _subheader(title: str) -> None:
    print()
    print(f"  ── {title} ──")


def _indent(text: str, prefix: str = "      ") -> None:
    for line in textwrap.wrap(str(text), width=70, initial_indent=prefix,
                               subsequent_indent=prefix):
        print(line)


def _row(label: str, value: Any, width: int = 22) -> None:
    print(f"      {label:<{width}} {value}")


def run_and_print_reasoner() -> dict[str, Any]:
    from src.integration_pipeline.reasoner import run_support_type_reasoner

    _header("REASONER")
    print(
        "  Scans every CSV column available for this person and scores it.\n"
        "  Columns that reach the acceptance threshold are forwarded to the\n"
        "  Matcher. Everything else is recorded but discarded.\n"
    )
    print(f"  Person ID  : {PERSON_ID}")
    print(f"  Data dir   : {DATA_DIR}")

    output = run_support_type_reasoner(person_id=PERSON_ID, data_dir=DATA_DIR)
    summary = output.get("summary", {})

    _subheader("Accepted fields  →  forwarded to Matcher")
    accepted = output.get("fields", [])
    if not accepted:
        print("      (none)")
    for field in accepted:
        print()
        _row("File",       field.get("file") or field.get("source_file"))
        _row("Column",     field.get("name") or field.get("field") or field.get("source_field"))
        _row("Role",       field.get("field_role", "primary_mapping_field"))
        _row("Score",      field.get("confidence"))
        if field.get("rationale"):
            print(f"      {'Rationale':<22}", end=" ")
            _indent(field["rationale"], prefix="")

    _subheader("Review fields  →  flagged for human review, not forwarded")
    review = output.get("review_fields", [])
    if not review:
        print("      (none)")
    for field in review:
        print()
        _row("File",   field.get("file") or field.get("source_file"))
        _row("Column", field.get("name") or field.get("field") or field.get("source_field"))
        _row("Score",  field.get("confidence"))
        if field.get("rationale"):
            _row("Rationale", field.get("rationale"))

    _subheader("Context fields  →  kept for downstream enrichment, not mapped")
    context = output.get("context_fields", [])
    if not context:
        print("      (none)")
    for field in context:
        file_ = field.get("file") or field.get("source_file", "")
        col   = field.get("name") or field.get("field") or field.get("source_field", "")
        print(f"      {file_}.{col}")

    _subheader("Rejected fields  →  scored too low, discarded")
    rejected = output.get("rejected_fields", [])
    if not rejected:
        print("      (none)")
    for field in rejected:
        file_ = field.get("file") or field.get("source_file", "")
        col   = field.get("name") or field.get("field") or field.get("source_field", "")
        score = field.get("confidence", "")
        print(f"      {file_}.{col}  score={score}")

    return output


def run_and_print_matcher(reasoner_output: dict[str, Any]) -> dict[str, Any]:
    from src.integration_pipeline.matcher import (
        load_support_type_mapping_rules,
        match_fields_to_rules,
    )

    _header("MATCHER")
    print(
        "  Checks every Reasoner-accepted field against the approved mapping\n"
        "  rules in src/semantic_specification/mappings.json. Only fields with an\n"
        "  approved rule are forwarded to the Transformer.\n"
    )

    mapping_rules = load_support_type_mapping_rules()
    print(f"  Mapping rules loaded: {len(mapping_rules)}")

    reasoner_fields = reasoner_output.get("fields", [])
    print(f"  Reasoner fields to match: {len(reasoner_fields)}")

    matcher_output = match_fields_to_rules(
        reasoner_fields=reasoner_fields,
        mapping_rules=mapping_rules,
    )

    summary = matcher_output["summary"]
    _subheader("Summary")
    print(f"      Reasoner fields checked : {summary['total_reasoner_fields']}")
    print(f"      Matched (→ Transformer) : {summary['matched_count']}")
    print(f"      Unmatched (→ review)    : {summary['unmatched_count']}")
    print(f"      Mapping rules available : {summary['mapping_rules_checked']}")

    _subheader("Matched fields  →  approved rule found, forwarding to Transformer")
    if not matcher_output["matched"]:
        print("      (none)")
    for field in matcher_output["matched"]:
        print()
        _row("Field",          f"{field['source_file']}.{field['source_field']}")
        _row("Rule ID",        ", ".join(field["rule_ids"]) or "(unnamed)")
        _row("Confidence",     field["reasoner_confidence"])
        for strategy in field.get("resolution_strategies", []):
            scope = strategy.get("value_scope")
            group = strategy.get("target_group", "?")
            if scope == "any":
                _row("Resolution", f"field → {group}; any value → {strategy.get('default_type')}")
            elif scope == "mapped":
                pairs = ", ".join(
                    f"{k} → {v}" for k, v in (strategy.get("value_map") or {}).items()
                )
                _row("Resolution", f"field → {group}; mapped: {pairs}")

    _subheader("Unmatched fields  →  no approved rule, flagged for manual review")
    if not matcher_output["unmatched"]:
        print("      (none)")
    for field in matcher_output["unmatched"]:
        print()
        _row("Field",      f"{field['source_file']}.{field['source_field']}")
        _row("Confidence", field["reasoner_confidence"])
        _indent(field.get("reason", ""), prefix="      Reason: ")

    return matcher_output


def run_and_print_transformer(matcher_output: dict[str, Any]) -> list[Any]:
    from src.integration_pipeline.transformer import transform_support_type

    _header("TRANSFORMER")
    print(
        "  Reads raw CSV rows for this person, applies each approved mapping\n"
        "  rule, and creates validated SupportType Pydantic objects. Each\n"
        "  object maps a raw source value to a standardised ontology concept.\n"
    )
    print(f"  Person ID : {PERSON_ID}")
    print(f"  Data dir  : {DATA_DIR}")

    matched_items = matcher_output.get("matched", [])
    matched_rules = []
    for item in matched_items:
        matched_rules.extend(item.get("rules", []))

    print(f"\n  Rules passed to Transformer : {len(matched_rules)}")

    support_types = transform_support_type(
        personal_id=PERSON_ID,
        mappings=matched_rules,
        data_dir=DATA_DIR,
    )

    _subheader("SupportType objects created")
    if not support_types:
        print("      (none)")
        print()
        print("  Possible reasons:")
        print("  • The source CSV for this person has no matching rows.")
        print("  • No mapping rule covers the actual values in the CSV.")
        print("  • The source_field name in the rule doesn't match the CSV column.")
        return support_types

    for i, st in enumerate(support_types, start=1):
        print()
        print(f"      Object #{i}")
        _row("support_type",     st.support_type.value)
        _row("support_group",    st.support_group.value)
        _row("source_value",     st.source_value)
        if st.source_description:
            _row("source_descr.",    st.source_description)
        _row("source_file",      st.source_file)
        _row("source_field",     st.source_field)
        _row("source_record_id", st.source_record_id)
        _row("mapping_rule_id",  st.mapping_rule_id)
        if st.mapping_rationale:
            print(f"      {'mapping_rationale':<22}", end=" ")
            _indent(st.mapping_rationale, prefix="")

    from collections import Counter
    tally = Counter(st.source_file for st in support_types)
    _subheader("Objects per source file")
    for filename, count in sorted(tally.items()):
        note = f"  ← {count} rows matched" if count > 1 else ""
        print(f"      {filename:<45} {count} object(s){note}")

    print()
    print(f"  Total SupportType objects: {len(support_types)}")
    if len(support_types) != len(matched_rules):
        diff = len(support_types) - len(matched_rules)
        print(
            f"  ({len(matched_rules)} rules passed in, {len(support_types)} objects produced — "
            f"+{diff} because {diff} extra row(s) matched in the source data)"
        )

    return support_types


def print_response(support_types: list[Any]) -> None:
    from src.integration_pipeline.transformer import serialise_results

    _header("RESPONSE  (serialised output)")
    print(
        "  Clean JSON payload that would be returned by the pipeline\n"
        "  to the calling service.\n"
    )
    result = serialise_results(support_types)
    print(json.dumps(result, indent=2, ensure_ascii=False))


def run() -> None:
    print()
    print(DIVIDER)
    print("  SupportType Pipeline")
    print(DIVIDER)
    print(f"  Person ID : {PERSON_ID}")
    print(f"  Data dir  : {DATA_DIR}")
    print()
    print("  Stages covered:")
    print("    Reasoner    — score CSV columns, accept candidate fields")
    print("    Matcher     — verify accepted fields have approved mapping rules")
    print("    Transformer — apply rules, create SupportType objects")
    print("    Response    — serialise final output")

    reasoner_output  = run_and_print_reasoner()
    matcher_output   = run_and_print_matcher(reasoner_output)

    print()
    print(THIN)
    print("  NOTE — Why the counts differ between stages")
    print(THIN)
    print(
        "  The Reasoner counts COLUMNS (one per CSV column that scored high\n"
        "  enough). The Matcher counts RULES (one per column). The Transformer\n"
        "  counts OBJECTS (one per rule × matching row — so if a person has\n"
        "  two rows in the same file, or a rule with value_scope=mapped fires\n"
        "  on two different values in the same file, the object count grows).\n"
    )

    matched_items = matcher_output.get("matched", [])
    multi_value_rules = [
        (item["source_file"], item["source_field"],
         list((item["rules"][0].get("value_map") or {}).keys()))
        for item in matched_items
        if item.get("rules") and item["rules"][0].get("value_scope") == "mapped"
    ]
    if multi_value_rules:
        print("  Rules with value_scope=mapped (one rule → N possible objects):")
        for src_file, src_field, values in multi_value_rules:
            print(f"    {src_file}.{src_field}  →  {values}")
        print()

    print(THIN)

    support_types = run_and_print_transformer(matcher_output)
    print_response(support_types)

    _header("PIPELINE COMPLETE")
    print(f"  Person ID           : {PERSON_ID}")
    print(f"  SupportType objects : {len(support_types)}")
    print()


if __name__ == "__main__":
    run()