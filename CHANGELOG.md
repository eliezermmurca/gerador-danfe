# Notas de versão — Gerador de DANFE

Formato: [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/). Datas no formato AAAA-MM-DD.

## [1.3] - 2026-12-11

### Novo
- Impressão **por nota fiscal**: na tela ("Imprimir por: Nota fiscal") ou `executar.py --nf NUM [NUM...]`.
  Quando o mesmo número existe em outra série/filial, a tela mostra a lista para escolher.
- Impressão **por data de entrega** (`tbSaidas.Data_v2`): a tela lista as notas do período (entrega, carga, NF,
  série, cliente, situação) com filtro e seleção; `executar.py --entrega DE [ATE] [--gerar]` no terminal.
- PDFs `NF_<número>.pdf` e `ENTREGA_<de>_a_<até>.pdf`, intercalando NF e boletos como no PDF da carga.
- Aba "PDFs gerados" (antes "Cargas geradas") mostra cargas, notas e períodos de entrega.

### Alterado
- Título sem código de barras deixa de ser erro: é cobrança sem boleto (Pix, depósito). A nota sai sem boleto
  e o PDF não fica `_INCOMPLETA`; o log informa os títulos nessa situação.

### Corrigido
- Nota com mais de uma linha em `tbOperacaoNfe` (tentativa rejeitada + autorizada): usa a linha com protocolo
  válido, em vez da primeira que aparecesse.

## [1.2.2] - 2026-12-11

Revisão do DANFE pelo Manual do DANFE (MOC, Anexo I), que já inclui a NT 2026.010 v1.10.

### Corrigido (fora da regra)
- Fonte Times (MOC 2.7: Times New Roman ou Courier New); opção `fonte_danfe` no config.
- Tamanhos mínimos (MOC 2.7.3 a 2.7.9): rótulos de campo com 6 pt; nenhum conteúdo abaixo de 6 pt.
- Quadro DANFE (MOC 2.7.4): "DOCUMENTO AUXILIAR DA NOTA FISCAL ELETRÔNICA" em maiúsculas com 8 pt;
  ENTRADA/SAÍDA 8 pt; número, série, folha e tipo de operação em negrito com 10 pt.
- Emitente (MOC 2.7.6): negrito, razão social 12 pt e demais dados 8 pt.
- NCM em coluna obrigatória, junto com o código (MOC 2.1.7 e 2.2).
- Informações Complementares longas continuam numa folha seguinte em vez de serem cortadas (MOC 2.1.8).
- Frete por conta "0 - Remetente", "1 - Destinatário"... (MOC 2.1.10).

### Alterado
- "Reservado ao Fisco" com cerca de 1/3 da largura.
- Letra dos itens 6,5 pt e títulos dos blocos 7 pt. Rótulos do boleto de 5 para 6 pt.

## [1.2.1] - 2026-12-11

### Alterado
- `infAdFisco` impresso em Informações Complementares; "Reservado ao Fisco" em branco (MOC 2.1.8 e 2.1.9).
- Linhas IS e IPI em todos os itens, vazias quando o XML não traz o grupo (`exibir_ipi_is_sempre`).
- Margem da folha de 7 para 4 mm (`margem_folha_mm`, de 2 a 8 mm conforme o MOC 2.6.2).

### Corrigido
- Marcação do ERP `[*CBENEFADIC*]…[*#CBENEFADIC*]` removida da descrição; `cBenef` impresso de forma legível.
- Textos longos quebram dentro da coluna da descrição em vez de invadir a próxima.

## [1.2] - 2026-12-11

### Novo
- Protocolo de autorização lido do banco (`tbOperacaoNfe.Xml_protNfe`), conferido (chave, cStat, digVal);
  SEFAZ consultada só quando falta. Cancelamento lido do ERP (`Canc_cStat`).
- Indicador de status da SEFAZ-SP na tela (NFeStatusServico4) e `executar.py --status-sefaz`.
- Boletos (ficha de compensação FEBRABAN + recibo com QR Pix) intercalados com as notas no PDF da carga.
- Testes automatizados (`tests/`, pytest).

### Corrigido
- Pacote do instalador montado com caminhos no padrão zip (`/`): resolve "pasta app não encontrada ao lado do
  instalador" ao instalar em outra máquina.

## [1.1] - 2026-12-11

### Novo
- Leiaute do DANFE conforme a NT 2026.010 (Reforma Tributária): bloco "Total do IBS/CBS/IS", CRT no emitente,
  cClassTrib e tributos IBS/CBS/IS por item.
- Coluna QTDE CX (caixas, lida de `infAdProd`).

## [1.0] - 2026-10-23

### Novo
- Geração do DANFE em lote a partir de chaves ou do número da carga (SQL Server do ERP), com PDF único por carga.
- Busca do XML no acervo, em XMLs manuais ou na SEFAZ (Distribuição DF-e), com certificado A1.
- Tela (Tkinter) e instalador para Windows.
