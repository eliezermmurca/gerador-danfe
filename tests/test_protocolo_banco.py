"""Protocolo de autorização lido do banco do ERP (dados fictícios) e consulta da carga."""
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

from danfe_app import fonte_sql  # noqa: E402

CHAVE = "35261211222333000181550040000000011000000010"
NFE = (f'<NFe xmlns="http://www.portalfiscal.inf.br/nfe"><infNFe Id="NFe{CHAVE}" versao="4.00"><ide><mod>55</mod>'
       '</ide></infNFe><Signature xmlns="http://www.w3.org/2000/09/xmldsig#"><SignedInfo><Reference>'
       '<DigestValue>abc123=</DigestValue></Reference></SignedInfo></Signature></NFe>').encode()


def prot(chave=CHAVE, cstat="100", dig="abc123="):
    return (f'<protNFe xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00"><infProt><tpAmb>1</tpAmb>'
            f'<chNFe>{chave}</chNFe><dhRecbto>2026-12-01T10:00:00-03:00</dhRecbto><nProt>135260000000001</nProt>'
            f'<digVal>{dig}</digVal><cStat>{cstat}</cStat><xMotivo>Autorizado o uso da NF-e</xMotivo>'
            '</infProt></protNFe>')


def test_monta_nfeproc_com_protocolo_do_banco():
    xml, motivo = fonte_sql.anexar_protocolo(NFE, prot(), CHAVE)
    assert motivo == "" and xml.count(b"<nfeProc") == 1 and b"<nProt>135260000000001</nProt>" in xml
    assert b"<?xml version='1.0'" not in xml


def test_recusa_protocolo_inconsistente():
    assert fonte_sql.anexar_protocolo(NFE, None, CHAVE)[0] is None
    assert "outra chave" in fonte_sql.anexar_protocolo(NFE, prot(chave="3" * 44), CHAVE)[1]
    assert "cStat 110" in fonte_sql.anexar_protocolo(NFE, prot(cstat="110"), CHAVE)[1]
    assert "digVal" in fonte_sql.anexar_protocolo(NFE, prot(dig="outro="), CHAVE)[1]
    assert "ilegível" in fonte_sql.anexar_protocolo(NFE, "<protNFe>", CHAVE)[1]


class _Cursor:
    def __init__(self, cols, linhas):
        self.description = [(c,) for c in cols]
        self._linhas = linhas

    def execute(self, *_):
        return self

    def fetchall(self):
        return self._linhas


class _Cn:
    def __init__(self, cur):
        self._cur = cur

    def cursor(self):
        return self._cur


def _conexao(cols, linhas):
    c = fonte_sql.ConexaoSql.__new__(fonte_sql.ConexaoSql)
    c.cfg = {"consulta_carga": fonte_sql.CONSULTA_CARGA_PADRAO}
    c.cn = _Cn(_Cursor(cols, linhas))
    return c


def test_buscar_carga_com_protocolo_e_cancelamento():
    cols = ["XML", "PROT_NFE", "CANC_CSTAT", "STATUS_NFE", "CHAVE_FATO"]
    notas, linhas, inval = _conexao(cols, [(NFE.decode(), prot(), "135 ", "A", "F1       ")]).buscar_carga("1")
    n = notas[0]
    assert (linhas, inval, n.chave, n.chave_fato, n.cancelada, n.protocolo_banco) == (1, 0, CHAVE, "F1", True, True)


def test_buscar_carga_consulta_antiga_continua_funcionando():
    notas, _, _ = _conexao(["XML"], [(NFE.decode(),)]).buscar_carga("1")
    assert not notas[0].protocolo_banco and "PROT_NFE" in notas[0].motivo_sem_protocolo


def test_desligar_protocolo_do_banco():
    cols = ["XML", "PROT_NFE"]
    notas, _, _ = _conexao(cols, [(NFE.decode(), prot())]).buscar_carga("1", usar_protocolo_do_banco=False)
    assert not notas[0].protocolo_banco


def test_consulta_padrao_v11_e_reconhecida():
    assert fonte_sql.mesma_consulta(fonte_sql.CONSULTA_CARGA_V11, "  " + fonte_sql.CONSULTA_CARGA_V11.lower())


def test_consultar_aceita_somente_select():
    c = _conexao(["A"], [(1,)])
    assert c.consultar("SELECT 1 AS A", ()) == [{"A": 1}]
    try:
        c.consultar("UPDATE x SET y = 1", ())
    except RuntimeError:
        return
    raise AssertionError("deveria recusar")
