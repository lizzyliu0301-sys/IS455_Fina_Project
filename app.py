"""Bird Explorer: a standalone Streamlit page for the IS445 final project.

Run: python -m streamlit run app.py
The bundled parks.csv is loaded relative to this file, not the terminal folder.
"""

from __future__ import annotations

import html
import json
import math
from pathlib import Path

import altair as alt
import pandas as pd
import pydeck as pdk
import streamlit as st
from mammal_sound import SOUND_VIEW


APP_DIR = Path(__file__).resolve().parent
DATA_PATH = APP_DIR / "parks.csv"
STATE_BOUNDARIES_PATH = APP_DIR / "us_states.geojson"
ALL_PARKS = "__all_matching_parks__"
GREEN = "#147D64"
ORANGE = "#C76822"


def prepare_data(raw: pd.DataFrame) -> pd.DataFrame:
    """Validate the park-level table without turning missing counts into zero."""
    required = {
        "park_code", "name", "states", "unit_type", "bird_species",
        "latitude", "longitude",
    }
    missing = sorted(required - set(raw.columns))
    if missing:
        raise ValueError("Missing required columns: " + ", ".join(missing))
    data = raw.copy()
    if data["park_code"].isna().any() or data["name"].isna().any():
        raise ValueError("Each record needs a park_code and a name.")
    data["park_code"] = data["park_code"].astype(str).str.strip()
    if data["park_code"].eq("").any() or data["park_code"].duplicated().any():
        raise ValueError("park_code must be nonempty and unique (one row per place).")
    for column in ["bird_species", "latitude", "longitude"]:
        data[column] = pd.to_numeric(data[column], errors="coerce")
    data.loc[data["bird_species"].lt(0), "bird_species"] = float("nan")
    data.loc[~data["latitude"].between(-85, 85), "latitude"] = float("nan")
    data.loc[~data["longitude"].between(-180, 180), "longitude"] = float("nan")
    if "visitors_2025" not in data:
        data["visitors_2025"] = float("nan")
    data["visitors_2025"] = pd.to_numeric(data["visitors_2025"], errors="coerce")
    data.loc[data["visitors_2025"].lt(0), "visitors_2025"] = float("nan")
    if "designation" not in data:
        data["designation"] = data["unit_type"]
    data["states"] = data["states"].fillna("").astype(str)
    data["unit_type"] = data["unit_type"].fillna("Not recorded").astype(str)
    data["state_list"] = data["states"].map(
        lambda value: [item.strip() for item in value.split("|") if item.strip()]
    )
    return data


@st.cache_data(show_spinner=False)
def load_data(path: str, modified_ns: int) -> pd.DataFrame:
    # modified_ns invalidates the cache when the local CSV changes.
    return prepare_data(pd.read_csv(path))


@st.cache_data(show_spinner=False)
def load_state_boundaries(path: str, modified_ns: int) -> dict:
    """Read the bundled Census outlines; no remote geometry request at runtime."""
    with Path(path).open(encoding="utf-8") as source:
        collection = json.load(source)
    if collection.get("type") != "FeatureCollection":
        raise ValueError("State boundaries must be a GeoJSON FeatureCollection.")
    return collection


def geometry_positions(coordinates):
    """Yield lon/lat pairs from Polygon or MultiPolygon coordinate arrays."""
    if not coordinates:
        return
    if isinstance(coordinates[0], (int, float)):
        yield float(coordinates[0]), float(coordinates[1])
    else:
        for child in coordinates:
            yield from geometry_positions(child)


def fitted_view(positions: list[tuple[float, float]]) -> pdk.ViewState:
    """Fit outlines with padding, including Alaska's antimeridian islands."""
    if not positions:
        return pdk.ViewState(latitude=38.5, longitude=-98, zoom=3)
    longitudes = [p[0] for p in positions]
    latitudes = [max(-85, min(85, p[1])) for p in positions]
    anchor = math.degrees(math.atan2(
        sum(math.sin(math.radians(lon)) for lon in longitudes),
        sum(math.cos(math.radians(lon)) for lon in longitudes),
    ))
    offsets = [(lon - anchor + 180) % 360 - 180 for lon in longitudes]
    west, east = min(offsets), max(offsets)
    longitude = (anchor + (west + east) / 2 + 180) % 360 - 180
    mercator_y = [math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) for lat in latitudes]
    south, north = min(mercator_y), max(mercator_y)
    latitude = math.degrees(2 * math.atan(math.exp((south + north) / 2)) - math.pi / 2)
    lon_fraction = max((east - west) / 360, 1e-5)
    lat_fraction = max((north - south) / (2 * math.pi), 1e-5)
    zoom = min(
        math.log2(600 * .82 / (512 * lon_fraction)),
        math.log2(460 * .82 / (512 * lat_fraction)),
    )
    return pdk.ViewState(latitude=latitude, longitude=longitude, zoom=max(1, min(8, zoom)))


def filter_parks(data: pd.DataFrame, states: list[str], types: list[str], minimum: int = 0) -> pd.DataFrame:
    result = data
    if states:
        state_set = set(states)
        mask = result["state_list"].map(lambda values: bool(state_set.intersection(values)))
        result = result.loc[mask]
    if types:
        result = result.loc[result["unit_type"].isin(types)]
    if minimum > 0:
        result = result.loc[result["bird_species"].ge(minimum)]
    # Filtering with a membership mask keeps a cross-state park as one record.
    return result.copy()


def emit_selection_sound(kind: str, code: str) -> None:
    if kind == 'state':
        value = st.session_state.get('birds_sound_state_counts', {}).get(code)
        label = f'{code}: matching park-system places'
    else:
        record = st.session_state.get('birds_sound_park_values', {}).get(code, {})
        value, label = record.get('value'), record.get('label',code)
    serial = st.session_state.get('birds_sound_serial',0) + 1
    st.session_state['birds_sound_serial'] = serial
    st.session_state['birds_sound_event'] = {'serial':serial,'label':label,'value':value,'kind':kind,'code':code}


def select_state_from_sound_bridge() -> None:
    code = (st.session_state.get('birds_mammal_sound', {}) or {}).get('map_state')
    if code in st.session_state.get('birds_sound_state_counts', {}):
        st.session_state['birds_states'] = [code]
        clear_park_selection()
        emit_selection_sound('state',code)


def select_place_with_sound() -> None:
    code = st.session_state.get('birds_selected_park',ALL_PARKS)
    if code != ALL_PARKS:
        emit_selection_sound('park',code)


def clear_park_selection() -> None:
    st.session_state["birds_selected_park"] = ALL_PARKS


def return_to_all_states() -> None:
    st.session_state["birds_states"] = []
    clear_park_selection()


def select_from_map() -> None:
    """Route one map selection to the existing state or park controls."""
    objects = st.session_state.get("birds_map", {}).get("selection", {}).get("objects", {})
    for layer_id in ("bird-park-points", "selected-bird-park"):
        picked = objects.get(layer_id, [])
        if picked and picked[0].get("park_code"):
            st.session_state["birds_selected_park"] = picked[0]["park_code"]
            emit_selection_sound("park",picked[0]["park_code"])
            return
    picked = objects.get("state-click-areas", [])
    if picked:
        state = picked[0].get("properties", {}).get("STUSAB")
        if state:
            st.session_state["birds_states"] = [state]
            clear_park_selection()
            emit_selection_sound("state",state)


def reset_controls() -> None:
    st.session_state["birds_states"] = []
    st.session_state["birds_types"] = []
    st.session_state["birds_top_n"] = 10
    st.session_state["birds_min_species"] = 0
    clear_park_selection()


def select_from_ranking() -> None:
    """Streamlit runs this callback before rerunning the rest of the page."""
    event = st.session_state.get("birds_ranking", {})
    selection = event.get("selection", {}).get("pick_park", [])
    if selection:
        st.session_state["birds_selected_park"] = selection[0]["park_code"]
        emit_selection_sound("park",selection[0]["park_code"])
    else:
        clear_park_selection()


def count_label(value: float, suffix: str = "") -> str:
    return "Not recorded" if pd.isna(value) else f"{value:,.0f}{suffix}"


def make_map(
    data: pd.DataFrame,
    selected_code: str,
    selected_states: list[str] | None = None,
    state_boundaries: dict | None = None,
) -> pdk.Deck:
    selected_states = selected_states or []
    features = [
        feature for feature in (state_boundaries or {}).get("features", [])
        if feature.get("properties", {}).get("STUSAB") in selected_states
        and feature.get("geometry")
    ]
    layers = []
    # A lightly shaded polygon for every state makes the whole state clickable.
    # Each feature carries its own tooltip text, shared with the point layers.
    all_features = [
        dict(feature,
             tooltip_title=html.escape(feature.get("properties", {}).get("NAME", "State")),
             tooltip_detail="Click to focus on this state and filter its parks.")
        for feature in (state_boundaries or {}).get("features", [])
        if feature.get("geometry")
    ]
    if all_features:
        layers.append(pdk.Layer(
            "GeoJsonLayer", id="state-click-areas",
            data={"type": "FeatureCollection", "features": all_features},
            filled=True, stroked=True, pickable=True, auto_highlight=True,
            get_fill_color=[20, 125, 100, 10],
            get_line_color=[93, 119, 110, 100], get_line_width=.6,
            line_width_units=pdk.types.String("pixels"),
            line_width_min_pixels=.6, line_width_max_pixels=.6,
            highlight_color=[20, 125, 100, 45],
        ))
    # Draw the selected state fill underneath the small park markers.
    if features:
        layers.append(pdk.Layer(
            "GeoJsonLayer", id="selected-state-outlines",
            data={"type": "FeatureCollection", "features": features},
            filled=True, stroked=True, pickable=False,
            get_fill_color=[22, 78, 59, 65],
            get_line_color=[22, 78, 59, 230],
            get_line_width=2,
            line_width_units=pdk.types.String("pixels"),
            line_width_min_pixels=1.5,
            line_width_max_pixels=2.5,
        ))
    points = data.dropna(subset=["latitude", "longitude"]).copy()
    points["bird_count_label"] = points["bird_species"].map(
        lambda value: count_label(value, " species")
    )
    points["visit_label"] = points["visitors_2025"].map(count_label)
    # Escape text because the map's tooltip uses HTML.
    for field in ["name", "states", "unit_type"]:
        points[field] = points[field].map(lambda text: html.escape(str(text)))
    points["tooltip_title"] = points["name"]
    points["tooltip_detail"] = (
        points["states"] + " · " + points["unit_type"]
        + "<br/>Bird checklist: " + points["bird_count_label"]
        + "<br/>2025 visits: " + points["visit_label"]
        + "<br/>Click to inspect this place."
    )
    points["point_color"] = points["bird_species"].map(
        lambda value: [157, 167, 176, 180] if pd.isna(value) else [20, 125, 100, 210]
    )
    chosen = points["park_code"].eq(selected_code)
    if chosen.any():
        points.loc[chosen, "point_color"] = pd.Series(
            [[199, 104, 34, 255]] * int(chosen.sum()), index=points.index[chosen]
        )
        row = points.loc[chosen].iloc[0]
        view = pdk.ViewState(latitude=float(row.latitude), longitude=float(row.longitude), zoom=6)
    elif features:
        positions = [
            position for feature in features
            for position in geometry_positions(feature["geometry"]["coordinates"])
        ]
        view = fitted_view(positions)
    elif selected_states and not points.empty:
        view = fitted_view(list(zip(points["longitude"], points["latitude"])))
    else:
        view = pdk.ViewState(latitude=38.5, longitude=-98, zoom=3)

    fields = ["park_code", "name", "states", "unit_type", "latitude", "longitude",
              "bird_count_label", "visit_label", "point_color", "tooltip_title", "tooltip_detail"]
    layers.append(pdk.Layer(
        "ScatterplotLayer", data=points.loc[~chosen, fields].to_dict("records"),
        id="bird-park-points", get_position="[longitude, latitude]",
        get_fill_color="point_color", get_radius=2.5,
        # A plain string is treated as an expression by Pydeck. String(...) is
        # essential here: radiusUnits must serialize as "pixels", not "@@=pixels".
        radius_units=pdk.types.String("pixels"),
        radius_min_pixels=2, radius_max_pixels=3,
        stroked=True, get_line_color=[255, 255, 255, 220], get_line_width=.6,
        line_width_units=pdk.types.String("pixels"),
        line_width_min_pixels=.6, line_width_max_pixels=.6,
        pickable=True, auto_highlight=True, highlight_color=[199, 104, 34, 255],
    ))
    if chosen.any():
        layers.append(pdk.Layer(
            "ScatterplotLayer", data=points.loc[chosen, fields].to_dict("records"),
            id="selected-bird-park", get_position="[longitude, latitude]",
            get_fill_color=[199, 104, 34, 255], get_radius=5,
            radius_units=pdk.types.String("pixels"),
            radius_min_pixels=4, radius_max_pixels=6,
            stroked=True, get_line_color=[255, 255, 255, 255], get_line_width=1,
            line_width_units=pdk.types.String("pixels"),
            line_width_min_pixels=1, line_width_max_pixels=1,
            pickable=True,
        ))
    return pdk.Deck(
        layers=layers, initial_view_state=view,
        map_provider="carto", map_style=pdk.map_styles.LIGHT,
        tooltip={
            "html": "<b>{tooltip_title}</b><br/>{tooltip_detail}",
            "style": {"backgroundColor": "#17392F", "color": "white", "fontSize": "13px"},
        },
    )


def make_ranking(top: pd.DataFrame, selected_code: str) -> alt.LayerChart:
    # Tie-break on park_code so the Top N is stable across reruns.
    base = alt.Chart(top).encode(
        x=alt.X("bird_species:Q", title="Bird species on the published checklist", scale=alt.Scale(zero=True)),
        y=alt.Y("name:N", sort=top["name"].tolist(), title=None, axis=alt.Axis(labelLimit=260)),
    )
    bars = base.mark_bar(cornerRadiusEnd=3, aria=True).encode(
        stroke=alt.condition(alt.datum.park_code == selected_code, alt.value("#18382D"), alt.value("transparent")),
        strokeWidth=alt.condition(alt.datum.park_code == selected_code, alt.value(3), alt.value(0)),
        color=alt.condition(alt.datum.park_code == selected_code, alt.value(ORANGE), alt.value(GREEN)),
        tooltip=[
            alt.Tooltip("name:N", title="Place"), alt.Tooltip("states:N", title="States"),
            alt.Tooltip("unit_type:N", title="Park type"),
            alt.Tooltip("bird_species:Q", title="Recorded bird species", format=",.0f"),
        ],
    )
    labels = base.mark_text(align="left", dx=5, fontSize=11).encode(
        text=alt.Text("bird_species:Q", format=",.0f")
    )
    pick = alt.selection_point(name="pick_park", fields=["park_code"], toggle=False, clear="dblclick")
    return (bars + labels).add_params(pick).properties(
        height=max(300, len(top) * 29),
        description="Horizontal bars compare published bird checklist counts. Click a bar to inspect its park.",
    ).configure_view(stroke=None)


def select_from_chart(key: str) -> None:
    selected = st.session_state.get(key, {}).get('selection', {}).get('pick_park', [])
    if selected:
        st.session_state['birds_selected_park'] = selected[0]['park_code']
        emit_selection_sound('park',selected[0]['park_code'])
    else:
        clear_park_selection()


def select_from_distribution() -> None:
    select_from_chart('birds_distribution')


def select_from_visits() -> None:
    select_from_chart('birds_visits')


def select_from_records() -> None:
    rows = st.session_state.get('birds_records', {}).get('selection', {}).get('rows', [])
    codes = st.session_state.get('birds_table_codes', [])
    if rows and 0 <= rows[0] < len(codes):
        st.session_state['birds_selected_park'] = codes[rows[0]]
        emit_selection_sound('park',codes[rows[0]])


def distribution_data(known: pd.DataFrame, width: int = 50) -> pd.DataFrame:
    ordered = known.sort_values(['bird_species', 'park_code']).copy()
    ordered['bin_start'] = (ordered['bird_species'] // width * width).astype(int)
    ordered['species_range'] = ordered['bin_start'].map(lambda n: f"{n}–{n + width - 1}")
    ordered['slot'] = ordered.groupby('bin_start').cumcount()
    # Wrap each bin after 20 squares, retaining one square per record.
    ordered['column'] = ordered['slot'] % 20
    ordered['within_bin_row'] = ordered['slot'] // 20
    return ordered


def make_distribution(squares: pd.DataFrame, selected_code: str) -> alt.Chart:
    ranges = squares[['bin_start', 'species_range']].drop_duplicates().sort_values('bin_start')['species_range'].tolist()
    pick = alt.selection_point(name='pick_park', fields=['park_code'], toggle=False, clear='dblclick')
    return alt.Chart(squares).mark_point(shape='square', filled=True, size=95, aria=True).encode(
        x=alt.X('column:O', axis=None, title=None, scale=alt.Scale(domain=list(range(20)))),
        y=alt.Y('within_bin_row:O', axis=None, title=None, sort='ascending'),
        row=alt.Row('species_range:N', sort=ranges, title='Bird species',
                    header=alt.Header(labelAngle=0, labelAlign='left', labelLimit=150)),
        color=alt.condition(alt.datum.park_code == selected_code, alt.value(ORANGE), alt.value('#718B7A')),
        stroke=alt.condition(alt.datum.park_code == selected_code, alt.value('#18382D'), alt.value('#4A5D50')),
        strokeWidth=alt.condition(alt.datum.park_code == selected_code, alt.value(3), alt.value(.6)),
        opacity=alt.value(1),
        tooltip=[alt.Tooltip('name:N', title='Place'), alt.Tooltip('states:N', title='States'),
                 alt.Tooltip('bird_species:Q', title='Recorded bird species', format=',.0f')],
    ).add_params(pick).properties(
        height=alt.Step(18),
        description='One square per park with a recorded bird checklist, grouped into fixed 50-species intervals.',
    ).configure_view(stroke=None).configure_facet(spacing=10)


def make_visits_chart(paired: pd.DataFrame, selected_code: str) -> alt.Chart:
    pick = alt.selection_point(name='pick_park', fields=['park_code'], toggle=False, clear='dblclick')
    return alt.Chart(paired).mark_circle(aria=True).encode(
        x=alt.X('visits_plus_one:Q', scale=alt.Scale(type='log'),
                title='2025 recreation visits + 1 (log scale)', axis=alt.Axis(format='~s')),
        y=alt.Y('bird_species:Q', title='Recorded bird species', scale=alt.Scale(zero=True)),
        color=alt.condition(alt.datum.park_code == selected_code, alt.value(ORANGE), alt.value(GREEN)),
        size=alt.condition(alt.datum.park_code == selected_code, alt.value(150), alt.value(55)),
        stroke=alt.condition(alt.datum.park_code == selected_code, alt.value('#18382D'), alt.value('white')),
        strokeWidth=alt.condition(alt.datum.park_code == selected_code, alt.value(2.5), alt.value(.5)),
        opacity=alt.value(.8),
        tooltip=[alt.Tooltip('name:N', title='Place'), alt.Tooltip('states:N', title='States'),
                 alt.Tooltip('bird_species:Q', title='Recorded bird species', format=',.0f'),
                 alt.Tooltip('visitors_2025:Q', title='2025 recreation visits', format=',.0f')],
    ).add_params(pick).interactive().properties(height=420,
        description='Scatterplot comparing published bird checklist counts and annual recreation visits. Each point is one place.')


def section(kicker: str, title: str, anchor: str) -> None:
    st.divider()
    st.caption(kicker)
    st.header(title, anchor=anchor)


def render_bird_page(data: pd.DataFrame) -> None:
    st.markdown("""<style>
    .stApp {background:#FAF9F6; color:#202C24;}
    h1,h2,h3 {font-family:Georgia,'Times New Roman',serif !important;}
    h1 {font-size:3.3rem !important;}
    a:focus-visible,button:focus-visible,input:focus-visible,select:focus-visible {outline:3px solid #99551D !important; outline-offset:3px;}
    [data-testid='stMetric'] {border-left:2px solid #C4CEBF; padding-left:1rem;}
    table {border-collapse:collapse; width:100%;} th,td {padding:.45rem; text-align:left; border-bottom:1px solid #D1D7CE;}
    caption {text-align:left; font-weight:bold; padding:.6rem 0;}
    </style>""", unsafe_allow_html=True)
    st.caption('PARK ATLAS / BIRDS')
    st.title('Bird Explorer', anchor='top')
    st.markdown('[Map](#map) · [Species rankings](#species) · [Distribution](#distribution) · [Birds and visits](#visits) · [Data](#data) · [Sources](#sources)')
    intro, focus = st.columns([1.7, 1], gap='large')
    with intro:
        st.subheader('Bird checklists across the National Park System')
        st.write('Compare recorded bird species across parks and related places. Start with the map, compare checklists, then look beyond annual visit totals to build your own shortlist.')
        st.caption('A checklist counts different species, not individual birds or the probability of seeing them.')
    with focus:
        st.caption('RESEARCH FOCUS')
        st.subheader('A large bird checklist and high visitation describe different things.')
        st.write('Use geography, recorded species and recreation visits together when exploring destinations. Checklist size alone does not measure visitor suitability.')
    steps = st.columns(4)
    for col, label, text in zip(steps, ['01 / LOCATE', '02 / COMPARE', '03 / UNDERSTAND', '04 / DISCOVER'],
                               ['Find places on the map.', 'Compare bird checklists.', 'Explore the count distribution.', 'Look beyond annual visits.']):
        col.markdown(f'**{label}**'); col.write(text)

    species_max = max(1., float(data['bird_species'].max())) if data['bird_species'].notna().any() else 1.
    visits_max = max(1., float(data['visitors_2025'].max())) if data['visitors_2025'].notna().any() else 1.
    states = sorted({state for values in data['state_list'] for state in values})
    types = sorted(data['unit_type'].unique().tolist())
    section('FILTER AND EXPLORE', 'Explore by interest', 'filters')
    st.write('Filter by location, type of place or minimum checklist size. Every chart uses the same filters; Top N changes only the ranking.')
    a, b, c = st.columns([1, 1.15, 1.2])
    with a:
        selected_states = st.multiselect('States / territories', states, key='birds_states',
            placeholder='All destinations', on_change=clear_park_selection,
            help='A cross-state park appears once when any selected state matches. This dropdown is the keyboard alternative to clicking the map.')
    with b:
        selected_types = st.multiselect('Park types', types, key='birds_types', placeholder='All park types', on_change=clear_park_selection)
    with c:
        minimum = st.slider('Minimum recorded bird species', min_value=0, max_value=int(species_max),
            value=0, step=1, key='birds_min_species', on_change=clear_park_selection,
            help='At 0, include unknown counts. Above 0, unknown counts cannot be checked against the minimum and are excluded.')
    st.button('Reset filters', on_click=reset_controls)
    st.caption('A minimum of 0 retains missing counts. A higher minimum excludes places without a recorded count.')

    filtered = filter_parks(data, selected_states, selected_types, minimum)
    known = filtered.loc[filtered['bird_species'].notna()].copy()
    missing_count = len(filtered) - len(known)
    median_value = float(known['bird_species'].median()) if not known.empty else float('nan')
    median = '—' if known.empty else f"{median_value:,.1f}".rstrip('0').rstrip('.')
    metrics = st.columns(4)
    for col, label, value in zip(metrics, ['Matching places', 'With bird checklists', 'Not recorded', 'Median checklist count'],
                                 [f'{len(filtered):,}', f'{len(known):,}', f'{missing_count:,}', median]):
        col.metric(label, value)
    st.write(f'{len(filtered):,} matching places: {len(known):,} have a recorded bird checklist and {missing_count:,} do not. Median recorded checklist: {median} species.')
    if filtered.empty:
        st.info('No places match this combination. Click another state or adjust the park-type or minimum-count filter.')

    # Sound mode follows the supplied MammalExplorer.html. No map replacement.
    state_codes = sorted({code for values in data['state_list'] for code in values})
    count_base = filter_parks(data, [], selected_types, minimum)
    exploded = count_base[['park_code', 'state_list']].explode('state_list')
    counts = exploded.drop_duplicates(['park_code', 'state_list']).groupby('state_list')['park_code'].nunique()
    state_counts = {code:int(counts.get(code,0)) for code in state_codes}
    st.session_state['birds_sound_state_counts'] = state_counts
    st.session_state['birds_sound_park_values'] = {str(row.park_code):{'label':row.name,'value':None if pd.isna(row.bird_species) else float(row.bird_species)} for row in data.itertuples()}
    sound_top = known.sort_values(['bird_species','park_code'],ascending=[False,True]).head(st.session_state.get('birds_top_n',10))
    try:
        sound_names = {f['properties']['STUSAB']:f['properties']['NAME'] for f in load_state_boundaries(str(STATE_BOUNDARIES_PATH),STATE_BOUNDARIES_PATH.stat().st_mtime_ns)['features']}
    except (OSError,ValueError):
        sound_names = {}
    state_rows = [{'label':f'{sound_names.get(code,code)} ({code})','name':sound_names.get(code,code),'code':code,'kind':'state','value':count} for code,count in sorted(state_counts.items(),key=lambda item:(-item[1],item[0]))]
    rank_rows = [{'label':row.name,'value':int(row.bird_species)} for row in sound_top.itertuples()]
    SOUND_VIEW(data={'states':state_rows,'ranking':rank_rows,'event':st.session_state.get('birds_sound_event')},key='birds_mammal_sound',on_map_state_change=select_state_from_sound_bridge)
    st.caption('Mammal Explorer sound mode: clicking a state plays its matching place count; selecting a park plays its recorded bird-species count. Hover only shows tooltips. State counts respect type/minimum filters before geographic selection; cross-state places count in each state.')

    names = filtered.set_index('park_code')['name'].to_dict()
    options = [ALL_PARKS] + sorted(names, key=lambda code: (names[code], code))
    if st.session_state.get('birds_selected_park', ALL_PARKS) not in options:
        clear_park_selection()
    selected_code = st.selectbox('Inspect a place', options, key='birds_selected_park', on_change=select_place_with_sound,
        format_func=lambda code: 'Browse all matching places' if code == ALL_PARKS else names[code],
        help='Keyboard alternative to map dots, ranking bars, distribution squares and scatterplot dots. Selection highlights a place in every chart; it does not remove other records.')
    selected_name = names.get(selected_code)

    # The geographic view precedes every species chart.
    section('01 / LOCATE DESTINATIONS', 'Where could you go?', 'map')
    st.write('Click a state to zoom in, shade its boundary and filter all views. Click a small park dot to inspect its details. Use the dropdown to compare several states.')
    st.button('Return to national view', key='birds_national_view', on_click=return_to_all_states,
              help='Clear state and place selections. Keep park-type and minimum-species filters.')
    boundaries = None
    try:
        boundaries = load_state_boundaries(str(STATE_BOUNDARIES_PATH), STATE_BOUNDARIES_PATH.stat().st_mtime_ns)
    except (OSError, ValueError):
        st.warning('State boundaries are unavailable. The state dropdown still works; place us_states.geojson beside app.py to enable state clicks.')
    if boundaries and selected_states:
        available = {f.get('properties', {}).get('STUSAB') for f in boundaries.get('features', []) if f.get('geometry')}
        unavailable = sorted(set(selected_states) - available)
        if unavailable:
            st.caption('No outline in this file for: ' + ', '.join(unavailable))
    mapped = filtered.dropna(subset=['latitude', 'longitude'])
    st.pydeck_chart(make_map(filtered, selected_code, selected_states, boundaries), height=490,
                    width='stretch', key='birds_map', selection_mode='single-object', on_select=select_from_map,
                    alt=f'Map of {len(mapped)} matching places. Use States / territories and Inspect a place for equivalent keyboard controls. Exact checklist counts are in the records table.')
    st.caption('Teal: bird count available · Gray: count not recorded · Orange with a larger marker: selected place. Selected states have a shaded fill and dark boundary. Marker size does not encode checklist size.')
    st.write(f"Map summary: {', '.join(selected_states) if selected_states else 'all states and territories'}; {len(mapped):,} matching places have usable coordinates. "
             + (f'Selected place: {selected_name}.' if selected_name else 'No individual place selected.'))
    if len(mapped) < len(filtered):
        st.caption(f'{len(filtered)-len(mapped)} places have no usable coordinates; they remain in the other views and full table.')
    st.caption('The national view centers on the mainland. Use the state dropdown for Alaska, Hawaii and territories. Return to national view keeps the other filters.')

    if selected_code != ALL_PARKS:
        row = filtered.loc[filtered['park_code'].eq(selected_code)].iloc[0]
        with st.container(border=True):
            st.subheader(row['name'])
            st.write(f"{row['states'].replace('|', ', ')} · {row['designation']}")
            left, right = st.columns(2)
            left.metric('Recorded bird species', count_label(row['bird_species']))
            right.metric('Recorded recreation visits, 2025', count_label(row['visitors_2025']))
            if pd.isna(row['bird_species']):
                st.write('No bird count is recorded here. That does not mean no birds occur at this place.')

    section('02 / COMPARE DESTINATIONS', 'Bird species rankings', 'species')
    st.write('Bar length shows the published checklist size. Click a bar to select the same place in every chart. A selected place has a dark outline as well as an orange fill.')
    top_n = st.slider('Number of places in the ranking', min_value=5, max_value=30, value=10, step=5, key='birds_top_n',
                      help='Only the ranking changes. The map, distribution, scatterplot and full table retain all matching places.')
    top = known.sort_values(['bird_species', 'park_code'], ascending=[False, True]).head(top_n)
    if top.empty:
        st.info('No recorded bird checklist counts match these filters. Missing counts are unknown, not zero.')
    else:
        st.altair_chart(make_ranking(top, selected_code), width='stretch', key='birds_ranking', on_select=select_from_ranking)
        leader = top.iloc[0]
        st.write(f"Ranking summary: {leader['name']} has the largest recorded checklist in this selection ({leader['bird_species']:,.0f} species). Showing {len(top)} of {len(known)} recorded checklists.")
        if selected_code != ALL_PARKS and selected_code not in set(top['park_code']):
            st.caption('Your selected place is outside this Top N or has no recorded count. Its map highlight and details remain above.')

    section('03 / SPECIES DISTRIBUTION', 'Distribution of bird checklist counts', 'distribution')
    st.write('Each square represents one place, grouped into fixed 50-species intervals. Rows wrap after 20 squares. Select a square to inspect the place. Missing counts are excluded from these intervals.')
    if known.empty:
        st.info('There are no recorded checklist counts to distribute.')
    else:
        squares = distribution_data(known)
        st.altair_chart(make_distribution(squares, selected_code), width='stretch', key='birds_distribution',
                        on_select=select_from_distribution)
        bins = squares.groupby(['bin_start', 'species_range'], sort=True).size().reset_index(name='places')
        modal_count = bins['places'].max()
        modal_labels = bins.loc[bins['places'].eq(modal_count), 'species_range'].tolist()
        st.write(f"Distribution summary: {len(known)} squares represent {len(known)} recorded checklists. The most common interval(s): {', '.join(modal_labels)} species, {modal_count} places each. {missing_count} missing counts are not shown as zero.")
        st.write('Interval totals: ' + '; '.join(f"{r.species_range} species: {r.places} places" for r in bins.itertuples()) + '.')

    section('04 / BIRDS AND VISITS', 'Bird species and annual recreation visits', 'visits')
    st.write('Each dot is one place with both values recorded. The horizontal axis uses visits + 1 on a logarithmic scale. Scroll to zoom, drag to pan, or select a dot to inspect a place.')
    paired = known.dropna(subset=['visitors_2025']).copy()
    paired['visits_plus_one'] = paired['visitors_2025'] + 1
    if paired.empty:
        st.info('No matching place has both a bird count and a visit total. This comparison cannot be drawn.')
    else:
        st.altair_chart(make_visits_chart(paired, selected_code), width='stretch', key='birds_visits',
                        on_select=select_from_visits)
        checklist_leader = paired.sort_values(['bird_species', 'park_code'], ascending=[False, True]).iloc[0]
        visit_leader = paired.sort_values(['visitors_2025', 'park_code'], ascending=[False, True]).iloc[0]
        relation = 'the same place' if checklist_leader['park_code'] == visit_leader['park_code'] else 'different places'
        st.write(f"Among the {len(paired)} places with both values, {checklist_leader['name']} has the largest checklist ({checklist_leader['bird_species']:,.0f}); {visit_leader['name']} has the most recreation visits ({visit_leader['visitors_2025']:,.0f}). They are {relation}.")
        st.caption(f'{len(filtered)-len(paired)} matching places are omitted because at least one value is not recorded. Annual visits do not measure crowding at a particular time. This plot does not establish a causal relationship.')

    section('05 / ALL MATCHING RECORDS', 'Explore the full data', 'data')
    st.write('Sort the full table or select a row to highlight its place in all charts. The Inspect a place dropdown provides the same selection without using the table. Every matching record is included.')
    table_source = filtered.sort_values(['bird_species', 'name'], ascending=[False, True], na_position='last')
    st.session_state['birds_table_codes'] = table_source['park_code'].tolist()
    table = table_source[['name', 'states', 'unit_type', 'bird_species', 'visitors_2025']].rename(columns={
        'name':'Place', 'states':'States', 'unit_type':'Park type', 'bird_species':'Recorded bird species', 'visitors_2025':'2025 recreation visits'})
    with st.expander(f'View all matching records ({len(table)})'):
        st.dataframe(table, hide_index=True, width='stretch', key='birds_records', on_select=select_from_records, selection_mode='single-row')
        st.caption('Blank cells mean not recorded. Selecting a row highlights it; it does not filter out other places.')
        st.download_button('Download matching records', table.to_csv(index=False).encode('utf-8'),
                           file_name='bird_explorer_filtered.csv', mime='text/csv', key='birds_download')
    with st.expander('Text table (screen-reader alternative)'):
        accessible_table = table.copy()
        for col in ['Recorded bird species', '2025 recreation visits']:
            accessible_table[col] = accessible_table[col].map(count_label)
        text_html = accessible_table.to_html(index=False, escape=True, border=0)
        text_html = text_html.replace('<thead>', f'<caption>All {len(table)} matching places. Not recorded means missing data.</caption><thead>', 1)
        st.html(text_html)
    with st.container(border=True):
        st.subheader('Finding a birding destination')
        if known.empty:
            st.write('These filters do not provide any recorded bird checklist counts. Broaden the selection or consult official park information before comparing destinations.')
        else:
            leader = known.sort_values(['bird_species', 'park_code'], ascending=[False, True]).iloc[0]
            st.write(f"{len(filtered)} places match your filters. {leader['name']} has the largest recorded checklist ({leader['bird_species']:,.0f} species), compared with a median of {median}. {missing_count} places have no recorded count in this file.")
            st.write('Use the map, distribution and annual-visit comparison to make a shortlist that fits your interests. The records are a starting point for research, not a promise of sightings or a quality score.')

    section('06 / ABOUT THE DATA', 'Data notes and sources', 'sources')
    st.write(f"The supplied snapshot contains {len(data):,} places; {data['bird_species'].notna().sum():,} have bird checklist counts. This includes monuments, seashores and other related areas as well as designated National Parks.")
    st.markdown(
        '- **Data:** [Park Atlas Open Data](https://github.com/kirkwood-justin/park-atlas-data), derived from NPS sources. This app uses the supplied CSV snapshot, without live updates.\n'
        '- **Meaning:** `bird_species` is a published checklist total. It does not give bird abundance, species names, recent sightings, the best season or the probability of seeing birds.\n'
        '- **Comparability:** habitat, park size and survey effort may differ. More recorded species alone does not establish a better visitor experience.\n'
        '- **Visits:** annual recreation visits are not unique visitors and do not measure crowding on a particular day.\n'
        '- **Missing values:** remain unknown. A positive minimum-count filter excludes unknown counts. Other chart exclusions are described beside each chart. Cross-state places appear only once.\n'
        '- **Map:** dots are park-level coordinates, not bird sightings or park boundaries. Basemap tiles require internet access.\n'
        '- **State outlines:** [U.S. Census Bureau, 2024 cartographic boundaries](https://www2.census.gov/geo/tiger/GENZ2024/shp/cb_2024_us_state_20m.zip), bundled locally. Coverage: 50 states, DC and Puerto Rico.\n'
        '- **Reuse:** the Park Atlas compilation is released under CC0 1.0.\n'
        '- **Accessibility support:** headings, labelled dropdown alternatives, exact numbers, chart summaries, selection outlines, a text table, CSV export and selection tones adapted from the supplied Mammal Explorer. A genuine click or keyboard selection initiates sound. This prototype has not undergone a full accessibility audit.\n'
        '- **Before visiting:** consult [official NPS bird information](https://www.nps.gov/subjects/birds/index.htm) and the individual park website.'
    )
    st.markdown('[Back to top ↑](#top)')


def main() -> None:
    st.set_page_config(page_title="Bird Explorer | Park Atlas", page_icon="🐦", layout="wide")
    if not DATA_PATH.exists():
        st.error("Place parks.csv in the same folder as this app, then rerun.")
        st.stop()
    try:
        data = load_data(str(DATA_PATH), DATA_PATH.stat().st_mtime_ns)
    except (ValueError, OSError, pd.errors.ParserError) as exc:
        st.error(f"Could not load the park data: {exc}")
        st.stop()
    render_bird_page(data)


if __name__ == "__main__":
    main()
