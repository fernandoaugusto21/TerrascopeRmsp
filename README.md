# TerrascopeRmsp

Greater São Paulo (Região Metropolitana de São Paulo, RMSP) layers and a **GRANDE SP** tab for
[Terrascope](https://github.com/fernandoaugusto21/Terrascope). [Português](README.pt-BR.md).

It is one of three packages:

- [TerrascopeBrCore](https://github.com/fernandoaugusto21/TerrascopeBrCore): the shared code and the common layers
  (IBGE outlines, INMET warnings, rain and temperature cropped to Brazil, city weather from INMET);
- [TerrascopeBr](https://github.com/fernandoaugusto21/TerrascopeBr): the BRASIL tab, with the national layers;
- TerrascopeRmsp (this one): what is exclusive to the RMSP or to the state of São Paulo.

## Install

The plugin needs the plugin API of Terrascope 1.1, in the `main` branch of the Terrascope fork, and TerrascopeBrCore is
not on PyPI. Install the core, then TerrascopeBrCore, then this package:

```sh
pip install "terrascope @ git+https://github.com/fernandoaugusto21/Terrascope@main"
pip install "terrascope-br-core @ git+https://github.com/fernandoaugusto21/TerrascopeBrCore@main"
pip install "terrascope-rmsp @ git+https://github.com/fernandoaugusto21/TerrascopeRmsp@main"
python -m terrascope_rmsp      # checks that the tab, the layers and the weather provider are registered
terrascope -t grande_sp
```

The standalone Windows and Linux builds of TerrascopeBr bundle the core and the three packages (see its README).

## The GRANDE SP tab

The tab opens on the 39 municipalities of the RMSP and zooms in to 4096 (about 17 m per braille dot), for the road
network. It lists this package's layers and TerrascopeBrCore's common ones (`br_ufs`, `br_municipios`,
`br_inmet_alerts`, `br_global_rain`, `br_global_temp`). The temperature labels take the place of the basemap's city
names, as on the WEATHER tab.

## Layers

| Layer (`--disable-layer`) | Key | Source | Refresh | Notes |
|---|---|---|---|---|
| `br_radar` | T, or the legend's `on \| off` | IAG-USP Chuva Online, 36 km radar | 10 min | hidden when the newest frame is over 30 min old; off, it fetches nothing and has no slider (the choice is kept between runs) |
| `br_pmsp_cge` | (legend switch) | CGE, flood-risk state of each of the 32 subprefeituras of the city of São Paulo; outlines from GeoSampa | 5 min (outlines: 30 days) | from zoom 16 on; watch / attention / overflow imminent / alert, read from the colours of the CGE alert map (see below); states hidden when over 1 h old |
| `br_viario` | (legend switch) | OpenStreetMap roads of the 39 municipalities of the Região Metropolitana de São Paulo (ODbL), a file built weekly and published as a release asset | once a week at most; kept for offline use | off when the tab opens; from zoom 16 motorways and trunk roads, 64 primary and secondary, 256 tertiary, 512 local streets; one colour per class (see below) |
| `sabesp_pressao` | (legend switch) | Sabesp, the water supply sectors under pressure reduction (ARSESP Deliberation 1.864/2026), the KMZ of its reduction map | checked once a day (If-Modified-Since); kept for offline use | off when the tab opens; each sector tinted with its hours of reduced pressure, grey outlines, names from zoom 512; click a sector for its regional and reduction window (see below) |
| `sabesp_mananciais` | (legend switch) | Sabesp's reservoir portal (mananciais.sabesp.com.br), public JSON API: useful volume, the day's change and rain, the month's rain against its mean, per production system | every hour while on (the data change once a day; systems and stations once a week); kept for offline use | off when the tab opens; one mark per system at its dam, coloured by volume (below 20%, 20–40%, 40–60%, 60% or more), with its name, volume and the day's change (`↑0.2` in green, `↓0.1` in red); click for the day's figures (see below) |
| `geosampa_piscinoes` | (legend switch) | GeoSampa `geoportal:reservatorio_amortecimento` (WFS, CC BY-SA 4.0): the 72 detention reservoirs (piscinões) of the city of São Paulo | 30 days; kept for offline use | off when the tab opens; outlines always, marks from zoom 128, names from 1024; click for the volume, stream, basin, who runs it and whether it is monitored in real time |
| `enel_falta_luz` | (legend switch) | Enel SP's outage map (the servlet behind its public page): customers without power, outages and crews, per municipality, and the capital's open outages by neighbourhood; outlines from the IBGE mesh and GeoSampa's 96 districts | 10 min (outlines: 30 days); kept for offline use | off when the tab opens; the 24 municipalities Enel serves outlined in braille, with a tint inside, by customers without power (76–999, 1,000–9,999, 10,000+), the capital by district; labels `[count][share]` beside the name from zoom 128 (municipalities) and `Name [count][≈share]` from 300 (districts, share estimated from the IBGE Censo 2022); click for the figures (see below) |
| `osm_energia` | (legend switch) | OpenStreetMap power lines of 88 kV and more and substations of the 39 municipalities (ODbL), a file built weekly with the road file | once a week at most; kept for offline use | off when the tab opens; one colour per voltage class (345 kV or more and 230 kV from zoom 16, 138 kV from 48, 88 kV from 96), substations from 256, their names from 1024; click a substation for its operator and voltage |
| `geosampa_onibus` | (legend switch) | GeoSampa `geoportal:corredor_onibus` and `geoportal:terminal_onibus` (WFS, CC BY-SA 4.0): the city's (SPTrans) and the metropolitan (EMTU/ARTESP) bus corridors, and 50 terminals | 30 days; kept for offline use | off when the tab opens; one colour for the city's corridors, one for the metropolitan ones, grey for the planned ones; terminals from zoom 128, names from 512; click for the fields |
| `osm_trilhos` | (legend switch) | OpenStreetMap lines and stations of the metro and the metropolitan trains (ODbL), a file built weekly with the road file; the situation of lines 1 to 5, 15 and 17 from the Metrô's page | network once a week at most, kept for offline use; situation every 5 min while on | off when the tab opens; one colour per line, stations from zoom 128, names from 512; a line in trouble is named in the legend; click a line or a station for its operator and situation (see below) |

The layer names keep the `br_` prefix they had in TerrascopeBr: the draw order (sorted by name across the installed
packages) and the on/off choices kept between runs depend on them.

The SP Águas rain gauge layer (`br_gauges`, state of São Paulo) is inactive since 2026-11-22: it is not registered
and makes no request. Its code stays in `sources/spaguas.py` for later use (`ENABLED`).

### Radar history

Each frame is drawn as the core draws its weather radar: every pixel's colour is a band of the frame's own colour bar
(1 dBZ bands from 10 to 60), and each terminal cell has two readings, top and bottom half, each the mean band of 3 x 3
points of the frame (drawn where at least half of them have rain), in the colour of that band. A cell whose halves
differ is a half block (▀ / ▄); a cell whose halves agree is a background colour, so outlines and names stay on top.

Two filters drop ground clutter before drawing. Near the radar, scattered pixels are dropped when most of their
neighbourhood is dry. A small static mask (about 500 pixels of the 1000 × 1000 frame: between Barueri and Santana de
Parnaíba, and near Osasco and Butantã) drops the echoes that the frames show in nearly every frame, dry days included. Rain over
those pixels is hidden. `packaging/radar/build_clutter_mask.py` rebuilds the mask from saved dry frames.

The Chuva Online site serves only its last ten frames, as ten files that are rewritten as new frames come (no archive).
The layer keeps every frame it sees in the last hour and its slider steps through them, as the core's radar slider
does (`[` and `]`, or the mouse on the slider row; the newest frame is the `LIVE` position). The loop uses the core's
radar animation settings: `--radar-animate` turns it on, and `frame_seconds` / `frame_hold_last_seconds` under
`layers.weather.radar` in the config file set the timing. The ▶ after the
slider's caption (or the space key) plays the loop from the oldest frame and ■ pauses it on the frame shown.
The history starts with the ten frames of the first fetch (about 30 minutes) and grows with each fetch.
A frame is known by its content: the site rewrites all ten files on each update, so a frame that moves to another
file is kept once. The newest file's frame is dated by its `Last-Modified`, and each older file one radar step
(3 minutes) before the next; those estimated times show with a `~` on the slider (`~-9m`).

The legend line has an `on | off` switch (key T does the same). Off, the radar draws nothing, fetches nothing
and has no slider. The choice is kept between runs in `br/radar.json` in the Terrascope config folder (`terrascope
--show-paths` shows it); a missing or unreadable file means on.

### Road network (OpenStreetMap)

The `br_viario` layer draws the roads of the Região Metropolitana de São Paulo, from OpenStreetMap (© OpenStreetMap
contributors, ODbL 1.0). Each zoom range has its own simplification, a half dot at the range's finest zoom (about 33 m
from 512 to 1024, 17 m from 1024 to 2048, 8 m from 2048 to 4096); a file built before the finer ranges is still drawn,
from its finest range at the finer zooms. It is off when the tab opens: its own switch is on the legend's first line. Only the roads in
view are drawn, one colour per class. The roads are drawn as lines, under the
IBGE outlines.

The plugin does not read OpenStreetMap itself. `packaging/roads/build_roads.py` reads the roads of a Geofabrik extract
(`--source pbf`; the Overpass API is a slow fallback), keeps those with a node inside one of the 39 municipalities of the
RMSP (`--area rmsp`, from the IBGE municipal mesh; `--area box` keeps a box instead) and writes `br-viario-rmsp.npz`
(format in
`src/terrascope_rmsp/roads_format.py`). `.github/workflows/build-roads.yml`
builds it weekly and publishes it as a release named `roads-<time>`, marked as not the latest release. The layer
downloads the file from the newest release of this repository that has it (of TerrascopeBr until
this one publishes one), the first time it is switched on, and checks for a newer one
once a week. Offline, the cached file is used.

To build it by hand (with numpy and osmium installed): `python packaging/roads/build_roads.py --source pbf --pbf
sudeste-latest.osm.pbf --out out/br-viario-rmsp.npz`.
Measurements of the file and of the layer's cost: [`docs/performance-viario.md`](docs/performance-viario.md).

### Sanitation group

Three layers make up the sanitation group (#45): the detention reservoirs (`geosampa_piscinoes`), the supply systems
(`sabesp_mananciais`) and the sectors under pressure reduction (`sabesp_pressao`). Their legend titles start with
"Sanitation ·", and they come one after the other in the draw order and in the legend: `geosampa_piscinoes` sorts
after the `br_` layers and before the `sabesp_` ones, and `sabesp_mananciais` names it in its `draw_after`. All three
are off when the tab opens. Urban drainage is part of basic sanitation in Brazilian law (Lei 11.445/2007, art. 3, I,
d), hence the reservoirs.

**Supply systems.** Sabesp's reservoir portal reads a public JSON API with no key. The layer asks
`dados/ultima-data` for the day of the latest data, then `sistemas/dados/resumo-diario/<day>` for each system's
useful volume (% and hm³), its change over the day, the day's rain and the month's rain against the month's
historical mean. `sistemas` and `postos` give each system's stations and their coordinates; they are kept a week. A
system is drawn at one of its dams: the Cantareira at Paiva Castro (Mairiporã), its last reservoir and the one inside
the RMSP, the others at their main reservoir. The aggregate "Sistema Integrado Metropolitano" and "Cantareira
Velho" are left out. A volume above 100% is shown as it comes (Cotia, 102.3% on 2026-12-28). The portal publishes no
terms of use; the layer asks little (two small answers an hour while it is on) and names Sabesp.

The water bodies of each system (#75) are OpenStreetMap shapes: the outline of each reservoir in the colour of its
system's volume, and the main rivers in a darker tone. A reservoir that Sabesp does not count in the system's volume is
grey: Billings and Capivari (Guarapiranga), Jaguari/PBS (Cantareira) and Cachoeira da Graça (Cotia). The names of the
reservoirs show from zoom 256, a click inside one selects its system, and the selected system's water is brighter.
`packaging/roads/build_water.py` makes the file, `rmsp-mananciais.json.gz` (format in
`src/terrascope_rmsp/water_format.py`), and the road workflow publishes it in the same `roads-<time>` release; the layer
looks for a newer one once a week and shows only the marks while it has none. By hand:
`python packaging/roads/build_water.py --pbf sudeste-latest.osm.pbf --out out/rmsp-mananciais.json.gz`.

**Detention reservoirs.** GeoSampa's WFS gives each reservoir's polygon, name, code, volume, stream, basin,
subprefeitura, who runs it (the City or the State) and whether it is monitored in real time. The layer covers the city
of São Paulo only, as GeoSampa does.

### Energy group

Two layers make up the energy group (#46): the customers without power (`enel_falta_luz`) and the power grid
(`osm_energia`). Their legend titles start with "Energy ·", they are off when the tab opens, and they are drawn near the end,
over the radar, the CGE regions and the INMET warnings (`draw_after`), the grid over the outages.

**Customers without power.** Enel SP's outage page reads a servlet with no key; the layer reads its summary
(`ocorrencias?site=pt-saopaulo`) every 10 minutes while it is on. A municipality with more than 75 customers without
power is outlined in braille in the colour of its class, chosen by the number, not by the share. The class comes
from the number because the share is tiny everywhere: Carapicuíba had 806 of 177,525 (0.45%). The
inside gets a tint of the same colour, over an INMET warning, its full-colour edge included (#77); global rain and
the CGE states keep their cells. In the capital, the open outages are read biggest first, up to 5 pages of 100, and summed by
district: the neighbourhood names of the outages are GeoSampa's district names. Above that, the legend and the
district box say the reading is partial.

Every area with more than 75 customers without power (#69) is labelled from zoom 128 for municipalities and 300 for districts: a
municipality as `[806][0,45%]` on the row below its name in the temperature layer, or above it when there is no room
(#78), or as `Carapicuíba [806][0,45%]` where that name is not on the map; and a district as
`Vila Mariana [1.191][≈1,46%]`. Enel gives no customer total per district: every outage carries the capital's. The
district share is therefore an estimate. It uses the district's occupied private households from the IBGE Censo
2022 (table 9922), scaled so the 96 add up to Enel's total for the capital, about 1.41 customers a household. The
district box says so. An area whose
point is out of the view is labelled on its part in view, where the label fits (#81). A label with no room beside
another layer's is left out, the biggest first; a click on the area still shows it.

The other 15 municipalities of the RMSP are served by EDP SP and Elektro, which publish no open outage data; they
have no outline, with a note in the legend. The operation stage (`estagioOperacao`) is shown as it comes: it has
been 0 in every reading so far, and nothing public says what each value means.

Enel's general terms of use forbid copying or retransmitting the site's content without a written licence. The layer
only shows each user what Enel's own page would show them, asks little (one summary every 10 minutes, the capital's
pages only with the layer on and up to 5), and names Enel SP on the map. No Enel answer is kept in this repository: the
tests use made-up ones.

**Power grid.** `packaging/roads/build_power.py` reads the `power=line` and `power=substation` ways and nodes of the
same Geofabrik extract and area as the road file, keeps the lines of 88 kV and more (the highest voltage of a
multi-voltage line) and the transmission, distribution, transition, converter, compensation and switching
substations (industrial, traction and minor distribution ones are left out), and writes `rmsp-energia.json.gz` (format
in `src/terrascope_rmsp/power_format.py`). The road workflow publishes it in the same `roads-<time>` release. By hand:
`python packaging/roads/build_power.py --pbf sudeste-latest.osm.pbf --out out/rmsp-energia.json.gz`.

### Transport group

Two layers make up the transport group (#47): the bus corridors and terminals (`geosampa_onibus`) and the rail network
(`osm_trilhos`). Their legend titles start with "Transport ·", they are off when the tab opens, and they are drawn after
the energy group. The rail network keeps its cells: the corridors pass under its lines, and a terminal's name goes on the
row below a station's name (or above it), left out when neither row has room.

**Rail network.** `packaging/roads/build_rail.py` reads the route relations of the lines (metro 1 to 6, 15 and 17,
trains 7 to 13, the Expresso Aeroporto and the airport's Aeromóvel) of the same Geofabrik extract as the road file:
their tracks and stops. The stops of one name within 600 m are one station. The names, colours and operators of the
lines are a table in `src/terrascope_rmsp/rail_format.py`, because OpenStreetMap still has former operators on some of
them. The file is `rmsp-trilhos.json.gz`, published in the same `roads-<time>` release; a line that is not found stops
the build. By hand: `python packaging/roads/build_rail.py --pbf sudeste-latest.osm.pbf --out out/rmsp-trilhos.json.gz`.

**Situation of the lines.** The Metrô's own page "Direto do Metrô" (no key) lists the lines 1 to 5, 15 and 17, with
those of its concessionaires. The layer reads it every 5 minutes while it is on, names the Metrô on the map and shows
the situation as it comes; a reading over 30 minutes old is not shown. The other lines say "no open source": ARTESP's
status page and API refuse programs, the terms of use of Trivia Trens forbid automated reading, TIC Trens reserves its
content, and the Direto dos Trens API needs a personal token.

**Buses.** The corridors and terminals are GeoSampa's, as of the day in the info box. Vehicle positions (SPTrans's Olho
Vivo) need a personal token and are not read.

### Sabesp pressure reduction

ARSESP Deliberation 1.864/2026 lets Sabesp reduce the water pressure, at night, in supply sectors with limited
infrastructure. The `sabesp_pressao` layer draws those sectors from the map on Sabesp's page
(https://www.sabesp.com.br/a-sabesp/reducao-pressao): the file `GDN_Setores.kmz` (208 sectors on 2026-12-24, each with
its name, regional and operation, such as "6 horas - Redução de pressão das 22h às 4h") and the colours of its legend
(`GDN_Setores_legend.json`; known colours are used when that file cannot be read). The GeoJSON beside the KMZ has broken
accents (U+FFFD), so the KMZ is read. Its rings are thinned to about 22 m (119 thousand vertices to 77 thousand) into a
2 MB file in the cache.

The layer is off when the tab opens: its own switch is on its legend line, and while it is off it draws and downloads
nothing. On, it checks for a newer file once a day and keeps the last good copy when the site fails. When the file is
gone (404) or holds no sector, the legend says "no sectors under special operation": the regime is temporary. The
sectors are drawn under the INMET warnings, the radar and the CGE regions, and over the IBGE outlines. Drawing a new view takes about
50 ms on the full file; a frame from the cache well under 1 ms.

### CGE flood risk by region

The CGE publishes the state of each subprefeitura of the city of São Paulo only as a picture: the page
`mapas.jsp?arq=alertas` shows the image `/cgesp/mapa_sp_geoserver.png` (made again every few minutes) and an HTML
image map with one circle per region, at its place on the image, with its name. The layer reads the colours inside
each circle: grey is watch, yellow attention, orange overflow imminent, red alert (the legend of that image). The
names of the image map are matched to the GeoSampa acronyms by a fixed table; a region the table does not know is left
out. The time of the data is the image's `Last-Modified`. A new look of that page or image shows up as "update
failed" in the legend, never as a wrong state. The outlines are GeoSampa's `geoportal:subprefeitura` (WFS), thinned
to about 110 m and kept 30 days.

By region, the layer also shows:

- **The name** of each subprefeitura (the CGE's own spelling), from zoom 128 on; a name that would cover another is
  left out. The label of the city of São Paulo is at the Sé: a name, mark or flood mark it would cover goes one row
  below, so the Sé is named under it (#68). Clicking a name, or a flood mark, opens the region in the info box and selects the city of São Paulo
  too (#59): its temperature label is drawn selected and the forecast box shows the city, as a click on that label
  does. A click elsewhere clears both; a click on the city's label selects the city alone.
- **Flood points of the day** (`alagamentos.jsp`, read every 5 minutes with the states): the CGE lists them by region,
  with no position, so a region with active points gets `≈<number>` after its name (a mark alone below zoom 128), red
  when one of them is impassable, yellow when they are passable. The info box lists the points of the day, active first
  (time, street, passable or not), three at most, then `+K more`. Flood points over 1 h old are not shown. If only the flood list fails, the states
  keep updating.
- **In the info box of a region:** its zone; the reading of the CGE station of that region (temperature, rain since
  the station's daily reset, wind), when it has one (27 of the 32 regions; `estacoes-meteorologicas.jsp` maps station
  names to regions by a fixed table); and the CGE forecast for today and tomorrow. **The CGE publishes one forecast for
  the whole city, not one per region**, and the box says so. Station and forecast are fetched when the region is
  selected and kept 10 and 30 minutes.

## City weather of the capital

This package registers a weather provider (`terrascope.weather_providers`, name `rmsp`) for the municipality of São
Paulo: the CGE (the city hall's weather centre), with the current conditions of the station of the place's
subprefeitura (found in the outlines the CGE layer keeps, the Sé's when the subprefeitura has none or the outlines are
not downloaded yet: temperature, wind, gust, humidity, pressure and the rain since the station's daily reset) and its
extended forecast (today and two days, with night, morning, afternoon and evening, the humidity range and each part's
rain potential, "PT"). It has a higher priority than TerrascopeBrCore's INMET provider and supersedes it: in the
capital INMET is not asked while the CGE answers, and Open-Meteo fills what the CGE lacks (the hourly temperature and
rain, the feels-like temperature, the sunrise and sunset). INMET covers the rest of Brazil and answers for the capital
when the CGE fails. Without this package, the capital gets INMET like every municipality.

## Cache and settings

The layers keep their files under `<cache-dir>/rmsp` (`terrascope --show-paths` shows the cache folder). The on/off
choices stay under the config folder's `br`, shared with the other Brazilian packages.

## Tests

```sh
pip install -e ".[dev]"
python -m pytest -q
```

## Sources and terms

Each source keeps its own terms (Enel SP's: see the energy group above); the reuse terms of the CGE, GeoSampa, IAG-USP and OpenStreetMap are listed in
TerrascopeBrCore's `docs/data-terms.md`. The credits are shown in the tab's attribution line, and GeoSampa
(CC BY-SA 4.0) on its own map line while the CGE regions are drawn.

## License

MIT. Each data source keeps its own terms.
