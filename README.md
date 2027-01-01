# PythonVertiefung – SHVV / SAMS Daten-Explorer

Tool zur Verarbeitung, Auswertung und interaktiven Ansicht von SHVV/SAMS-Volleyball-Spielplänen (inkl. Team-Statistiken, Filterung und Ausreißer-Erkennung).

## Team & Zuständigkeiten
* **Frontend:** Viktoria
* **Logik/Backend & Datensammlung:** Felix
* **Logik/Backend & Design:** Erva

## Projektstruktur
* `data/` – Spielplan-CSVs (UTF-8, Semikolon-getrennt)
* `script/data_loader.py` – Streaming-Loader, SAMS-Spaltenmapping, Liga-Normalisierung & Deduplizierung
* `script/stream_analytics.py` – Kennzahlen, Auswertungen & Tabellenformatierung
* `script/tab_data_explorer.py` – Streamlit-Explorer (Filter, KPIs, Upload, manuelle Eingabe, Team-Statistik)
* `src/requirements.txt` – Python-Abhängigkeiten

## Installation
```powershell
pip install -r src/requirements.txt
