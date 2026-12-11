"""Boletos: dígitos verificadores, validação dos títulos e desenho (dados fictícios)."""
import io
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

from danfe_app import boletos as bl  # noqa: E402
from danfe_app.danfe_pdf import gerar_danfe_unico  # noqa: E402

PIX_EXEMPLO_BCB = ("00020126580014br.gov.bcb.pix0136123e4567-e12b-12d1-a456-4266554400005204000053039865802BR"
                   "5913Fulano de Tal6008BRASILIA62070503***63041D3D")


def codigo_ficticio(banco="001", fator="1650", valor="0000012345", livre="0000002276617000104628517") -> str:
    sem_dv = banco + "9" + fator + valor + livre
    provisorio = sem_dv[:4] + "0" + sem_dv[4:]
    return sem_dv[:4] + str(bl.dv_codigo_barras(provisorio)) + sem_dv[4:]


def linha(**extra) -> dict:
    cb = codigo_ficticio()
    base = {"COD_BANCO": "001", "CARTEIRA": "17", "AGENCIA_COD_BENEFICIARIO": "1234-5 / 00001111-2",
            "NOSSO_NUMERO": "00000000000000000001", "VALOR_DOCTO": Decimal("123.45"), "VALOR_SALDO": Decimal("123.45"),
            "DATA_DOCTO": datetime(2026, 12, 1), "BENEFICIARIO": "EMPRESA TESTE LTDA", "CHAVE_SAIDA": "F00000001",
            "NUM_NF": 1, "NUMERO_DOCTO": "NE-004-1/1", "NOME_PAGADOR": "CLIENTE FICTICIO",
            "CNPJ_PAGADOR": "11222333000181", "ENDERECO_PAGADOR": "RUA A, 1", "BAIRRO_PAGADOR": "CENTRO - X/SP",
            "CEP_PAGADOR": "15000-000", "CHAVE_TITULO": "T00000001", "PARCELA": 1, "QTDE_PARCELAS": 1,
            "VENCIMENTO": None, "STATUS_TITULO": "A", "LINHA_DIGITAVEL": bl.linha_do_codigo(cb),
            "CODIGO_BARRAS": cb, "QR_COD_PIX": PIX_EXEMPLO_BCB, "ACEITE": "N"}
    base.update(extra)
    return base


def test_digitos_conhecidos():
    assert [bl.dv_banco(b) for b in ("001", "237", "341")] == ["9", "2", "7"]
    assert bl.dv_modulo10("001900000") == 9
    assert bl.pix_valido(PIX_EXEMPLO_BCB)
    assert not bl.pix_valido(PIX_EXEMPLO_BCB[:-1] + "E")


def test_linha_digitavel_e_formatacao():
    cb = codigo_ficticio()
    ld = bl.linha_do_codigo(cb)
    assert len(ld) == 47 and ld[32] == cb[4] and ld[33:] == cb[5:19]
    assert bl.fmt_linha(ld).count(" ") == 4


def test_fator_vencimento_base_nova():
    assert bl.data_do_fator(1000, datetime(2025, 3, 1).date()) == datetime(2025, 2, 22).date()


def test_boleto_valido():
    b = bl.montar_boleto(linha())
    assert b.cod_banco == "001" and b.valor_documento == Decimal("123.45") and b.pix and not b.avisos


@pytest.mark.parametrize("extra, codigo", [
    ({"CODIGO_BARRAS": None}, "BOLETO_SEM_CODIGO"),
    ({"CODIGO_BARRAS": "123"}, "BOLETO_INVALIDO"),
    ({"CODIGO_BARRAS": codigo_ficticio()[:4] + "0" + codigo_ficticio()[5:]}, "BOLETO_INVALIDO"),
    ({"COD_BANCO": "237"}, "BOLETO_INVALIDO"),
    ({"LINHA_DIGITAVEL": "0" * 47}, "BOLETO_INVALIDO"),
])
def test_boleto_invalido(extra, codigo):  # o DV geral nunca é 0, então trocar por 0 sempre invalida
    with pytest.raises(bl.ErroBoleto) as e:
        bl.montar_boleto(linha(**extra))
    assert e.value.codigo == codigo


def test_avisos_valor_pix_e_liquidado():
    b = bl.montar_boleto(linha(VALOR_DOCTO=Decimal("99.00"), QR_COD_PIX="000201xx6304ABCD", STATUS_TITULO="L"))
    assert b.liquidado and not b.pix
    assert any("valor" in a for a in b.avisos) and any("Pix" in a for a in b.avisos)


def test_montar_boletos_agrupa_e_reporta():
    linhas = [linha(), linha(CHAVE_TITULO="T2", PARCELA=2, QTDE_PARCELAS=2),
              linha(CHAVE_SAIDA="F2", CHAVE_TITULO="T3", CODIGO_BARRAS=""),
              linha(CHAVE_SAIDA="F3", CHAVE_TITULO="T4", STATUS_TITULO="C"),
              linha(CHAVE_SAIDA="F4", CHAVE_TITULO=None)]
    res = bl.montar_boletos(linhas)
    assert len(res.por_saida["F00000001"]) == 2
    assert res.erros == []  # sem código de barras = Pix/depósito: não é erro, a nota sai sem boleto
    assert res.sem_boleto == ["NF 1 parcela 1/1"] and "F2" not in res.por_saida
    assert len(res.ignorados) == 1 and "F4" not in res.por_saida


def test_pdf_intercala_danfe_e_boletos(tmp_path):
    xml = (RAIZ / "exemplos" / "nota_exemplo_homologacao.xml").read_bytes()
    b = bl.montar_boleto(linha())
    so_danfe = gerar_danfe_unico([(xml, None)], tmp_path / "a.pdf", "t")
    com_boletos = gerar_danfe_unico([(xml, None, [b, b]), (xml, None, [])], tmp_path / "b.pdf", "t")
    assert com_boletos == 2 * so_danfe + 2
    assert (tmp_path / "b.pdf").read_bytes().startswith(b"%PDF")


def test_desenho_boleto_sem_pix():
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    assert bl.desenhar_boletos(c, [bl.montar_boleto(linha(QR_COD_PIX=None))], {"instrucoes": ["Teste"]}) == 1
    c.save()
