"""Streamlit-Tab für SHVV/SAMS-Datenimport, Filterung, manuelle Eingabe und Tabellen."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Callable, Optional

import pandas as pd
import streamlit as st

from data_loader import (
    DATA_DIR,
    DataLoadError,
    MatchRecord,
    ShvvCsvStreamLoader,
    discover_csv_files,
)
from stream_analytics import AnalyticsTableFormatter, MatchFilterEngine, SeasonAnalyticsEngine


def _load_from_uploaded_bytes(
    loader: ShvvCsvStreamLoader,
    raw_bytes: bytes,
    source_name: str = "upload.csv",
) -> tuple[list[MatchRecord], list[str]]:
    """Liest hochgeladene UTF-8-CSV-Bytes über StringIO und den Loader."""
    text = raw_bytes.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text), delimiter=loader.delimiter)
    if reader.fieldnames is None:
        raise DataLoadError("CSV-Header fehlt in der hochgeladenen Datei.")

    matches: list[MatchRecord] = []
    errors: list[str] = []
    for line_no, row in enumerate(reader, start=2):
        if not any((val or "").strip() != "" for val in row.values() if val is not None):
            continue
        try:
            matches.append(loader.parse_row(row, source_file=source_name))
        except DataLoadError as exc:
            errors.append(f"Zeile {line_no}: {exc}")
    return matches, errors


def render_data_explorer_tab(
    on_select_match_for_referee: Optional[Callable[[MatchRecord], None]] = None,
) -> None:
    """Rendert den Streamlit-Tab für Person 1."""
    loader = ShvvCsvStreamLoader(delimiter=";")
    filter_engine = MatchFilterEngine()
    analytics_engine = SeasonAnalyticsEngine()
    formatter = AnalyticsTableFormatter()

    if "matches" not in st.session_state:
        st.session_state["matches"] = []

    st.subheader("SHVV / SAMS Daten-Explorer & Saison-Statistik")

    available_files = discover_csv_files(DATA_DIR)
    selected_files = st.multiselect(
        "Liga-CSVs aus /data auswählen",
        options=available_files,
        default=available_files,
        format_func=lambda p: Path(p).name,
    )

    col_load, col_upload = st.columns(2)
    with col_load:
        if st.button("Ausgewählte CSVs aus /data laden"):
            if not selected_files:
                st.warning("Bitte mindestens eine CSV-Datei auswählen.")
            else:
                errors: list[str] = []
                try:
                    loaded = list(
                        loader.stream_multiple_csvs(
                            selected_files,
                            skip_invalid=True,
                            errors_out=errors,
                            deduplicate_by_match_number=True,
                        )
                    )
                    st.session_state["matches"] = loaded
                    st.success(f"{len(loaded)} Spiele geladen.")
                    if errors:
                        st.warning(f"{len(errors)} fehlerhafte Zeilen übersprungen.")
                except DataLoadError as exc:
                    st.error(f"Importfehler: {exc}")

    with col_upload:
        uploaded = st.file_uploader("Oder eigene UTF-8-CSV hochladen", type=["csv"])
        if uploaded is not None:
            try:
                loaded, errors = _load_from_uploaded_bytes(
                    loader,
                    uploaded.getvalue(),
                    source_name=uploaded.name,
                )
                st.session_state["matches"] = loaded
                st.success(f"{len(loaded)} Spiele aus Upload geladen.")
                if errors:
                    st.warning(f"{len(errors)} fehlerhafte Zeilen übersprungen.")
            except (UnicodeDecodeError, DataLoadError) as exc:
                st.error(f"Upload-Fehler: {exc}")

    matches: list[MatchRecord] = st.session_state["matches"]

    with st.expander("Spiel manuell hinzufügen"):
        with st.form("manual_match_form"):
            c1, c2, c3, c4, c5 = st.columns(5)
            m_no = c1.number_input("Spielnummer #", min_value=1, value=999, step=1)
            m_st = c2.text_input("Spieltag", value="Spieltag 1")
            m_t1 = c3.text_input("Mannschaft 1")
            m_t2 = c4.text_input("Mannschaft 2")
            m_res = c5.text_input("Ergebnis", value="-")
            submitted = st.form_submit_button("Spiel hinzufügen")

        if submitted:
            try:
                if m_t1.strip() == "" or m_t2.strip() == "":
                    raise ValueError("Mannschaft 1 und Mannschaft 2 dürfen nicht leer sein.")
                record = loader.parse_row(
                    {
                        "#": f"{int(m_no)}",
                        "ST": m_st.strip(),
                        "Mannschaft 1": m_t1.strip(),
                        "Mannschaft 2": m_t2.strip(),
                        "Ergebnis": m_res.strip() if m_res.strip() != "" else "-",
                    },
                    source_file="manuell",
                )
                matches.append(record)
                st.session_state["matches"] = matches
                st.success(f"Spiel #{record.match_number} hinzugefügt.")
            except (ValueError, DataLoadError) as exc:
                st.warning(f"Ungültige Eingabe: {exc}")

    if len(matches) == 0:
        st.info("Noch keine Spieldaten geladen.")
        return

    f1, f2, f3, f4 = st.columns(4)
    leagues = sorted({m.league for m in matches if m.league})
    selected_leagues = f1.multiselect("Liga", leagues, default=leagues)
    matchday_filter = f2.text_input("Filter Spieltag (z. B. Spieltag 1)")
    team_filter = f3.text_input("Filter Team")
    only_finished = f4.checkbox("Nur gespielte Partien", value=False)

    exclude_outliers = st.checkbox(
        "Dauer-Ausreißer ausblenden (<45 oder >160 Min.)",
        value=False,
    )

    filtered = filter_engine.filter_matches(
        matches,
        matchday=matchday_filter.strip() if matchday_filter.strip() != "" else None,
        team=team_filter.strip() if team_filter.strip() != "" else None,
        only_finished=only_finished,
    )
    if selected_leagues:
        league_set = set(selected_leagues)
        filtered = [m for m in filtered if m.league in league_set]

    outliers = [
        m
        for m in filtered
        if m.total_duration_min is not None
        and (m.total_duration_min < 45 or m.total_duration_min > 160)
    ]
    if exclude_outliers:
        outlier_ids = {id(m) for m in outliers}
        filtered = [m for m in filtered if id(m) not in outlier_ids]

    sorted_matches = filter_engine.sort_matches(filtered)
    duration_info = analytics_engine.duration_summary(sorted_matches)
    stats_map = analytics_engine.compute_team_stats(sorted_matches)

    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Spiele", len(sorted_matches))
    k2.metric("Beendet", sum(1 for m in sorted_matches if m.is_finished))
    k3.metric("Teams", len(stats_map))
    k4.metric("Ø Dauer (Min.)", duration_info["avg_min"])
    k5.metric("Max Dauer (Min.)", duration_info["max_min"])

    if outliers:
        st.info(
            f"{len(outliers)} Spiel(e) mit ungewöhnlicher Dauer erkannt "
            f"(max. {max(m.total_duration_min for m in outliers if m.total_duration_min is not None)} Min.)."
        )

    table_rows = [
        {
            "#": match.match_number,
            "Liga": match.league,
            "Spieltag": match.matchday,
            "Termin": match.kickoff.strftime("%d.%m.%Y %H:%M")
            if match.kickoff is not None
            else (match.kickoff_raw or "-"),
            "Mannschaft 1": match.team1,
            "Mannschaft 2": match.team2,
            "Ergebnis": match.raw_result,
            "Min.": match.total_duration_min if match.total_duration_min is not None else "-",
            "Schiedsgericht": match.referee_team,
        }
        for match in sorted_matches
    ]
    st.dataframe(pd.DataFrame(table_rows), use_container_width=True, hide_index=True)

    st.markdown("### Team-Statistik")
    st.code(formatter.format_team_stats_table(stats_map, tablefmt="grid"))

    if on_select_match_for_referee is not None and len(sorted_matches) > 0:
        options = {
            f"#{m.match_number} | {m.team1} vs. {m.team2}": m
            for m in sorted_matches
        }
        choice = st.selectbox("Spiel an 2. SR übergeben", list(options.keys()))
        if st.button("Ausgewähltes Spiel übernehmen"):
            on_select_match_for_referee(options[choice])
            st.success(f"Übergeben: {choice}")


if __name__ == "__main__":
    st.set_page_config(page_title="SHVV Daten-Explorer", layout="wide")
    render_data_explorer_tab()