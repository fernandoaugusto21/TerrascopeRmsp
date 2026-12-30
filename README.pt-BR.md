# TerrascopeRmsp

Camadas da Grande São Paulo (Região Metropolitana de São Paulo, RMSP) e uma aba **GRANDE SP** para o
[Terrascope](https://github.com/fernandoaugusto21/Terrascope). [English](README.md).

É um de três pacotes:

- [TerrascopeBrCore](https://github.com/fernandoaugusto21/TerrascopeBrCore): o código comum e as camadas comuns
  (contornos do IBGE, avisos do INMET, chuva e temperatura recortadas no Brasil, clima das cidades pelo INMET);
- [TerrascopeBr](https://github.com/fernandoaugusto21/TerrascopeBr): a aba BRASIL, com as camadas nacionais;
- TerrascopeRmsp (este): o que é exclusivo da RMSP ou do estado de São Paulo.

## Instalação

Ele precisa da API de plugins do Terrascope 1.1, na branch `main` do fork do Terrascope, e o TerrascopeBrCore não está
no PyPI. Instale o core, depois o TerrascopeBrCore, depois este pacote:

```sh
pip install "terrascope @ git+https://github.com/fernandoaugusto21/Terrascope@main"
pip install "terrascope-br-core @ git+https://github.com/fernandoaugusto21/TerrascopeBrCore@main"
pip install "terrascope-rmsp @ git+https://github.com/fernandoaugusto21/TerrascopeRmsp@main"
python -m terrascope_rmsp      # confere se a aba, as camadas e o provedor de clima estão registrados
terrascope -t grande_sp
```

Os builds independentes para Windows e Linux do TerrascopeBr juntam o core e os três pacotes (veja o README dele).

## A aba GRANDE SP

A aba abre nos 39 municípios da RMSP e aproxima até o zoom 4096 (cerca de 17 m por ponto braille), por causa do
viário. Ela lista as camadas deste pacote e as comuns do TerrascopeBrCore (`br_ufs`, `br_municipios`,
`br_inmet_alerts`, `br_global_rain`, `br_global_temp`). Os rótulos de temperatura substituem os nomes de cidades do
mapa base, como na aba CLIMA.

## Camadas

| Camada (`--disable-layer`) | Tecla | Fonte | Atualização | Observações |
|---|---|---|---|---|
| `br_radar` | T, ou o `ligado \| desligado` da legenda | IAG-USP Chuva Online, radar de 36 km | 10 min | oculta quando o quadro mais recente tem mais de 30 min; desligado, não busca nada e não tem deslizador (a escolha fica guardada entre as execuções) |
| `br_pmsp_cge` | (chave na legenda) | CGE, estado de risco de alagamento de cada uma das 32 subprefeituras da cidade de São Paulo; contornos do GeoSampa | 5 min (contornos: 30 dias) | a partir do zoom 16; observação / atenção / iminência de transbordamento / alerta, lidos das cores do mapa de alertas do CGE (veja abaixo); estados ocultos quando têm mais de 1 h |
| `br_viario` | (chave na legenda) | vias do OpenStreetMap dos 39 municípios da Região Metropolitana de São Paulo (ODbL), um arquivo gerado toda semana e publicado como asset de uma release | no máximo uma vez por semana; guardado para uso offline | desligada ao abrir a aba; a partir do zoom 16 autopistas e vias expressas, 64 vias primárias e secundárias, 256 terciárias, 512 ruas locais; uma cor por classe (veja abaixo) |
| `sabesp_pressao` | (chave na legenda) | Sabesp, setores de abastecimento com redução de pressão (Deliberação ARSESP nº 1.864/2026), o KMZ do mapa de redução | consultado uma vez por dia (If-Modified-Since); guardado para uso offline | desligada ao abrir a aba; cada setor colorido pelas horas de pressão reduzida, contornos cinza, nomes a partir do zoom 512; clique num setor para ver a regional e o horário da redução (veja abaixo) |
| `sabesp_mananciais` | (chave na legenda) | portal de mananciais da Sabesp (mananciais.sabesp.com.br), API JSON pública: volume útil, variação e chuva do dia, chuva do mês contra a média, por sistema produtor | a cada hora enquanto ligada (os dados mudam uma vez por dia; sistemas e postos, uma vez por semana); guardado para uso offline | desligada ao abrir a aba; uma marca por sistema na sua barragem, colorida pelo volume (abaixo de 20%, 20–40%, 40–60%, 60% ou mais), com nome, volume e a variação do dia (`↑0,2` em verde, `↓0,1` em vermelho); clique para ver os números do dia (veja abaixo) |
| `geosampa_piscinoes` | (chave na legenda) | GeoSampa `geoportal:reservatorio_amortecimento` (WFS, CC BY-SA 4.0): os 72 piscinões da cidade de São Paulo | 30 dias; guardado para uso offline | desligada ao abrir a aba; contornos sempre, marcas a partir do zoom 128, nomes a partir do 1024; clique para ver volume, córrego, bacia, gestão e se há monitoramento em tempo real |
| `enel_falta_luz` | (chave na legenda) | Mapa de ocorrências da Enel SP (o servlet por trás da página pública): clientes sem luz, ocorrências e equipes por município, e as ocorrências abertas da capital por bairro; contornos da malha do IBGE e dos 96 distritos do GeoSampa | 10 min (contornos: 30 dias); guardado para uso offline | desligada ao abrir a aba; os 24 municípios atendidos pela Enel contornados em braille, com um tom suave por dentro, pelos clientes sem luz (76–999, 1.000–9.999, 10.000+), a capital por distrito; rótulos `[contagem][fração]` junto do nome a partir do zoom 128 (municípios) e `Nome [contagem][≈fração]` a partir do 300 (distritos, fração estimada pelo Censo 2022 do IBGE); clique para ver os números (veja abaixo) |
| `osm_energia` | (chave na legenda) | Linhas de transmissão de 88 kV ou mais e subestações do OpenStreetMap nos 39 municípios (ODbL), um arquivo gerado toda semana junto com o do viário | no máximo uma vez por semana; guardado para uso offline | desligada ao abrir a aba; uma cor por classe de tensão (345 kV ou mais e 230 kV a partir do zoom 16, 138 kV do 48, 88 kV do 96), subestações a partir do 256, nomes a partir do 1024; clique numa subestação para ver a operadora e a tensão |
| `geosampa_onibus` | (chave na legenda) | GeoSampa `geoportal:corredor_onibus` e `geoportal:terminal_onibus` (WFS, CC BY-SA 4.0): os corredores de ônibus municipais (SPTrans) e metropolitanos (EMTU/ARTESP) e 50 terminais | 30 dias; guardado para uso offline | desligada ao abrir a aba; uma cor para os corredores municipais, outra para os metropolitanos, cinza para os previstos; terminais a partir do zoom 128, nomes a partir de 512; clique para ver os campos |
| `osm_trilhos` | (chave na legenda) | linhas e estações do metrô e dos trens metropolitanos no OpenStreetMap (ODbL), arquivo gerado toda semana com o das vias; situação das linhas 1 a 5, 15 e 17 pela página do Metrô | malha no máximo uma vez por semana, guardada para uso offline; situação a cada 5 min enquanto ligada | desligada ao abrir a aba; uma cor por linha, estações a partir do zoom 128, nomes a partir de 512; a linha com problema aparece na legenda; clique numa linha ou estação para ver operadora e situação (veja abaixo) |

Os nomes das camadas mantêm o prefixo `br_` que tinham no TerrascopeBr: a ordem de desenho (por nome, entre os
pacotes instalados) e as escolhas de ligado/desligado guardadas entre as execuções dependem deles.

A camada de pluviômetros da SP Águas (`br_gauges`, estado de São Paulo) está inativa desde 22/11/2026: ela não é
registrada e não faz nenhuma requisição. O código continua em `sources/spaguas.py` para uso futuro (`ENABLED`).

### Histórico do radar

Cada quadro é desenhado como o core desenha o seu radar do clima: a cor de cada pixel é uma faixa da própria barra de
cores do quadro (faixas de 1 dBZ, de 10 a 60), e cada célula do terminal tem duas leituras, a metade de cima e a de
baixo, cada uma a faixa média de 3 x 3 pontos do quadro (desenhada onde ao menos metade deles tem chuva), na cor dessa
faixa. Uma célula com metades diferentes é um meio bloco (▀ / ▄); uma com metades iguais é uma cor de fundo, e os
contornos e nomes ficam por cima.

Dois filtros tiram o eco de solo antes do desenho. Perto do radar, pixels esparsos saem quando quase toda a vizinhança
está seca. Uma máscara estática pequena (cerca de 500 pixels do quadro de 1000 × 1000: entre Barueri e Santana de
Parnaíba, e perto de Osasco e do Butantã) tira os ecos que aparecem em quase todos os quadros, inclusive em dias secos. A chuva sobre esses
pixels fica escondida. `packaging/radar/build_clutter_mask.py` refaz a máscara a partir de quadros secos salvos.

O site do Chuva Online serve só os seus últimos dez quadros, em dez arquivos que são regravados à medida que chegam
quadros novos (sem arquivo histórico). A camada guarda todos os quadros que vê na última hora, e o seu deslizador os
percorre, como o deslizador de radar do core (`[` e `]`, ou o mouse na linha do deslizador; o quadro mais recente é a
posição `LIVE`, `AO VIVO` em pt-BR). A animação usa as configurações de animação do radar do core: `--radar-animate` a
liga, e `frame_seconds` / `frame_hold_last_seconds` em `layers.weather.radar` no arquivo de configuração definem o
tempo. O ▶ depois da legenda do deslizador (ou a tecla Espaço) toca
a animação a partir do quadro mais antigo, e o ■ a pausa no quadro mostrado.
O histórico começa com os dez quadros da primeira busca (cerca de 30 minutos) e cresce a cada busca.
Um quadro é reconhecido pelo conteúdo: o site regrava os dez arquivos a cada atualização, então um quadro que passa
para outro arquivo é guardado uma vez só. O quadro do arquivo mais novo leva o `Last-Modified` dele, e cada arquivo
anterior fica um passo do radar (3 minutos) antes do seguinte; esses horários estimados aparecem com `~` no
deslizador (`~-9m`).

A linha do radar na legenda tem a chave `ligado | desligado` (a tecla T faz o mesmo). Desligado, o radar não desenha
nada, não busca nada e não tem deslizador. A escolha fica guardada entre as execuções em `br/radar.json` na pasta de
configuração do Terrascope (`terrascope --show-paths` mostra a pasta); arquivo ausente ou ilegível significa ligado.

### Viário (OpenStreetMap)

A camada `br_viario` desenha as vias da Região Metropolitana de São Paulo, do OpenStreetMap (© OpenStreetMap
contributors, ODbL 1.0). Cada faixa de zoom tem a sua simplificação, meio ponto no zoom mais fino da faixa (cerca de
33 m de 512 a 1024, 17 m de 1024 a 2048, 8 m de 2048 a 4096); um arquivo gerado antes das faixas mais finas continua
sendo desenhado, na faixa mais fina que ele tem nos zooms maiores. Ela fica desligada quando a aba abre: o seu interruptor está na primeira linha da legenda. Só as
vias da vista são desenhadas, uma cor por classe. As vias são desenhadas como linhas, abaixo dos
contornos do IBGE.

O plugin não lê o OpenStreetMap diretamente. O `packaging/roads/build_roads.py` lê as vias de um extrato da Geofabrik
(`--source pbf`; a Overpass API é uma reserva lenta), mantém as que têm um nó dentro de um dos 39 municípios da RMSP
(`--area rmsp`, pela malha municipal do IBGE; `--area box` mantém um retângulo) e grava `br-viario-rmsp.npz` (formato em
`src/terrascope_rmsp/roads_format.py`). O `.github/workflows/build-roads.yml` o gera
toda semana e o publica numa release chamada `roads-<hora>`, marcada como não sendo a mais recente. A camada baixa o
arquivo da release mais nova deste repositório que o tem (do TerrascopeBr, enquanto este não
publicar uma), na primeira vez em que é ligada, e procura um mais novo uma vez por semana.
Offline, usa o arquivo do cache.

Para gerá-lo à mão (com numpy e osmium instalados): `python packaging/roads/build_roads.py --source pbf --pbf
sudeste-latest.osm.pbf --out out/br-viario-rmsp.npz`. Medidas do arquivo e do custo da camada:
[`docs/performance-viario.md`](docs/performance-viario.md).

### Grupo de saneamento

Três camadas formam o grupo de saneamento (#45): os piscinões (`geosampa_piscinoes`), os sistemas produtores
(`sabesp_mananciais`) e os setores com redução de pressão (`sabesp_pressao`). Os títulos delas na legenda começam
com "Saneamento ·", e elas vêm seguidas na ordem de desenho e na legenda: `geosampa_piscinoes` fica depois das
camadas `br_` e antes das `sabesp_` pelo nome, e `sabesp_mananciais` a cita no seu `draw_after`. As três ficam
desligadas ao abrir a aba. A drenagem urbana faz parte do saneamento básico na lei (Lei 11.445/2007, art. 3º, I, d),
daí os piscinões.

**Sistemas produtores.** O portal de mananciais da Sabesp lê uma API JSON pública, sem chave. A camada pede a
`dados/ultima-data` o dia do dado mais recente e depois a `sistemas/dados/resumo-diario/<dia>` o volume útil (% e
hm³) de cada sistema, a variação do dia, a chuva do dia e a chuva do mês contra a média histórica do mês.
`sistemas` e `postos` dão os postos de cada sistema e as coordenadas deles; ficam guardados uma semana. Cada sistema é
desenhado numa das suas barragens: o Cantareira na Paiva Castro (Mairiporã), a última represa dele e a que fica na
RMSP; os outros no reservatório principal. O agregado "Sistema Integrado Metropolitano" e o "Cantareira Velho"
ficam de fora. Um volume acima de 100% aparece como vem (Cotia, 102,3% em 28/12/2026). O portal não publica termos de
uso; a camada pede pouco (duas respostas pequenas por hora enquanto ligada) e cita a Sabesp.

Os corpos d'água de cada sistema (#75) são formas do OpenStreetMap: o contorno de cada represa na cor do volume do
sistema e os rios principais num tom mais escuro. Uma represa que a Sabesp não conta no volume do sistema fica cinza:
Billings e Capivari (Guarapiranga), Jaguari/PBS (Cantareira) e Cachoeira da Graça (Cotia). Os nomes das represas
aparecem a partir do zoom 256, um clique dentro de uma delas seleciona o sistema, e a água do sistema selecionado fica
mais clara. `packaging/roads/build_water.py` gera o arquivo, `rmsp-mananciais.json.gz` (formato em
`src/terrascope_rmsp/water_format.py`), e o workflow do viário o publica na mesma release `roads-<hora>`; a camada
procura um mais novo uma vez por semana e mostra só as marcas enquanto não tem nenhum. À mão:
`python packaging/roads/build_water.py --pbf sudeste-latest.osm.pbf --out out/rmsp-mananciais.json.gz`.

**Piscinões.** O WFS do GeoSampa dá o polígono de cada piscinão, com nome, código, volume, córrego, bacia,
subprefeitura, gestão (Prefeitura ou Estado) e se há monitoramento em tempo real. A camada cobre só a cidade de São
Paulo, como o GeoSampa.

### Grupo de energia

Duas camadas formam o grupo de energia (#46): os clientes sem luz (`enel_falta_luz`) e a rede elétrica
(`osm_energia`). Os títulos na legenda começam com "Energia ·", as duas ficam desligadas ao abrir a aba e são
desenhadas perto do fim, sobre o radar, as regiões do CGE e os avisos do INMET (`draw_after`), a rede sobre as faltas.

**Clientes sem luz.** A página de ocorrências da Enel SP lê um servlet sem chave; a camada lê o resumo
(`ocorrencias?site=pt-saopaulo`) a cada 10 minutos enquanto ligada. O município com mais de 75 clientes sem luz
ganha um contorno em braille na cor da sua faixa, escolhida pelo número, não pela fração. A faixa vem do número
porque a fração é mínima em todo lugar: Carapicuíba teve 806 de 177.525 (0,45%). O interior
ganha um tom suave da mesma cor, por cima do aviso do INMET, inclusive da borda em cor cheia (#77); a chuva global e os
estados do CGE mantêm as células deles. Na capital, as ocorrências abertas são lidas das maiores para as menores, até 5 páginas de 100, e somadas por distrito:
os bairros das ocorrências são os nomes dos distritos do GeoSampa. Acima disso, a legenda e a caixa do distrito
avisam que a leitura é parcial.

Toda área com mais de 75 clientes sem luz (#69) ganha rótulo a partir do zoom 128 nos municípios e do 300 nos distritos: o município
como `[806][0,45%]`, na linha abaixo do nome dele na camada de temperatura, ou acima quando não há espaço (#78), ou como
`Carapicuíba [806][0,45%]` onde esse nome não está no mapa; e o distrito como
`Vila Mariana [1.191][≈1,46%]`. A Enel não dá o total de clientes por distrito: toda ocorrência traz o da capital.
Por isso, a fração do distrito é uma estimativa. Ela usa os domicílios particulares ocupados de cada distrito no
Censo 2022 do IBGE (tabela 9922), ajustados para que os 96 somem o total da Enel na capital, cerca de 1,41 cliente
por domicílio. A caixa do distrito avisa disso. A área cujo ponto está fora da vista
ganha o rótulo na parte visível, onde ele couber (#81). Um rótulo sem espaço junto aos de outra camada fica de fora,
com prioridade para os maiores; o clique na área continua mostrando os números.

Os outros 15 municípios da RMSP são atendidos pela EDP SP e pela Elektro, que não publicam dados abertos de
ocorrências; ficam sem contorno, com nota na legenda. O estágio da operação (`estagioOperacao`) aparece como vem:
veio 0 em todas as leituras até agora, e nada público diz o que cada valor significa.

Os termos gerais de uso da Enel proíbem copiar ou retransmitir o conteúdo do site sem licença escrita. A camada só
mostra a cada usuário o que a própria página da Enel mostraria a ele, pede pouco (um resumo a cada 10 minutos, as
páginas da capital só com a camada ligada e até 5) e cita a Enel SP no mapa. Nenhuma resposta da Enel fica neste
repositório: os testes usam respostas inventadas.

**Rede elétrica.** `packaging/roads/build_power.py` lê as ways e nós `power=line` e `power=substation` do mesmo
extrato da Geofabrik e da mesma área do viário, fica com as linhas de 88 kV ou mais (a maior tensão de uma linha com
várias) e com as subestações de transmissão, distribuição, transição, conversão, compensação e manobra (as
industriais, de tração e de distribuição menor ficam de fora), e grava `rmsp-energia.json.gz` (formato em
`src/terrascope_rmsp/power_format.py`). O workflow do viário publica o arquivo na mesma release `roads-<hora>`. À mão:
`python packaging/roads/build_power.py --pbf sudeste-latest.osm.pbf --out out/rmsp-energia.json.gz`.

### Grupo de transporte

Duas camadas formam o grupo de transporte (#47): os corredores e terminais de ônibus (`geosampa_onibus`) e a malha de
trilhos (`osm_trilhos`). Os títulos na legenda começam com "Transporte ·", as duas ficam desligadas ao abrir a aba e são
desenhadas depois do grupo de energia. A malha de trilhos mantém as suas células: os corredores passam por baixo das
linhas, e o nome de um terminal fica na linha abaixo do nome da estação (ou acima dele), ou é omitido quando nenhuma das
duas tem espaço.

**Malha de trilhos.** `packaging/roads/build_rail.py` lê as relações de rota das linhas (metrô 1 a 6, 15 e 17, trens 7 a
13, o Expresso Aeroporto e o Aeromóvel do aeroporto) no mesmo extrato da Geofabrik do arquivo das vias: os trilhos e as
paradas. As paradas de mesmo nome a até 600 m são uma estação só. Os nomes, as cores e as operadoras das linhas são uma
tabela em `src/terrascope_rmsp/rail_format.py`, porque o OpenStreetMap ainda traz operadoras antigas em algumas. O
arquivo é `rmsp-trilhos.json.gz`, publicado na mesma release `roads-<hora>`; uma linha não encontrada interrompe a
geração. À mão: `python packaging/roads/build_rail.py --pbf sudeste-latest.osm.pbf --out out/rmsp-trilhos.json.gz`.

**Situação das linhas.** A página "Direto do Metrô", do próprio Metrô (sem chave), lista as linhas 1 a 5, 15 e 17,
inclusive as concedidas. A camada lê a página a cada 5 minutos enquanto ligada, cita o Metrô no mapa e mostra a situação
como ela vem; uma leitura com mais de 30 minutos não aparece. As outras linhas dizem "sem fonte aberta": a página de
situação e a API da ARTESP recusam programas, os termos de uso da Trivia Trens proíbem a leitura automatizada, a TIC
Trens reserva o conteúdo dela, e a API do Direto dos Trens exige um token pessoal.

**Ônibus.** Os corredores e terminais são os do GeoSampa, na data que a caixa de informações mostra. A posição dos
veículos (Olho Vivo, da SPTrans) exige um token pessoal e não é lida.

### Redução de pressão da Sabesp

A Deliberação ARSESP nº 1.864/2026 permite à Sabesp reduzir a pressão da água, à noite, em setores de abastecimento
com infraestrutura limitada. A camada `sabesp_pressao` desenha esses setores a partir do mapa da página da Sabesp
(https://www.sabesp.com.br/a-sabesp/reducao-pressao): o arquivo `GDN_Setores.kmz` (208 setores em 24/12/2026, cada um
com nome, regional e operação, como "6 horas - Redução de pressão das 22h às 4h") e as cores da legenda dele
(`GDN_Setores_legend.json`; sem esse arquivo, valem as cores conhecidas). O GeoJSON ao lado do KMZ tem os acentos
quebrados (U+FFFD), por isso o KMZ é o lido. Os contornos são afinados a cerca de 22 m (de 119 mil para 77 mil vértices)
num arquivo de 2 MB no cache.

A camada fica desligada ao abrir a aba: a chave dela fica na sua linha da legenda, e desligada ela não desenha nem
baixa nada. Ligada, procura um arquivo mais novo uma vez por dia e mantém a última cópia boa quando o site falha. Quando
o arquivo some (404) ou não tem setor, a legenda diz "nenhum setor em operação especial": o regime é temporário. Os
setores ficam por baixo dos avisos do INMET, do radar e das regiões do CGE, e por cima dos contornos do IBGE. Desenhar uma vista nova leva
cerca de 50 ms com o arquivo inteiro; um quadro do cache, bem menos de 1 ms.

### Risco de alagamento do CGE por região

O CGE publica o estado de cada subprefeitura da cidade de São Paulo só como imagem: a página `mapas.jsp?arq=alertas`
mostra a imagem `/cgesp/mapa_sp_geoserver.png` (refeita a cada poucos minutos) e um mapa de imagem HTML com um círculo
por região, na sua posição na imagem, com o seu nome. A camada lê as cores dentro de cada círculo: cinza é
observação, amarelo atenção, laranja iminência de transbordamento, vermelho alerta (a legenda dessa imagem). Os nomes
do mapa de imagem são associados às siglas do GeoSampa por uma tabela fixa; uma região que a tabela não conhece fica
de fora. O horário dos dados é o `Last-Modified` da imagem. Uma mudança no visual dessa página ou imagem aparece como
"update failed" ("falha na atualização" em pt-BR) na legenda, nunca como um estado errado. Os contornos são a camada
`geoportal:subprefeitura` do GeoSampa (WFS), simplificados para cerca de 110 m e mantidos por 30 dias.

Por região, a camada também mostra:

- **O nome** de cada subprefeitura (com a grafia do próprio CGE), a partir do zoom 128; um nome que cobriria outro
  fica de fora. O rótulo da cidade de São Paulo fica na Sé: um nome, marca ou alagamento que ele cobriria desce uma
  linha, e assim a Sé aparece logo abaixo dele (#68). Clicar em um nome, ou numa marca de alagamento, abre a região na caixa de informações e seleciona
  também a cidade de São Paulo (#59): o rótulo de temperatura dela aparece selecionado e a caixa de previsão mostra
  a cidade, como um clique nesse rótulo faz. Um clique em outro lugar limpa as duas; um clique no rótulo da cidade
  seleciona só a cidade.
- **Os pontos de alagamento do dia** (`alagamentos.jsp`, lido a cada 5 minutos junto com os estados): o CGE os lista
  por região, sem posição, então uma região com pontos ativos ganha `≈<número>` depois do nome (só a marca, abaixo do
  zoom 128), em vermelho quando um deles está intransitável e em amarelo quando estão transitáveis. A caixa de
  informações lista os pontos do dia, os ativos primeiro (horário, rua, transitável ou não), no máximo três, e depois `+K mais`. Pontos de alagamento com
  mais de 1 h não são mostrados. Se só a lista de alagamentos falhar, os estados continuam sendo atualizados.
- **Na caixa de informações de uma região:** a sua zona; a leitura da estação do CGE daquela região (temperatura,
  chuva desde a zeragem diária da estação, vento), quando ela tem uma (27 das 32 regiões; o
  `estacoes-meteorologicas.jsp` associa os nomes das estações às regiões por uma tabela fixa); e a previsão do CGE
  para hoje e amanhã. **O CGE publica uma previsão para a cidade inteira, não uma por região**, e a caixa avisa isso.
  A estação e a previsão são buscadas quando a região é selecionada e mantidas por 10 e 30 minutos.

## Clima da capital

Este pacote registra um provedor de clima (`terrascope.weather_providers`, nome `rmsp`) para o município de São Paulo:
o CGE (o centro de meteorologia da prefeitura), com as condições atuais da estação da subprefeitura do lugar
(encontrada nos contornos que a camada do CGE guarda; a da Sé quando a subprefeitura não tem estação ou os contornos
ainda não foram baixados: temperatura, vento, rajada, umidade, pressão e a chuva desde o zeramento diário da estação) e
a previsão estendida (hoje e mais dois dias, com madrugada, manhã, tarde e noite, a faixa de umidade e o potencial de
chuva, "PT", de cada período). Ele tem prioridade maior que o provedor do INMET do TerrascopeBrCore e o substitui: na
capital o INMET não é consultado enquanto o CGE responde, e o Open-Meteo preenche o que falta ao CGE (a temperatura e a
chuva por hora, a sensação térmica, o nascer e o pôr do sol). O INMET cobre o resto do Brasil e responde pela capital
quando o CGE falha. Sem este pacote, a capital recebe o INMET como qualquer município.

## Cache e configurações

As camadas guardam os seus arquivos em `<pasta-de-cache>/rmsp` (`terrascope --show-paths` mostra a pasta). As escolhas
de ligado/desligado ficam na pasta `br` da configuração, compartilhada com os outros pacotes brasileiros.

## Testes

```sh
pip install -e ".[dev]"
python -m pytest -q
```

## Fontes e termos

Cada fonte mantém os seus próprios termos (os da Enel SP: veja o grupo de energia acima); os termos de reuso do CGE, GeoSampa, IAG-USP e OpenStreetMap estão listados
no `docs/data-terms.md` do TerrascopeBrCore. Os créditos aparecem na linha de atribuição da aba, e o GeoSampa
(CC BY-SA 4.0) na sua própria linha do mapa enquanto as regiões do CGE são desenhadas.

## Licença

MIT. Cada fonte de dados mantém os seus próprios termos.
