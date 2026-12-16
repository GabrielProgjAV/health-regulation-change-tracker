"""Load corpus.yaml into LegalAct models."""

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

from hrct.models import LegalAct


class Corpus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    acts: list[LegalAct]

    @model_validator(mode="after")
    def _unique_ids(self) -> "Corpus":
        ids = [act.id for act in self.acts]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"duplicate act ids in corpus: {duplicates}")
        return self


def load_corpus(path: Path) -> list[LegalAct]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return Corpus.model_validate(data).acts
