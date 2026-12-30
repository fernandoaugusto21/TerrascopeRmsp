Samples of public responses kept to exercise the parsers offline. Captured from the
public endpoints listed in the package README. The INMET and IBGE samples of the
common layers are in TerrascopeBrCore; the INMET forecast and nearest-station
samples here feed the provider chain tests (CGE for the capital, INMET elsewhere).

`cge_alagamentos_18112026.html`: CGE flood list (`https://www.cgesp.org/v3/alagamentos.jsp?dataBusca=18/11/2026`),
captured on 2026-11-22; only the content part kept (menus and scripts removed). Edited: the first point of Vila
Maria/Vila Guilherme made "ativo-transitavel" and the Pirituba/Jaraguá point "ativo-intransitavel", because every
point of a past day reads as inactive. `cge_alagamentos_vazio.html`: the same page on 2026-11-22, a day with no
flood. `cge_estacoes.html`: the station links of `https://www.cgesp.org/v3/estacoes-meteorologicas.jsp`, captured
on 2026-11-22.

`mananciais_sistemas.json`, `mananciais_postos.json`, `mananciais_resumo_28122026.json` and
`mananciais_ultima_data.json`: Sabesp's reservoir portal API (`https://mananciais.sabesp.com.br/api/v4/sistemas`,
`/postos`, `/sistemas/dados/resumo-diario/2026-12-28` and `/dados/ultima-data`), captured on 2026-12-28; written
back without spaces, the content unchanged. `geosampa_piscinoes.json`: GeoSampa's
`geoportal:reservatorio_amortecimento` (WFS 2.0.0, GeoJSON, EPSG:4326), captured on 2026-12-28; the coordinates
rounded to 6 decimals and the collection's count, time stamp and CRS members removed.

`geosampa_corredores.json` and `geosampa_terminais.json`: GeoSampa's `geoportal:corredor_onibus` and
`geoportal:terminal_onibus` (WFS 2.0.0, GeoJSON, EPSG:4326), captured on 2026-12-30; treated as the piscinões file.
`metro_situacao.html`: the list of lines of the Metrô's page
`https://www.metro.sp.gov.br/wp-content/themes/metrosp/direto-metro.php`, captured on 2026-12-30; only the list kept.
