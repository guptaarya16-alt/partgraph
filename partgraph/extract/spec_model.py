"""The strict shape of an extracted spec sheet.

Pydantic checks every value before it reaches the database. Missing values are
allowed (None means 'not on the document'), but values that are present must
make sense: positive sizes, a known category, a single-letter revision.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Category = Literal["bracket", "panel", "housing", "shaft", "bushing", "fastener"]

# Generous upper limits: a value above these is far more likely a unit mistake than a real part.
MAX_SIZE_MM = 2000.0


class SpecSheet(BaseModel):
    # extra="forbid": the model only has the fields we define. Text in a document
    # can never add a field like 'approved_substitute', however it is phrased.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    doc_id: str
    part_name: str | None = None
    part_ref: str | None = None            # drawing / part number as printed
    revision: str | None = Field(default=None, pattern=r"^[A-Z]$")
    category: Category | None = None
    material: str | None = None
    thickness_mm: float | None = Field(default=None, gt=0, le=MAX_SIZE_MM)
    width_mm: float | None = Field(default=None, gt=0, le=MAX_SIZE_MM)
    length_mm: float | None = Field(default=None, gt=0, le=MAX_SIZE_MM)
    outer_diameter_mm: float | None = Field(default=None, gt=0, le=MAX_SIZE_MM)
    hole_count: int | None = Field(default=None, ge=0, le=100)
    hole_diameter_mm: float | None = Field(default=None, gt=0, le=MAX_SIZE_MM)
    hole_spacing_mm: float | None = Field(default=None, gt=0, le=MAX_SIZE_MM)
    notes: str | None = None               # untrusted free text, kept as data only

    # Where each value came from: field name -> the exact line on the document.
    evidence: dict[str, str] = Field(default_factory=dict)

    @field_validator("category", "material", mode="before")
    @classmethod
    def lowercase(cls, value):
        return value.lower() if isinstance(value, str) else value
