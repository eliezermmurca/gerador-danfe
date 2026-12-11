"""XMLs vindos do SQL Server.

1) Exportação do SELECT (.txt/.csv) colocada em entrada/: cada linha/célula com o
   XML da NF-e é reconhecida automaticamente.
2) Conexão direta (opcional): o programa recebe só as chaves e busca o XML no banco
   com a consulta configurada em config.json -> "sql_server".
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from lxml import etree

_XML_NFE = re.compile(rb"<(nfeProc|NFe)\b[^>]*>.*?</\1>", re.S)
_ID_CHAVE = re.compile(rb'Id\s*=\s*"+NFe(\d{44})"')

# Consulta padrão da carga (v1.2): além do XML traz o protocolo de autorização gravado pelo ERP,
# a situação de cancelamento e a Chave_fato da saída (liga a nota aos boletos).
CONSULTA_CARGA_PADRAO = (
    "SELECT NF.Xml_nfe AS XML, NF.Xml_protNfe AS PROT_NFE, NF.Canc_cStat AS CANC_CSTAT, "
    "NF.Status AS STATUS_NFE, S.Chave_fato AS CHAVE_FATO "
    "FROM tbOperacaoNfe AS NF INNER JOIN tbSaidas AS S ON S.Chave_fato = NF.Chave_fato "
    "WHERE S.Num_carga = ? ORDER BY S.Num_docto"
)
# consulta da v1.1 (só o XML): é trocada automaticamente pela padrão ao carregar o config
CONSULTA_CARGA_V11 = (
    "SELECT NF.Xml_nfe AS XML FROM tbOperacaoNfe AS NF INNER JOIN tbSaidas AS S "
    "ON S.Chave_fato = NF.Chave_fato WHERE S.Num_carga = ? ORDER BY NF.xMotivo"
)
CSTAT_CANCELAMENTO = {"101", "135", "151", "155"}

# Impressão por nota ou por data de entrega (v1.3): primeiro lista as saídas, depois busca os XMLs
# das saídas escolhidas pela Chave_fato. {marcas} vira "?, ?, ..." (um por valor).
CONSULTA_NOTAS_SAIDAS = (
    "SELECT NF.Xml_nfe AS XML, NF.Xml_protNfe AS PROT_NFE, NF.Canc_cStat AS CANC_CSTAT, "
    "NF.Status AS STATUS_NFE, S.Chave_fato AS CHAVE_FATO "
    "FROM tbOperacaoNfe AS NF INNER JOIN tbSaidas AS S ON S.Chave_fato = NF.Chave_fato "
    "WHERE S.Chave_fato IN ({marcas}) ORDER BY S.Num_docto"
)
_LISTA = (
    "SELECT S.Chave_fato AS CHAVE_FATO, S.Cod_filial AS FILIAL, S.Serie_seq AS SERIE, S.Num_docto AS NUM_NF, "
    "S.Num_carga AS CARGA, S.Data_v2 AS ENTREGA, S.Data_emissao AS EMISSAO, cad.Nome_cadastro AS CLIENTE, "
    "MAX(CASE WHEN NF.Status = 'A' OR NF.Xml_protNfe IS NOT NULL THEN 1 ELSE 0 END) AS AUTORIZADA, "
    "MAX(CASE WHEN NF.Status = 'C' OR NF.Canc_cStat IN ('101', '135', '151', '155') THEN 1 ELSE 0 END) "
    "AS CANCELADA "
    "FROM tbSaidas AS S INNER JOIN tbOperacaoNfe AS NF ON NF.Chave_fato = S.Chave_fato "
    "LEFT JOIN tbCadastroGeral AS cad ON cad.Cod_cadastro = S.Cod_cli_for "
    "WHERE {filtro} "
    "GROUP BY S.Chave_fato, S.Cod_filial, S.Serie_seq, S.Num_docto, S.Num_carga, S.Data_v2, S.Data_emissao, "
    "cad.Nome_cadastro ORDER BY S.Data_v2, S.Num_carga, S.Num_docto"
)
CONSULTA_LISTA_POR_NF = _LISTA.replace("{filtro}", "S.Num_docto IN ({marcas})")
CONSULTA_LISTA_POR_ENTREGA = _LISTA.replace("{filtro}", "S.Data_v2 >= ? AND S.Data_v2 < ?")
LOTE_IN = 500  # valores por consulta (o SQL Server aceita até 2100 parâmetros)


def com_marcas(sql: str, n: int) -> str:
    return sql.replace("{marcas}", ", ".join("?" * n))


@dataclass
class NotaResumo:
    """Uma saída (nota) listada para o usuário escolher."""
    chave_fato: str
    filial: str
    serie: str
    numero: int
    carga: str
    entrega: object  # datetime ou None
    emissao: object
    cliente: str
    autorizada: bool
    cancelada: bool

    @property
    def situacao(self) -> str:
        return "CANCELADA" if self.cancelada else ("autorizada" if self.autorizada else "sem autorização")


def mesma_consulta(a: str, b: str) -> bool:
    return " ".join((a or "").split()).lower() == " ".join((b or "").split()).lower()


@dataclass
class NotaCarga:
    chave: str
    xml: bytes                  # <nfeProc> quando o protocolo veio do banco; senão a <NFe>
    chave_fato: str = ""
    cancelada: bool = False
    protocolo_banco: bool = False
    motivo_sem_protocolo: str = ""


def anexar_protocolo(xml: bytes, prot, chave: str) -> tuple[bytes | None, str]:
    """Monta o <nfeProc> com o <protNFe> gravado pelo ERP. Retorna (xml, "") ou (None, motivo)."""
    from .sefaz import montar_proc_nfe  # noqa: PLC0415

    if b"protNFe" in xml:
        return xml, ""
    if prot is None or not str(prot).strip():
        return None, "protocolo não gravado no banco"
    dado = prot.encode("utf-8") if isinstance(prot, str) else bytes(prot)
    try:
        raiz = etree.fromstring(dado.strip())
    except etree.XMLSyntaxError:
        return None, "protocolo do banco ilegível"
    el = raiz if etree.QName(raiz).localname == "protNFe" else next(
        iter(raiz.xpath("//*[local-name()='protNFe']")), None)
    if el is None:
        return None, "protocolo do banco sem <protNFe>"

    def txt(tag):
        r = el.xpath(f".//*[local-name()='{tag}']")
        return (r[0].text or "").strip() if r else ""

    if txt("chNFe") != chave:
        return None, "protocolo do banco é de outra chave"
    if txt("cStat") not in ("100", "150"):
        return None, f"protocolo do banco com cStat {txt('cStat')}"
    digest = re.search(rb"<(?:\w+:)?DigestValue>([^<]+)<", xml)
    if digest and txt("digVal") and digest.group(1).decode().strip() != txt("digVal"):
        return None, "digVal do protocolo não confere com a assinatura do XML"
    return montar_proc_nfe(xml, etree.tostring(el, encoding="unicode").encode("utf-8")), ""


def chave_do_xml(xml: bytes) -> str | None:
    m = _ID_CHAVE.search(xml)
    return m.group(1).decode() if m else None


def _normalizar(bloco: bytes) -> bytes | None:
    """Desfaz aspas duplicadas de CSV (xmlns=""..."") e valida o XML."""
    if b'=""' in bloco:
        bloco = bloco.replace(b'""', b'"')
    try:
        etree.fromstring(bloco)
    except etree.XMLSyntaxError:
        return None
    return bloco


def extrair_xmls(conteudo: bytes) -> tuple[list[tuple[str, bytes]], bytes, int]:
    """Devolve ([(chave, xml)], conteúdo restante sem os XMLs, qtde de blocos inválidos)."""
    achados, invalidos = [], 0
    for m in _XML_NFE.finditer(conteudo):
        xml = _normalizar(m.group(0))
        chave = chave_do_xml(xml) if xml else None
        if xml and chave:
            achados.append((chave, xml))
        else:
            invalidos += 1
    restante = _XML_NFE.sub(b"\n", conteudo)
    return achados, restante, invalidos


DRIVERS_PREFERIDOS = ("ODBC Driver 18 for SQL Server", "ODBC Driver 17 for SQL Server", "SQL Server")


def escolher_driver(preferido: str | None, instalados: list[str]) -> str:
    """Usa o driver do config se instalado; senão o melhor disponível (o 'SQL Server' vem com o Windows)."""
    if preferido and preferido in instalados:
        return preferido
    for d in DRIVERS_PREFERIDOS:
        if d in instalados:
            return d
    raise RuntimeError("nenhum driver ODBC do SQL Server instalado. Instale o 'ODBC Driver 18 for SQL Server'.")


class ConexaoSql:
    """Busca XML por chave direto no SQL Server (requer 'pip install pyodbc')."""

    def __init__(self, cfg: dict):
        try:
            import pyodbc  # noqa: PLC0415
        except ImportError as e:
            raise RuntimeError("para conectar ao SQL Server instale o pyodbc: python -m pip install pyodbc") from e
        self.cfg = cfg
        self.driver = escolher_driver(cfg.get("driver"), pyodbc.drivers())
        partes = [f"DRIVER={{{self.driver}}}", f"SERVER={cfg['servidor']}", f"DATABASE={cfg['banco']}"]
        if cfg.get("autenticacao_windows", True):
            partes.append("Trusted_Connection=yes")
        else:
            from .segredo import obter_senha  # noqa: PLC0415
            senha = obter_senha(cfg, Path(__file__).resolve().parents[2] / "config" / "senha_sql.dat")
            partes += [f"UID={cfg['usuario']}", f"PWD={{{senha}}}"]
        if self.driver != "SQL Server":  # driver antigo do Windows não conhece essa opção
            partes.append("TrustServerCertificate=yes")
        # o programa só lê o banco; readonly avisa o driver disso
        self.cn = pyodbc.connect(";".join(partes), timeout=int(cfg.get("timeout_segundos", 15)), readonly=True)

    def _consulta(self, nome: str) -> str:
        sql = (self.cfg.get(nome) or "").strip()
        if not sql:
            raise RuntimeError(f"config.json: preencha sql_server.{nome}")
        if sql.count("?") != 1:
            raise RuntimeError(f"config.json: sql_server.{nome} deve ter exatamente um '?'")
        return sql

    def buscar_carga(self, carga: str, usar_protocolo_do_banco: bool = True) -> tuple[list[NotaCarga], int, int]:
        """Executa a consulta da carga. Retorna ([NotaCarga] na ordem do SELECT, linhas, inválidas).

        Colunas reconhecidas pelo nome (todas opcionais menos o XML, que pode ser a 1ª coluna):
        XML, PROT_NFE, CANC_CSTAT, STATUS_NFE, CHAVE_FATO.
        """
        cur = self.cn.cursor()
        cur.execute(self._consulta("consulta_carga"), int(carga) if str(carga).isdigit() else carga)
        return self._ler_notas(cur, usar_protocolo_do_banco)

    def buscar_saidas(self, chaves_fato: list[str],
                      usar_protocolo_do_banco: bool = True) -> tuple[list[NotaCarga], int, int]:
        """XMLs das saídas escolhidas (impressão por nota ou por data de entrega)."""
        notas, linhas, invalidas, vistas = [], 0, 0, set()
        for i in range(0, len(chaves_fato), LOTE_IN):
            lote = chaves_fato[i:i + LOTE_IN]
            cur = self.cn.cursor()
            cur.execute(com_marcas(CONSULTA_NOTAS_SAIDAS, len(lote)), *lote)
            n, li, inv = self._ler_notas(cur, usar_protocolo_do_banco)
            notas += [x for x in n if x.chave not in vistas]
            vistas.update(x.chave for x in n)
            linhas, invalidas = linhas + li, invalidas + inv
        return notas, linhas, invalidas

    def listar_por_nf(self, numeros: list[int]) -> list[NotaResumo]:
        res = []
        for i in range(0, len(numeros), LOTE_IN):
            lote = numeros[i:i + LOTE_IN]
            res += self._resumos(com_marcas(CONSULTA_LISTA_POR_NF, len(lote)), lote)
        return res

    def listar_por_entrega(self, inicio, fim) -> list[NotaResumo]:
        """Saídas com data de entrega (tbSaidas.Data_v2) de 'inicio' até 'fim', inclusive (date)."""
        from datetime import timedelta  # noqa: PLC0415
        return self._resumos(CONSULTA_LISTA_POR_ENTREGA, [inicio, fim + timedelta(days=1)])

    def _resumos(self, sql: str, parametros: list) -> list[NotaResumo]:
        txt = lambda v: str(v).strip() if v is not None else ""  # noqa: E731
        return [NotaResumo(txt(r["CHAVE_FATO"]), txt(r["FILIAL"]), txt(r["SERIE"]), int(r["NUM_NF"] or 0),
                           txt(r["CARGA"]), r["ENTREGA"], r["EMISSAO"], txt(r["CLIENTE"]),
                           bool(r["AUTORIZADA"]), bool(r["CANCELADA"]))
                for r in self.consultar(sql, tuple(parametros))]

    def _ler_notas(self, cur, usar_protocolo_do_banco: bool) -> tuple[list[NotaCarga], int, int]:
        cols = [(d[0] or "").upper() for d in cur.description]

        def col(linha, nome):
            return linha[cols.index(nome)] if nome in cols else None

        i_xml = cols.index("XML") if "XML" in cols else 0
        notas, vistas, linhas, invalidas = [], {}, 0, 0
        for linha in cur.fetchall():
            linhas += 1
            valor = linha[i_xml]
            if valor is None:
                invalidas += 1
                continue
            dado = valor.encode("utf-8") if isinstance(valor, str) else bytes(valor)
            achados, _, inval = extrair_xmls(dado)
            invalidas += inval if achados else max(inval, 1)
            canc = (str(col(linha, "CANC_CSTAT") or "").strip() in CSTAT_CANCELAMENTO
                    or str(col(linha, "STATUS_NFE") or "").strip().upper() == "C")
            for ch, xml in achados:
                anterior = vistas.get(ch)
                if anterior is not None and anterior.protocolo_banco:
                    continue
                nota = NotaCarga(ch, xml, str(col(linha, "CHAVE_FATO") or "").strip(), canc)
                if "PROT_NFE" not in cols:
                    nota.motivo_sem_protocolo = "consulta_carga não traz a coluna PROT_NFE"
                elif not usar_protocolo_do_banco:
                    nota.motivo_sem_protocolo = "uso do protocolo do banco desligado no config"
                else:
                    proc, motivo = anexar_protocolo(xml, col(linha, "PROT_NFE"), ch)
                    if proc is not None:
                        nota.xml, nota.protocolo_banco = proc, True
                    nota.motivo_sem_protocolo = motivo
                # a mesma saída pode ter várias linhas em tbOperacaoNfe (tentativa rejeitada + autorizada):
                # fica a que tem protocolo válido, na posição da primeira
                if anterior is None:
                    notas.append(nota)
                elif nota.protocolo_banco:
                    notas[next(i for i, x in enumerate(notas) if x is anterior)] = nota
                else:
                    continue
                vistas[ch] = nota
        return notas, linhas, invalidas

    def consultar(self, sql: str, parametros: tuple) -> list[dict]:
        """SELECT genérico e somente leitura; devolve as linhas como dicionários (coluna em maiúsculas)."""
        if not sql.lstrip().upper().startswith(("SELECT", "WITH")):
            raise RuntimeError("apenas consultas SELECT são permitidas")
        cur = self.cn.cursor()
        cur.execute(sql, *parametros)
        cols = [(d[0] or "").upper() for d in cur.description]
        return [dict(zip(cols, linha)) for linha in cur.fetchall()]

    def buscar(self, chave: str) -> bytes | None:
        cur = self.cn.cursor()
        cur.execute(self._consulta("consulta"), chave)
        for linha in cur.fetchall():
            valor = linha[0]
            if valor is None:
                continue
            dado = valor.encode("utf-8") if isinstance(valor, str) else bytes(valor)
            achados, _, _ = extrair_xmls(dado)
            for ch, xml in achados:
                if ch == chave:
                    return xml
        return None

    def fechar(self):
        try:
            self.cn.close()
        except Exception:  # noqa: BLE001
            pass


def salvar_importados(achados: list[tuple[str, bytes]], pasta: Path) -> None:
    pasta.mkdir(parents=True, exist_ok=True)
    for chave, xml in achados:
        (pasta / f"{chave}-nfe.xml").write_bytes(xml)
