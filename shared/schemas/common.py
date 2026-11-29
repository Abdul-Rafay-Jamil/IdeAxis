"""Common wire types. Version 1 permits additive changes within the API major version."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Identifier = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}$")]
VersionTag = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:@-]{0,127}$")]
CitationId = Annotated[
    str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}#c(0|[1-9][0-9]*)$")
]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4096)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]
Score = Annotated[float, Field(strict=True, ge=0, le=5)]
Probability = Annotated[float, Field(strict=True, ge=0, le=1)]
Percentage = Annotated[float, Field(strict=True, ge=0, le=100)]
PositiveInt = Annotated[int, Field(strict=True, gt=0)]
Count = Annotated[int, Field(strict=True, ge=0)]
NonNegative = Annotated[float, Field(strict=True, ge=0)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class V1Contract(Contract):
    schema_version: Literal[1] = 1
