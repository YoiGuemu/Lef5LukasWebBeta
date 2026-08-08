from dataclasses import dataclass
from typing import Any, Dict

from .utils import elo_round, fmt_elo


@dataclass
class Player:
    name: str
    elo: float
    active: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "elo": elo_round(self.elo),
            "elo_text": fmt_elo(self.elo),
            "active": self.active,
        }
