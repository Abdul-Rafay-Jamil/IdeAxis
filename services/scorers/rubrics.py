"""Load the versioned rubric files (``rubrics/*.yaml``) into the M10 ``Rubric`` contract."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from shared.schemas.inference import Rubric
from shared.schemas.verdict import Dimension


@dataclass(frozen=True)
class RubricSet:
    set_version: str
    rubrics: dict[Dimension, Rubric]
    features: dict[Dimension, tuple[str, ...]]


def load_rubrics(directory: Path) -> RubricSet:
    registry: dict[str, Any] = yaml.safe_load((directory / "rubrics.yaml").read_text("utf-8"))
    files: dict[str, str] = registry["dimensions"]
    if set(files) != {d.value for d in Dimension}:
        raise ValueError("the rubric registry must list all six dimensions exactly once")
    rubrics: dict[Dimension, Rubric] = {}
    features: dict[Dimension, tuple[str, ...]] = {}
    for name, filename in files.items():
        data: dict[str, Any] = yaml.safe_load((directory / filename).read_text("utf-8"))
        dimension = Dimension(name)
        if data["dimension"] != name:
            raise ValueError(f"{filename} declares the wrong dimension")
        anchors = {str(level): str(text) for level, text in data["anchors"].items()}
        if set(anchors) != {"0", "1", "2", "3", "4", "5"}:
            raise ValueError(f"{filename} needs one anchor for every score from 0 to 5")
        if {int(e["level"]) for e in data.get("examples", [])} != {0, 1, 2, 3, 4, 5}:
            raise ValueError(f"{filename} needs a worked example for every level")
        rubrics[dimension] = Rubric.model_validate(
            {
                "dimension": dimension,
                "version": f"{name}@v{int(data['version'])}",
                "question": " ".join(str(data["question"]).split()),
                "anchors": anchors,
                "guidance": [str(g) for g in data.get("guidance", [])],
            }
        )
        features[dimension] = tuple(str(f) for f in data.get("features", []))
    return RubricSet(str(registry["set_version"]), rubrics, features)
