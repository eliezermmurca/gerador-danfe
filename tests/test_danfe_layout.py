"""Leiaute do DANFE: texto do produto, quebra de linha, IPI/IS e dados adicionais (dados fictícios)."""
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

from reportlab.lib.units import mm  # noqa: E402
from reportlab.pdfbase.pdfmetrics import stringWidth  # noqa: E402

from danfe_app import danfe_pdf as dp  # noqa: E402

XML = (RAIZ / "exemplos" / "nota_exemplo_homologacao.xml").read_bytes()


def test_limpa_marcacao_cbenef_do_erp():
    assert dp.limpar_texto_produto("CORACAO CONGELADO 1 KG [*CBENEFADIC*]cBenef:SP020450|cBenef:[*#CBENEFADIC*]") \
        == "CORACAO CONGELADO 1 KG"
    assert dp.limpar_texto_produto("cBenef:SP020450|cBenef:[*DT_PRD*]Qtde_aux=10 [*DT_PRD_FIM*]") == ""
    assert dp.limpar_texto_produto("LOTE 12 VALIDADE 30 DIAS") == "LOTE 12 VALIDADE 30 DIAS"


def test_quebra_palavra_maior_que_a_coluna():
    larg = 30 * mm
    linhas = dp.quebrar_texto("A" * 80 + " FIM", "Helvetica", 6, larg)
    assert len(linhas) > 1 and all(stringWidth(ln, "Helvetica", 6) <= larg for ln in linhas)
    assert "".join(linhas).replace(" ", "") == "A" * 80 + "FIM"


def test_ipi_e_is_sempre_visiveis():
    nf = dp.ler_nfe(XML)
    rotulos = [t.rotulo for t in nf.itens[0].tributos]
    assert "IPI" in rotulos and "IS" in rotulos
    dp.EXIBIR_IPI_IS_SEMPRE["ativo"] = False
    try:
        rotulos = [t.rotulo for t in dp.ler_nfe(XML).itens[0].tributos]
    finally:
        dp.EXIBIR_IPI_IS_SEMPRE["ativo"] = True
    assert "IS" not in rotulos


def test_cbenef_legivel_na_linha_de_classificacao():
    xml = XML.replace(b"</NCM>", b"</NCM><cBenef>SP000001</cBenef>", 1)
    assert "cBenef: SP000001" in dp.ler_nfe(xml).itens[0].classificacao


def test_inf_ad_fisco_vai_para_informacoes_complementares(tmp_path, monkeypatch):
    nf = dp.ler_nfe(XML)
    nf.d["infAdFisco"], nf.d["infCpl"] = "TEXTO DO FISCO", "TEXTO DO CONTRIBUINTE"
    caixas = {}
    monkeypatch.setattr(dp.DanfeRenderer, "caixa_texto",
                        lambda self, x, y, w, h, rot, txt, tam=6.5: caixas.__setitem__(rot, txt))
    monkeypatch.setattr(dp.DanfeRenderer, "titulo", lambda self, y, txt: y + 3)
    r = dp.DanfeRenderer(nf)
    r.c = None
    r.adicionais()
    assert caixas["INFORMAÇÕES COMPLEMENTARES"] == "TEXTO DO FISCO\nTEXTO DO CONTRIBUINTE"
    assert caixas["RESERVADO AO FISCO"] == ""


def test_informacoes_complementares_longas_continuam_na_folha_seguinte(tmp_path):
    from reportlab.pdfgen import canvas
    nf = dp.ler_nfe(XML)
    nf.d["infCpl"] = "TEXTO LONGO DE INFORMACOES COMPLEMENTARES. " * 120
    r = dp.DanfeRenderer(nf)
    c = canvas.Canvas(str(tmp_path / "c.pdf"), pagesize=dp.A4)
    assert r.desenhar(c) == 2  # nada é cortado: o excedente vai para uma folha de continuação
    texto = "\n".join(r._continuacoes())
    assert texto.split()[-1] == "COMPLEMENTARES."


def test_fonte_e_tamanhos_minimos_do_moc():
    assert dp.DanfeRenderer.FN.startswith("Times")  # MOC 2.7
    assert dp.DanfeRenderer.TAM_MIN >= 6 and dp.DanfeRenderer.TAM_ROTULO >= 6 and dp.FONTE_ITEM >= 6


def test_pdf_com_margem_menor(tmp_path):
    dp.gerar_danfe(XML, tmp_path / "d.pdf")
    assert (tmp_path / "d.pdf").stat().st_size > 1000
