"""Impressão por número de NF e por data de entrega (dados fictícios, sem banco)."""
import sys
from datetime import date
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

from danfe_app import boletos, fonte_sql, servico  # noqa: E402


def test_ler_data():
    assert servico.ler_data("01/12/2026") == date(2026, 12, 1)
    assert servico.ler_data("1-12-26") == date(2026, 12, 1)
    with pytest.raises(ValueError):
        servico.ler_data("31/02/2026")
    with pytest.raises(ValueError):
        servico.ler_data("amanhã")


def test_nomes_dos_pdfs():
    assert servico.nomes_por_nf([123]) == ("NF 123", "NF_123")
    assert servico.nomes_por_nf([1, 2, 3, 4])[1] == "NF_1_e_mais_3"
    t, a = servico.nomes_por_entrega(date(2026, 12, 1), date(2026, 12, 5), parcial=False)
    assert (t, a) == ("Entrega 01/12/2026 a 05/12/2026", "ENTREGA_20261201_a_20261205")
    assert servico.nome_do_pdf(a + "_INCOMPLETA") == "Entrega 01/12/2026 a 05/12/2026 (INCOMPLETA)"
    assert servico.nome_do_pdf("CARGA_1234") == "Carga 1234"
    assert servico.nome_do_pdf("NF_123") == "NF 123"
    assert "(seleção)" in servico.nome_do_pdf(servico.nomes_por_entrega(date(2026, 12, 1), date(2026, 12, 1), True)[1])


def test_consultas_com_marcas():
    sql = fonte_sql.com_marcas(fonte_sql.CONSULTA_LISTA_POR_NF, 3)
    assert "S.Num_docto IN (?, ?, ?)" in sql and "{" not in sql
    bol = boletos.consulta_boletos_por_saidas(2)
    assert "s.Chave_fato IN (?, ?)" in bol and "Num_carga = ?" not in bol


class _Cursor:
    def __init__(self, linhas):
        self.description = [("XML",), ("PROT_NFE",), ("CHAVE_FATO",)]
        self._linhas = linhas

    def fetchall(self):
        return self._linhas


def test_mesma_nota_rejeitada_e_autorizada_fica_a_autorizada(monkeypatch):
    chave = "3" * 44
    xml = f'<NFe xmlns="http://www.portalfiscal.inf.br/nfe"><infNFe Id="NFe{chave}"/></NFe>'
    monkeypatch.setattr(fonte_sql, "anexar_protocolo",
                        lambda x, prot, ch: (x + b"<!--proc-->", "") if prot else (None, "sem protocolo"))
    con = fonte_sql.ConexaoSql.__new__(fonte_sql.ConexaoSql)
    notas, linhas, _ = con._ler_notas(_Cursor([(xml, None, "F1"), (xml, "<protNFe/>", "F1")]), True)
    assert linhas == 2 and len(notas) == 1 and notas[0].protocolo_banco
