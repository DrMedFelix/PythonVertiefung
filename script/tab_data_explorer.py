"""Streamlit-Tab für SHVV/SAMS-Datenimport, Filterung, manuelle Eingabe und Tabellen."""

from __future__ import annotations

import csv
import io
from typing import Callable, Optional

import pandas as pd
import streamlit as st

from data_loader import DEFAULT_CSV_PATH, DataLoadError, MatchRecord, ShvvCsvStreamLoader
from stream_analytics import AnalyticsTableFormatter, MatchFilterEngine, SeasonAnalyticsEngine


def _load_from_uploaded_bytes(
    loader: ShvvCsvStreamLoader,
    raw_bytes: bytes,
) -> tuple[list[MatchRecord], list[str]]:
    """Liest hochgeladene UTF-8-CSV-Bytes über StringIO und den Loader."""
    text = raw_bytes.decode("utf-8")
    reader = csv.DictReader(io.StringIO(text), delimiter=loader.delimiter)
    if reader.fieldnames is None:
        raise DataLoadError("CSV-Header fehlt in der hochgeladenen Datei.")

    matches: list[MatchRecord] = []
    errors: list[str] = []
    for line_no, row in enumerate(reader, start=2):
        if not any((val or "").strip() != "" for val in row.values() if val is not None):
            continue
        try:
            matches.append(loader.parse_row(row))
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

    col_load, col_upload = st.columns(2)
    with col_load:
        if st.button("Standard-CSV aus /daten laden"):
            errors: list[str] = []
            try:
                loaded = list(
                    loader.stream_matches(
                        DEFAULT_CSV_PATH,
                        skip_invalid=True,
                        errors_out=errors,
                    )
                )
                st.session_state["matches"] = loaded
                st.success(f"{len(loaded)} Spiele geladen.")
                if len(errors) > 0:
                    st.warning(f"{len(errors)} fehlerhafte Zeilen übersprungen.")
            except DataLoadError as exc:
                st.error(f"Importfehler: {exc}")

    with col_upload:
        uploaded = st.file_uploader("Oder eigene UTF-8-CSV hochladen", type=["csv"])
        if uploaded is not None:
            try:
                loaded, errors = _load_from_uploaded_bytes(loader, uploaded.getvalue())
                st.session_state["matches"] = loaded
                st.success(f"{len(loaded)} Spiele aus Upload geladen.")
                if len(errors) > 0:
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
                    }
                )
                matches.append(record)
                st.session_state["matches"] = matches
                st.success(f"Spiel #{record.match_number} hinzugefügt.")
            except (ValueError, DataLoadError) as exc:
                st.warning(f"Ungültige Eingabe: {exc}")

    if len(matches) == 0:
        st.info("Noch keine Spieldaten geladen.")
        return

    f1, f2, f3 = st.columns(3)
    matchday_filter = f1.text_input("Filter Spieltag (z. B. Spieltag 1)")
    team_filter = f2.text_input("Filter Team")
    only_finished = f3.checkbox("Nur gespielte Partien", value=False)

    filtered = filter_engine.filter_matches(
        matches,
        matchday=matchday_filter.strip() if matchday_filter.strip() != "" else None,
        team=team_filter.strip() if team_filter.strip() != "" else None,
        only_finished=only_finished,
    )
    sorted_matches = filter_engine.sort_matches(filtered)

    table_rows = [
        {
            "#": match.match_number,
            "Spieltag": match.matchday,
            "Termin": match.kickoff.strftime("%d.%m.%Y %H:%M")
            if match.kickoff is not None
            else "-",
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
    stats_map = analytics_engine.compute_team_stats(filtered)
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