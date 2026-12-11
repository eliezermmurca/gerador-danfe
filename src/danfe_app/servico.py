"""Operações usadas pela tela (app_gui.pyw), sem dependência de interface gráfica."""
from __future__ import annotations

import io
import json
import re
import shutil
import sys
import threading
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import processador, segredo, trava
from .certificado import Certificado, ErroCertificado

RAIZ = processador.RAIZ
ARQ_CONFIG = processador.PASTAS["config"] / "config.json"
SENHA_CERT = processador.PASTAS["config"] / "senha_certificado.dat"
SENHA_SQL = processador.PASTAS["config"] / "senha_sql.dat"
PASTA_CARGAS = processador.PASTAS["saida"] / "cargas"
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
VERSAO = "1.3"


# ------------------------------------------------------------------ config
def ler_config() -> dict:
    with open(ARQ_CONFIG, encoding="utf-8-sig") as f:
        return json.load(f)


def gravar_config(cfg: dict) -> None:
    tmp = ARQ_CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(ARQ_CONFIG)


# ------------------------------------------------------------------ status
@dataclass
class Status:
    ok: bool
    texto: str


def status_certificado() -> Status:
    try:
        cfg = ler_config()
    except Exception as e:  # noqa: BLE001
        return Status(False, f"config.json inválido: {e}")
    lista = cfg.get("certificados") or []
    if not lista:
        return Status(False, "Nenhum certificado configurado")
    item = lista[0]
    arq = processador._resolver(item.get("arquivo", ""))
    if not arq.is_file():
        return Status(False, f"Arquivo do certificado não encontrado ({arq.name})")
    try:
        senha = segredo.obter_senha(item, SENHA_CERT)
    except RuntimeError as e:
        return Status(False, str(e))
    if not senha:
        return Status(False, "Senha do certificado não gravada")
    try:
        cert = Certificado(arq, senha)
    except ErroCertificado as e:
        return Status(False, str(e))
    if cert.vencido:
        return Status(False, f"Certificado VENCIDO em {cert.validade:%d/%m/%Y}")
    dias = (cert.validade - datetime.now(cert.validade.tzinfo)).days
    nome = cert.titular.split(":")[0]
    alerta = f"  (vence em {dias} dias!)" if dias <= 30 else ""
    return Status(True, f"{nome} · válido até {cert.validade:%d/%m/%Y}{alerta}")


def status_banco(testar: bool = True) -> Status:
    try:
        sql = ler_config().get("sql_server", {})
    except Exception as e:  # noqa: BLE001
        return Status(False, f"config.json inválido: {e}")
    if not sql.get("servidor") or "NOME_DO" in sql.get("servidor", ""):
        return Status(False, "Banco de dados não configurado")
    rotulo = f"{sql.get('banco')} em {sql.get('servidor')}"
    if not testar:
        return Status(True, rotulo)
    try:
        from .fonte_sql import ConexaoSql  # noqa: PLC0415
        cn = ConexaoSql(sql)
        cn.fechar()
        return Status(True, rotulo)
    except Exception as e:  # noqa: BLE001
        msg = str(e)
        if "18456" in msg or "Login failed" in msg or "Falha de logon" in msg:
            msg = "usuário ou senha do banco incorretos"
        elif "08001" in msg or "tempo limite" in msg.lower() or "timeout" in msg.lower():
            msg = "servidor não encontrado ou inacessível pela rede"
        return Status(False, f"{rotulo}: {msg[:160]}")


# ------------------------------------------------------------- status SEFAZ
@dataclass
class StatusSefaz:
    nivel: str          # ok | aviso | erro | desligado
    texto: str
    bloqueado: bool = False   # 656: esperar 1 hora antes de consultar de novo


def status_sefaz() -> StatusSefaz:
    """Consulta uma vez o NFeStatusServico4 da UF do certificado (padrão SP)."""
    import requests  # noqa: PLC0415

    from .chaves import UF_SIGLA_PARA_CODIGO  # noqa: PLC0415
    from .sefaz import URLS_STATUS_SERVICO, ErroSefaz, consultar_status_servico, preparar_ssl  # noqa: PLC0415

    try:
        cfg = processador.carregar_config()
    except BaseException as e:  # noqa: BLE001 - carregar_config usa SystemExit
        return StatusSefaz("erro", f"config.json inválido: {e}")
    mon = cfg["monitor_sefaz"]
    item = (cfg.get("certificados") or [{}])[0]
    uf = (item.get("uf") or cfg["uf_autor"]).upper()
    url = mon.get("url") or (URLS_STATUS_SERVICO.get(uf) or ("", ""))[0 if cfg["ambiente"] == "producao" else 1]
    if not url:
        return StatusSefaz("desligado", f"SEFAZ-{uf}: endereço do serviço de status não configurado")
    arq = processador._resolver(item.get("arquivo", ""))
    try:
        senha = segredo.obter_senha(item, SENHA_CERT)
        if not arq.is_file() or not senha:
            return StatusSefaz("aviso", f"SEFAZ-{uf}: configure o certificado para consultar")
        v = cfg["verificar_ssl"]
        verificar = str(processador._resolver(v)) if isinstance(v, str) else (
            preparar_ssl(processador.PASTAS["config"]) if v else False)
        with Certificado(arq, senha) as cert:
            sessao = requests.Session()
            sessao.cert, sessao.verify = cert.par_pem, verificar
            ret = consultar_status_servico(sessao, url, "1" if cfg["ambiente"] == "producao" else "2",
                                           UF_SIGLA_PARA_CODIGO[uf], min(int(cfg["timeout_segundos"]), 20))
    except ErroSefaz as e:
        hora = datetime.now().strftime("%H:%M")
        if e.codigo in ("FALHA_CONEXAO", "FALHA_SEFAZ"):
            return StatusSefaz("erro", f"SEFAZ-{uf}: fora do ar ou sem resposta · {hora}")
        return StatusSefaz("erro", f"SEFAZ-{uf}: {e.mensagem[:90]} · {hora}")
    except Exception as e:  # noqa: BLE001
        return StatusSefaz("erro", f"SEFAZ-{uf}: {str(e)[:100]}")
    hora = datetime.now().strftime("%H:%M")
    if ret.cstat == "107":
        tmed = f", tempo médio {ret.tempo_medio}s" if ret.tempo_medio else ""
        return StatusSefaz("ok", f"SEFAZ-{uf}: em operação{tmed} · {hora}")
    if ret.cstat == "656":
        return StatusSefaz("erro", f"SEFAZ-{uf}: consumo indevido (656), nova consulta em 1 hora · {hora}", True)
    nivel = "aviso" if ret.cstat == "108" else "erro"
    obs = f" ({ret.obs})" if ret.obs else ""
    return StatusSefaz(nivel, f"SEFAZ-{uf}: {ret.cstat} {ret.motivo}{obs} · {hora}")


def intervalo_monitor_ms() -> int | None:
    """Intervalo do monitor da SEFAZ (mínimo 5 min) ou None se desligado."""
    try:
        mon = processador.carregar_config()["monitor_sefaz"]
    except BaseException:  # noqa: BLE001
        return None
    if not mon.get("ativo", True):
        return None
    return int(max(5.0, float(mon.get("intervalo_minutos", 10))) * 60_000)


def boletos_ativos() -> bool:
    try:
        return bool(processador.carregar_config()["boletos"]["ativo"])
    except BaseException:  # noqa: BLE001
        return False


def definir_boletos(ativo: bool) -> None:
    cfg = ler_config()
    cfg.setdefault("boletos", {})["ativo"] = bool(ativo)
    gravar_config(cfg)


# ------------------------------------------------------- configurar certificado
def configurar_certificado(arquivo_pfx: str, senha: str) -> str:
    origem = Path(arquivo_pfx)
    cert = Certificado(origem, senha)  # valida senha antes de qualquer alteração
    if cert.vencido:
        raise ErroCertificado(f"o certificado venceu em {cert.validade:%d/%m/%Y}")
    destino_dir = processador.PASTAS["certificados"]
    destino_dir.mkdir(exist_ok=True)
    destino = destino_dir / origem.name
    if origem.resolve() != destino.resolve():
        shutil.copy2(origem, destino)
    segredo.salvar(SENHA_CERT, senha)
    cfg = ler_config()
    item = (cfg.get("certificados") or [{}])[0]
    item.update({"arquivo": f"certificados/{origem.name}", "senha": "",
                 "cnpj": cert.cnpj or item.get("cnpj", ""), "uf": item.get("uf") or cfg.get("uf_autor", "SP")})
    item.setdefault("senha_variavel_ambiente", "DANFE_SENHA_CERT")
    cfg["certificados"] = [item]
    gravar_config(cfg)
    return cert.descricao()


# ------------------------------------------------------------ configurar banco
def configurar_banco(servidor: str, banco: str, usuario: str, senha: str | None, login_windows: bool) -> None:
    cfg = ler_config()
    sql = cfg.setdefault("sql_server", {})
    sql.update({"servidor": servidor.strip(), "banco": banco.strip(),
                "autenticacao_windows": bool(login_windows), "usuario": usuario.strip(), "senha": ""})
    if senha:  # vazio = mantém a senha já gravada
        segredo.salvar(SENHA_SQL, senha)
    gravar_config(cfg)


# --------------------------------------------------------------- geração
class _Saida(io.TextIOBase):
    """Recebe os print() do processamento e repassa linha a linha (sem cores ANSI)."""

    def __init__(self, ao_receber_linha):
        self._f, self._buf = ao_receber_linha, ""

    def write(self, s):
        self._buf += s
        while "\n" in self._buf:
            linha, self._buf = self._buf.split("\n", 1)
            self._f(_ANSI.sub("", linha))
        return len(s)

    def flush(self):
        if self._buf:
            self._f(_ANSI.sub("", self._buf))
            self._buf = ""


def separar_cargas(texto: str) -> list[str]:
    return [c for c in re.split(r"[\s,;]+", texto.strip()) if c]


def separar_numeros(texto: str) -> list[str]:
    return separar_cargas(texto)


def ler_data(texto: str):
    """dd/mm/aaaa (ou dd/mm/aa, ou dd/mm = ano atual) -> date. ValueError se inválida."""
    partes = [p for p in re.split(r"[/.\-]", texto.strip()) if p]
    if len(partes) == 2:
        partes.append(str(datetime.now().year))
    if len(partes) != 3 or not all(p.isdigit() for p in partes):
        raise ValueError(f"data inválida: {texto!r} (use dd/mm/aaaa)")
    d, m, a = (int(p) for p in partes)
    return datetime(a + 2000 if a < 100 else a, m, d).date()


def nomes_por_nf(numeros: list[int]) -> tuple[str, str]:
    """(título, nome do arquivo) do PDF gerado por número de nota."""
    if len(numeros) == 1:
        return f"NF {numeros[0]}", f"NF_{numeros[0]}"
    return (f"NFs {', '.join(map(str, numeros[:3]))}" + (f" e mais {len(numeros) - 3}" if len(numeros) > 3 else ""),
            f"NF_{numeros[0]}_e_mais_{len(numeros) - 1}")


def nomes_por_entrega(inicio, fim, parcial: bool) -> tuple[str, str]:
    """(título, nome do arquivo) do PDF gerado por período de entrega; 'parcial' = só parte das notas."""
    titulo = f"Entrega {inicio:%d/%m/%Y}" + (f" a {fim:%d/%m/%Y}" if fim != inicio else "")
    arquivo = f"ENTREGA_{inicio:%Y%m%d}" + (f"_a_{fim:%Y%m%d}" if fim != inicio else "")
    if parcial:
        titulo += " (seleção)"
        arquivo += datetime.now().strftime("_selecao_%H%M%S")
    return titulo, arquivo


def listar_notas(numeros: list[int] | None, entrega: tuple | None, ao_terminar) -> threading.Thread:
    """Consulta em segundo plano. ao_terminar(lista: list[NotaResumo], erro: str | None)."""

    def trabalho():
        try:
            ao_terminar(processador.listar_notas(numeros, entrega), None)
        except Exception as e:  # noqa: BLE001
            ao_terminar([], f"{type(e).__name__}: {e}")

    t = threading.Thread(target=trabalho, daemon=True)
    t.start()
    return t


def gerar_notas(notas: list, titulo: str, arquivo: str, ao_receber_linha, ao_terminar) -> threading.Thread:
    """Gera um PDF com as notas escolhidas (mesmo retorno de gerar_cargas)."""
    return gerar_cargas([], ao_receber_linha, ao_terminar,
                        executar=lambda rel: processador.executar_notas(notas, titulo, arquivo, rel))


def gerar_cargas(cargas: list[str], ao_receber_linha, ao_terminar, executar=None) -> threading.Thread:
    """Executa em segundo plano. ao_terminar(relatorio: list[dict], erro: str | None)."""

    def trabalho():
        relatorio, erro = [], None
        saida = _Saida(ao_receber_linha)
        try:
            trava.adquirir()
        except trava.EmExecucao as e:
            ao_terminar([], str(e))
            return
        try:
            with redirect_stdout(saida), redirect_stderr(saida):
                if executar is not None:
                    executar(relatorio)
                else:
                    processador.executar_cargas(cargas, relatorio)
        except BaseException as e:  # noqa: BLE001
            erro = f"{type(e).__name__}: {e}"
        finally:
            saida.flush()
            trava.liberar()
        ao_terminar(relatorio, erro)

    t = threading.Thread(target=trabalho, daemon=True)
    t.start()
    return t


def nome_do_pdf(stem: str) -> str:
    """CARGA_1234_INCOMPLETA -> 'Carga 1234 (INCOMPLETA)'; NF_..., ENTREGA_... idem."""
    incompleta = stem.endswith("_INCOMPLETA")
    stem = stem.removesuffix("_INCOMPLETA")
    tipo, _, resto = stem.partition("_")
    rotulo = {"CARGA": "Carga", "NF": "NF", "ENTREGA": "Entrega"}.get(tipo)
    if rotulo is None:
        nome = stem
    elif tipo == "ENTREGA":
        m = re.match(r"(\d{8})(?:_a_(\d{8}))?(_selecao_\d+)?$", resto)
        fmt = lambda s: f"{s[6:]}/{s[4:6]}/{s[:4]}"  # noqa: E731
        nome = (f"Entrega {fmt(m.group(1))}" + (f" a {fmt(m.group(2))}" if m.group(2) else "")
                + (" (seleção)" if m.group(3) else "")) if m else f"Entrega {resto}"
    else:
        nome = f"{rotulo} {resto.replace('_', ' ')}"
    return nome + (" (INCOMPLETA)" if incompleta else "")


def cargas_recentes(limite: int = 200) -> list[tuple[str, Path, datetime]]:
    if not PASTA_CARGAS.is_dir():
        return []
    itens = []
    for pdf in PASTA_CARGAS.glob("*.pdf"):
        nome = nome_do_pdf(pdf.stem)
        itens.append((nome, pdf, datetime.fromtimestamp(pdf.stat().st_mtime)))
    itens.sort(key=lambda x: x[2], reverse=True)
    return itens[:limite]


def abrir(caminho: str | Path, imprimir: bool = False) -> None:
    import os  # noqa: PLC0415
    import subprocess  # noqa: PLC0415
    caminho = str(caminho)
    if sys.platform == "win32":
        if imprimir:
            try:
                os.startfile(caminho, "print")  # noqa: S606 - usa o leitor de PDF padrão
                return
            except OSError:
                pass  # sem programa associado à impressão: apenas abre
        os.startfile(caminho)  # noqa: S606
    else:
        subprocess.Popen(["xdg-open", caminho])  # noqa: S603, S607
