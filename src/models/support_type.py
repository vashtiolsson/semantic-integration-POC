from __future__ import annotations

from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, field_validator, model_validator


class SupportTypeValue(str, Enum):
    StudyGrant = "StudyGrant"
    StudyLoan = "StudyLoan"
    ActivitySupport = "ActivitySupport"


class SupportGroupValue(str, Enum):
    StudySupport = "StudySupport"
    WorkSupport = "WorkSupport"


class SupportType(BaseModel):
    support_type: SupportTypeValue
    support_group: SupportGroupValue
    source_value: str
    source_description: Optional[str] = None
    source_file: str
    source_field: str
    source_record_id: str
    mapping_rule_id: str
    mapping_rationale: Optional[str] = None

    @field_validator(
        "source_value",
        "source_file",
        "source_field",
        "source_record_id",
        "mapping_rule_id",
    )
    @classmethod
    def required_text_fields_must_not_be_empty(cls, value: str) -> str:
        if value is None or str(value).strip() == "":
            raise ValueError("field must not be empty")
        return str(value).strip()

    @model_validator(mode="after")
    def support_type_and_group_must_match(self) -> "SupportType":
        expected_group_by_type = {
            SupportTypeValue.ActivitySupport: SupportGroupValue.WorkSupport,
            SupportTypeValue.StudyGrant: SupportGroupValue.StudySupport,
            SupportTypeValue.StudyLoan: SupportGroupValue.StudySupport,
        }

        expected_group = expected_group_by_type[self.support_type]
        if self.support_group != expected_group:
            raise ValueError(
                f"{self.support_type.value} must belong to {expected_group.value}, "
                f"not {self.support_group.value}"
            )

        return self

    def to_pipeline_json(self) -> dict[str, Any]:
        return {
            "support_type": self.support_type.value,
            "support_group": self.support_group.value,
            "source_value": self.source_value,
            "source_description": self.source_description,
            "source_field": self.source_field,
            "source_file": self.source_file,
            "source_record_id": self.source_record_id,
            "mapping_rule_id": self.mapping_rule_id,
            "mapping_rationale": self.mapping_rationale,
        }