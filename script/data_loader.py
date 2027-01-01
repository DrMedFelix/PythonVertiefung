"""Streaming-Loader für SHVV/SAMS-Spielplan-CSVs."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Iterator

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR.parent / "data"
DEFAULT_CSV_PATH = DATA_DIR / "Spielplan_Verbandsliga_Männer_2026-12-21_18-25.csv"

SET_SCORE_PATTERN = re.compile(r"^\s*(\d+)\s*:\s*(\d+)\s*$")


class DataLoadError(Exception):
    """Fehler beim Laden oder Validieren einer SHVV/SAMS-CSV-Datei."""


@dataclass(frozen=True)
class SetScore:
    set_number: int
    points_team1: int | None
    points_team2: int | None


@dataclass
class MatchRecord:
    kickoff: datetime | None
    kickoff_raw: str
    weekday: str
    match_number: int
    matchday: str
    host_team: str
    team1: str
    team1_club: str
    team2: str
    team2_club: str
    referee_team: str
    raw_result: str
    venue: str
    season: str
    league: str
    sets_won_1: int | None
    sets_won_2: int | None
    total_duration_min: int | None
    sets: list[SetScore] = field(default_factory=list)
    source_file: str = ""

    @property
    def is_finished(self) -> bool:
        if self.sets_won_1 is not None and self.sets_won_2 is not None:
            return True
        cleaned = self.raw_result.strip()
        return bool(cleaned and cleaned != "-")


def discover_csv_files(directory: Path = DATA_DIR) -> list[Path]:
    """Findet alle CSV-Dateien im Zielverzeichnis sortiert nach Namen."""
    target_dir = Path(directory)
    if not target_dir.exists():
        return []
    return sorted(p for p in target_dir.iterdir() if p.is_file() and p.suffix.lower() == ".csv")


def _parse_optional_int(value: str | None) -> int | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    try:
        return int(cleaned)
    except ValueError:
        return None


def _parse_kickoff(raw: str) -> datetime | None:
    cleaned = raw.strip()
    if not cleaned or cleaned == "-":
        return None
    for fmt in ("%d.%m.%Y, %H:%M:%S", "%d.%m.%Y %H:%M:%S", "%d.%m.%Y, %H:%M", "%d.%m.%Y %H:%M"):
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
    return None


def _parse_sets(row: dict[str, str]) -> list[SetScore]:
    sets: list[SetScore] = []
    for set_num in range(1, 6):
        raw_p1 = row.get(f"Satz {set_num} - Ballpunkte 1")
        raw_p2 = row.get(f"Satz {set_num} - Ballpunkte 2")
        p1 = _parse_optional_int(raw_p1)
        p2 = _parse_optional_int(raw_p2)
        if p1 is not None or p2 is not None:
            sets.append(SetScore(set_number=set_num, points_team1=p1, points_team2=p2))
            continue

        raw_combined = row.get(f"Satz {set_num}", "") or ""
        match = SET_SCORE_PATTERN.match(raw_combined)
        if match:
            sets.append(
                SetScore(
                    set_number=set_num,
                    points_team1=int(match.group(1)),
                    points_team2=int(match.group(2)),
                )
            )
    return sets


class ShvvCsvStreamLoader:
    """Streaming-Loader für SHVV/SAMS-Spielplan-CSVs."""

    def __init__(self, delimiter: str = ";", encoding: str = "utf-8-sig") -> None:
        self.delimiter = delimiter
        self.encoding = encoding

    def stream_matches(
        self,
        csv_path: Path,
        skip_invalid: bool = True,
        errors_out: list[str] | None = None,
    ) -> Iterator[MatchRecord]:
        path = Path(csv_path)
        if not path.exists():
            raise DataLoadError(f"Datei nicht gefunden: {path}")

        try:
            with path.open("r", encoding=self.encoding, newline="") as handle:
                reader = csv.DictReader(handle, delimiter=self.delimiter)
                if reader.fieldnames is None:
                    raise DataLoadError(f"Keine Kopfzeile in Datei {path.name} gefunden.")

                for line_no, row in enumerate(reader, start=2):
                    if not any((val or "").strip() for val in row.values() if val is not None):
                        continue
                    try:
                        yield self.parse_row(row, source_file=path.name)
                    except (KeyError, ValueError, DataLoadError) as exc:
                        msg = f"{path.name}:{line_no}: {exc}"
                        if errors_out is not None:
                            errors_out.append(msg)
                        if not skip_invalid:
                            raise DataLoadError(msg) from exc
        except UnicodeDecodeError as exc:
            raise DataLoadError(
                f"Datei {path.name} ist nicht UTF-8-kodiert. "
                f"Bitte vorher nach UTF-8 speichern: {exc}"
            ) from exc

    def stream_multiple_csvs(
        self,
        csv_paths: list[Path] | tuple[Path, ...],
        skip_invalid: bool = True,
        errors_out: list[str] | None = None,
        deduplicate_by_match_number: bool = True,
    ) -> Iterator[MatchRecord]:
        seen_keys: set[tuple[str, str, int]] = set()

        for source_path in csv_paths:
            path = Path(source_path)
            for record in self.stream_matches(
                path,
                skip_invalid=skip_invalid,
                errors_out=errors_out,
            ):
                if deduplicate_by_match_number:
                    dedup_key = (
                        record.league or path.stem,
                        record.season or "",
                        record.match_number,
                    )
                    if dedup_key in seen_keys:
                        continue
                    seen_keys.add(dedup_key)
                yield record

    @staticmethod
    def parse_row(row: dict[str, str], source_file: str = "") -> MatchRecord:
        raw_match_no = (row.get("#") or row.get("Spielnummer") or "").strip()
        match_number = _parse_optional_int(raw_match_no)
        if match_number is None:
            raise DataLoadError(f"Ungültige oder fehlende Spielnummer: {raw_match_no!r}")

        team1 = (row.get("Mannschaft 1") or "").strip()
        team2 = (row.get("Mannschaft 2") or "").strip()
        if not team1 or not team2:
            raise DataLoadError("Mannschaft 1 oder Mannschaft 2 fehlt.")

        sets = _parse_sets(row)
        sets_won_1 = _parse_optional_int(row.get("Satzpunkte 1") or row.get("Sätze 1"))
        sets_won_2 = _parse_optional_int(row.get("Satzpunkte 2") or row.get("Sätze 2"))

        duration = _parse_optional_int(
            row.get("Spieldauer")
            or row.get("Dauer (Min.)")
            or row.get("Dauer")
            or row.get("Minuten")
        )

        kickoff_raw = (row.get("Datum und Uhrzeit") or row.get("Datum") or "").strip()

        round_name = (
            row.get("Spielrunde")
            or row.get("Liga")
            or row.get("Staffel")
            or ""
        ).strip()
        gender = (row.get("Geschlecht") or "").strip().lower()

        if gender.startswith("w"):
            gender_label = "Frauen"
        elif gender.startswith("m"):
            gender_label = "Männer"
        else:
            gender_label = (row.get("Geschlecht") or "").strip()

        if round_name and gender_label:
            already_has_gender = any(
                token in round_name.lower()
                for token in ("frauen", "männer", "damen", "herren", "weiblich", "männlich")
            )
            league = round_name if already_has_gender else f"{round_name} {gender_label}".strip()
        else:
            league = round_name

        return MatchRecord(
            kickoff=_parse_kickoff(kickoff_raw),
            kickoff_raw=kickoff_raw,
            weekday=(row.get("Wochentag") or "").strip(),
            match_number=match_number,
            matchday=(row.get("ST") or row.get("Spieltag") or "").strip(),
            host_team=(
                row.get("Gastgeber")
                or row.get("Ausrichter")
                or row.get("Heimverein")
                or ""
            ).strip(),
            team1=team1,
            team1_club=(
                row.get("Mannschaft 1: Verein")
                or row.get("Verein 1")
                or ""
            ).strip(),
            team2=team2,
            team2_club=(
                row.get("Mannschaft 2: Verein")
                or row.get("Verein 2")
                or ""
            ).strip(),
            referee_team=(row.get("Schiedsgericht") or "").strip(),
            raw_result=(row.get("Ergebnis") or "").strip(),
            venue=(
                row.get("Austragungsort")
                or row.get("Halle")
                or row.get("Spielort")
                or ""
            ).strip(),
            season=(row.get("Saison") or "").strip(),
            league=league,
            sets_won_1=sets_won_1,
            sets_won_2=sets_won_2,
            total_duration_min=duration,
            sets=sets,
            source_file=source_file,
        )