from typing import Annotated

from pydantic import BaseModel, Field

Code = Annotated[str, Field(min_length=3,max_length=26,pattern=r"^[A-Z0-9]+(?:-[A-Z0-9]+)*$")]


class InspectionIn(BaseModel):
    code: Code
    rim_code: Code


class ReadingIn(BaseModel):
    knot: int = Field(ge=1,le=48)
    tension_cn: int = Field(ge=5,le=65)
    lift_mm: float = Field(ge=0,le=12,allow_inf_nan=False)


class VoucherIn(BaseModel):
    spool_ref: Code


class ConsumeIn(BaseModel):
    knot: int = Field(ge=1,le=48)
