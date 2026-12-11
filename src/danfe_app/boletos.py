"""Boletos (ficha de compensação FEBRABAN) dos títulos das notas de uma carga.

Os dados vêm do banco do ERP (mesma conexão da NF-e). O código de barras e a linha digitável
já são gerados pelo ERP/banco: aqui eles são conferidos (dígitos verificadores, banco, linha x
código) e desenhados. Título sem código de barras é cobrança sem boleto (Pix, depósito): a nota
sai sem boleto, só com um aviso. Código inconsistente vira erro no relatório; nada é inventado.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal

from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.common import I2of5
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from .danfe_pdf import LARGURA, MARGEM, DanfeRenderer, fmt_doc, fmt_num

# Consulta dos títulos da carga (baseada na consulta enviada pelo financeiro). Parâmetros, nesta
# ordem: filial, série da carga, número da carga. Sobrescrevível em config.json -> boletos.consulta.
CONSULTA_BOLETOS = """
SELECT
    banco.Cod_banco                                   AS COD_BANCO,
    TRIM(banco.Cod_carteira)                          AS CARTEIRA,
    CASE
        WHEN banco.Cod_banco = '001' THEN
            TRIM(banco.Num_agencia) + '-' + TRIM(banco.DV_Agencia) + ' / ' +
            RIGHT('00000000' + TRIM(banco.Num_conta), 8) + '-' + TRIM(banco.DV_Conta)
        WHEN banco.Cod_banco IN ('237', '341') THEN
            TRIM(banco.Num_agencia) + '-' + TRIM(banco.DV_Agencia) + ' / ' +
            RIGHT('0000000' + TRIM(banco.Num_conta), 7) + '-' + TRIM(banco.DV_Conta)
        ELSE
            TRIM(banco.Num_agencia) + '-' + TRIM(banco.DV_Agencia) + ' / ' +
            TRIM(banco.Num_conta) + '-' + TRIM(banco.DV_Conta)
    END                                               AS AGENCIA_COD_BENEFICIARIO,
    CASE
        WHEN banco.Cod_banco = '001' THEN
            RIGHT('00000000000000000000' + REPLACE(TRIM(t.Num_nosso_rec_bc), ' ', ''), 20)
        WHEN banco.Cod_banco = '237' THEN
            SUBSTRING(RIGHT('00000000' + REPLACE(TRIM(t.Num_nosso_rec_bc), ' ', ''), 8), 1, 2) + '/' +
            SUBSTRING(RIGHT('00000000' + REPLACE(TRIM(t.Num_nosso_rec_bc), ' ', ''), 8), 3, 5) + '-' +
            SUBSTRING(RIGHT('00000000' + REPLACE(TRIM(t.Num_nosso_rec_bc), ' ', ''), 8), 8, 1)
        WHEN banco.Cod_banco = '341' THEN
            SUBSTRING(RIGHT('000000000000' + REPLACE(TRIM(t.Num_nosso_rec_bc), ' ', ''), 12), 1, 3) + '/' +
            SUBSTRING(RIGHT('000000000000' + REPLACE(TRIM(t.Num_nosso_rec_bc), ' ', ''), 12), 4, 8) + '-' +
            SUBSTRING(RIGHT('000000000000' + REPLACE(TRIM(t.Num_nosso_rec_bc), ' ', ''), 12), 12, 1)
        ELSE TRIM(t.Num_nosso_rec_bc)
    END                                               AS NOSSO_NUMERO,
    t.Valor_titulo                                    AS VALOR_DOCTO,
    t.Valor_saldo                                     AS VALOR_SALDO,
    t.Data_emissao_original                           AS DATA_DOCTO,
    ISNULL(TRIM(empr.Nome_filial), '') + ' ' + ISNULL(TRIM(empr.Endereco), '') + ', ' +
        ISNULL(TRIM(empr.Numero), '') + ' - ' + ISNULL(TRIM(empr.Cidade), '') + ' - ' +
        ISNULL(TRIM(empr.Uf), '') + ' - ' + ISNULL(TRIM(empr.Cep), '') + ' - CNPJ.: ' +
        ISNULL(STUFF(STUFF(STUFF(STUFF(TRIM(empr.Cpf_Cgc), 13, 0, '-'), 9, 0, '/'), 6, 0, '.'), 3, 0, '.'), '')
                                                      AS BENEFICIARIO,
    s.Chave_fato                                      AS CHAVE_SAIDA,
    s.Num_docto                                       AS NUM_NF,
    'NE-' + CAST(s.Serie_seq AS VARCHAR(10)) + '-' + CAST(s.Num_docto AS VARCHAR(20)) + '/' +
        CAST(t.Num_parcela AS VARCHAR(10))            AS NUMERO_DOCTO,
    s.Cod_cli_for                                     AS CODIGO_PAGADOR,
    cad.Nome_cadastro                                 AS NOME_PAGADOR,
    cad.Cpf_Cgc                                       AS CNPJ_PAGADOR,
    ISNULL(TRIM(ender.Endereco), '') + ISNULL(', ' + NULLIF(TRIM(ender.Numero), ''), '') AS ENDERECO_PAGADOR,
    ISNULL(TRIM(ender.Bairro), '') + ' - ' + ISNULL(TRIM(ender.Cidade), '') + '/' + ISNULL(TRIM(ender.Uf), '')
                                                      AS BAIRRO_PAGADOR,
    ISNULL(STUFF(CAST(TRIM(ender.Cep) AS VARCHAR(8)), 6, 0, '-'), '') AS CEP_PAGADOR,
    t.Chave_fato                                      AS CHAVE_TITULO,
    t.Num_parcela                                     AS PARCELA,
    t.Qtde_parcela                                    AS QTDE_PARCELAS,
    t.Data_vencto_util                                AS VENCIMENTO,
    t.Status_titulo                                   AS STATUS_TITULO,
    t.Linha_digitavel_bc                              AS LINHA_DIGITAVEL,
    t.Cod_barras                                      AS CODIGO_BARRAS,
    t.QrCode_pix                                      AS QR_COD_PIX,
    banco.Aceite_duplicata                            AS ACEITE
FROM dbo.tbSaidas s
LEFT JOIN tbTituloRec     t     ON t.Chave_fato_orig = s.Chave_fato
LEFT JOIN tbCadastroGeral cad   ON cad.Cod_cadastro = s.Cod_cli_for
LEFT JOIN tbFilial        empr  ON empr.Cod_filial = s.Cod_filial
LEFT JOIN tbEndereco      ender ON ender.Cod_cadastro = cad.Cod_cadastro AND ender.Tipo_endereco = 'F'
LEFT JOIN tbBancoCaixa    banco ON banco.Cod_banco_caixa = t.Cod_banco_caixa
WHERE s.Cod_filial = ? AND s.Serie_carga = ? AND s.Num_carga = ? AND s.Cod_docto = 'NE'
ORDER BY s.Num_docto, t.Num_parcela
"""

_WHERE_CARGA = "WHERE s.Cod_filial = ? AND s.Serie_carga = ? AND s.Num_carga = ? AND s.Cod_docto = 'NE'"


def consulta_boletos_por_saidas(n: int) -> str:
    """Mesma consulta, filtrada pelas saídas escolhidas (impressão por nota ou por data de entrega)."""
    return CONSULTA_BOLETOS.replace(_WHERE_CARGA, "WHERE s.Chave_fato IN (" + ", ".join("?" * n) + ")")


NOMES_BANCO = {"001": "Banco do Brasil", "033": "Santander", "041": "Banrisul", "077": "Banco Inter",
               "104": "Caixa", "136": "Unicred", "237": "Bradesco", "341": "Itaú", "422": "Safra",
               "748": "Sicredi", "756": "Sicoob"}
LOCAL_PAGAMENTO = "PAGÁVEL EM QUALQUER BANCO ATÉ O VENCIMENTO"
BASE_FATOR_NOVA = date(2025, 2, 22)   # fator 1000 a partir de 22/02/2025 (FEBRABAN)
BASE_FATOR_ANTIGA = date(1997, 10, 7)


class ErroBoleto(Exception):
    def __init__(self, codigo: str, mensagem: str):
        super().__init__(mensagem)
        self.codigo, self.mensagem = codigo, mensagem


# ------------------------------------------------------------ dígitos verificadores
def dv_modulo10(numero: str) -> int:
    soma, peso = 0, 2
    for d in reversed(numero):
        p = int(d) * peso
        soma += p // 10 + p % 10
        peso = 1 if peso == 2 else 2
    return (10 - soma % 10) % 10


def _soma_mod11(numero: str) -> int:
    soma, peso = 0, 2
    for d in reversed(numero):
        soma += int(d) * peso
        peso = 2 if peso == 9 else peso + 1
    return soma


def dv_codigo_barras(codigo44: str) -> int:
    """DV geral (5ª posição) do código de barras, módulo 11 FEBRABAN."""
    dv = 11 - _soma_mod11(codigo44[:4] + codigo44[5:]) % 11
    return 1 if dv in (0, 10, 11) else dv


def dv_banco(cod_banco: str) -> str:
    dv = 11 - _soma_mod11(cod_banco) % 11
    return "X" if dv == 10 else "0" if dv == 11 else str(dv)


def linha_do_codigo(codigo44: str) -> str:
    """Linha digitável (47 dígitos) correspondente ao código de barras."""
    livre = codigo44[19:]
    c1 = codigo44[:4] + livre[:5]
    c2 = livre[5:15]
    c3 = livre[15:25]
    return (c1 + str(dv_modulo10(c1)) + c2 + str(dv_modulo10(c2)) + c3 + str(dv_modulo10(c3))
            + codigo44[4] + codigo44[5:19])


def fmt_linha(linha47: str) -> str:
    l = linha47  # noqa: E741
    return f"{l[:5]}.{l[5:10]} {l[10:15]}.{l[15:21]} {l[21:26]}.{l[26:32]} {l[32]} {l[33:]}"


def data_do_fator(fator: int, referencia: date) -> date:
    """Data do fator de vencimento; o fator recomeça em 1000 a cada 9000 dias (o mais próximo da referência)."""
    candidatas = [BASE_FATOR_ANTIGA + timedelta(days=fator), BASE_FATOR_NOVA + timedelta(days=fator - 1000)]
    return min(candidatas, key=lambda d: abs((d - referencia).days))


def crc16_pix(payload: str) -> str:
    crc = 0xFFFF
    for b in payload.encode("utf-8"):
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else crc << 1
            crc &= 0xFFFF
    return f"{crc:04X}"


def pix_valido(payload: str) -> bool:
    return len(payload) > 8 and payload[-8:-4] == "6304" and crc16_pix(payload[:-4]) == payload[-4:].upper()


# ------------------------------------------------------------------- dados
def _txt(v) -> str:
    return "" if v is None else str(v).strip()


def _so_digitos(v) -> str:
    return "".join(c for c in _txt(v) if c.isdigit())


def _data(v) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    return v if isinstance(v, date) else None


@dataclass
class Boleto:
    chave_saida: str
    num_nf: str
    cod_banco: str
    codigo_barras: str
    linha_digitavel: str
    vencimento: date | None
    valor_documento: Decimal
    valor_saldo: Decimal | None = None
    carteira: str = ""
    agencia_codigo: str = ""
    nosso_numero: str = ""
    numero_documento: str = ""
    data_documento: date | None = None
    beneficiario: str = ""
    pagador_nome: str = ""
    pagador_doc: str = ""
    pagador_endereco: str = ""
    pagador_bairro: str = ""
    pagador_cep: str = ""
    parcela: str = ""
    aceite: str = "N"
    pix: str = ""
    liquidado: bool = False
    avisos: list[str] = field(default_factory=list)

    @property
    def nome_banco(self) -> str:
        return NOMES_BANCO.get(self.cod_banco, f"Banco {self.cod_banco}")


def montar_boleto(linha: dict) -> Boleto:
    """Valida uma linha da consulta e devolve o boleto (ou ErroBoleto com o motivo)."""
    num_nf = _txt(linha.get("NUM_NF"))
    parcela = f"{_txt(linha.get('PARCELA'))}/{_txt(linha.get('QTDE_PARCELAS'))}"
    ref = f"NF {num_nf} parcela {parcela}"
    codigo = _so_digitos(linha.get("CODIGO_BARRAS"))
    if not codigo:
        raise ErroBoleto("BOLETO_SEM_CODIGO", f"{ref}: título sem código de barras no banco de dados")
    if len(codigo) != 44:
        raise ErroBoleto("BOLETO_INVALIDO", f"{ref}: código de barras com {len(codigo)} dígitos (esperado 44)")
    if int(codigo[4]) != dv_codigo_barras(codigo):
        raise ErroBoleto("BOLETO_INVALIDO", f"{ref}: dígito verificador do código de barras não confere")
    cod_banco = _txt(linha.get("COD_BANCO")).zfill(3)
    if codigo[:3] != cod_banco:
        raise ErroBoleto("BOLETO_INVALIDO", f"{ref}: código de barras é do banco {codigo[:3]}, título do {cod_banco}")
    esperada = linha_do_codigo(codigo)
    linha_dig = _so_digitos(linha.get("LINHA_DIGITAVEL"))
    avisos = []
    if linha_dig and linha_dig != esperada:
        raise ErroBoleto("BOLETO_INVALIDO", f"{ref}: linha digitável não corresponde ao código de barras")
    if not linha_dig:
        avisos.append("linha digitável calculada a partir do código de barras")
    valor = Decimal(str(linha.get("VALOR_DOCTO") or 0))
    valor_cb = Decimal(int(codigo[9:19])) / 100
    if valor_cb and valor_cb != valor:
        avisos.append(f"valor no código de barras ({fmt_num(valor_cb)}) difere do título ({fmt_num(valor)})")
    venc = _data(linha.get("VENCIMENTO"))
    fator = int(codigo[5:9])
    if venc and fator and data_do_fator(fator, venc) != venc:
        avisos.append(f"vencimento no código de barras ({data_do_fator(fator, venc):%d/%m/%Y}) difere do "
                      f"título ({venc:%d/%m/%Y})")
    pix = _txt(linha.get("QR_COD_PIX"))
    if pix and not pix_valido(pix):
        avisos.append("QR Code Pix com CRC inválido: não impresso")
        pix = ""
    saldo = linha.get("VALOR_SALDO")
    status = _txt(linha.get("STATUS_TITULO")).upper()
    if status == "L":
        avisos.append("título já liquidado")
    return Boleto(
        chave_saida=_txt(linha.get("CHAVE_SAIDA")), num_nf=num_nf, cod_banco=cod_banco, codigo_barras=codigo,
        linha_digitavel=esperada, vencimento=venc, valor_documento=valor,
        valor_saldo=Decimal(str(saldo)) if saldo is not None else None,
        carteira=_txt(linha.get("CARTEIRA")), agencia_codigo=_txt(linha.get("AGENCIA_COD_BENEFICIARIO")),
        nosso_numero=_txt(linha.get("NOSSO_NUMERO")), numero_documento=_txt(linha.get("NUMERO_DOCTO")),
        data_documento=_data(linha.get("DATA_DOCTO")), beneficiario=_txt(linha.get("BENEFICIARIO")),
        pagador_nome=_txt(linha.get("NOME_PAGADOR")), pagador_doc=_so_digitos(linha.get("CNPJ_PAGADOR")),
        pagador_endereco=_txt(linha.get("ENDERECO_PAGADOR")), pagador_bairro=_txt(linha.get("BAIRRO_PAGADOR")),
        pagador_cep=_txt(linha.get("CEP_PAGADOR")), parcela=parcela,
        aceite=_txt(linha.get("ACEITE")).upper()[:1] or "N",
        pix=pix, liquidado=status == "L", avisos=avisos)


@dataclass
class BoletosCarga:
    por_saida: dict[str, list[Boleto]] = field(default_factory=dict)  # Chave_fato da saída -> boletos
    erros: list[tuple[str, str, str]] = field(default_factory=list)   # (chave_saida, código, mensagem)
    ignorados: list[str] = field(default_factory=list)                 # títulos cancelados
    sem_boleto: list[str] = field(default_factory=list)                # títulos sem código de barras (Pix etc.)


def montar_boletos(linhas: list[dict]) -> BoletosCarga:
    res = BoletosCarga()
    vistos = set()
    for linha in linhas:
        chave_titulo = _txt(linha.get("CHAVE_TITULO"))
        if not chave_titulo or chave_titulo in vistos:  # nota sem título (à vista) ou linha repetida
            continue
        vistos.add(chave_titulo)
        saida = _txt(linha.get("CHAVE_SAIDA"))
        if _txt(linha.get("STATUS_TITULO")).upper() == "C":
            res.ignorados.append(f"NF {_txt(linha.get('NUM_NF'))} parcela {_txt(linha.get('PARCELA'))}: "
                                 "título cancelado")
            continue
        if not _so_digitos(linha.get("CODIGO_BARRAS")):
            # título sem código de barras = cobrança sem boleto (Pix, depósito...): a nota sai sem boleto
            res.sem_boleto.append(f"NF {_txt(linha.get('NUM_NF'))} parcela {_txt(linha.get('PARCELA'))}/"
                                  f"{_txt(linha.get('QTDE_PARCELAS')) or '?'}")
            continue
        try:
            res.por_saida.setdefault(saida, []).append(montar_boleto(linha))
        except ErroBoleto as e:
            res.erros.append((saida, e.codigo, e.mensagem))
    return res


# ------------------------------------------------------------------ desenho
def _fmt_data(d: date | None) -> str:
    return f"{d:%d/%m/%Y}" if d else ""


class BoletoRenderer:
    """Uma folha A4: recibo do pagador (com QR Pix) em cima e ficha de compensação embaixo."""

    _y = DanfeRenderer._y
    _texto = DanfeRenderer._texto
    _ajustar = DanfeRenderer._ajustar
    campo = DanfeRenderer.campo
    FN, FB, FI = "Helvetica", "Helvetica-Bold", "Helvetica-Oblique"  # o boleto não segue a regra de fonte do DANFE
    TAM_MIN = 5.5
    TAM_ROTULO = 6

    DIR = 45           # largura da coluna da direita (mm)
    H = 8.5             # altura padrão dos campos (mm)

    def __init__(self, b: Boleto, local_pagamento: str = LOCAL_PAGAMENTO, instrucoes: list[str] | None = None):
        self.b = b
        self.local_pagamento = local_pagamento
        self.instrucoes_extra = instrucoes or []
        self.c: canvas.Canvas | None = None

    # -------------------------------------------------------------- partes
    def _cabecalho(self, y: float, titulo: str | None = None) -> float:
        b, c = self.b, self.c
        h = 10
        c.setLineWidth(1.2)
        c.line(MARGEM * mm, self._y(y + h), (MARGEM + LARGURA) * mm, self._y(y + h))
        c.setLineWidth(0.5)
        nome, t = self._ajustar(b.nome_banco, 45, "Helvetica-Bold", 12)
        self._texto(MARGEM, y + h - 2.5, nome, "Helvetica-Bold", t)
        x = MARGEM + 48
        c.setLineWidth(1.2)
        c.line(x * mm, self._y(y + 3), x * mm, self._y(y + h))
        c.line((x + 20) * mm, self._y(y + 3), (x + 20) * mm, self._y(y + h))
        c.setLineWidth(0.5)
        self._texto(x, y + h - 2.3, f"{b.cod_banco}-{dv_banco(b.cod_banco)}", "Helvetica-Bold", 14, "C", 20)
        direita = fmt_linha(b.linha_digitavel) if titulo is None else titulo
        txt, t = self._ajustar(direita, LARGURA - 70, "Helvetica-Bold", 11 if titulo is None else 10)
        self._texto(x + 21, y + h - 2.5, txt, "Helvetica-Bold", t, "R", LARGURA - 69)
        return y + h

    def _instrucoes(self) -> list[str]:
        # multa/juros não são deduzidos do cadastro do banco no ERP (unidade do campo não confirmada):
        # o texto fixo vem de config.json -> boletos.instrucoes
        b = self.b
        return [*self.instrucoes_extra, f"Referente à NF-e nº {b.num_nf} - parcela {b.parcela}."]

    def _valor_cobrado(self) -> str:
        b = self.b
        if b.valor_saldo is None or b.valor_saldo in (0, b.valor_documento):
            return ""
        return fmt_num(b.valor_saldo)

    def recibo(self, y: float) -> float:
        b = self.b
        self._texto(MARGEM, y - 1, "RECIBO DO PAGADOR", "Helvetica-Bold", 7)
        y = self._cabecalho(y, fmt_linha(b.linha_digitavel))
        H, xq = self.H, MARGEM + LARGURA - 40
        larg = LARGURA - 40          # área à esquerda do QR Code
        self.campo(MARGEM, y, larg, H, "Beneficiário", b.beneficiario, tam=7)
        y += H
        w = larg / 4
        self.campo(MARGEM, y, w, H, "Agência / Código do Beneficiário", b.agencia_codigo)
        self.campo(MARGEM + w, y, w, H, "Nosso Número", b.nosso_numero)
        self.campo(MARGEM + 2 * w, y, w, H, "Nº do Documento", b.numero_documento)
        self.campo(MARGEM + 3 * w, y, w, H, "Vencimento", _fmt_data(b.vencimento), "R", 9, True)
        y += H
        self.campo(MARGEM, y, larg - w, H, "Pagador",
                   f"{b.pagador_nome}  -  CNPJ/CPF: {fmt_doc(b.pagador_doc)}", tam=7)
        self.campo(MARGEM + 3 * w, y, w, H, "(=) Valor do Documento", fmt_num(b.valor_documento), "R", 9, True)
        y += H
        self.campo(MARGEM, y, w, H, "Data do Documento", _fmt_data(b.data_documento))
        self.campo(MARGEM + w, y, w, H, "Carteira", b.carteira)
        self.campo(MARGEM + 2 * w, y, w, H, "NF-e / Parcela", f"{b.num_nf}  -  {b.parcela}")
        self.campo(MARGEM + 3 * w, y, w, H, "(=) Valor Cobrado", self._valor_cobrado(), "R")
        y += H
        topo_qr = y - 4 * H
        self.c.rect(xq * mm, self._y(y), 40 * mm, 4 * H * mm)
        if b.pix:
            self._qr(xq + 4.5, topo_qr + 1.5, 4 * H - 6.5)
            self._texto(xq, y - 1.4, "Pague com Pix", "Helvetica-Bold", 7, "C", 40)
        else:
            self._texto(xq, topo_qr + 2 * H, "(sem QR Code Pix)", tam=6, alinh="C", larg=40)
        self._texto(MARGEM + LARGURA - 60, y + 3, "Autenticação mecânica", tam=6, alinh="R", larg=60)
        return y + 5

    def _qr(self, x: float, y_topo: float, lado: float):
        w = QrCodeWidget(self.b.pix, barLevel="M")
        x0, y0, x1, y1 = w.getBounds()
        d = Drawing(lado * mm, lado * mm, transform=[lado * mm / (x1 - x0), 0, 0, lado * mm / (y1 - y0), 0, 0])
        d.add(w)
        renderPDF.draw(d, self.c, x * mm, self._y(y_topo + lado))

    def corte(self, y: float):
        c = self.c
        c.setDash(2, 2)
        c.line(MARGEM * mm, self._y(y), (MARGEM + LARGURA) * mm, self._y(y))
        c.setDash()
        self._texto(MARGEM, y - 1, "Corte na linha pontilhada", tam=6, alinh="R", larg=LARGURA)

    def ficha(self, y: float) -> float:
        b, H, D = self.b, self.H, self.DIR
        esq = LARGURA - D
        xd = MARGEM + esq
        y = self._cabecalho(y)
        self.campo(MARGEM, y, esq, H, "Local de Pagamento", self.local_pagamento, tam=7.5)
        self.campo(xd, y, D, H, "Vencimento", _fmt_data(b.vencimento), "R", 10, True)
        y += H
        self.campo(MARGEM, y, esq, H, "Beneficiário", b.beneficiario, tam=7)
        self.campo(xd, y, D, H, "Agência / Código do Beneficiário", b.agencia_codigo, "R")
        y += H
        larguras = [28, esq - 28 - 18 - 14 - 28, 18, 14, 28]
        valores = [("Data do Documento", _fmt_data(b.data_documento)), ("Nº do Documento", b.numero_documento),
                   ("Espécie Doc.", "DM"), ("Aceite", b.aceite),
                   ("Data Processamento", f"{date.today():%d/%m/%Y}")]
        x = MARGEM
        for w, (rot, val) in zip(larguras, valores):
            self.campo(x, y, w, H, rot, val)
            x += w
        self.campo(xd, y, D, H, "Nosso Número", b.nosso_numero, "R")
        y += H
        larguras = [28, 28, 18, esq - 28 - 28 - 18 - 36, 36]
        valores = [("Uso do Banco", ""), ("Carteira", b.carteira), ("Espécie", "R$"), ("Quantidade", ""),
                   ("Valor", "")]
        x = MARGEM
        for w, (rot, val) in zip(larguras, valores):
            self.campo(x, y, w, H, rot, val)
            x += w
        self.campo(xd, y, D, H, "(=) Valor do Documento", fmt_num(b.valor_documento), "R", 10, True)
        y += H
        alt_instr = 5 * H
        self.c.rect(MARGEM * mm, self._y(y + alt_instr), esq * mm, alt_instr * mm)
        self._texto(MARGEM + 0.7, y + 2.0, "Instruções (texto de responsabilidade do beneficiário)", tam=6)
        for i, linha in enumerate(self._instrucoes()):
            txt, t = self._ajustar(linha, esq - 2, "Helvetica", 8)
            self._texto(MARGEM + 1, y + 6 + i * 4, txt, tam=t)
        for i, rot in enumerate(["(-) Desconto / Abatimento", "(-) Outras Deduções", "(+) Mora / Multa",
                                 "(+) Outros Acréscimos", "(=) Valor Cobrado"]):
            self.campo(xd, y + i * H, D, H, rot, self._valor_cobrado() if i == 4 else "", "R")
        y += alt_instr
        alt_pag = 17
        self.c.rect(MARGEM * mm, self._y(y + alt_pag), LARGURA * mm, alt_pag * mm)
        self._texto(MARGEM + 0.7, y + 2.0, "Pagador", tam=6)
        linhas = [f"{b.pagador_nome}  -  CNPJ/CPF: {fmt_doc(b.pagador_doc)}", b.pagador_endereco,
                  f"{b.pagador_bairro}  -  CEP: {b.pagador_cep}"]
        for i, linha in enumerate(linhas):
            txt, t = self._ajustar(linha, LARGURA - 3, "Helvetica-Bold" if i == 0 else "Helvetica", 8)
            self._texto(MARGEM + 1.5, y + 5.5 + i * 3.6, txt, "Helvetica-Bold" if i == 0 else "Helvetica", t)
        self._texto(MARGEM + 1, y + alt_pag - 1, "Sacador/Avalista:", tam=6)
        y += alt_pag
        self._texto(MARGEM + LARGURA - 80, y + 2.6, "Autenticação mecânica - FICHA DE COMPENSAÇÃO",
                    "Helvetica-Bold", 6, "R", 80)
        self._barras(MARGEM + 3, y + 4)
        return y + 4 + 13

    def _barras(self, x: float, y_topo: float):
        # padrão FEBRABAN: intercalado 2 de 5, barra fina ~0,254 mm, razão 1:3, 13 mm de altura (≈103 mm)
        cb = I2of5(self.b.codigo_barras, barWidth=0.254 * mm, ratio=3, checksum=0, bearers=0, quiet=0,
                   barHeight=13 * mm, humanReadable=0)
        cb.drawOn(self.c, x * mm, self._y(y_topo + 13))

    def marca(self):
        if not self.b.liquidado:
            return
        c = self.c
        c.saveState()
        c.setFillGray(0.85)
        c.setFont("Helvetica-Bold", 40)
        c.translate(105 * mm, 150 * mm)
        c.rotate(30)
        c.drawCentredString(0, 0, "TÍTULO LIQUIDADO")
        c.restoreState()

    def desenhar(self, c: canvas.Canvas) -> int:
        self.c = c
        c.setLineWidth(0.5)
        self.marca()
        self.recibo(MARGEM + 3)
        alt_ficha = 10 + 4 * self.H + 5 * self.H + 17 + 17
        topo = 297 - MARGEM - alt_ficha
        self.corte(topo - 7)
        self.ficha(topo)
        c.showPage()
        return 1


def desenhar_boletos(c: canvas.Canvas, boletos: list[Boleto], cfg_boletos: dict | None = None) -> int:
    cfg_boletos = cfg_boletos or {}
    folhas = 0
    for b in boletos:
        folhas += BoletoRenderer(b, cfg_boletos.get("local_pagamento") or LOCAL_PAGAMENTO,
                                 cfg_boletos.get("instrucoes") or []).desenhar(c)
    return folhas
