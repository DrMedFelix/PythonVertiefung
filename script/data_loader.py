"""Laden, Validieren und Streamen von SHVV/SAMS-Spielplan-CSV-Daten."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Iterator, Optional

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "daten"
DEFAULT_CSV_PATH = DATA_DIR / "spielplan_landesliga_maenner.csv"


class DataLoadError(Exception):
    """Ausnahme für Fehler beim Laden oder Parsen von SHVV/SAMS-Daten."""


@dataclass
class SetResult:
    """Repräsentiert Ballpunkte und Satzdauer eines einzelnen Satzes."""

    set_number: int
    points_team1: Optional[int] = None
    points_team2: Optional[int] = None
    duration_min: Optional[int] = None

    @property
    def is_played(self) -> bool:
        """Gibt True zurück, wenn Ballpunkte für beide Teams vorliegen."""
        return self.points_team1 is not None and self.points_team2 is not None

    @property
    def winner(self) -> Optional[str]:
        """Liefert 'team1', 'team2' oder None bei offenem/unentschiedenem Satz."""
        if not self.is_played:
            return None
        if self.points_team1 is not None and self.points_team2 is not None:
            if self.points_team1 > self.points_team2:
                return "team1"
            if self.points_team2 > self.points_team1:
                return "team2"
        return None


@dataclass
class MatchRecord:
    """Repräsentiert einen Spielplaneintrag aus der SHVV/SAMS-CSV."""

    match_number: int
    matchday: str
    kickoff: Optional[datetime]
    weekday: str
    team1: str
    team1_club: str
    team2: str
    team2_club: str
    referee_team: str
    host_team: str
    venue: str
    raw_result: str
    sets_won_1: Optional[int]
    sets_won_2: Optional[int]
    total_duration_min: Optional[int]
    season: str
    league: str
    sets: list[SetResult] = field(default_factory=list)

    @property
    def is_finished(self) -> bool:
        """Prüft, ob ein fertiges Satzergebnis erfasst wurde."""
        return self.sets_won_1 is not None and self.sets_won_2 is not None


class ShvvRegexPatterns:
    """Kompilierte reguläre Ausdrücke für SHVV/SAMS-Felder."""

    MATCHDAY = re.compile(r"^Spieltag\s+(\d+)$", re.IGNORECASE)
    KICKOFF = re.compile(r"^(\d{2}\.\d{2}\.\d{4}),\s*(\d{2}:\d{2}:\d{2})$")
    RESULT = re.compile(r"^(\d+):(\d+)\s*/\s*(\d+):(\d+)$")
    OPEN_RESULT = re.compile(r"^[-–]+$")
    PLZ_VENUE = re.compile(r"^(.*?)\s*\((\d{5})\s+([^)]+)\)\s*$")


class ShvvCsvStreamLoader:
    """Streamender CSV-Loader mit UTF-8-Standard und Fehlerbehandlung."""

    def __init__(self, delimiter: str = ";") -> None:
        """Initialisiert den Loader mit dem gewünschten Trennzeichen."""
        self.delimiter = delimiter

    @staticmethod
    def _parse_optional_int(raw_val: Optional[str]) -> Optional[int]:
        """Wandelt Zeichenketten sicher in int oder None um."""
        if raw_val is None:
            return None
        cleaned = raw_val.strip()
        if cleaned == "" or cleaned in {"-", "—", "NaN", "nan"}:
            return None
        try:
            return int(float(cleaned))
        except ValueError as exc:
            raise DataLoadError(f"Ungültiger Zahlenwert: {raw_val!r}") from exc

    @staticmethod
    def _parse_kickoff(raw_dt: Optional[str]) -> Optional[datetime]:
        """Validiert und parst Datum und Uhrzeit ('TT.MM.JJJJ, HH:MM:SS')."""
        if raw_dt is None or raw_dt.strip() == "":
            return None
        cleaned = raw_dt.strip()
        if ShvvRegexPatterns.KICKOFF.match(cleaned) is None:
            raise DataLoadError(f"Unerwartetes Datums-/Zeitformat: {cleaned!r}")
        try:
            return datetime.strptime(cleaned, "%d.%m.%Y, %H:%M:%S")
        except ValueError as exc:
            raise DataLoadError(f"Ungültiges Datum: {cleaned!r}") from exc

    def _parse_sets(self, row: dict[str, str]) -> list[SetResult]:
        """Liest Satz 1 bis 5 inklusive Ballpunkten und Satzdauer aus."""
        sets: list[SetResult] = []
        for idx in range(1, 6):
            p1 = self._parse_optional_int(row.get(f"Satz {idx} - Ballpunkte 1"))
            p2 = self._parse_optional_int(row.get(f"Satz {idx} - Ballpunkte 2"))
            dur = self._parse_optional_int(row.get(f"Satz {idx} - Satzdauer"))
            if p1 is not None or p2 is not None or dur is not None:
                sets.append(
                    SetResult(
                        set_number=idx,
                        points_team1=p1,
                        points_team2=p2,
                        duration_min=dur,
                    )
                )
        return sets

    def parse_row(self, row: dict[str, str]) -> MatchRecord:
        """Wandelt eine CSV-Zeile in einen validierten MatchRecord um."""
        cleaned_row = {
            (key.strip() if key is not None else ""): (val.strip() if isinstance(val, str) else "")
            for key, val in row.items()
            if key is not None and key.strip() != ""
        }

        match_num = self._parse_optional_int(cleaned_row.get("#"))
        if match_num is None:
            raise DataLoadError("Pflichtfeld '#' (Spielnummer) fehlt oder ist ungültig.")

        matchday = cleaned_row.get("ST", "")
        if ShvvRegexPatterns.MATCHDAY.match(matchday) is None:
            raise DataLoadError(f"Ungültiger Spieltag: {matchday!r}")

        raw_result = cleaned_row.get("Ergebnis", "-")
        sets_1 = self._parse_optional_int(cleaned_row.get("Satzpunkte 1"))
        sets_2 = self._parse_optional_int(cleaned_row.get("Satzpunkte 2"))

        if raw_result != "" and ShvvRegexPatterns.OPEN_RESULT.match(raw_result) is None:
            if ShvvRegexPatterns.RESULT.match(raw_result) is None:
                raise DataLoadError(f"Ungültiges Ergebnisformat: {raw_result!r}")

        return MatchRecord(
            match_number=match_num,
            matchday=matchday,
            kickoff=self._parse_kickoff(cleaned_row.get("Datum und Uhrzeit")),
            weekday=cleaned_row.get("Wochentag", ""),
            team1=cleaned_row.get("Mannschaft 1", ""),
            team1_club=cleaned_row.get("Mannschaft 1: Verein", ""),
            team2=cleaned_row.get("Mannschaft 2", ""),
            team2_club=cleaned_row.get("Mannschaft 2: Verein", ""),
            referee_team=cleaned_row.get("Schiedsgericht", ""),
            host_team=cleaned_row.get("Gastgeber", ""),
            venue=cleaned_row.get("Austragungsort", ""),
            raw_result=raw_result,
            sets_won_1=sets_1,
            sets_won_2=sets_2,
            total_duration_min=self._parse_optional_int(cleaned_row.get("Spieldauer")),
            season=cleaned_row.get("Saison", ""),
            league=cleaned_row.get("Spielrunde", ""),
            sets=self._parse_sets(cleaned_row),
        )

    def stream_matches(
        self,
        file_path: Path,
        skip_invalid: bool = True,
        errors_out: Optional[list[str]] = None,
    ) -> Iterator[MatchRecord]:
        """Generator, der MatchRecord-Objekte zeilenweise in UTF-8 aus der CSV streamt."""
        if not file_path.exists() or not file_path.is_file():
            raise DataLoadError(f"Datei nicht gefunden: {file_path}")

        try:
            with file_path.open("r", encoding="utf-8", newline="") as handle:
                reader = csv.DictReader(handle, delimiter=self.delimiter)
                if reader.fieldnames is None:
                    raise DataLoadError(f"CSV-Header fehlt in {file_path}")

                for line_no, row in enumerate(reader, start=2):
                    if not any(
                        (val or "").strip() != ""
                        for val in row.values()
                        if val is not None
                    ):
                        continue
                    try:
                        yield self.parse_row(row)
                    except DataLoadError as exc:
                        msg = f"Zeile {line_no}: {exc}"
                        if errors_out is not None:
                            errors_out.append(msg)
                        if not skip_invalid:
                            raise DataLoadError(msg) from exc
        except UnicodeDecodeError as exc:
            raise DataLoadError(
                f"Datei {file_path.name} ist nicht UTF-8-kodiert. "
                f"Bitte vorher nach UTF-8 speichern: {exc}"
            ) from exc
        except OSError as exc:
            raise DataLoadError(f"Fehler beim Lesen von {file_path}: {exc}") from exc


if __name__ == "__main__":
    loader = ShvvCsvStreamLoader(delimiter=";")
    errors: list[str] = []
    try:
        loaded = list(loader.stream_matches(DEFAULT_CSV_PATH, skip_invalid=True, errors_out=errors))
        print(f"Geladen: {len(loaded)} Spiele, Fehler: {len(errors)}")
    except DataLoadError as exc:
        print(f"Abbruch: {exc}")