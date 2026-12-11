# Project Context — Gerador de DANFE 

> Context file to bootstrap a new project/chat. Written in English; Brazilian fiscal terms are kept in Portuguese.
> Current version: **v1.3** (2026-12-11). Release notes: `CHANGELOG.md`. Project folder: `<pasta do projeto>` (the old `Downloads\gerador_danfe` copy is obsolete). Language of the end users and UI: **Portuguese (pt-BR)**.

---

## 1. Goal and business problem

The company **the company** (São Paulo, CRT 3) issues NF-e (model 55, series 4) for poultry sales, grouped by **carga** (truck load). Their ERP authorizes NF-e at SEFAZ correctly, but **building/printing the DANFE took 15+ minutes per note and froze the system**. Goal: an in-house Python tool that, given only a **carga number**, fetches the already-authorized XMLs from the ERP database, builds the DANFEs fast (≈8 ms/note), and merges them into **one PDF per carga** for batch printing.

## 2. Key findings / constraints (learned the hard way)

1. **SEFAZ will not return the issuer's own notes.** `NFeDistribuicaoDFe` (consChNFe) only serves the XML to destinatário/transportador/autXML. For the emitente it returns **cStat 641** ("NF-e indisponível para o emitente"). No config fixes this.
2. **Public portal (consulta completa) needs captcha** → not automated, by policy. Sites like consultadanfe.com likely use captcha solving or XML databases; not an option.
3. **Solution adopted:** the XML already exists in the ERP database (SQL Server). The tool reads it and only queries the **protocol** via `NfeConsultaProtocolo4` (official, no captcha, allowed for the emitente), then assembles `<nfeProc>` = `<NFe>` + `<protNFe>`.
4. **XML from the DB is not byte-identical** to what was signed (the signature digest doesn't verify). The DANFE data is correct, but don't send this XML to customers as the official file.
5. **SSL to SEFAZ-SP failed** (`CERTIFICATE_VERIFY_FAILED`) because of the ICP-Brasil chain. Fixed by building a bundle: certifi + Windows cert store + official ITI ICP-Brasil chain (`http://acraiz.icpbrasil.gov.br/credenciadas/CertificadosAC-ICP-Brasil/ACcompactado.zip`, SHA-512 checked) → `config/cadeia_ssl.pem` (cached 30 days). The installer ships `config/icp_brasil/cadeia_icp_brasil.pem`.
6. **Rate limiting:** SEFAZ rejection **656** (consumo indevido) blocks the CNPJ for ~1h. Mitigations: one query per key ever (cache in `acervo_xml/`), interval between queries, stop all queries in the run upon 656, and a lock file preventing simultaneous runs.
7. ERP adds internal markup in `infAdProd`: `[*DT_PRD*]Qtde_aux=10 [*DT_PRD_FIM*]` — removed from the description; the `Qtde_aux` value (number of boxes) is shown in its own column **QTDE CX**.
8. The user's VS editor once reverted `config.json` by saving over it — close/reload the file before testing edits made externally.

## 3. Environment (user side)

- Windows, Python 3.15 on dev machine (installer installs 3.12.10 if missing), PowerShell 5.1.
- Dev folder: `<pasta do projeto>` (installer zips go in `dist\`, built with Python zipfile so paths use `/`).
- Installed location: `C:\GeradorDANFE` (fallback `%LOCALAPPDATA%\GeradorDANFE`), with a `.venv`.
- Certificate: A1 `certificados/<arquivo>.pfx` , UF SP.
- SQL Server: `<servidor>` (default port), database `<banco>`, SQL login `<usuario>` (password stored via DPAPI). ODBC drivers available: 18, 17 and legacy "SQL Server" (auto-selected in that order).
- Carga query (the `?` is the carga number; the v1.1 query is auto-upgraded):

```sql
SELECT NF.Xml_nfe AS XML, NF.Xml_protNfe AS PROT_NFE, NF.Canc_cStat AS CANC_CSTAT,
       NF.Status AS STATUS_NFE, S.Chave_fato AS CHAVE_FATO
  FROM tbOperacaoNfe AS NF
 INNER JOIN tbSaidas AS S ON S.Chave_fato = NF.Chave_fato
 WHERE S.Num_carga = ?
 ORDER BY S.Num_docto
```
- Other DB facts: `tbSaidas.Data_v2` = delivery date (print by delivery date); `tbSaidas.Num_docto` = NF number, `Serie_seq` = series; one saída can have several `tbOperacaoNfe` rows (rejected `Status='R'` + authorized `'A'`): the row with a valid protocol wins. Customer: `tbCadastroGeral.Nome_cadastro` via `Cod_cli_for`. Boletos: `tbTituloRec` (`Chave_fato_orig` = saída) + `tbBancoCaixa`.
- Example carga used in tests: **18486**. Sample notes: real carga data (not published).

## 4. Architecture

```
gerador_danfe/
├── app_gui.pyw            Tkinter GUI (tabs: Gerar DANFEs [carga | NF | data de entrega] | PDFs gerados | Configurações)
├── executar.py            CLI
├── GERAR_CARGA.bat / GERAR_DANFE.bat
├── requirements.txt       requests, lxml, cryptography, reportlab, pyodbc
├── config/config.json     all settings (+ senha_*.dat DPAPI files, cadeia_ssl.pem, icp_brasil/)
├── certificados/          .pfx
├── entrada/               .txt/.csv with keys or raw XML (SELECT export); moved to processados/
├── xml_manual/            user XMLs; importados/ = XMLs extracted from SQL/exports
├── acervo_xml/            cache of complete nfeProc (+ <chave>.CANCELADA marker)
├── saida/                 lote_*/carga_* folders (pdf/, xml/, relatorio.csv, ERROS.csv, REPROCESSAR.txt, log.txt)
│   └── cargas/CARGA_<n>.pdf, NF_<n>.pdf, ENTREGA_<de>_a_<ate>.pdf  (+ _INCOMPLETA when something failed)
├── recursos/danfe.ico
└── src/danfe_app/
    ├── chaves.py        key parsing/validation (44 digits, UF, month, DV mod 11, model 55)
    ├── certificado.py   A1 loading (pkcs12), CNPJ from OID 2.16.76.1.3.3, temp PEM files
    ├── sefaz.py         DistDFe, Ciência da Operação (210210, XMLDSig RSA-SHA1), NfeConsultaProtocolo4
    │                    (URLs per UF; SP = nfe.fazenda.sp.gov.br/ws/nfeconsultaprotocolo4.asmx),
    │                    montar_proc_nfe, preparar_ssl (ICP bundle)
    ├── fonte_sql.py     extract XMLs from text/CSV, ConexaoSql (pyodbc), buscar_carga / buscar(chave),
    │                    driver auto-selection
    ├── danfe_pdf.py     XML → DANFE PDF (reportlab), single or merged (gerar_danfe_unico, NF + boletos)
    ├── boletos.py       titles from the ERP, barcode/linha/Pix checks, FEBRABAN ficha + recibo
    ├── processador.py   orchestration, BuscadorXml (acervo → xml_manual → SQL → SEFAZ), error codes,
    │                    reports, executar() / executar_cargas() / listar_notas() / executar_notas()
    ├── segredo.py       DPAPI password storage (Windows user + machine bound)
    ├── trava.py         lock file config/.em_execucao.lock (expires 3h)
    └── servico.py       GUI service layer (status, config save, background generation), VERSAO="1.3"
```

**XML lookup order:** `acervo_xml` → `xml_manual` (+ `pastas_xml`) → SQL Server (if `sql_server.ativo`) → SEFAZ DistDFe. If the XML has no `protNFe`, the protocol is fetched (`_completar_protocolo`) using the issuer's certificate.

## 5. Usage

- GUI: shortcut "Gerador de DANFE" → "Imprimir por" Carga / Nota fiscal / Data de entrega (period list with filter and multi-select) → Abrir PDF / Imprimir / Abrir pasta. Top bar shows certificate (warns <30 days to expiry) and DB status.
- CLI: `python executar.py --carga 18486 [18487 …]`, `--nf N [N…]`, `--entrega DE [ATE] [--gerar]`, `--status-sefaz`, `--reprocessar [pasta]`, `--salvar-senha`, `--salvar-senha-sql`, `--testar-certificado`, `--testar-banco`; without args processes `entrada/`.
- Installer: extract `GeradorDANFE_Instalador_v1.3.zip`, run `INSTALAR.bat` (→ `instalar.ps1`): finds/installs Python, creates `.venv`, installs deps, checks ODBC driver, creates shortcuts. Re-running = update (robocopy excludes `config.json`; config/cert/passwords/PDFs preserved). Passwords are never shipped; set once per machine in the Configurações tab.

## 6. config.json keys

`ambiente` (producao/homologacao), `uf_autor`, `certificados[]` (arquivo, senha, senha_variavel_ambiente, cnpj, uf, senha_protegida), `sql_server` (servidor, banco, driver, autenticacao_windows, usuario, senha, senha_variavel_ambiente, consulta_carga, ativo, consulta), `consultar_protocolo` (true), `gerar_sem_protocolo` (false), `intervalo_consulta_protocolo_segundos` (1.0), `incluir_canceladas_no_pdf_da_carga` (false), `pastas_xml`, `manifestar_ciencia_automaticamente` (false), `intervalo_entre_consultas_segundos` (2), `tentativas_conexao` (3), `timeout_segundos` (30), `verificar_ssl` (true | path), `urls_consulta_protocolo`, `logo_emitente`, `nome_arquivo_pdf` (`DANFE_{numero}_{chave}.pdf`), `remover_do_texto_produto` (regex list), `coluna_qtde_aux` (`{"ativo": true, "rotulo": "QTDE CX", "regex": "Qtde_aux\\s*=\\s*([0-9.,]+)"}`), `mover_entradas_processadas`, `usar_protocolo_do_banco` (true), `boletos` {ativo, filial, serie_carga, consulta, local_pagamento, instrucoes}, `monitor_sefaz` {ativo, intervalo_minutos}, `exibir_ipi_is_sempre` (true), `margem_folha_mm` (4), `fonte_danfe` (times).

## 7. Error codes (ERROS.csv / GUI)

CHAVE_INVALIDA, MODELO_NAO_SUPORTADO, SEM_CERTIFICADO, CERTIFICADO, CERTIFICADO_RECUSADO, NAO_LOCALIZADA, NOTA_PROPRIA (641), APENAS_RESUMO, CONSUMO_INDEVIDO (656), NAO_CONSULTADA, SEM_PROTOCOLO, NAO_AUTORIZADA (217), DENEGADA, SQL, FALHA_CONEXAO, FALHA_SSL, FALHA_SEFAZ, RESPOSTA_INVALIDA, REJEICAO_SEFAZ, XML_INVALIDO, ERRO_PDF. Cancelled notes (cStat 101/151 or event 110111) → status AVISO, watermark "NF-e CANCELADA", excluded from the carga PDF by default. Boleto codes: BOLETO_INVALIDO, BOLETOS_SQL (since v1.3 a title **without** barcode is Pix/deposit: the note is printed without boleto, not an error). Any error → `<name>_INCOMPLETA.pdf`; re-running the carga only re-queries the failed keys.

## 8. DANFE layout (v1.2.2 — MOC Anexo I + NT 2026.010 v1.10, Reforma Tributária)

Rule source: **NT 2026.010** (published 01/10/2026, production 01/12/2026; v1.10 approved by Ato Técnico Conjunto nº 14 on 03/12/2026, published 07/12/2026). XML fields from NT 2025.002-RTC.

- Official rule text: https://moc.sped.fazenda.pr.gov.br/NFe_NFCe/DanfeCodigoBarras.html (section 2.13 = NT 2026.010 v1.10). The field-size tables of section 2.8 are images (not machine-readable).
- A4 portrait, layout drawn with 7 mm margins then scaled to `margem_folha_mm` (4 mm), Times (MOC 2.7; `fonte_danfe`), minimum 6 pt for labels and content, DANFE block 8/10/13 pt, emitente bold 12/8 pt, Code128 barcode of the key, canhoto, watermarks ("SEM VALOR FISCAL", "SEM PROTOCOLO DE AUTORIZAÇÃO", "NF-e CANCELADA").
- **Emitente:** IE | IE ST | CNPJ | **Código do Regime Tributário** (CRT C21, e.g. "3 - Regime Normal"). "Tipo de Regime de Apuração do IBS/CBS" is reserved — not printed until a future NT defines its tag.
- **Totals in 3 blocks:**
  1. *Total dos Produtos e Total da Nota:* vProd, vFrete, vSeg, vDesc, vOutro, total. Total = `vNFTot` when present **and** dhEmi ≥ 2027-01-01, else `vNF`.
  2. *Total do ICMS/IPI:* vBC, vICMS, vBCST, vST, vIPI + conditional (only if ≠0): vFCP, vFCPST, vICMSUFDest, vFCPUFDest, qBCMono, vICMSMono, qBCMonoReten, vICMSMonoReten.
  3. *Total do IBS/CBS/IS:* vCBS (W56, `IBSCBSTot/gCBS/vCBS`), vIBSUF (W41, `gIBS/gIBSUF/vIBSUF`), vIBSMun (W46), vIS (W33, `ISTot/vIS`); monofásico vIBSMono/vCBSMono only if `gMono` exists; retention ones only if ≠0. Blank (not zero) when the note has no RTC groups.
- **Items:** columns CÓDIGO/NCM 14 | DESCRIÇÃO 46 | O/CST 8 | CFOP 8 | UN 7 | QUANT 15 | **QTDE CX 10** | V.UNIT 15 | V.TOTAL 16 | TRIBUTO 12 | BASES DE CÁLCULO 17 | ALÍQUOTAS (%) 11 | VALOR DOS TRIBUTOS 17 (=196 mm; without QTDE CX the description gets 56). Below the description, italic: `cClassTrib: … CST IBS/CBS: … cBenef: …` (parts never split; long words hard-wrapped inside the column). ERP markup `[*CBENEFADIC*]…` removed. IS and IPI rows always shown (empty without group; `exibir_ipi_is_sempre`). infAdFisco + infCpl go to Informações Complementares (overflow continues on an extra sheet); Reservado ao Fisco (68 mm) stays blank. One row per tax present in the item: ICMS (if any of vBC/pICMS/vICMS), IBS UF / IBS MUN / CBS (base = UB16 vBC), IBS MONO / CBS MONO (and M.RET) from `gIBSCBSMono` (quantity base, ad rem rate), IS (pIS or pISEspec/uTrib), IPI (only IPITrib). Rates: if `gRed` present → `pAliqEfet` (UB28/UB47/UB66); `gCompraGov` → pAliqIBSUF/pAliqIBSMun/pAliqCBS. Rates printed with 2 decimals (up to 4 if needed).
- **Not implemented:** v1.10 items 4.8–4.10 (commercial price "with IBS/CBS/IS" in unit/total) — no XML field yet; XML values (vUnCom/vProd) are used, allowed during transition (deadline up to 01/2027). QR Code on DANFE NF-e deferred to a future NT.
- 2026 test rates: IBS UF 0.1%, CBS 0.9% (the company's notes have 100% reduction → effective 0.00). 2027–2028: IBS 0.05% state + 0.05% municipal.

## 9. Testing approach used

- No real SEFAZ/SQL access from the dev container: tests used mocked `requests.Session.post` (protocol/DistDFe responses, signature verification), a fake `pyodbc` returning the 3 real sample XMLs, a fake `tkinter` for GUI logic, and a self-signed test certificate.
- Visual checks by rasterizing PDFs (pdftoppm). Benchmarks: 500 DANFEs in 4 s.
- Real-world validation done by the user: certificate OK, ICP chain fix OK, DB connection OK, DANFEs generated successfully.

## 10. History (milestones)

1. Batch generator by access key (DistDFe + Ciência, reports, reprocessing).
2. Discovered 641 (own notes) → read XML from ERP export/SQL + protocol lookup.
3. SSL fix with ICP-Brasil chain.
4. Carga automation: SQL query by carga, merged `CARGA_<n>.pdf`, DPAPI passwords, 656 protection, lock.
5. Tkinter GUI + PowerShell installer (v1.0).
6. **v1.1:** NT 2026.010 layout (IBS/CBS/IS), CRT, QTDE CX column, vNFTot rule.
7. **v1.2:** protocol read from `tbOperacaoNfe.Xml_protNfe` (checked: chave, cStat 100/150, digVal) so cargas skip SEFAZ; cancellation from `Canc_cStat` 135/155; SEFAZ-SP status indicator (NFeStatusServico4, every 10 min, min 5, 1 h pause after 656, CLI `--status-sefaz`); boletos (`boletos.py`: user's SQL parametrized filial/serie_carga/carga, barcode/linha/DV checks, FEBRABAN ficha + recibo with Pix QR, ITF 2of5) interleaved NF1, boletos NF1, NF2... linked by `tbSaidas.Chave_fato`; notes ordered by `S.Num_docto`; `tests/` with pytest.

8. **v1.2.1 / v1.2.2:** DANFE audited against MOC Anexo I (see section 8).
9. **v1.3:** print by NF number and by delivery date (`tbSaidas.Data_v2`, list + selection); title without barcode = Pix/deposit (not an error); duplicate tbOperacaoNfe rows resolved by valid protocol.

## 11. Open items / ideas

- Monitor NT 2026.010 updates (commercial price fields, regime de apuração tag, QR Code).
- Boletos: multa/juros not printed automatically (`tbBancoCaixa.PercJurosMensal` unit unconfirmed); use `boletos.instrucoes`.
- Possible: direct print to a chosen printer, scheduled/automatic generation, logo of the emitente (`logo_emitente`).
- The DANFE renderer is custom (reportlab); the PyPI package `brazilfiscalreport` was not available in the dev environment.
