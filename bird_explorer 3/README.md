# Bird Explorer — styled Streamlit edition

Appearance follows MammalExplorer(2).html: warm off-white #FAF9F6, charcoal #20221F, brown #98502C, Georgia headings and Arial body text, compact spacing and square controls. Page copy, CSV and sound implementation are unchanged. Chart marks use the reference sage palette; original teal/gray map symbols retain their existing legend meaning.

## Run locally

Use Python 3.11+. From this folder:

    pip install -r requirements.txt
    python -m streamlit run app.py

## Deploy

Upload this entire folder to your GitHub repository, including .streamlit/config.toml. Choose app.py as the Streamlit Community Cloud entry point. If nesting the app in a repository subfolder, put .streamlit/config.toml at the repository root as well so Streamlit discovers the theme. No API keys or geometry download are required.

The map remains Pydeck + CARTO LIGHT. Existing attribution is preserved. State geometry is the supplied U.S. Census Bureau 2024 cartographic boundary dataset, covering the 50 states, DC and Puerto Rico. The same geometry is compressed and embedded in app.py; a missing, invalid or incomplete us_states.geojson automatically falls back to that copy. Other territories remain available in the state dropdown and fit to matching park coordinates. Basemap tiles still require internet access.

Sound remains a 0.25-second sine with frequency 180 + 7 * value Hz and the original envelope. Click Test sound to activate playback. State values count matching places; park values count recorded bird species. Missing values stay unknown and silent. Sequence playback, stop/mute/volume, keyboard selectors and native WAV fallback remain available. Styling changes do not constitute a full accessibility audit.
