"""Geração do PDF do DANFE (NF-e modelo 55, retrato A4) a partir do XML.

Leiaute conforme NT 2026.010 (DANFE da Reforma Tributária, v1.10):
- CRT no quadro do emitente;
- quadros "Total dos Produtos e Total da Nota", "Total do ICMS/IPI" e "Total do IBS/CBS/IS";
- por item: NCM e cClassTrib abaixo da descrição; bases de cálculo, alíquotas e valores de
  ICMS, IBS UF, IBS Município, CBS, IS e IPI (alíquota efetiva quando houver gRed/gCompraGov).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

from lxml import etree
from reportlab.graphics.barcode.code128 import Code128
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

NS = {"n": "http://www.portalfiscal.inf.br/nfe"}

# MOC 2.1.10 (modFrete, NT 2018.005); exemplo de impressão do manual: "0 - Remetente"
MOD_FRETE = {
    "0": "0 - Remetente", "1": "1 - Destinatário", "2": "2 - Terceiros",
    "3": "3 - Próprio Remetente", "4": "4 - Próprio Destinatário", "9": "9 - Sem Transporte",
}


# padrões (regex) removidos da descrição (xProd) e das informações adicionais do produto; ajustável pelo config
FILTROS_INF_AD_PROD: list[str] = [r"\[\*DT_PRD\*\].*?\[\*DT_PRD_FIM\*\]"]
# marcações internas do ERP sempre removidas do texto do produto: o código de benefício fiscal
# ([*CBENEFADIC*]cBenef:SP020450|cBenef:[*#CBENEFADIC*]) é impresso de forma legível a partir da tag
# <cBenef>, na linha de classificação do item
FILTROS_ERP: list[str] = [r"\[\*CBENEFADIC\*\].*?\[\*#CBENEFADIC\*\]", r"(?:\|?cBenef:[A-Za-z0-9]*)+"]
# NT 2026.010: IS e IPI ficam visíveis em todos os itens (vazios quando o XML não traz o grupo); ajustável
EXIBIR_IPI_IS_SEMPRE = {"ativo": True}
MARGEM_IMPRESSAO = {"mm": 4.0}  # margem real da folha (MOC: de 0,2 a 0,8 cm em cada lado)

# coluna extra ao lado da quantidade, lida de infAdProd (ex.: caixas "Qtde_aux=10"); ajustável pelo config
QTDE_AUX = {"ativo": True, "rotulo": "QTDE CX", "regex": r"Qtde_aux\s*=\s*([0-9.,]+)"}

CRT_DESC = {"1": "1 - Simples Nacional", "2": "2 - Simples Nacional - excesso sublimite",
            "3": "3 - Regime Normal", "4": "4 - Simples Nacional - MEI"}


def configurar(cfg: dict) -> None:
    """Aplica as opções do config.json que afetam o desenho."""
    if cfg.get("remover_do_texto_produto") is not None:
        FILTROS_INF_AD_PROD[:] = cfg["remover_do_texto_produto"]
    if isinstance(cfg.get("coluna_qtde_aux"), dict):
        QTDE_AUX.update(cfg["coluna_qtde_aux"])
    if "exibir_ipi_is_sempre" in cfg:
        EXIBIR_IPI_IS_SEMPRE["ativo"] = bool(cfg["exibir_ipi_is_sempre"])
    if cfg.get("margem_folha_mm") is not None:
        MARGEM_IMPRESSAO["mm"] = min(8.0, max(2.0, float(cfg["margem_folha_mm"])))
    fonte = str(cfg.get("fonte_danfe") or "times").lower()
    DanfeRenderer.FN, DanfeRenderer.FB, DanfeRenderer.FI = FONTES.get(fonte, FONTES["times"])


def quebrar_texto(texto: str, fonte: str, tam: float, larg_pt: float) -> list[str]:
    """Quebra por palavras e, se uma palavra sozinha não couber, também no meio dela:
    nenhuma linha passa da largura da coluna."""
    linhas = []
    for ln in simpleSplit(texto, fonte, tam, larg_pt) or [""]:
        while stringWidth(ln, fonte, tam) > larg_pt and len(ln) > 1:
            corte = len(ln) - 1
            while corte > 1 and stringWidth(ln[:corte], fonte, tam) > larg_pt:
                corte -= 1
            linhas.append(ln[:corte])
            ln = ln[corte:].lstrip()
        linhas.append(ln)
    return linhas


def limpar_texto_produto(texto: str) -> str:
    for padrao in FILTROS_ERP + FILTROS_INF_AD_PROD:
        texto = re.sub(padrao, " ", texto, flags=re.S)
    return re.sub(r"[ \t]{2,}", " ", texto).strip(" |\t")


class ErroXml(Exception):
    pass


# ---------------------------------------------------------------- formatação
def _dec(v) -> Decimal | None:
    try:
        return Decimal(str(v).strip()) if v not in (None, "") else None
    except InvalidOperation:
        return None


def fmt_num(v, casas=2, vazio="") -> str:
    d = _dec(v)
    if d is None:
        return vazio
    s = f"{d:,.{casas}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def fmt_doc(v: str) -> str:
    v = "".join(c for c in (v or "") if c.isdigit())
    if len(v) == 14:
        return f"{v[:2]}.{v[2:5]}.{v[5:8]}/{v[8:12]}-{v[12:]}"
    if len(v) == 11:
        return f"{v[:3]}.{v[3:6]}.{v[6:9]}-{v[9:]}"
    return v


def fmt_cep(v: str) -> str:
    v = (v or "").strip()
    return f"{v[:5]}-{v[5:]}" if len(v) == 8 else v


def fmt_fone(v: str) -> str:
    v = (v or "").strip()
    if len(v) == 10:
        return f"({v[:2]}) {v[2:6]}-{v[6:]}"
    if len(v) == 11:
        return f"({v[:2]}) {v[2:7]}-{v[7:]}"
    return v


def fmt_aliq(v) -> str:
    """Alíquota com 2 casas (padrão da NT); usa até 4 se necessário para não perder precisão."""
    d = _dec(v)
    if d is None:
        return ""
    casas = 2
    while casas < 4 and d != round(d, casas):
        casas += 1
    return fmt_num(d, casas)


def fmt_data(v: str) -> str:
    v = (v or "").strip()
    return f"{v[8:10]}/{v[5:7]}/{v[0:4]}" if len(v) >= 10 else v


def fmt_hora(v: str) -> str:
    v = (v or "").strip()
    return v[11:19] if len(v) >= 19 else ""


def fmt_chave(ch: str) -> str:
    return " ".join(ch[i:i + 4] for i in range(0, len(ch), 4))


# --------------------------------------------------------------- leitura XML
@dataclass
class LinhaTributo:
    rotulo: str
    base: str = ""
    aliq: str = ""
    valor: str = ""


@dataclass
class Item:
    codigo: str
    descricao: str
    ncm: str
    cst: str
    cfop: str
    unidade: str
    qtd: str
    qtd_aux: str
    v_unit: str
    v_total: str
    classificacao: str
    tributos: list[LinhaTributo] = field(default_factory=list)


@dataclass
class NotaFiscal:
    chave: str
    d: dict = field(default_factory=dict)
    itens: list[Item] = field(default_factory=list)
    duplicatas: list[tuple[str, str, str]] = field(default_factory=list)
    protocolo: str = ""
    autorizada: bool = False

    @property
    def homologacao(self) -> bool:
        return self.d.get("tpAmb") == "2"


def _t(el, caminho: str) -> str:
    if el is None:
        return ""
    r = el.find(caminho, NS)
    return (r.text or "").strip() if r is not None and r.text else ""


def _f(el, caminho: str):
    return el.find(caminho, NS) if el is not None else None


def _aliq_rtc(grupo, tag_aliq: str) -> str:
    """Alíquota do IBS UF / IBS Mun / CBS: efetiva quando houver redução (gRed) — NT 2026.010 4.3."""
    if grupo is None:
        return ""
    if _f(grupo, "n:gRed") is not None and _t(grupo, "n:gRed/n:pAliqEfet"):
        return fmt_aliq(_t(grupo, "n:gRed/n:pAliqEfet"))
    return fmt_aliq(_t(grupo, f"n:{tag_aliq}"))


def _tributos_item(imp) -> tuple[list[LinhaTributo], str, str]:
    """Linhas de tributos do item + (CST IBS/CBS, cClassTrib)."""
    linhas: list[LinhaTributo] = []
    if imp is None:
        return linhas, "", ""
    # ICMS
    icms_grp = _f(imp, "n:ICMS")
    icms = icms_grp[0] if icms_grp is not None and len(icms_grp) else None
    if icms is not None and any(_t(icms, f"n:{k}") for k in ("vBC", "pICMS", "vICMS")):
        linhas.append(LinhaTributo("ICMS", fmt_num(_t(icms, "n:vBC")), fmt_aliq(_t(icms, "n:pICMS")),
                                   fmt_num(_t(icms, "n:vICMS"))))
    # IBS / CBS (grupo UB)
    ibscbs = _f(imp, "n:IBSCBS")
    cst_ibs, cclass = _t(ibscbs, "n:CST"), _t(ibscbs, "n:cClassTrib")
    g = _f(ibscbs, "n:gIBSCBS")
    if g is not None:
        base = fmt_num(_t(g, "n:vBC"))
        guf, gmun, gcbs = _f(g, "n:gIBSUF"), _f(g, "n:gIBSMun"), _f(g, "n:gCBS")
        gov = _f(g, "n:gCompraGov")
        a_uf, a_mun, a_cbs = _aliq_rtc(guf, "pIBSUF"), _aliq_rtc(gmun, "pIBSMun"), _aliq_rtc(gcbs, "pCBS")
        if gov is not None:  # compra governamental: alíquotas efetivas do grupo próprio
            a_uf = fmt_aliq(_t(gov, "n:pAliqIBSUF")) or a_uf
            a_mun = fmt_aliq(_t(gov, "n:pAliqIBSMun")) or a_mun
            a_cbs = fmt_aliq(_t(gov, "n:pAliqCBS")) or a_cbs
        linhas.append(LinhaTributo("IBS UF", base, a_uf, fmt_num(_t(guf, "n:vIBSUF"))))
        linhas.append(LinhaTributo("IBS MUN", base, a_mun, fmt_num(_t(gmun, "n:vIBSMun"))))
        linhas.append(LinhaTributo("CBS", base, a_cbs, fmt_num(_t(gcbs, "n:vCBS"))))
    # Monofásico (NT 2026.010 v1.10, item 4.4): base quantitativa e alíquota ad rem (sem %)
    mono = _f(ibscbs, "n:gIBSCBSMono")
    if mono is not None:
        pad, ret = _f(mono, "n:gMonoPadrao"), _f(mono, "n:gMonoReten")
        if pad is not None:
            q = fmt_num(_t(pad, "n:qBCMono"), 4)
            linhas.append(LinhaTributo("IBS MONO", q, fmt_num(_t(pad, "n:adRemIBS"), 4), fmt_num(_t(pad, "n:vIBSMono"))))
            linhas.append(LinhaTributo("CBS MONO", q, fmt_num(_t(pad, "n:adRemCBS"), 4), fmt_num(_t(pad, "n:vCBSMono"))))
        if ret is not None:
            q = fmt_num(_t(ret, "n:qBCMonoReten"), 4)
            linhas.append(LinhaTributo("IBS M.RET", q, fmt_num(_t(ret, "n:adRemIBSReten"), 4),
                                       fmt_num(_t(ret, "n:vIBSMonoReten"))))
            linhas.append(LinhaTributo("CBS M.RET", q, fmt_num(_t(ret, "n:adRemCBSReten"), 4),
                                       fmt_num(_t(ret, "n:vCBSMonoReten"))))
    # Imposto Seletivo (alíquota ad valorem pIS ou específica pISEspec)
    is_ = _f(imp, "n:IS")
    if is_ is not None:
        aliq = fmt_aliq(_t(is_, "n:pIS"))
        if not aliq and _t(is_, "n:pISEspec"):
            aliq = fmt_num(_t(is_, "n:pISEspec"), 4) + (f"/{_t(is_, 'n:uTrib')}" if _t(is_, "n:uTrib") else "")
        linhas.append(LinhaTributo("IS", fmt_num(_t(is_, "n:vBCIS")), aliq, fmt_num(_t(is_, "n:vIS"))))
    elif EXIBIR_IPI_IS_SEMPRE["ativo"]:
        linhas.append(LinhaTributo("IS"))  # sem grupo IS no XML: linha visível e vazia (nada é inferido)
    # IPI: valores quando tributado (IPITrib); senão a linha fica visível e vazia
    ipi = _f(imp, "n:IPI/n:IPITrib")
    if ipi is not None:
        linhas.append(LinhaTributo("IPI", fmt_num(_t(ipi, "n:vBC")), fmt_aliq(_t(ipi, "n:pIPI")),
                                   fmt_num(_t(ipi, "n:vIPI"))))
    elif EXIBIR_IPI_IS_SEMPRE["ativo"]:
        linhas.append(LinhaTributo("IPI"))
    return linhas, cst_ibs, cclass


def _qtde_aux(texto: str) -> str:
    if not QTDE_AUX.get("ativo") or not texto:
        return ""
    m = re.search(QTDE_AUX.get("regex") or r"$^", texto, flags=re.I)
    if not m:
        return ""
    bruto = m.group(1).strip()
    d = _dec(bruto.replace(".", "").replace(",", ".") if "," in bruto else bruto)
    if d is None:
        return bruto
    return fmt_num(d, 0 if d == d.to_integral_value() else 3)


def ler_nfe(xml: bytes) -> NotaFiscal:
    try:
        raiz = etree.fromstring(xml)
    except etree.XMLSyntaxError as e:
        raise ErroXml(f"XML mal formado: {e}") from e
    inf = raiz if raiz.tag == f"{{{NS['n']}}}infNFe" else raiz.find(".//n:infNFe", NS)
    if inf is None:
        raise ErroXml("o arquivo não contém uma NF-e (infNFe não encontrado)")

    nf = NotaFiscal(chave=(inf.get("Id") or "")[3:])
    ide, emit, dest = inf.find("n:ide", NS), inf.find("n:emit", NS), inf.find("n:dest", NS)
    total = inf.find("n:total", NS)
    tot = _f(total, "n:ICMSTot")
    transp, adic = inf.find("n:transp", NS), inf.find("n:infAdic", NS)
    ee = emit.find("n:enderEmit", NS) if emit is not None else None
    ed = dest.find("n:enderDest", NS) if dest is not None else None
    tr = transp.find("n:transporta", NS) if transp is not None else None
    vei = transp.find("n:veicTransp", NS) if transp is not None else None

    d = nf.d
    for k in ("nNF", "serie", "natOp", "tpNF", "tpAmb", "tpEmis", "mod"):
        d[k] = _t(ide, f"n:{k}")
    d["dhEmi"] = _t(ide, "n:dhEmi") or _t(ide, "n:dEmi")
    d["dhSaiEnt"] = _t(ide, "n:dhSaiEnt") or _t(ide, "n:dSaiEnt")

    d["emit_nome"] = _t(emit, "n:xNome")
    d["emit_fant"] = _t(emit, "n:xFant")
    d["emit_doc"] = _t(emit, "n:CNPJ") or _t(emit, "n:CPF")
    d["emit_ie"], d["emit_iest"] = _t(emit, "n:IE"), _t(emit, "n:IEST")
    d["emit_crt"] = CRT_DESC.get(_t(emit, "n:CRT"), _t(emit, "n:CRT"))
    end = f"{_t(ee, 'n:xLgr')}, {_t(ee, 'n:nro')}"
    if _t(ee, "n:xCpl"):
        end += f" - {_t(ee, 'n:xCpl')}"
    d["emit_end1"] = end
    d["emit_end2"] = f"{_t(ee, 'n:xBairro')} - CEP {fmt_cep(_t(ee, 'n:CEP'))}"
    d["emit_end3"] = f"{_t(ee, 'n:xMun')} - {_t(ee, 'n:UF')}" + \
        (f"   Fone: {fmt_fone(_t(ee, 'n:fone'))}" if _t(ee, "n:fone") else "")

    d["dest_nome"] = _t(dest, "n:xNome")
    d["dest_doc"] = _t(dest, "n:CNPJ") or _t(dest, "n:CPF") or _t(dest, "n:idEstrangeiro")
    d["dest_ie"] = _t(dest, "n:IE")
    end = f"{_t(ed, 'n:xLgr')}, {_t(ed, 'n:nro')}" if ed is not None else ""
    if _t(ed, "n:xCpl"):
        end += f" - {_t(ed, 'n:xCpl')}"
    d["dest_end"] = end
    d["dest_bairro"], d["dest_cep"] = _t(ed, "n:xBairro"), fmt_cep(_t(ed, "n:CEP"))
    d["dest_mun"], d["dest_uf"], d["dest_fone"] = _t(ed, "n:xMun"), _t(ed, "n:UF"), fmt_fone(_t(ed, "n:fone"))

    for k in ("vBC", "vICMS", "vBCST", "vST", "vProd", "vFrete", "vSeg", "vDesc", "vOutro", "vIPI", "vNF",
              "vTotTrib", "vII", "vFCP", "vFCPST", "vFCPUFDest", "vICMSUFDest", "qBCMono", "vICMSMono",
              "qBCMonoReten", "vICMSMonoReten"):
        d[k] = _t(tot, f"n:{k}")
    # Totais IBS/CBS/IS (W34..W59b) e vNFTot
    ibst = _f(total, "n:IBSCBSTot")
    d["tem_rtc"] = ibst is not None or _f(total, "n:ISTot") is not None
    d["vIBSUF"] = _t(ibst, "n:gIBS/n:gIBSUF/n:vIBSUF")
    d["vIBSMun"] = _t(ibst, "n:gIBS/n:gIBSMun/n:vIBSMun")
    d["vCBS"] = _t(ibst, "n:gCBS/n:vCBS")
    d["vIS"] = _t(total, "n:ISTot/n:vIS")
    mono = _f(ibst, "n:gMono")
    d["tem_mono"] = mono is not None
    for k in ("vIBSMono", "vCBSMono", "vIBSMonoReten", "vCBSMonoReten"):
        d[k] = _t(mono, f"n:{k}")
    # NT 2026.010 v1.10 (4.11): a partir das NF-e emitidas em 2027, o total impresso é vNFTot quando informado
    d["vNFTot"] = _t(total, "n:vNFTot")
    d["vNF_impresso"] = d["vNFTot"] if d["vNFTot"] and d["dhEmi"][:4] >= "2027" else d["vNF"]

    d["mod_frete"] = MOD_FRETE.get(_t(transp, "n:modFrete"), _t(transp, "n:modFrete"))
    d["transp_nome"] = _t(tr, "n:xNome")
    d["transp_doc"] = _t(tr, "n:CNPJ") or _t(tr, "n:CPF")
    d["transp_ie"], d["transp_end"] = _t(tr, "n:IE"), _t(tr, "n:xEnder")
    d["transp_mun"], d["transp_uf"] = _t(tr, "n:xMun"), _t(tr, "n:UF")
    d["placa"], d["placa_uf"], d["rntc"] = _t(vei, "n:placa"), _t(vei, "n:UF"), _t(vei, "n:RNTC")
    vols = transp.findall("n:vol", NS) if transp is not None else []
    soma = lambda tag, casas: fmt_num(sum((_dec(_t(v, tag)) or 0) for v in vols), casas) \
        if any(_t(v, tag) for v in vols) else ""  # noqa: E731
    d["qVol"], d["pesoB"], d["pesoL"] = soma("n:qVol", 0), soma("n:pesoB", 3), soma("n:pesoL", 3)
    d["esp"] = _t(vols[0], "n:esp") if vols else ""
    d["marca"] = _t(vols[0], "n:marca") if vols else ""
    d["nVol"] = _t(vols[0], "n:nVol") if vols else ""

    d["infCpl"] = _t(adic, "n:infCpl")
    d["infAdFisco"] = _t(adic, "n:infAdFisco")

    cobr = inf.find("n:cobr", NS)
    if cobr is not None:
        fat = cobr.find("n:fat", NS)
        d["fat"] = (_t(fat, "n:nFat"), _t(fat, "n:vOrig"), _t(fat, "n:vDesc"), _t(fat, "n:vLiq"))
        for dup in cobr.findall("n:dup", NS):
            nf.duplicatas.append((_t(dup, "n:nDup"), fmt_data(_t(dup, "n:dVenc")), fmt_num(_t(dup, "n:vDup"))))

    for det in inf.findall("n:det", NS):
        p, imp = det.find("n:prod", NS), det.find("n:imposto", NS)
        icms_grp = _f(imp, "n:ICMS")
        icms = icms_grp[0] if icms_grp is not None and len(icms_grp) else None
        cst = (_t(icms, "n:orig") + (_t(icms, "n:CST") or _t(icms, "n:CSOSN"))) if icms is not None else ""
        inf_ad_bruto = _t(det, "n:infAdProd")
        inf_ad = limpar_texto_produto(inf_ad_bruto)
        desc = limpar_texto_produto(_t(p, "n:xProd")) + (("\n" + inf_ad) if inf_ad else "")
        tributos, cst_ibs, cclass = _tributos_item(imp)
        partes = []  # o NCM vai na coluna do código (MOC 2.2: "Código do Produto" com "NCM/SH")
        if cclass:
            partes.append(f"cClassTrib: {cclass}")
        if cst_ibs:
            partes.append(f"CST IBS/CBS: {cst_ibs}")
        if _t(p, "n:cBenef"):
            partes.append(f"cBenef: {_t(p, 'n:cBenef')}")
        nf.itens.append(Item(
            codigo=_t(p, "n:cProd"), descricao=desc, ncm=_t(p, "n:NCM"), cst=cst,
            cfop=_t(p, "n:CFOP"), unidade=_t(p, "n:uCom"),
            qtd=fmt_num(_t(p, "n:qCom"), 4), qtd_aux=_qtde_aux(inf_ad_bruto),
            v_unit=fmt_num(_t(p, "n:vUnCom"), 4), v_total=fmt_num(_t(p, "n:vProd")),
            classificacao=" | ".join(partes), tributos=tributos,
        ))

    prot = raiz.find(".//n:protNFe/n:infProt", NS)
    if prot is not None:
        nf.autorizada = _t(prot, "n:cStat") in ("100", "150")
        dh = _t(prot, "n:dhRecbto")
        nf.protocolo = f"{_t(prot, 'n:nProt')} - {fmt_data(dh)} {fmt_hora(dh)}".strip(" -")
    return nf


# ------------------------------------------------------------------ desenho
LARG_PAG, ALT_PAG = A4
MARGEM = 7  # mm
LARGURA = 210 - 2 * MARGEM  # 196 mm
LIMITE_INF = 297 - MARGEM
ALT_ADIC = 31  # título + quadro de dados adicionais
ALT_CAMPO = 7
LARG_INF_CPL = 128  # o restante (68 mm) é o quadro Reservado ao Fisco
ALT_CONT = LIMITE_INF - (MARGEM + 46 + 3)  # Informações Complementares nas folhas de continuação


def _colunas() -> list[tuple[str, float, str, str]]:
    """(rótulo, largura mm, alinhamento, atributo). Total = 196 mm."""
    aux = bool(QTDE_AUX.get("ativo"))
    desc = 46 if aux else 56
    cols = [("CÓDIGO / NCM", 14, "L", "codigo"), ("DESCRIÇÃO DO PRODUTO / SERVIÇO", desc, "L", "descricao"),
            ("O/CST", 8, "C", "cst"), ("CFOP", 8, "C", "cfop"), ("UN", 7, "C", "unidade"),
            ("QUANT.", 15, "R", "qtd")]
    if aux:
        cols.append((QTDE_AUX.get("rotulo") or "QTDE AUX", 10, "R", "qtd_aux"))
    cols += [("VALOR UNIT.", 15, "R", "v_unit"), ("VALOR TOTAL", 16, "R", "v_total"),
             ("TRIBUTO", 12, "L", "t_rotulo"), ("BASES DE CÁLCULO", 17, "R", "t_base"),
             ("ALÍQUOTAS (%)", 11, "R", "t_aliq"), ("VALOR DOS TRIBUTOS", 17, "R", "t_valor")]
    return cols


FONTE_ITEM = 6.5  # MOC 2.7.7: conteúdo dos itens com no mínimo 6 pontos
LINHA_ITEM = 2.6  # mm
# MOC 2.7: caracteres em Times New Roman ou Courier New (Times-Roman é a métrica equivalente do PDF)
FONTES = {"times": ("Times-Roman", "Times-Bold", "Times-Italic"),
          "helvetica": ("Helvetica", "Helvetica-Bold", "Helvetica-Oblique")}


class DanfeRenderer:
    FN, FB, FI = FONTES["times"]
    TAM_MIN = 6       # MOC 2.7.7 a 2.7.9: nenhum conteúdo abaixo de 6 pontos
    TAM_ROTULO = 6    # MOC 2.7.3: descritivo dos campos com no mínimo 6 pontos, em maiúsculas

    def __init__(self, nf: NotaFiscal, logo: str | Path | None = None, marca_dagua: str | None = None):
        self.nf = nf
        self.logo = Path(logo) if logo and Path(logo).exists() else None
        self.marca = marca_dagua
        if marca_dagua is None:
            if nf.homologacao:
                self.marca = "SEM VALOR FISCAL"
            elif not nf.protocolo:
                self.marca = "SEM PROTOCOLO DE AUTORIZAÇÃO"
        self.c: canvas.Canvas | None = None
        self.cols = _colunas()
        self.campos_icms = self._campos_icms()
        self.campos_rtc = self._campos_rtc()

    # ---- utilitários de coordenadas (y medido do topo, em mm)
    def _y(self, y: float) -> float:
        return ALT_PAG - y * mm

    def _texto(self, x, y, txt, fonte=None, tam=7, alinh="L", larg=None):
        c = self.c
        c.setFont(fonte or self.FN, tam)
        if alinh == "C" and larg:
            c.drawCentredString((x + larg / 2) * mm, self._y(y), txt)
        elif alinh == "R" and larg:
            c.drawRightString((x + larg) * mm, self._y(y), txt)
        else:
            c.drawString(x * mm, self._y(y), txt)

    def _ajustar(self, txt, larg_mm, fonte, tam, minimo=None):
        minimo = self.TAM_MIN if minimo is None else minimo
        while tam > minimo and stringWidth(txt, fonte, tam) > larg_mm * mm:
            tam -= 0.5
        while txt and stringWidth(txt, fonte, tam) > larg_mm * mm:
            txt = txt[:-2] + "…"
        return txt, tam

    def campo(self, x, y, w, h, rotulo, valor="", alinh="L", tam=8, negrito=False):
        c = self.c
        c.rect(x * mm, self._y(y + h), w * mm, h * mm)
        rot, trot = self._ajustar(rotulo, w - 1.2, self.FN, self.TAM_ROTULO, self.TAM_ROTULO - 1)
        self._texto(x + 0.7, y + 2.1, rot, tam=trot)
        if valor:
            fonte = self.FB if negrito else self.FN
            txt, t = self._ajustar(str(valor), w - 1.4, fonte, tam)
            self._texto(x + 0.7, y + h - 1.4, txt, fonte, t, alinh, w - 1.4)

    AVISO_CONTINUA = "(CONTINUA NA FOLHA SEGUINTE)"

    def _quebra_caixa(self, texto, w, h, tam=7.0) -> tuple[list[str], float, str]:
        """Linhas que cabem no quadro (reduzindo a fonte até o mínimo) e o texto que sobra.
        MOC 2.1.8: o que não couber continua na folha seguinte, nunca é cortado."""
        cabem = lambda t: int((h - 3.4) / (t * 0.42))  # noqa: E731
        while True:
            linhas = []
            for par in (texto or "").splitlines() or [""]:
                linhas += quebrar_texto(par, self.FN, tam, (w - 1.6) * mm)
            if len(linhas) <= cabem(tam) or tam <= self.TAM_MIN:
                break
            tam -= 0.5
        if len(linhas) <= cabem(tam):
            return linhas, tam, ""
        n = cabem(tam) - 1
        return linhas[:n] + [self.AVISO_CONTINUA], tam, "\n".join(linhas[n:])

    def caixa_texto(self, x, y, w, h, rotulo, texto, tam=7.0) -> str:
        """Desenha o quadro e devolve o texto que não coube (vazio se coube tudo)."""
        self.c.rect(x * mm, self._y(y + h), w * mm, h * mm)
        self._texto(x + 0.7, y + 2.1, rotulo, tam=self.TAM_ROTULO)
        linhas, tam, resto = self._quebra_caixa(texto, w, h, tam)
        for i, ln in enumerate(linhas):
            fonte = self.FB if ln == self.AVISO_CONTINUA else self.FN
            self._texto(x + 0.8, y + 3.4 + (i + 1) * tam * 0.42 - 0.4, ln, fonte, tam)
        return resto

    def titulo(self, y, txt) -> float:
        # MOC 2.7.1: descritivo do bloco em negrito e maiúsculas, mínimo 5 pontos
        self._texto(MARGEM, y + 2.5, txt.upper(), self.FB, 7)
        return y + 3

    def marca_dagua(self):
        if not self.marca:
            return
        c = self.c
        c.saveState()
        c.setFillColorRGB(0.82, 0.82, 0.82)
        c.translate(LARG_PAG / 2, ALT_PAG / 2)
        c.rotate(52)
        tam = 46 if len(self.marca) < 20 else 30
        c.setFont(self.FB, tam)
        c.drawCentredString(0, 0, self.marca)
        c.restoreState()

    def _grade(self, y, campos: list[tuple[str, str]], por_linha=6, destaque: str | None = None) -> float:
        """Desenha campos (rótulo, valor numérico) em linhas de até 'por_linha' caixas."""
        x = MARGEM
        for ini in range(0, len(campos), por_linha):
            linha = campos[ini:ini + por_linha]
            w = LARGURA / len(linha)
            for i, (rot, val) in enumerate(linha):
                self.campo(x + i * w, y, w, ALT_CAMPO, rot, val, "R", 8, rot == destaque)
            y += ALT_CAMPO
        return y

    # ---- blocos
    def canhoto(self, y) -> float:
        d, x = self.nf.d, MARGEM
        txt = (f"RECEBEMOS DE {d['emit_nome']} OS PRODUTOS E/OU SERVIÇOS CONSTANTES DA NOTA FISCAL "
               f"ELETRÔNICA INDICADA AO LADO. EMISSÃO: {fmt_data(d['dhEmi'])}  DEST./REM.: {d['dest_nome']}  "
               f"VALOR TOTAL: R$ {fmt_num(d['vNF_impresso'])}")
        self.c.rect(x * mm, self._y(y + 8.5), 160 * mm, 8.5 * mm)
        linhas = simpleSplit(txt, self.FN, 6, 158 * mm)[:3]
        for i, ln in enumerate(linhas):
            self._texto(x + 1, y + 2.6 + i * 2.5, ln, tam=6)
        self.campo(x, y + 8.5, 40, 8.5, "DATA DE RECEBIMENTO")
        self.campo(x + 40, y + 8.5, 120, 8.5, "IDENTIFICAÇÃO E ASSINATURA DO RECEBEDOR")
        self.c.rect((x + 160) * mm, self._y(y + 17), 36 * mm, 17 * mm)
        self._texto(x + 160, y + 6, "NF-e", self.FB, 11, "C", 36)
        self._texto(x + 160, y + 11, f"Nº {self._numero()}", self.FB, 9, "C", 36)
        self._texto(x + 160, y + 15, f"SÉRIE {d['serie'].zfill(3)}", self.FB, 9, "C", 36)
        self.c.saveState()
        self.c.setDash(2, 2)
        self.c.line(x * mm, self._y(y + 19), (x + LARGURA) * mm, self._y(y + 19))
        self.c.restoreState()
        return y + 21

    def _numero(self):
        n = self.nf.d["nNF"].zfill(9)
        return f"{n[:3]}.{n[3:6]}.{n[6:]}"

    def cabecalho(self, y, folha, total) -> float:
        d, x, c = self.nf.d, MARGEM, self.c
        # emitente
        ew, dw = 72, 40 # larguras dos quadros do emitente e do DANFE; a chave fica com o restante
        c.rect(x * mm, self._y(y + 32), ew * mm, 32 * mm)
        self._texto(x + 0.7, y + 2.1, "IDENTIFICAÇÃO DO EMITENTE", tam=self.TAM_ROTULO)
        tx, tw = x + 1, ew - 2
        if self.logo:
            try:
                img = ImageReader(str(self.logo))
                iw, ih = img.getSize()
                esc = min(20 / iw, 24 / ih)
                c.drawImage(img, (x + 1.5) * mm, self._y(y + 4 + ih * esc), iw * esc * mm, ih * esc * mm,
                            mask="auto")
                tx, tw = x + 23, ew - 24
            except Exception:  # logo inválido não impede o DANFE
                pass
        # MOC 2.7.6: conteúdo em negrito; razão social com no mínimo 12 pontos e os demais dados com 8
        nome = simpleSplit(d["emit_nome"], self.FB, 12, tw * mm)[:2]
        end = [sub for ln in (d["emit_end1"], d["emit_end2"], d["emit_end3"])
               for sub in simpleSplit(ln, self.FB, 8, tw * mm)[:2]]
        alt = len(nome) * 4.6 + 1.2 + len(end) * 3.3
        yy = y + 3 + max(0.0, (29 - alt) / 2) + 3.6
        for ln in nome:
            self._texto(tx, yy, ln, self.FB, 12, "C", tw)
            yy += 4.6
        yy += 1.2 - 4.6 + 3.3
        for sub in end:
            self._texto(tx, yy, sub, self.FB, 8, "C", tw)
            yy += 3.3
        # DANFE (MOC 2.7.4: "DANFE" negrito >= 12 pt; descrições >= 8 pt em maiúsculas;
        # número, série, folha e tipo de operação em negrito >= 10 pt)
        bx = x + ew
        c.rect(bx * mm, self._y(y + 32), dw * mm, 32 * mm)
        self._texto(bx, y + 5, "DANFE", self.FB, 13, "C", dw)
        self._texto(bx, y + 8.4, "DOCUMENTO AUXILIAR DA", tam=8, alinh="C", larg=dw)
        self._texto(bx, y + 11.4, "NOTA FISCAL ELETRÔNICA", tam=8, alinh="C", larg=dw)
        self._texto(bx + 3, y + 15.3, "0 - ENTRADA", tam=8)
        self._texto(bx + 3, y + 18.6, "1 - SAÍDA", tam=8)
        c.rect((bx + dw - 10) * mm, self._y(y + 19.2), 6 * mm, 6 * mm)
        self._texto(bx + dw - 10, y + 17.7, d["tpNF"], self.FB, 12, "C", 6)
        self._texto(bx, y + 23.4, f"Nº {self._numero()}", self.FB, 10, "C", dw)
        self._texto(bx, y + 27, f"SÉRIE {d['serie'].zfill(3)}", self.FB, 10, "C", dw)
        self._texto(bx, y + 30.6, f"FOLHA {folha}/{total}", self.FB, 10, "C", dw)
        # chave + código de barras
        kx, kw = x + ew + dw, LARGURA - ew - dw
        c.rect(kx * mm, self._y(y + 13), kw * mm, 13 * mm)
        bc = Code128(self.nf.chave, barWidth=1, barHeight=10 * mm, quiet=False, humanReadable=False)
        bc = Code128(self.nf.chave, barWidth=((kw - 4) * mm) / bc.width, barHeight=10 * mm,
                     quiet=False, humanReadable=False)
        bc.drawOn(c, (kx + 2) * mm, self._y(y + 11.5))
        self.campo(kx, y + 13, kw, 7, "CHAVE DE ACESSO", fmt_chave(self.nf.chave), "C", 8.5, True)
        c.rect(kx * mm, self._y(y + 32), kw * mm, 12 * mm)
        self._texto(kx, y + 25, "Consulta de autenticidade no portal nacional da NF-e", tam=8, alinh="C", larg=kw)
        self._texto(kx, y + 28.6, "www.nfe.fazenda.gov.br/portal ou no site da Sefaz Autorizadora",
                    tam=8, alinh="C", larg=kw)
        y += 32
        self.campo(x, y, kx - x, 7, "NATUREZA DA OPERAÇÃO", d["natOp"])
        self.campo(kx, y, kw, 7, "PROTOCOLO DE AUTORIZAÇÃO DE USO", self.nf.protocolo, "C", 8.5, True)
        y += 7
        # NT 2026.010: CRT no quadro do emitente. "Tipo de Regime de Apuração do IBS/CBS" fica reservado
        # (não impresso) até uma NT futura definir a tag de origem.
        self.campo(x, y, 45, 7, "INSCRIÇÃO ESTADUAL", d["emit_ie"])
        self.campo(x + 45, y, 45, 7, "INSC. ESTADUAL DO SUBST. TRIBUT.", d["emit_iest"])
        self.campo(x + 90, y, 46, 7, "CNPJ / CPF", fmt_doc(d["emit_doc"]))
        self.campo(x + 136, y, 60, 7, "CÓDIGO DO REGIME TRIBUTÁRIO", d["emit_crt"])
        return y + 7

    def destinatario(self, y) -> float:
        d, x = self.nf.d, MARGEM
        y = self.titulo(y, "DESTINATÁRIO / REMETENTE")
        self.campo(x, y, 120, 7, "NOME / RAZÃO SOCIAL", d["dest_nome"])
        self.campo(x + 120, y, 46, 7, "CNPJ / CPF", fmt_doc(d["dest_doc"]), "C")
        self.campo(x + 166, y, 30, 7, "DATA DA EMISSÃO", fmt_data(d["dhEmi"]), "C")
        y += 7
        self.campo(x, y, 100, 7, "ENDEREÇO", d["dest_end"])
        self.campo(x + 100, y, 45, 7, "BAIRRO / DISTRITO", d["dest_bairro"])
        self.campo(x + 145, y, 21, 7, "CEP", d["dest_cep"], "C")
        self.campo(x + 166, y, 30, 7, "DATA DA SAÍDA/ENTRADA", fmt_data(d["dhSaiEnt"]), "C")
        y += 7
        self.campo(x, y, 80, 7, "MUNICÍPIO", d["dest_mun"])
        self.campo(x + 80, y, 40, 7, "FONE / FAX", d["dest_fone"])
        self.campo(x + 120, y, 10, 7, "UF", d["dest_uf"], "C")
        self.campo(x + 130, y, 36, 7, "INSCRIÇÃO ESTADUAL", d["dest_ie"])
        self.campo(x + 166, y, 30, 7, "HORA DA SAÍDA/ENTRADA", fmt_hora(d["dhSaiEnt"]), "C")
        return y + 7

    def _alt_fatura(self) -> float:
        if self.nf.duplicatas:
            return 3 + 6 * ((len(self.nf.duplicatas) + 3) // 4)
        return 3 + 6 if self.nf.d.get("fat") else 0

    def fatura(self, y) -> float:
        x = MARGEM
        if self.nf.duplicatas:
            y = self.titulo(y, "FATURA / DUPLICATAS")
            for i, (num, venc, val) in enumerate(self.nf.duplicatas):
                cx, cy = x + (i % 4) * 49, y + (i // 4) * 6
                self.c.rect(cx * mm, self._y(cy + 6), 49 * mm, 6 * mm)
                self._texto(cx + 1, cy + 2.4, f"Núm.: {num}", tam=6)
                self._texto(cx + 1, cy + 5, f"Venc.: {venc}", tam=6)
                self._texto(cx + 27, cy + 5, f"R$ {val}", self.FB, 6.5, "R", 21)
            return y + 6 * ((len(self.nf.duplicatas) + 3) // 4)
        if self.nf.d.get("fat"):
            n, vo, vd, vl = self.nf.d["fat"]
            y = self.titulo(y, "FATURA")
            self.campo(x, y, LARGURA, 6, "",
                       f"Nº {n}   Valor original: R$ {fmt_num(vo)}   Desconto: R$ {fmt_num(vd, vazio='0,00')}   "
                       f"Valor líquido: R$ {fmt_num(vl)}", tam=7)
            return y + 6
        return y

    # ---- quadros de totais (NT 2026.010)
    def _campos_icms(self) -> list[tuple[str, str]]:
        d = self.nf.d
        z = lambda k: fmt_num(d.get(k), vazio="0,00")  # noqa: E731
        campos = [("BASE DE CÁLC. DO ICMS", z("vBC")), ("VALOR DO ICMS", z("vICMS")),
                  ("BASE DE CÁLC. ICMS S.T.", z("vBCST")), ("VALOR DO ICMS SUBST.", z("vST")),
                  ("VALOR TOTAL DO IPI", z("vIPI"))]
        # campos condicionais: só quando a NF-e traz valor
        cond = [("VALOR DO FCP", "vFCP", 2), ("VALOR DO FCP RETIDO POR ST", "vFCPST", 2),
                ("VALOR ICMS UF DESTINO (DIFAL)", "vICMSUFDest", 2), ("VALOR FCP UF DESTINO", "vFCPUFDest", 2),
                ("QTDE TRIB. ICMS MONOFÁSICO", "qBCMono", 4), ("VALOR ICMS MONOFÁSICO", "vICMSMono", 2),
                ("QTDE TRIB. ICMS MONO RETENÇÃO", "qBCMonoReten", 4),
                ("VALOR ICMS MONO RETENÇÃO", "vICMSMonoReten", 2)]
        for rot, k, casas in cond:
            if (_dec(d.get(k)) or 0) != 0:
                campos.append((rot, fmt_num(d[k], casas)))
        return campos

    def _campos_rtc(self) -> list[tuple[str, str]]:
        d = self.nf.d
        v = lambda k: fmt_num(d.get(k), vazio="0,00" if d.get("tem_rtc") else "")  # noqa: E731
        campos = [("VALOR DA CBS", v("vCBS")), ("VALOR DO IBS UF", v("vIBSUF")),
                  ("VALOR DO IBS MUNICÍPIO", v("vIBSMun")), ("VALOR DO IMPOSTO SELETIVO", v("vIS"))]
        if d.get("tem_mono"):  # somente quando o XML traz o grupo gMono (W57)
            campos += [("VALOR DO IBS MONOFÁSICO", v("vIBSMono")), ("VALOR DA CBS MONOFÁSICA", v("vCBSMono"))]
            if (_dec(d.get("vIBSMonoReten")) or 0) != 0 or (_dec(d.get("vCBSMonoReten")) or 0) != 0:
                campos += [("IBS MONOFÁSICO POR RETENÇÃO", v("vIBSMonoReten")),
                           ("CBS MONOFÁSICA POR RETENÇÃO", v("vCBSMonoReten"))]
        return campos

    @staticmethod
    def _alt_grade(n, por_linha=6) -> float:
        return 3 + ALT_CAMPO * ((n + por_linha - 1) // por_linha)

    def _alt_totais(self) -> float:
        return self._alt_grade(6) + self._alt_grade(len(self.campos_icms)) + self._alt_grade(len(self.campos_rtc), 4)

    def totais(self, y) -> float:
        d = self.nf.d
        z = lambda k: fmt_num(d.get(k), vazio="0,00")  # noqa: E731
        y = self.titulo(y, "TOTAL DOS PRODUTOS E TOTAL DA NOTA")
        y = self._grade(y, [("VALOR TOTAL DOS PRODUTOS", z("vProd")), ("VALOR DO FRETE", z("vFrete")),
                            ("VALOR DO SEGURO", z("vSeg")), ("DESCONTO", z("vDesc")),
                            ("OUTRAS DESPESAS ACESSÓRIAS", z("vOutro")),
                            ("VALOR TOTAL DA NOTA", z("vNF_impresso"))], destaque="VALOR TOTAL DA NOTA")
        y = self.titulo(y, "TOTAL DO ICMS/IPI")
        y = self._grade(y, self.campos_icms)
        y = self.titulo(y, "TOTAL DO IBS/CBS/IS")
        return self._grade(y, self.campos_rtc, por_linha=4)

    def transporte(self, y) -> float:
        d, x = self.nf.d, MARGEM
        y = self.titulo(y, "TRANSPORTADOR / VOLUMES TRANSPORTADOS")
        self.campo(x, y, 70, 7, "NOME / RAZÃO SOCIAL", d["transp_nome"])
        self.campo(x + 70, y, 30, 7, "FRETE POR CONTA", d["mod_frete"], "C", 7)
        self.campo(x + 100, y, 22, 7, "CÓDIGO ANTT", d["rntc"], "C")
        self.campo(x + 122, y, 20, 7, "PLACA DO VEÍCULO", d["placa"], "C")
        self.campo(x + 142, y, 10, 7, "UF", d["placa_uf"], "C")
        self.campo(x + 152, y, 44, 7, "CNPJ / CPF", fmt_doc(d["transp_doc"]), "C")
        y += 7
        self.campo(x, y, 96, 7, "ENDEREÇO", d["transp_end"])
        self.campo(x + 96, y, 56, 7, "MUNICÍPIO", d["transp_mun"])
        self.campo(x + 152, y, 10, 7, "UF", d["transp_uf"], "C")
        self.campo(x + 162, y, 34, 7, "INSCRIÇÃO ESTADUAL", d["transp_ie"])
        y += 7
        for i, (rot, k, al) in enumerate([("QUANTIDADE", "qVol", "R"), ("ESPÉCIE", "esp", "L"),
                                          ("MARCA", "marca", "L"), ("NUMERAÇÃO", "nVol", "L"),
                                          ("PESO BRUTO", "pesoB", "R"), ("PESO LÍQUIDO", "pesoL", "R")]):
            self.campo(x + i * LARGURA / 6, y, LARGURA / 6, 7, rot, d[k], al)
        return y + 7

    def adicionais(self):
        x = MARGEM
        y = self.titulo(LIMITE_INF - ALT_ADIC, "DADOS ADICIONAIS")
        # MOC, Anexo I (DANFE) 2.1.8: "Informações Complementares" contém <infAdFisco> e <infCpl>;
        # 2.1.9: o contribuinte não deve preencher o quadro "Reservado ao Fisco" (uso exclusivo do fisco)
        # Larguras: cerca de 2/3 para Informações Complementares e 1/3 para o Reservado ao Fisco
        self.caixa_texto(x, y, LARG_INF_CPL, ALT_ADIC - 3, "INFORMAÇÕES COMPLEMENTARES", self._texto_adicional())
        self.caixa_texto(x + LARG_INF_CPL, y, LARGURA - LARG_INF_CPL, ALT_ADIC - 3, "RESERVADO AO FISCO", "")

    def _texto_adicional(self) -> str:
        d = self.nf.d
        return "\n".join(t for t in (d["infAdFisco"], d["infCpl"]) if t)

    def _continuacoes(self) -> list[str]:
        """Partes das Informações Complementares que não couberam na 1ª folha, uma por folha extra."""
        partes = []
        resto = self._quebra_caixa(self._texto_adicional(), LARG_INF_CPL, ALT_ADIC - 3)[2]
        while resto:
            partes.append(resto)
            resto = self._quebra_caixa(resto, LARGURA, ALT_CONT)[2]
        return partes

    # ---- itens
    def _larg(self, attr) -> float:
        return next(w for _, w, _, a in self.cols if a == attr)

    def _linhas_desc(self, item: Item) -> list[tuple[str, bool]]:
        larg = (self._larg("descricao") - 1.2) * mm
        linhas = []
        for par in item.descricao.splitlines():
            linhas += [(t, False) for t in quebrar_texto(par, self.FN, FONTE_ITEM, larg)]
        if item.classificacao:  # agrupa as informações inteiras (NCM, cClassTrib, CST) sem parti-las
            atual = ""
            for parte in item.classificacao.split(" | "):
                tentativa = f"{atual}  {parte}" if atual else parte
                if atual and stringWidth(tentativa, self.FI, FONTE_ITEM - 0.5) > larg:
                    linhas.append((atual, True))
                    atual = parte
                else:
                    atual = tentativa
            if atual:
                linhas.append((atual, True))
            linhas = [(t, menor) for ln, menor in linhas
                      for t in (quebrar_texto(ln, self.FI, FONTE_ITEM - 0.5, larg) if menor else [ln])]
        return linhas

    def _alt_item(self, item: Item) -> float:
        return max(2 if item.ncm else 1, len(self._linhas_desc(item)), len(item.tributos)) * LINHA_ITEM + 1.0

    def _cab_itens(self, y) -> float:
        y = self.titulo(y, "DADOS DOS PRODUTOS / SERVIÇOS")
        cx = MARGEM
        for rot, w, _, _ in self.cols:
            self.c.rect(cx * mm, self._y(y + 6), w * mm, 6 * mm)
            linhas = simpleSplit(rot, self.FN, 5.5, (w - 0.8) * mm)[:2]
            base = y + (3.6 if len(linhas) == 1 else 2.5)
            for i, ln in enumerate(linhas):
                self._texto(cx, base + i * 2.2, ln, tam=5.5, alinh="C", larg=w)
            cx += w
        return y + 6

    def _desenhar_itens(self, y_ini, y_fim, itens: list[Item]):
        c = self.c
        c.rect(MARGEM * mm, self._y(y_fim), LARGURA * mm, (y_fim - y_ini) * mm)
        cx = MARGEM
        for _, w, _, _ in self.cols[:-1]:
            cx += w
            c.line(cx * mm, self._y(y_ini), cx * mm, self._y(y_fim))
        y = y_ini
        for n, item in enumerate(itens):
            h = self._alt_item(item)
            cx = MARGEM
            for _, w, al, attr in self.cols:
                if attr == "descricao":
                    for i, (ln, menor) in enumerate(self._linhas_desc(item)):
                        self._texto(cx + 0.6, y + 2.6 + i * LINHA_ITEM, ln,
                                    self.FI if menor else self.FN,
                                    FONTE_ITEM - 0.5 if menor else FONTE_ITEM)
                elif attr == "codigo":
                    for i, txt in enumerate(t for t in (item.codigo, item.ncm) if t):
                        txt, t = self._ajustar(txt, w - 1.0, self.FN, FONTE_ITEM)
                        self._texto(cx + 0.5, y + 2.6 + i * LINHA_ITEM, txt, self.FN, t, al, w - 1.0)
                elif attr.startswith("t_"):
                    campo = {"t_rotulo": "rotulo", "t_base": "base", "t_aliq": "aliq", "t_valor": "valor"}[attr]
                    for i, trib in enumerate(item.tributos):
                        txt = getattr(trib, campo)
                        fonte = self.FB if campo == "rotulo" else self.FN
                        txt, t = self._ajustar(txt, w - 1.0, fonte, FONTE_ITEM - (0.5 if campo == "rotulo" else 0))
                        self._texto(cx + 0.5, y + 2.6 + i * LINHA_ITEM, txt, fonte, t, al, w - 1.0)
                else:
                    txt, t = self._ajustar(getattr(item, attr), w - 1.0, self.FN, FONTE_ITEM)
                    fonte = self.FB if attr == "qtd_aux" else self.FN
                    self._texto(cx + 0.5, y + 2.6, txt, fonte, t, al, w - 1.0)
                cx += w
            y += h
            if n < len(itens) - 1:
                c.saveState()
                c.setStrokeColorRGB(0.6, 0.6, 0.6)
                c.setLineWidth(0.3)
                c.line(MARGEM * mm, self._y(y - 0.3), (MARGEM + LARGURA) * mm, self._y(y - 0.3))
                c.restoreState()

    # ---- paginação
    def _topo_itens_p1(self) -> float:
        return MARGEM + 21 + 46 + 24 + self._alt_fatura() + self._alt_totais() + 24 + 9

    def _paginar(self) -> list[list[Item]]:
        cap1 = (LIMITE_INF - ALT_ADIC - 1) - self._topo_itens_p1()
        capn = LIMITE_INF - (MARGEM + 46 + 9)
        paginas, atual, usado, cap = [], [], 0.0, cap1
        for item in self.nf.itens:
            h = self._alt_item(item)
            if atual and usado + h > cap:
                paginas.append(atual)
                atual, usado, cap = [], 0.0, capn
            atual.append(item)
            usado += h
        paginas.append(atual)
        return paginas

    def _ampliar_ate_a_margem(self):
        """O leiaute é desenhado com margem de 7 mm; aqui ele é ampliado por igual até a margem
        configurada (padrão 4 mm), deixando letras e quadros maiores. Vale só para a folha atual."""
        m = MARGEM_IMPRESSAO["mm"]
        sx = (210 - 2 * m) / LARGURA
        sy = (297 - 2 * m) / (297 - 2 * MARGEM)
        self.c.translate((m - MARGEM * sx) * mm, (m - MARGEM * sy) * mm)
        self.c.scale(sx, sy)

    def desenhar(self, c: canvas.Canvas) -> int:
        """Desenha todas as folhas desta NF-e no canvas informado (permite juntar várias notas)."""
        self.c = c
        c.setLineWidth(0.5)
        paginas = self._paginar()
        continuacoes = self._continuacoes()
        total = len(paginas) + len(continuacoes)
        for i, itens in enumerate(paginas, start=1):
            self._ampliar_ate_a_margem()
            self.marca_dagua()
            c.setLineWidth(0.5)
            if i == 1:
                y = self.canhoto(MARGEM)
                y = self.cabecalho(y, i, total)
                y = self.destinatario(y)
                y = self.fatura(y)
                y = self.totais(y)
                y = self.transporte(y)
                y = self._cab_itens(y)
                self._desenhar_itens(y, LIMITE_INF - ALT_ADIC - 1, itens)
                self.adicionais()
            else:
                y = self.cabecalho(MARGEM, i, total)
                y = self._cab_itens(y)
                self._desenhar_itens(y, LIMITE_INF, itens)
            c.showPage()
        for i, texto in enumerate(continuacoes, start=len(paginas) + 1):
            self._ampliar_ate_a_margem()
            self.marca_dagua()
            c.setLineWidth(0.5)
            y = self.titulo(self.cabecalho(MARGEM, i, total), "DADOS ADICIONAIS (CONTINUAÇÃO)")
            linhas, tam, _ = self._quebra_caixa(texto, LARGURA, ALT_CONT)
            alt = min(ALT_CONT, 3.4 + (len(linhas) + 1) * tam * 0.42 + 1)  # quadro do tamanho do texto
            self.caixa_texto(MARGEM, y, LARGURA, alt, "INFORMAÇÕES COMPLEMENTARES", texto)
            c.showPage()
        return total

    def gerar(self, destino: str | Path) -> int:
        d = self.nf.d
        c = canvas.Canvas(str(destino), pagesize=A4)
        c.setTitle(f"DANFE NF-e {d['nNF']} - {self.nf.chave}")
        c.setAuthor(d["emit_nome"])
        total = self.desenhar(c)
        c.save()
        return total


def _validar_modelo(nf: NotaFiscal):
    if nf.d.get("mod") and nf.d["mod"] != "55":
        raise ErroXml(f"o XML é de modelo {nf.d['mod']}; este gerador cobre apenas NF-e modelo 55")


def gerar_danfe(xml: bytes, destino: str | Path, logo=None, marca_dagua=None) -> NotaFiscal:
    nf = ler_nfe(xml)
    _validar_modelo(nf)
    DanfeRenderer(nf, logo, marca_dagua).gerar(destino)
    return nf


def gerar_danfe_unico(itens: list[tuple], destino: str | Path, titulo: str, logo=None,
                      cfg_boletos: dict | None = None) -> int:
    """Junta vários DANFEs num único PDF, na ordem recebida. Retorna nº de folhas.

    Cada item é (xml, marca d'água) ou (xml, marca d'água, [boletos]): os boletos da nota
    entram logo depois do seu DANFE (NF 1, boletos da NF 1, NF 2, ...).
    """
    from .boletos import desenhar_boletos  # noqa: PLC0415 - evita import circular

    c = canvas.Canvas(str(destino), pagesize=A4)
    c.setTitle(titulo)
    folhas = 0
    for xml, marca, *resto in itens:
        nf = ler_nfe(xml)
        _validar_modelo(nf)
        folhas += DanfeRenderer(nf, logo, marca).desenhar(c)
        if resto and resto[0]:
            folhas += desenhar_boletos(c, resto[0], cfg_boletos)
    c.save()
    return folhas
