# Gerador de DANFE em lote

Gera o PDF do DANFE (NF-e modelo 55, retrato A4) a partir das **chaves de acesso**.
O XML de cada nota é buscado na SEFAZ (Ambiente Nacional) com o seu certificado A1.

## Tela do programa (uso diário)

Abra pelo atalho **Gerador de DANFE** (criado pelo instalador) ou com duplo clique em `app_gui.pyw`.

- **Gerar DANFEs:** escolha em **Imprimir por**:
  - **Carga:** digite o número da carga (ou várias) e tecle Enter.
  - **Nota fiscal:** digite o número da NF (ou várias). Sai um PDF só com essas notas e os seus boletos.
    Se o mesmo número existir em outra série/filial, o programa mostra a lista para você escolher.
  - **Data de entrega:** informe o período (data de entrega da saída, `tbSaidas.Data_v2`) e clique em
    **Buscar notas**. A lista mostra entrega, carga, NF, série, cliente e situação, com todas marcadas.
    Use **Filtrar** (por carga, cliente, NF...), Ctrl/Shift + clique, **Marcar todas** ou **Desmarcar**, e clique em
    **Gerar selecionadas**. O PDF sai na ordem da lista (entrega, carga, NF).

  Ao terminar, use **Abrir PDF**, **Imprimir** ou **Abrir pasta**. "Incluir boletos" vale para os três modos.
- **PDFs gerados:** histórico dos PDFs (cargas, notas e períodos de entrega), para abrir ou reimprimir.
- **Configurações:** selecionar o certificado (.pfx) e a senha, e configurar e testar o banco de dados.

No topo da tela aparece se o certificado, o banco e a SEFAZ-SP estão OK (e um alerta quando o certificado
estiver a menos de 30 dias de vencer).

O histórico completo de versões está em [CHANGELOG.md](CHANGELOG.md).

## Novidades da v1.3

- **Impressão por nota fiscal** (tela e `python executar.py --nf 2257881 2257882`): PDF `NF_<número>.pdf`.
- **Impressão por data de entrega** (tela, ou `python executar.py --entrega 01/12/2026 05/12/2026` para listar e
  `--gerar` para gerar todas as listadas): PDF `ENTREGA_<de>_a_<até>.pdf` (com `_selecao_<hora>` quando só parte
  das notas do período foi marcada).
- **Título sem código de barras não é mais erro:** é cobrança sem boleto (Pix, depósito). A nota sai sem boleto,
  o log mostra "título(s) sem código de barras (Pix/depósito)" e o PDF **não** fica `_INCOMPLETA`.
- Quando o ERP tem mais de uma linha da mesma nota em `tbOperacaoNfe` (tentativa rejeitada + autorizada),
  o programa usa a que tem protocolo válido.

## Novidades da v1.2.2 (revisão do DANFE pelo Manual do DANFE / MOC)

- Fonte Times (MOC 2.7: Times New Roman ou Courier New). `fonte_danfe` no config volta para `helvetica`, fora da regra.
- Tamanhos mínimos do MOC 2.7: rótulos de campo com 6 pt; conteúdo com 6 pt ou mais (nada é mais encolhido abaixo
  disso); "DANFE" 13 pt; "DOCUMENTO AUXILIAR DA NOTA FISCAL ELETRÔNICA", "0 - ENTRADA" e "1 - SAÍDA" com 8 pt;
  número, série, folha e tipo de operação em negrito com 10 pt ou mais; emitente em negrito (razão social 12 pt, demais 8 pt).
- NCM em coluna própria, junto com o código (MOC 2.1.7 e 2.2).
- "Reservado ao Fisco" com cerca de 1/3 da largura; Informações Complementares longas continuam numa folha seguinte
  (MOC 2.1.8), em vez de serem cortadas.
- Frete por conta: "0 - Remetente", "1 - Destinatário"... (MOC 2.1.10).
- Boleto: rótulos de 5 para 6 pt.

## Novidades da v1.2.1 (leiaute do DANFE)

- `infAdFisco` sai no quadro **Informações Complementares**, antes do `infCpl` (MOC, Anexo do DANFE,
  item 2.1.8). O quadro **Reservado ao Fisco** fica em branco (item 2.1.9: uso exclusivo do fisco).
- Linhas **IS** e **IPI** em todos os itens, vazias quando o XML não traz o grupo (`exibir_ipi_is_sempre`).
- Margem da folha em 4 mm (`margem_folha_mm`, de 2 a 8 conforme o MOC 2.6.2): o leiaute é ampliado por igual.
- A marcação `[*CBENEFADIC*]…[*#CBENEFADIC*]` e as sobras `cBenef:…|` são removidas da descrição e do
  infAdProd; o código de benefício sai legível (`cBenef: SP020450`) na linha do NCM, a partir da tag `<cBenef>`.
  Palavras maiores que a coluna são quebradas dentro dela.

## Novidades da v1.2

- **Protocolo lido do banco:** a consulta da carga traz o `<protNFe>` gravado pelo ERP
  (`tbOperacaoNfe.Xml_protNfe`). O programa confere chave, cStat (100/150) e o digVal contra a
  assinatura do XML e monta o `nfeProc` sem consultar a SEFAZ. A SEFAZ só é consultada para a nota
  cujo protocolo falte ou não confira (`usar_protocolo_do_banco: false` volta ao comportamento antigo).
  Notas com cancelamento registrado no ERP (`Canc_cStat` 135/155) saem como canceladas.
- **Indicador da SEFAZ-SP** no topo da tela (NFeStatusServico4 com o certificado A1): verde = em
  operação, laranja = paralisado momentaneamente, vermelho = fora do ar/paralisado. Consulta ao abrir e a
  cada `monitor_sefaz.intervalo_minutos` (padrão 10, mínimo 5); se a SEFAZ responder 656, espera 1 hora.
  No terminal: `python executar.py --status-sefaz`.
- **Boletos junto com as notas:** com "Incluir boletos" marcado, o PDF da carga sai na ordem
  NF 1, boletos da NF 1, NF 2, boletos da NF 2... (notas em ordem de número). Um boleto por folha A4:
  recibo do pagador com QR Code Pix (quando o título tem) e ficha de compensação com código de barras
  intercalado 2 de 5. O código de barras e a linha digitável vêm do ERP e são conferidos (DV, banco,
  linha x código); título com código inconsistente aparece como erro e a carga sai como
  `_INCOMPLETA` (desde a v1.3, título **sem** código de barras é Pix/depósito e não é erro). Títulos cancelados não são impressos; títulos já liquidados saem com a marca
  "TÍTULO LIQUIDADO". Configuração em `boletos` no config.json: `filial`, `serie_carga`,
  `local_pagamento`, `instrucoes` (linhas fixas no campo de instruções) e `consulta` (vazio = padrão).

## Instalar em outra máquina

Use o pacote `GeradorDANFE_Instalador_v<versão>.zip` (pasta `dist/`): extraia e dê duplo clique em `INSTALAR.bat`.
Para atualizar, faça o mesmo por cima: `config.json`, certificado, senhas e PDFs são preservados.
Veja `LEIA-ME_INSTALACAO.txt` dentro do pacote.

## Estrutura

```
gerador_danfe/
├── executar.py            ← rode este
├── GERAR_DANFE.bat        ← atalho: processa a pasta entrada/
├── GERAR_CARGA.bat        ← atalho: pede o Nº da carga e gera o PDF único
├── config/config.json     ← certificados e opções
├── certificados/          ← seus .pfx / .p12 (A1)
├── entrada/               ← coloque aqui os .txt / .csv com as chaves
│   └── processados/       ← arquivos já lidos são movidos para cá, por lote
├── xml_manual/            ← (opcional) XMLs que você já tem; dispensam a SEFAZ
├── acervo_xml/            ← cache automático dos XMLs baixados
├── saida/
│   └── lote_AAAAMMDD_HHMMSS/
│       ├── pdf/           ← os DANFEs
│       ├── xml/           ← XML de cada nota do lote
│       ├── relatorio.csv  ← status de todas as chaves
│       ├── ERROS.csv      ← só os erros: motivo + o que fazer
│       ├── REPROCESSAR.txt← chaves que podem ser tentadas de novo
│       └── log.txt
├── exemplos/              ← nota fictícia para testar a instalação
└── src/danfe_app/         ← código
```

## Instalação (uma vez)

1. Python 3.10 ou superior.
2. Na pasta do programa: `pip install -r requirements.txt`

Teste sem certificado: copie `exemplos/nota_exemplo_homologacao.xml` para `xml_manual/`
e `exemplos/chaves_exemplo.txt` para `entrada/`, rode `python executar.py` e veja o PDF
em `saida/lote_.../pdf/` (sai com a tarja "SEM VALOR FISCAL", pois é de homologação).

## Configuração (`config/config.json`)

| Opção | O que faz |
|---|---|
| `ambiente` | `producao` ou `homologacao` |
| `uf_autor` | UF da sua empresa (ex.: `SP`) — usada se o certificado não tiver `uf` própria |
| `certificados` | lista; aceita vários CNPJs. Por certificado: `arquivo`, `senha` **ou** `senha_variavel_ambiente`, e opcionalmente `cnpj` (se não der para ler do certificado) e `uf` |
| `manifestar_ciencia_automaticamente` | `true` registra a **Ciência da Operação** quando a SEFAZ só entrega o resumo (veja abaixo) |
| `intervalo_entre_consultas_segundos` | pausa entre consultas, para evitar bloqueio por consumo indevido |
| `tentativas_conexao`, `timeout_segundos` | repetição automática em quedas de conexão |
| `verificar_ssl` | `true` (padrão), `false`, ou caminho de um arquivo `.pem` com a cadeia ICP-Brasil |
| `logo_emitente` | caminho de um PNG/JPG para o quadro do emitente (opcional) |
| `nome_arquivo_pdf` | padrão do nome; aceita `{chave}`, `{numero}`, `{serie}`, `{cnpj}` |
| `mover_entradas_processadas` | move os .txt/.csv lidos para `entrada/processados/` |

**Senha do certificado:** evite gravá-la no JSON. Deixe `"senha": ""` e defina a variável de
ambiente indicada em `senha_variavel_ambiente` (ex.: `setx DANFE_SENHA_CERT "minhasenha"` no Windows),
ou simplesmente digite quando o programa pedir.

Para conferir os certificados: `python executar.py --testar-certificado`

## Uso

1. Coloque um ou mais `.txt`/`.csv` em `entrada/`. Pode ser uma chave por linha ou um CSV
   com a chave em qualquer coluna; chaves com espaços (`3526 1012 ...`) também são aceitas.
   Chaves repetidas são processadas uma vez.
2. `python executar.py` (ou duplo clique em `GERAR_DANFE.bat`).
3. Veja o resumo na tela. Os PDFs ficam em `saida/lote_.../pdf/`.

### Ordem de busca do XML

1. `acervo_xml/` (já baixado antes → não consulta a SEFAZ de novo)
2. `xml_manual/` (qualquer XML seu, com qualquer nome)
3. SEFAZ, tentando primeiro o certificado cujo CNPJ é o emitente da chave

## Geração por Nº da carga (recomendado)

```
python executar.py --carga 18486
```
ou dê duplo clique em **GERAR_CARGA.bat** e digite o número da carga (várias separadas por espaço).

O programa:
1. Executa `sql_server.consulta_carga` no banco com o número da carga.
2. Gera o DANFE de cada NF-e. O protocolo vem do banco (`tbOperacaoNfe.Xml_protNfe`); a SEFAZ-SP só é
   consultada quando ele falta ou não confere. O XML completo fica guardado em `acervo_xml/`.
3. Junta tudo, na ordem do SELECT, em **`saida/cargas/CARGA_18486.pdf`**, pronto para imprimir.
   - Se alguma nota falhar, o arquivo se chama `CARGA_18486_INCOMPLETA.pdf` e o erro aparece na tela.
     Depois de corrigir, rode a mesma carga de novo: as notas já prontas não são consultadas outra vez.
   - Notas canceladas ficam fora do PDF da carga (`incluir_canceladas_no_pdf_da_carga`).
4. Os DANFEs individuais, os XMLs e os relatórios ficam em `saida/carga_18486_<data_hora>/`.

## Geração por nota fiscal ou por data de entrega (v1.3)

```
python executar.py --nf 2257881 2257882
python executar.py --entrega 01/12/2026 05/12/2026          (só lista)
python executar.py --entrega 01/12/2026 05/12/2026 --gerar  (gera todas as listadas)
```

1. Lista as saídas em `tbSaidas` (por `Num_docto` ou por `Data_v2`, a data de entrega), só leitura.
2. Busca o XML e o protocolo de cada nota escolhida pela `Chave_fato` da saída (mesma regra da carga).
3. Boletos: mesma consulta da carga, filtrada pelas saídas escolhidas (a `boletos.consulta` personalizada do
   config vale só para o modo carga).
4. PDF em `saida/cargas/` (`NF_...pdf` ou `ENTREGA_...pdf`); lote em `saida/nf_..._<data_hora>/` ou
   `saida/entrega_..._<data_hora>/`.

### Configuração do banco (`sql_server` no config.json)
| Campo | Exemplo |
|---|---|
| `servidor` | `SRVERP\SQLEXPRESS` ou `192.168.0.10,1433` |
| `banco` | nome do banco do ERP |
| `driver` | o driver ODBC instalado (veja com `python executar.py --testar-banco`) |
| `autenticacao_windows` | `true` usa o login do Windows; `false` usa `usuario` + senha |
| `consulta_carga` | o SELECT da carga, com `?` no lugar do número |

Instale o pyodbc com `python -m pip install pyodbc` e teste com `python executar.py --testar-banco`.

### Senhas salvas (sem digitar a cada execução)
```
python executar.py --salvar-senha        (certificado: confere a senha antes de gravar)
python executar.py --salvar-senha-sql    (somente se não usar autenticação do Windows)
```
As senhas ficam em `config/*.dat`, criptografadas pelo Windows (DPAPI). O arquivo só abre com o
mesmo usuário do Windows, no mesmo computador. Se mudar de computador ou de usuário, grave de novo.

### Proteções contra problemas com a SEFAZ
- Cada chave é consultada **uma única vez**: o XML com protocolo fica em `acervo_xml/` e é reaproveitado
  ao imprimir de novo ou reprocessar.
- Intervalo entre consultas de protocolo (`intervalo_consulta_protocolo_segundos`, padrão 1 s).
- Se a SEFAZ responder **656 (consumo indevido)**, o programa suspende as consultas daquela execução na
  hora e marca o restante como `NAO_CONSULTADA`. Aguarde cerca de 1 hora antes de rodar de novo.
- Não deixa rodar duas gerações ao mesmo tempo (`config/.em_execucao.lock`).
- Falhas de rede são repetidas automaticamente (`tentativas_conexao`).

## Leiaute do DANFE — Reforma Tributária (NT 2026.010, v1.10)

A partir da versão 1.1, o DANFE segue a NT 2026.010 (DANFE com IBS, CBS e Imposto Seletivo):

- **Emitente:** inclui o *Código do Regime Tributário* (CRT, ex.: "3 - Regime Normal"). O campo
  "Tipo de Regime de Apuração do IBS/CBS" fica reservado e não é impresso até a SEFAZ definir a tag.
- **Totais** em três quadros:
  - *Total dos Produtos e Total da Nota:* produtos, frete, seguro, desconto, outras despesas e total da nota.
    Para NF-e emitidas a partir de 01/01/2027 que trazem `vNFTot`, o total impresso é o `vNFTot`.
  - *Total do ICMS/IPI:* base/valor do ICMS e do ICMS ST e IPI. FCP, FCP-ST, DIFAL e ICMS monofásico
    aparecem só quando a nota tem valor.
  - *Total do IBS/CBS/IS:* CBS, IBS UF, IBS Município e Imposto Seletivo. IBS e CBS monofásicos aparecem
    só quando o XML tem o grupo `gMono` (os de retenção, só quando há retenção).
- **Itens:** NCM, cClassTrib e CST do IBS/CBS ficam abaixo da descrição. As colunas *Tributo / Bases de
  cálculo / Alíquotas / Valor dos tributos* mostram uma linha para cada tributo do item: ICMS, IBS UF,
  IBS MUN, CBS, IBS/CBS monofásicos, IS e IPI (só os que existem no item).
  - Com redução de alíquota (`gRed`) ou compra governamental, a alíquota impressa é a **efetiva**.
  - No monofásico, a base é a quantidade e a alíquota é em R$ por unidade (ad rem).
- **Não implementado (sem campo no XML):** o preço comercial "com IBS/CBS/IS" da v1.10 (itens 4.8 a 4.10).
  O DANFE continua usando os valores do XML (`vUnCom`, `vProd`), como a própria NT permite na transição.

### Coluna de caixas (QTDE CX)

Ao lado da quantidade, a coluna **QTDE CX** mostra o número de caixas lido do `infAdProd`
(ex.: `[*DT_PRD*]Qtde_aux=10 [*DT_PRD_FIM*]` → 10). Ajuste em `config.json`:

```json
"coluna_qtde_aux": {"ativo": true, "rotulo": "QTDE CX", "regex": "Qtde_aux\\s*=\\s*([0-9.,]+)"}
```
Com `"ativo": false`, a coluna some e a descrição fica mais larga.

## Notas emitidas pela própria empresa (XML do SQL Server)

A SEFAZ não devolve ao emitente as notas que ele emitiu (rejeição 641). Por isso, para as
notas próprias o XML vem do banco do ERP, e o gerador completa só o **protocolo de
autorização**, consultando a SEFAZ autorizadora pela chave (serviço oficial, sem captcha).

### Opção A: colar o resultado do SELECT
1. Rode o SELECT no SQL Server e salve o resultado como `.txt` ou `.csv`
   (uma NF-e por linha; pode ter outras colunas junto).
2. Coloque o arquivo em `entrada/` e rode `python executar.py`.

O programa reconhece cada XML, guarda uma cópia em `xml_manual/importados/`, busca o protocolo
e gera o DANFE. Aviso: o SSMS pode cortar textos longos (notas com muitos itens) na grade de
resultados. Se aparecer "bloco de XML incompleto", use a opção B ou "Results to File".

### Opção B: só as chaves (conexão direta ao banco)
1. `python -m pip install pyodbc` (uma vez) e o "ODBC Driver 17 (ou 18) for SQL Server".
2. Preencha `sql_server` no `config.json` e coloque `"ativo": true`:
   - `servidor`, `banco`, `autenticacao_windows` (ou `usuario` + senha via `senha_variavel_ambiente`)
   - `consulta`: o SELECT que devolve o XML de **uma** chave, com `?` no lugar dela.
     Ex.: `SELECT XmlNota FROM NotasFiscais WHERE ChaveAcesso = ?`
3. Coloque apenas as chaves em `entrada/` e rode `python executar.py`.

### Protocolo
| Opção | O que faz |
|---|---|
| `consultar_protocolo` | `true` (padrão) busca o protocolo na SEFAZ da UF da nota |
| `gerar_sem_protocolo` | `false` (padrão): sem protocolo vira erro `SEM_PROTOCOLO`. Com `true`, gera com tarja |
| `urls_consulta_protocolo` | substitui o endereço da UF, ex.: `{"SP": "https://..."}` |
| `remover_do_texto_produto` | expressões removidas das informações do produto (ex.: marcações internas do ERP) |

Códigos de erro novos: `SEM_PROTOCOLO`, `NAO_AUTORIZADA` (217, a nota não está autorizada na SEFAZ),
`DENEGADA`, `SQL`, `NOTA_PROPRIA` (nota própria sem XML disponível).
Notas canceladas saem com a tarja "NF-e CANCELADA" e status AVISO.

**Importante:** o XML guardado no banco não é necessariamente idêntico, byte a byte, ao que foi
assinado (bancos e exportações costumam alterar a formatação). Os dados do DANFE são os mesmos,
mas para enviar o XML oficial ao cliente use o arquivo do seu emissor, não o do `acervo_xml/`.

## Erros e reprocessamento

Nenhum erro interrompe o lote. Cada chave com problema aparece em vermelho na tela e
vai para `ERROS.csv` com o **motivo** e **o que fazer**. As que podem ser tentadas de novo
vão para `REPROCESSAR.txt`. Depois de tratar:

```
python executar.py --reprocessar                       (último lote)
python executar.py --reprocessar saida/lote_20261023_111900
```

| Código | Significado / ação |
|---|---|
| `CHAVE_INVALIDA` | tamanho, UF, mês ou dígito verificador errado → corrigir a chave |
| `MODELO_NAO_SUPORTADO` | chave de NFC-e (65) ou outro modelo |
| `NAO_LOCALIZADA` | a SEFAZ não entregou a nota ao CNPJ do certificado (ver abaixo) |
| `APENAS_RESUMO` | você é destinatário e falta a Ciência da Operação |
| `CONSUMO_INDEVIDO` | rejeição 656: SEFAZ bloqueou o CNPJ temporariamente → aguarde ~1h |
| `NAO_CONSULTADA` | não consultada porque houve 656 nesta execução |
| `CERTIFICADO` / `SEM_CERTIFICADO` | arquivo, senha, validade ou CNPJ do certificado |
| `FALHA_CONEXAO` / `FALHA_SSL` / `FALHA_SEFAZ` | rede, SSL ou instabilidade da SEFAZ |
| `XML_INVALIDO` / `ERRO_PDF` | problema no XML ou na montagem do PDF (detalhes no `log.txt`) |

PDFs gerados com ressalva (homologação, sem protocolo, NF-e cancelada) ficam com status
`AVISO` e tarja no documento.

## Regras da SEFAZ que você precisa saber

- **Só baixa nota da qual sua empresa participa.** O serviço de Distribuição de DF-e entrega o XML
  ao CNPJ que é emitente, destinatário ou transportador (ou autorizado no campo autXML da nota).
  Chave de terceiros resulta em `NAO_LOCALIZADA` — nesse caso, use `xml_manual/`.
- **Destinatário recebe só o resumo até manifestar.** Com `manifestar_ciencia_automaticamente: true`
  o programa registra a Ciência da Operação (evento 210210, assinado com o certificado) e tenta baixar
  o XML completo em seguida. A ciência é um registro oficial na SEFAZ, por isso vem desligada; ligue
  se for o procedimento da sua empresa.
- **Consumo indevido (656).** Consultas em excesso bloqueiam o CNPJ por um período. O programa
  pausa entre consultas, guarda os XMLs no acervo para nunca repetir a mesma chave, e para de consultar
  um CNPJ assim que recebe 656.
- **SSL.** Os servidores da SEFAZ usam cadeia ICP-Brasil, que pode não estar no repositório do Python.
  Se aparecer `FALHA_SSL`, aponte `verificar_ssl` para um `.pem` com a cadeia ICP-Brasil
  (ou, por sua conta, use `false`).
- Os endereços dos serviços estão em `src/danfe_app/sefaz.py` (`URLS_PADRAO`); se a SEFAZ mudar,
  você pode sobrescrevê-los no config com uma chave `"urls"` no mesmo formato.
