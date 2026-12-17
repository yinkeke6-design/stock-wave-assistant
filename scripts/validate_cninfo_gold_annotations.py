#!/usr/bin/env python3
"""Fail-closed quality gate for human CNINFO PDF gold annotations.

Blank rows are allowed as an explicit unreviewed queue. Once a row is annotated,
the semantic label, materiality, page/quote evidence and review protocol are mandatory.
"""
from __future__ import annotations

import argparse
import csv
from pathlib import Path

LABELS = {
    "BID_WIN": {"PREQUALIFIED_CANDIDATE", "FORMAL_AWARD_NOTICE", "CONTRACT_SIGNED_AFTER_AWARD",
                "PROJECT_EXECUTION_UPDATE", "FAILED_OR_WITHDRAWN", "UNCERTAIN"},
    "ORDER_CONTRACT": {"FRAMEWORK_ONLY", "MATERIAL_CONTRACT_SIGNED", "CONTRACT_PROGRESS",
                       "CONTRACT_CHANGE_OR_TERMINATION", "BID_RELATED_NOT_CONTRACT",
                       "LEGAL_MENTION_ONLY", "UNCERTAIN"},
    "EARNINGS_FORECAST": {"FIRST_FORECAST", "FORECAST_REVISION", "EARNINGS_FLASH",
                          "FORMAL_REPORT", "UNCERTAIN"},
}
MATERIALITY = {"HIGH", "MEDIUM", "LOW", "NOT_STATED", "UNCERTAIN"}
GOLD_FIELDS = (
    "semantic_stage_gold", "economic_materiality_gold", "amount_gold", "counterparty_gold",
    "profit_impact_gold", "evidence_page", "evidence_quote", "reviewer_1", "reviewer_2",
    "adjudication", "notes",
)
REQUIRED_ON_ANNOTATION = (
    "semantic_stage_gold", "economic_materiality_gold", "evidence_page",
    "evidence_quote", "reviewer_1", "adjudication",
)


def validate_rows(rows):
    errors = []
    seen_events = set()
    for line_no, row in enumerate(rows, start=2):
        values = {key: (row.get(key) or "").strip() for key in GOLD_FIELDS}
        if not any(values.values()):
            continue  # explicitly unreviewed queue row
        kind = (row.get("kind") or "").strip()
        event_key = ((row.get("code") or "").strip(), (row.get("announcement_id") or "").strip())
        if all(event_key):
            if event_key in seen_events:
                errors.append(f"line {line_no}: duplicate code/announcement_id {event_key!r}")
            seen_events.add(event_key)
        label = values["semantic_stage_gold"]
        if kind not in LABELS:
            errors.append(f"line {line_no}: unsupported kind {kind!r}")
        elif label not in LABELS[kind]:
            errors.append(f"line {line_no}: invalid semantic_stage_gold {label!r} for {kind}")
        if values["economic_materiality_gold"] not in MATERIALITY:
            errors.append(f"line {line_no}: invalid economic_materiality_gold")
        adjudication = values["adjudication"]
        if adjudication not in LABELS.get(kind, set()):
            errors.append(f"line {line_no}: adjudication must be a controlled semantic label for {kind}")
        if adjudication and label and adjudication != label:
            errors.append(f"line {line_no}: adjudication must match semantic_stage_gold final label")
        if adjudication and not values["notes"]:
            errors.append(f"line {line_no}: adjudication requires a written rationale in notes")
        for key in REQUIRED_ON_ANNOTATION:
            if not values[key]:
                errors.append(f"line {line_no}: annotated row missing {key}")
        page = values["evidence_page"]
        if page:
            try:
                if int(page) < 1:
                    raise ValueError
            except ValueError:
                errors.append(f"line {line_no}: evidence_page must be a positive integer")
        quote = values["evidence_quote"]
        if quote and len(quote) < 8:
            errors.append(f"line {line_no}: evidence_quote is too short to audit")
        reviewer_1, reviewer_2 = values["reviewer_1"], values["reviewer_2"]
        if reviewer_2 and reviewer_1 and reviewer_1.casefold() == reviewer_2.casefold():
            note = values["notes"].casefold()
            if "same-reviewer" not in note or "blind" not in note:
                errors.append(f"line {line_no}: same reviewer requires notes to declare same-reviewer and blind second pass")
        elif not reviewer_2:
            note = values["notes"].casefold()
            if "same-reviewer" not in note or "blind" not in note:
                errors.append(f"line {line_no}: reviewer_2 required unless delayed same-reviewer blind pass is documented")
    return errors


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("csv_path", nargs="?", default="data/research/cninfo_pdf_gold_standard_template.csv")
    args = parser.parse_args()
    with Path(args.csv_path).open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    errors = validate_rows(rows)
    if errors:
        for error in errors:
            print(error)
        raise SystemExit(f"BLOCKED: {len(errors)} gold-annotation validation error(s)")
    annotated = sum(any((row.get(k) or "").strip() for k in GOLD_FIELDS) for row in rows)
    print(f"PASS: {len(rows)} queue rows; {annotated} annotated; {len(rows)-annotated} explicitly unreviewed")


if __name__ == "__main__":
    main()
