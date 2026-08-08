import csv
import math
from pathlib import Path
from typing import Any, Dict, List


def create_csv_if_missing(path: Path, fieldnames: List[str]) -> None:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()


def read_csv(path: Path) -> List[Dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, fieldnames: List[str], rows: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fieldnames})


def append_csv(path: Path, fieldnames: List[str], rows: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path_exists = path.exists()
    with path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if not path_exists or path.stat().st_size == 0:
            writer.writeheader()
        for row in rows:
            writer.writerow(row)


def to_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(str(value).replace(",", ".").strip())
    except (ValueError, TypeError):
        return default


def require_finite_number(
    value: Any,
    label: str = "valor",
    minimum: float | None = None,
    maximum: float | None = None,
) -> float:
    """Convierte y valida números recibidos desde formularios o la API."""
    if isinstance(value, bool):
        raise ValueError(f"Valor inválido para {label}.")
    parsed = to_float(value, float("nan"))
    if not math.isfinite(parsed):
        raise ValueError(f"Valor inválido para {label}.")
    if minimum is not None and parsed < minimum:
        raise ValueError(f"Valor inválido para {label}: debe ser mayor o igual a {minimum:g}.")
    if maximum is not None and parsed > maximum:
        raise ValueError(f"Valor inválido para {label}: debe ser menor o igual a {maximum:g}.")
    return parsed


def require_finite_integer(
    value: Any,
    label: str = "valor",
    minimum: int | None = None,
    maximum: int | None = None,
) -> int:
    parsed = require_finite_number(value, label, minimum, maximum)
    if not parsed.is_integer():
        raise ValueError(f"Valor inválido para {label}: debe ser un número entero.")
    return int(parsed)


def clean_round(value: float) -> float:
    return round(float(value), 2)


def elo_round(value: float) -> float:
    return round(float(value), 1)


def fmt_elo(value: float) -> str:
    return f"{elo_round(value):.1f}"


def fmt_delta(value: float) -> str:
    return f"{clean_round(value):.2f}"


def split_players(value: str) -> List[str]:
    if not value:
        return []
    return [p.strip() for p in str(value).split(";") if p.strip()]
