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
