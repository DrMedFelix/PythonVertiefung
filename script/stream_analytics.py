"""Filter-, Statistik- und Tabellenlogik auf Basis gestreamter MatchRecord-Daten."""

from __future__ import annotations

from dataclasses import dataclass, field
from statistics import mean
from typing import Callable, Iterable, Optional

from tabulate import tabulate

from data_loader import MatchRecord


@dataclass
class TeamSeasonStats:
    """Saisonkennzahlen einer Mannschaft inklusive Schiedsgerichtseinsätzen."""

    team_name: str
    matches_played: int = 0
    wins: int = 0
    losses: int = 0
    sets_for: int = 0
    sets_against: int = 0
    points_for: int = 0
    points_against: int = 0
    referee_duties: int = 0
    durations_min: list[int] = field(default_factory=list)

    @property
    def avg_duration_min(self) -> float:
        """Berechnet die durchschnittliche Spieldauer in Minuten."""
        if len(self.durations_min) == 0:
            return 0.0
        return round(mean(self.durations_min), 1)


class MatchFilterEngine:
    """Filtert und sortiert Spiele mit List Comprehensions, Lambdas und *args/**kwargs."""

    def filter_matches(
        self,
        matches: Iterable[MatchRecord],
        *predicates: Callable[[MatchRecord], bool],
        matchday: Optional[str] = None,
        team: Optional[str] = None,
        only_finished: bool = False,
        min_duration: Optional[int] = None,
    ) -> list[MatchRecord]:
        """Filtert Spiele über benannte Kriterien und beliebige Zusatz-Prädikate."""
        match_list = list(matches)
        matchday_clean = matchday.strip().lower() if matchday is not None else ""
        team_clean = team.strip().lower() if team is not None else ""

        return [
            match
            for match in match_list
            if (matchday_clean == "" or match.matchday.lower() == matchday_clean)
            and (
                team_clean == ""
                or team_clean in (match.team1.lower(), match.team2.lower())
            )
            and (not only_finished or match.is_finished)
            and (
                min_duration is None
                or (
                    match.total_duration_min is not None
                    and match.total_duration_min >= min_duration
                )
            )
            and all(predicate(match) for predicate in predicates)
        ]

    @staticmethod
    def sort_matches(
        matches: Iterable[MatchRecord],
        key_fn: Optional[Callable[[MatchRecord], object]] = None,
        descending: bool = False,
    ) -> list[MatchRecord]:
        """Sortiert Spiele standardmäßig nach Spielnummer oder einem Lambda-Schlüssel."""
        selector = key_fn if key_fn is not None else (lambda m: m.match_number)
        return sorted(matches, key=selector, reverse=descending)


class SeasonAnalyticsEngine:
    """Berechnet Team-, Satz- und Spieldauerstatistiken über Spielströme."""

    def compute_team_stats(self, matches: Iterable[MatchRecord]) -> dict[str, TeamSeasonStats]:
        """Aggregiert Siege, Sätze, Ballpunkte, Spieldauer und Schiedsgerichtseinsätze."""
        stats: dict[str, TeamSeasonStats] = {}

        def _ensure_team(name: str) -> TeamSeasonStats:
            if name not in stats:
                stats[name] = TeamSeasonStats(team_name=name)
            return stats[name]

        for match in matches:
            team1_stats = _ensure_team(match.team1)
            team2_stats = _ensure_team(match.team2)
            if match.referee_team != "":
                _ensure_team(match.referee_team).referee_duties += 1

            if not match.is_finished or match.sets_won_1 is None or match.sets_won_2 is None:
                continue

            team1_stats.matches_played += 1
            team2_stats.matches_played += 1
            team1_stats.sets_for += match.sets_won_1
            team1_stats.sets_against += match.sets_won_2
            team2_stats.sets_for += match.sets_won_2
            team2_stats.sets_against += match.sets_won_1

            if match.sets_won_1 > match.sets_won_2:
                team1_stats.wins += 1
                team2_stats.losses += 1
            elif match.sets_won_2 > match.sets_won_1:
                team2_stats.wins += 1
                team1_stats.losses += 1

            if match.total_duration_min is not None:
                team1_stats.durations_min.append(match.total_duration_min)
                team2_stats.durations_min.append(match.total_duration_min)

            for set_item in match.sets:
                if set_item.points_team1 is not None:
                    team1_stats.points_for += set_item.points_team1
                    team2_stats.points_against += set_item.points_team1
                if set_item.points_team2 is not None:
                    team2_stats.points_for += set_item.points_team2
                    team1_stats.points_against += set_item.points_team2

        return stats

    @staticmethod
    def duration_summary(matches: Iterable[MatchRecord]) -> dict[str, float | int]:
        """Liefert Kennzahlen zur Spieldauer abgeschlossener Partien."""
        durations = [
            match.total_duration_min
            for match in matches
            if match.total_duration_min is not None and match.total_duration_min > 0
        ]
        if len(durations) == 0:
            return {"count": 0, "avg_min": 0.0, "min_min": 0, "max_min": 0}
        return {
            "count": len(durations),
            "avg_min": round(mean(durations), 1),
            "min_min": min(durations),
            "max_min": max(durations),
        }


class AnalyticsTableFormatter:
    """Formatiert Spiel- und Teamstatistiken als ASCII-/Markdown-Tabellen."""

    @staticmethod
    def format_matches_table(matches: Iterable[MatchRecord], tablefmt: str = "github") -> str:
        """Erstellt eine kompakte Tabelle der Spielplan- und Ergebniseinträge."""
        rows = [
            [
                match.match_number,
                match.matchday,
                match.kickoff.strftime("%d.%m.%Y %H:%M")
                if match.kickoff is not None
                else (match.kickoff_raw or "-"),
                f"{match.team1} vs. {match.team2}",
                match.raw_result,
                match.total_duration_min if match.total_duration_min is not None else "-",
                match.referee_team,
            ]
            for match in matches
        ]
        headers = ["#", "Spieltag", "Termin", "Begegnung", "Ergebnis", "Min.", "Schiedsger."]
        return tabulate(rows, headers=headers, tablefmt=tablefmt)

    @staticmethod
    def format_team_stats_table(
        stats_map: dict[str, TeamSeasonStats],
        tablefmt: str = "github",
    ) -> str:
        """Erstellt eine sortierte Übersichtstabelle je Mannschaft."""
        ordered = sorted(
            stats_map.values(),
            key=lambda s: (
                s.wins,
                s.sets_for - s.sets_against,
                s.points_for - s.points_against,
            ),
            reverse=True,
        )
        rows = [
            [
                team_stat.team_name,
                team_stat.matches_played,
                team_stat.wins,
                team_stat.losses,
                f"{team_stat.sets_for}:{team_stat.sets_against}",
                f"{team_stat.points_for}:{team_stat.points_against}",
                team_stat.avg_duration_min,
                team_stat.referee_duties,
            ]
            for team_stat in ordered
        ]
        headers = ["Team", "Sp.", "S", "N", "Sätze", "Punkte", "Ø Min.", "SR-Einsätze"]
        return tabulate(rows, headers=headers, tablefmt=tablefmt)