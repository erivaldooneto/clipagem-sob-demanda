# =====================================================================
#  MOTOR DE CLIPAGEM (compartilhado pelos componentes deste fluxo)
#  Busca no Google Notícias com filtro estrito de data e de veículo,
#  captura prints das matérias (Playwright/Chrome) e monta o PDF.
# =====================================================================
import asyncio
import datetime as dt
import json
import os
import re
import subprocess
import sys
import unicodedata
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Fortaleza")
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
         "agosto", "setembro", "outubro", "novembro", "dezembro"]
DIAS = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira",
        "sexta-feira", "sábado", "domingo"]
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

# Catálogo de veículos: nome exibido, domínio e (opcional) caminho obrigatório na URL
CATALOGO_PADRAO = """Diário do Nordeste | diariodonordeste.verdesmares.com.br
O Povo | opovo.com.br
O Estado CE | oestadoce.com.br | pdf: auto
O Otimista | ootimista.com.br | pdf: auto
G1 Ceará | g1.globo.com/ce
Opinião CE | opiniaoce.com.br | pdf: auto
Tribuna do Ceará | tribunadoceara.com.br
CN7 | cn7.com.br"""

APELIDOS = {
    "diario": "diario do nordeste", "dn": "diario do nordeste", "diario do nordeste": "diario do nordeste",
    "povo": "o povo", "o povo": "o povo", "jornal o povo": "o povo",
    "estado": "o estado ce", "o estado": "o estado ce", "o estado ce": "o estado ce", "estado ce": "o estado ce",
    "otimista": "o otimista", "o otimista": "o otimista",
    "g1": "g1 ceara", "g1 ce": "g1 ceara", "g1 ceara": "g1 ceara",
    "opiniao": "opiniao ce", "opiniao ce": "opiniao ce", "opiniao ceara": "opiniao ce",
    "tribuna": "tribuna do ceara", "tribuna do ceara": "tribuna do ceara",
    "cn7": "cn7",
}


def norm(txt: str) -> str:
    txt = unicodedata.normalize("NFKD", str(txt or "")).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ./-]", " ", txt.lower())).strip()


def agora() -> dt.datetime:
    return dt.datetime.now(TZ)


def data_extenso(d) -> str:
    return f"{d.day} de {MESES[d.month - 1]} de {d.year}"


def data_hoje_texto() -> str:
    a = agora()
    return (f"Hoje é {DIAS[a.weekday()]}, {data_extenso(a)} ({a:%d/%m/%Y}), "
            f"{a:%H:%M} no horário de Fortaleza (America/Fortaleza).")


# ---------------------------------------------------------------- veículos
def ler_catalogo(texto: str) -> dict:
    """'Nome | dominio[/caminho] [| pdf: auto|URL]' por linha -> {chave_normalizada: veiculo}.
    'pdf: auto' procura a edição impressa (PDF) publicada no próprio site do jornal;
    'pdf: URL' indica a página onde o jornal lista as edições em PDF."""
    cat = {}
    for linha in (texto or "").splitlines():
        if "|" not in linha:
            continue
        partes = [p.strip() for p in linha.split("|")]
        nome, alvo, extras = partes[0], partes[1], partes[2:]
        alvo = re.sub(r"^https?://", "", alvo).strip("/")
        dominio, _, caminho = alvo.partition("/")
        dominio = dominio.removeprefix("www.")
        pdf = ""
        for ex in extras:
            if ex.lower().startswith("pdf"):
                pdf = ex.split(":", 1)[1].strip() if ":" in ex else "auto"
        cat[norm(nome)] = {"nome": nome, "dominio": dominio, "pdf": pdf,
                           "caminho": ("/" + caminho.strip("/") + "/") if caminho else ""}
    return cat


def resolver_jornais(pedido, catalogo_txt: str = CATALOGO_PADRAO):
    """Converte 'O Povo, Opinião e diariodonordeste...' em lista de veículos.
    Aceita nomes do catálogo, apelidos, 'Nome (dominio)' ou domínios soltos."""
    catalogo = ler_catalogo(CATALOGO_PADRAO)
    catalogo.update(ler_catalogo(catalogo_txt))
    if isinstance(pedido, (list, tuple)):
        partes = [str(p) for p in pedido]
    else:
        partes = [p for linha in re.split(r"[\n,;]", str(pedido or ""))
                  for p in ([linha] if "|" in linha else re.split(r"\s+e\s+", linha))]
    achados, nao_reconhecidos = [], []
    for parte in partes:
        parte = parte.strip(" .-•*")
        if not parte:
            continue
        if "|" in parte:
            achados.extend(ler_catalogo(parte).values())
            continue
        if norm(parte) in ("todos", "todos os jornais", "todas"):
            return list({v["dominio"] + v["caminho"]: v for v in catalogo.values()}.values()), []
        m = re.search(r"\(([^)]+\.[a-z]{2,}[^)]*)\)", parte)
        dominio_txt = m.group(1) if m else (parte if re.fullmatch(r"(https?://)?[\w.-]+\.[a-z]{2,}(/\S*)?", parte.strip()) else "")
        if dominio_txt:
            alvo = re.sub(r"^https?://", "", dominio_txt.strip()).strip("/")
            dom, _, cam = alvo.partition("/")
            dom = dom.removeprefix("www.")
            existente = next((v for v in catalogo.values() if v["dominio"] == dom), None)
            nome = existente["nome"] if existente else (re.sub(r"\(.*\)", "", parte).strip() if m else dom)
            achados.append({"nome": nome, "dominio": dom,
                             "caminho": ("/" + cam.strip("/") + "/") if cam else (existente["caminho"] if existente else "")})
            continue
        chave = norm(parte)
        chave = APELIDOS.get(chave, chave)
        if chave.startswith("jornal "):
            chave = APELIDOS.get(chave[7:], chave[7:])
        if chave in catalogo:
            achados.append(catalogo[chave])
        else:
            nao_reconhecidos.append(parte)
    unicos = list({v["dominio"] + v["caminho"]: v for v in achados}.values())
    padrao = {v["dominio"]: v for v in ler_catalogo(CATALOGO_PADRAO).values()}
    for v in unicos:  # catálogos antigos (sem a coluna pdf) herdam a fonte do catálogo padrão
        v.setdefault("pdf", "")
        if not v["pdf"] and v["dominio"] in padrao:
            v["pdf"] = padrao[v["dominio"]].get("pdf", "")
    return unicos, nao_reconhecidos


# ---------------------------------------------------------------- datas
def interpretar_data(txt, referencia=None):
    """Aceita 2026-11-06, 06/11/2026, 06/11, '6 de novembro [de 2026]', hoje, ontem, anteontem."""
    if txt is None or str(txt).strip() == "":
        return None
    if isinstance(txt, dt.date):
        return txt
    ref = referencia or agora().date()
    t = norm(txt)
    if t in ("hoje",):
        return ref
    if t == "ontem":
        return ref - dt.timedelta(days=1)
    if t == "anteontem":
        return ref - dt.timedelta(days=2)
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", t)
    if m:
        return dt.date(int(m[1]), int(m[2]), int(m[3]))
    m = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{2,4}))?", t)
    if m:
        ano = int(m[3]) if m[3] else ref.year
        ano = ano + 2000 if ano < 100 else ano
        return dt.date(ano, int(m[2]), int(m[1]))
    meses_norm = [norm(x) for x in MESES]
    m = re.fullmatch(r"(\d{1,2}) de ([a-z]+)(?: de (\d{4}))?", t)
    if m and m[2] in meses_norm:
        return dt.date(int(m[3]) if m[3] else ref.year, meses_norm.index(m[2]) + 1, int(m[1]))
    raise ValueError(f"Não entendi a data '{txt}'. Use o formato DD/MM/AAAA.")


def janela_por_datas(data_inicio, data_fim=None):
    """Janela [inicio 00:00, fim 23:59] em Fortaleza. Rejeita datas futuras."""
    hoje = agora().date()
    ini = interpretar_data(data_inicio)
    fim = interpretar_data(data_fim) or ini
    if ini is None:
        raise ValueError("Informe a data (ou o período) da clipagem.")
    if fim < ini:
        ini, fim = fim, ini
    if ini > hoje:
        raise ValueError(
            f"DATA_FUTURA: a data pedida ({ini:%d/%m/%Y}) ainda não chegou. {data_hoje_texto()} "
            "Não é possível fazer clipagem de notícias que ainda não foram publicadas.")
    aviso = ""
    if fim > hoje:
        aviso = f"O período terminava em {fim:%d/%m/%Y}, mas foi limitado até hoje ({hoje:%d/%m/%Y})."
        fim = hoje
    if (fim - ini).days > 31:
        raise ValueError("O período máximo por clipagem é de 31 dias. Divida o pedido em partes menores.")
    # Edição do dia D: o jornal de D é fechado na noite anterior e publicado na madrugada/manhã de D.
    # Por isso a janela começa às 20h do dia anterior e vai até o fim de D (ou até agora, se D for hoje).
    inicio = dt.datetime.combine(ini - dt.timedelta(days=1), dt.time(20, 0), TZ)
    termino = min(dt.datetime.combine(fim, dt.time(23, 59, 59), TZ), agora())
    return inicio, termino, aviso


def janela_diaria(modo: str, momento=None):
    """Janela da execução diária. 'ultimo_dia_util': de ontem (ou sexta, na segunda) no
    mesmo horário até agora — nada publicado no fim de semana se perde. '24h': 24h fixas."""
    fim = momento or agora()
    if "24" in str(modo):
        return fim - dt.timedelta(hours=24), fim
    dias = 3 if fim.weekday() == 0 else (2 if fim.weekday() == 6 else 1)
    return fim - dt.timedelta(days=dias), fim


# ---------------------------------------------------------------- busca
def limpar_termos(palavras) -> list:
    if isinstance(palavras, (list, tuple)):
        itens = palavras
    else:
        itens = re.split(r"[\n,;]", str(palavras or ""))
    vistos, saida = set(), []
    for t in itens:
        t = t.strip().strip('"').strip()
        if t and norm(t) not in vistos:
            vistos.add(norm(t))
            saida.append(t)
    return saida


def _query(termos, veiculo, inicio, fim) -> str:
    termos_q = " OR ".join(f'"{t}"' if " " in t else t for t in termos)
    site = veiculo["dominio"] + (veiculo["caminho"].rstrip("/") if veiculo["caminho"] else "")
    # after/before do Google são aproximados: abrimos 1 dia de folga e filtramos depois
    a = (inicio.date() - dt.timedelta(days=1)).isoformat()
    b = (fim.date() + dt.timedelta(days=1)).isoformat()
    return f"({termos_q}) site:{site} after:{a} before:{b}"


def _baixar_rss(q: str) -> bytes:
    url = ("https://news.google.com/rss/search?" +
           urllib.parse.urlencode({"q": q, "hl": "pt-BR", "gl": "BR", "ceid": "BR:pt-419"}))
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "pt-BR"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def _limpar_html(txt: str) -> str:
    import html as _html
    return re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", txt or ""))).strip()


def parse_rss(xml_bytes: bytes, veiculo: dict, inicio, fim) -> list:
    itens = []
    raiz = ET.fromstring(xml_bytes)
    for it in raiz.iter("item"):
        titulo = (it.findtext("title") or "").strip()
        fonte_el = it.find("source")
        fonte_url = (fonte_el.get("url") if fonte_el is not None else "") or ""
        fonte_nome = (fonte_el.text if fonte_el is not None else "") or ""
        dom_fonte = re.sub(r"^https?://", "", fonte_url).split("/")[0].removeprefix("www.")
        # trava de veículo: só aceita se a fonte for o domínio pedido
        if dom_fonte and not (dom_fonte == veiculo["dominio"] or dom_fonte.endswith("." + veiculo["dominio"])):
            continue
        try:
            pub = parsedate_to_datetime(it.findtext("pubDate")).astimezone(TZ)
        except Exception:
            continue
        # trava de data: só entra o que foi publicado dentro da janela
        if not (inicio <= pub <= fim):
            continue
        if fonte_nome and titulo.endswith(" - " + fonte_nome):
            titulo = titulo[: -len(fonte_nome) - 3]
        itens.append({
            "titulo": titulo.strip(),
            "veiculo": veiculo["nome"],
            "dominio": veiculo["dominio"],
            "caminho": veiculo["caminho"],
            "publicado_em": pub.isoformat(),
            "link": (it.findtext("link") or "").strip(),
            "trecho": _limpar_html(it.findtext("description"))[:300],
        })
    return itens


async def buscar_materias(termos, veiculos, inicio, fim, max_materias=40, log=print) -> list:
    """Uma consulta por veículo (e por lote de 8 termos), em paralelo, com deduplicação."""
    termos = limpar_termos(termos)
    if not termos:
        raise ValueError("Nenhuma palavra-chave informada.")
    lotes = [termos[i:i + 8] for i in range(0, len(termos), 8)]
    sem = asyncio.Semaphore(4)

    async def uma(veiculo, lote):
        q = _query(lote, veiculo, inicio, fim)
        async with sem:
            try:
                xml_bytes = await asyncio.to_thread(_baixar_rss, q)
                return parse_rss(xml_bytes, veiculo, inicio, fim)
            except Exception as e:  # um veículo fora do ar não derruba a clipagem
                log(f"[busca] falha em {veiculo['nome']}: {e}")
                return []

    resultados = await asyncio.gather(*(uma(v, l) for v in veiculos for l in lotes))
    vistos, materias = set(), []
    for lista in resultados:
        for m in lista:
            chave = norm(m["titulo"])[:90]
            if chave in vistos:
                continue
            vistos.add(chave)
            materias.append(m)
    # reparte o limite entre os veículos (um jornal com muitas matérias não "engole" os outros)
    por_veiculo = {}
    for m in sorted(materias, key=lambda m: m["publicado_em"], reverse=True):
        por_veiculo.setdefault(m["veiculo"], []).append(m)
    filas = [por_veiculo.get(v["nome"], []) for v in veiculos]
    escolhidas, limite = [], int(max_materias or 40)
    while len(escolhidas) < limite and any(filas):
        for fila in filas:
            if fila and len(escolhidas) < limite:
                escolhidas.append(fila.pop(0))
    ordem = {v["nome"]: i for i, v in enumerate(veiculos)}
    materias = sorted(escolhidas, key=lambda m: (ordem.get(m["veiculo"], 99), m["publicado_em"]))
    for i, m in enumerate(materias, 1):
        m["id"] = f"m{i}"
    return materias


# ---------------------------------------------------------------- edições impressas (PDF)
def _http_get(url, timeout=40, limite_mb=80) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "pt-BR"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        dados = r.read(limite_mb * 1024 * 1024 + 1)
    if len(dados) > limite_mb * 1024 * 1024:
        raise RuntimeError("arquivo maior que o limite")
    return dados


def datas_no_nome(texto: str, ano_ref: int) -> set:
    """Datas presentes em nomes de arquivo/títulos: 12-11-2026, 12_11_2026, 2026-11-12, 12.11.26,
    e edições de fim de semana como 28_29-03-2026 ou 17e18-01-2026."""
    t = urllib.parse.unquote(str(texto or "")).lower()
    achadas = set()
    for a, m, d in re.findall(r"(20\d{2})[-_.](\d{1,2})[-_.](\d{1,2})", t):
        achadas.add((int(a), int(m), int(d)))
    for d1, d2, m, a in re.findall(r"(?<!\d)(\d{1,2})(?:[-_ ]?e[-_ ]?|[-_])(\d{1,2})[-_.](\d{1,2})[-_.](\d{2,4})(?!\d)", t):
        a = int(a) + (2000 if len(a) == 2 else 0)
        achadas.update({(a, int(m), int(d1)), (a, int(m), int(d2))})
    for d, m, a in re.findall(r"(?<!\d)(\d{1,2})[-_.](\d{1,2})[-_.](\d{2,4})(?!\d)", t):
        a = int(a) + (2000 if len(a) == 2 else 0)
        achadas.add((a, int(m), int(d)))
    validas = set()
    for a, m, d in achadas:
        try:
            validas.add(dt.date(a, m, d))
        except ValueError:
            pass
    return validas


def _pdfs_wordpress(dominio, data, log=print) -> list:
    """Sites em WordPress (Opinião CE, O Otimista, O Estado...) publicam a edição como mídia PDF."""
    achados = []
    depois = (data - dt.timedelta(days=4)).isoformat() + "T00:00:00"
    for host in (dominio, "www." + dominio, "api." + dominio):
        url = (f"https://{host}/wp-json/wp/v2/media?mime_type=application/pdf&per_page=40"
               f"&orderby=date&after={depois}&_fields=date,source_url,title")
        try:
            itens = json.loads(_http_get(url, timeout=20))
        except Exception:
            continue
        for it in itens if isinstance(itens, list) else []:
            src = it.get("source_url", "")
            titulo = (it.get("title") or {}).get("rendered", "") if isinstance(it.get("title"), dict) else ""
            datas = datas_no_nome(src.rsplit("/", 1)[-1] + " " + titulo, data.year)
            try:
                publicado = dt.date.fromisoformat(it.get("date", "")[:10])
            except ValueError:
                publicado = None
            if data in datas or (not datas and publicado in (data, data - dt.timedelta(days=1))):
                achados.append(src)
        if achados:
            break
    return list(dict.fromkeys(achados))


def _pdfs_na_pagina(url_pagina, data) -> list:
    html = _http_get(url_pagina, timeout=25, limite_mb=10).decode("utf-8", "ignore")
    links = re.findall(r'href=["\']([^"\']+\.pdf(?:\?[^"\']*)?)["\']', html, re.I)
    saida = []
    for l in links:
        l = urllib.parse.urljoin(url_pagina, l)
        if data in datas_no_nome(l.rsplit("/", 1)[-1], data.year):
            saida.append(l)
    return list(dict.fromkeys(saida))


def _veiculo_do_arquivo(nome_arquivo, veiculos):
    alvo = norm(nome_arquivo).replace(" ", "")
    for v in veiculos:
        chaves = {norm(v["nome"]).replace(" ", ""), v["dominio"].split(".")[0]}
        chaves |= {k.replace(" ", "") for k, val in APELIDOS.items() if val == norm(v["nome"]) and len(k) > 3}
        if any(k and k in alvo for k in chaves):
            return v
    return None


def localizar_edicoes(veiculos, data, pasta_edicoes, pasta_trabalho, log=print) -> list:
    """Retorna [{'veiculo', 'arquivo', 'origem'}] com os PDFs da edição do dia `data`:
    1) PDFs que você colocar em <pasta_edicoes> (ou <pasta_edicoes>/AAAA-MM-DD/) — use para jornais
       de assinatura (Diário do Nordeste, O Povo): baixe a edição logado e solte o arquivo na pasta;
    2) PDFs publicados abertamente no site do jornal (catálogo com 'pdf: auto' ou 'pdf: URL')."""
    edicoes = []
    pasta_edicoes = os.path.expanduser(pasta_edicoes or "")
    if pasta_edicoes and os.path.isdir(pasta_edicoes):
        candidatos = []
        sub = os.path.join(pasta_edicoes, data.isoformat())
        if os.path.isdir(sub):
            candidatos += [os.path.join(sub, a) for a in os.listdir(sub) if a.lower().endswith(".pdf")]
        for a in os.listdir(pasta_edicoes):
            if a.lower().endswith(".pdf") and data in datas_no_nome(a, data.year):
                candidatos.append(os.path.join(pasta_edicoes, a))
        for arq in candidatos:
            v = _veiculo_do_arquivo(os.path.basename(arq), veiculos)
            if v is None and veiculos and len(veiculos) > 1:
                log(f"[edições] {os.path.basename(arq)}: não identifiquei o jornal pelo nome do arquivo; "
                    "inclua o nome do jornal no arquivo (ex.: OPovo_12-11-2026.pdf)")
                continue
            edicoes.append({"veiculo": v or veiculos[0], "arquivo": arq, "origem": "pasta"})
    ja_tem = {e["veiculo"]["nome"] for e in edicoes}
    os.makedirs(pasta_trabalho, exist_ok=True)
    for v in veiculos:
        if not v.get("pdf") or v["nome"] in ja_tem:
            continue
        try:
            urls = (_pdfs_wordpress(v["dominio"], data, log) if v["pdf"].lower() == "auto"
                    else _pdfs_na_pagina(v["pdf"], data))
        except Exception as e:
            log(f"[edições] {v['nome']}: não consegui listar as edições ({e})")
            continue
        for i, url in enumerate(urls[:2]):
            destino = os.path.join(pasta_trabalho, f"{norm(v['nome']).replace(' ', '_')}_{data.isoformat()}_{i + 1}.pdf")
            try:
                if not os.path.exists(destino):
                    with open(destino, "wb") as f:
                        f.write(_http_get(url))
                edicoes.append({"veiculo": v, "arquivo": destino, "origem": url})
                log(f"[edições] {v['nome']}: edição de {data:%d/%m} baixada")
            except Exception as e:
                log(f"[edições] {v['nome']}: falha ao baixar {url} ({e})")
        if not urls:
            log(f"[edições] {v['nome']}: nenhuma edição em PDF de {data:%d/%m} encontrada no site")
    return edicoes


def _casa_termo(termo, texto_norm, texto_colado):
    t = norm(termo)
    if not t:
        return False
    if re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", texto_norm):
        return True
    colado = t.replace(" ", "")
    return len(colado) >= 8 and colado in texto_colado  # tolera ligaduras quebradas ("reafi rma")


def paginas_com_termos(edicoes, termos, data, log=print) -> list:
    """Lê cada PDF e devolve as páginas que citam os termos, como itens de clipagem."""
    from pypdf import PdfReader
    itens = []
    for ed in edicoes:
        try:
            leitor = PdfReader(ed["arquivo"])
        except Exception as e:
            log(f"[edições] não consegui abrir {os.path.basename(ed['arquivo'])}: {e}")
            continue
        for n, pagina in enumerate(leitor.pages):
            try:
                bruto = pagina.extract_text() or ""
            except Exception:
                bruto = ""
            texto = norm(bruto)
            colado = texto.replace(" ", "")
            achados = [t for t in termos if _casa_termo(t, texto, colado)]
            if not achados:
                continue
            pos = texto.find(norm(achados[0]))
            trecho = re.sub(r"\s+", " ", bruto)
            trecho_norm_pos = max(0, pos - 120) if pos >= 0 else 0
            itens.append({
                "tipo": "impresso",
                "titulo": f"Edição impressa de {data:%d/%m/%Y} · página {n + 1}",
                "veiculo": ed["veiculo"]["nome"],
                "dominio": ed["veiculo"]["dominio"],
                "caminho": "",
                "publicado_em": dt.datetime.combine(data, dt.time(6, 0), TZ).isoformat(),
                "link": ed["origem"] if str(ed["origem"]).startswith("http") else "",
                "arquivo_pdf": ed["arquivo"],
                "pagina": n,
                "termos": achados,
                "trecho": trecho[trecho_norm_pos:trecho_norm_pos + 320],
            })
    return itens


def buscar_edicoes(termos, veiculos, datas, pasta_edicoes, pasta_trabalho, log=print, max_paginas=20,
                   relatorio=None) -> list:
    termos = limpar_termos(termos)
    itens = []

    def registrar(msg):
        log(msg)
        if relatorio is not None:
            relatorio.append(msg.replace("[edições] ", ""))

    for d in datas:
        eds = localizar_edicoes(veiculos, d, pasta_edicoes, pasta_trabalho, registrar)
        for e in eds:
            if e["origem"] == "pasta":
                registrar(f"[edições] {e['veiculo']['nome']}: edição de {d:%d/%m} lida da pasta de edições")
        sem_fonte = [v["nome"] for v in veiculos if not v.get("pdf") and v["nome"] not in {e["veiculo"]["nome"] for e in eds}]
        if sem_fonte:
            registrar(f"[edições] sem PDF de {d:%d/%m} para {', '.join(sem_fonte)} (assinatura ou sem edição em PDF "
                      "aberta: coloque o PDF na pasta de edições para incluir)")
        itens += paginas_com_termos(eds, termos, d, registrar)
    itens.sort(key=lambda m: -len(m["termos"]))
    itens = itens[:max_paginas]
    for i, m in enumerate(itens, 1):
        m["id"] = f"p{i}"
    return itens


# ---------------------------------------------------------------- prints
JS_LIMPAR = r"""() => {
  const sels = ['[id*="cookie" i]','[class*="cookie" i]','[id*="consent" i]','[class*="consent" i]',
    '[class*="lgpd" i]','[id*="lgpd" i]','[class*="paywall" i]','[id*="paywall" i]','[class*="newsletter" i]',
    '[class*="popup" i]','[id*="popup" i]','[class*="onesignal" i]','[id*="onesignal" i]',
    '[class*="modal-backdrop" i]','[id*="google_ads" i]','[class*="ad-slot" i]','[class*="publicidade" i]'];
  for (const s of sels) document.querySelectorAll(s).forEach(e => {
    if (e !== document.body && e !== document.documentElement && !e.querySelector('article, h1')) e.remove();
  });
  const vh = window.innerHeight;
  for (const e of Array.from(document.querySelectorAll('body *'))) {
    const cs = getComputedStyle(e);
    if (cs.position === 'fixed' || cs.position === 'sticky') {
      const r = e.getBoundingClientRect();
      if (r.height > vh * 0.25 || r.top > vh * 0.5) e.remove();
    }
  }
  for (const el of [document.documentElement, document.body]) {
    el.style.setProperty('overflow', 'auto', 'important');
    el.classList.remove('modal-open', 'no-scroll', 'noscroll', 'overflow-hidden');
  }
}"""


LARG, ALT = 1240, 1754  # proporção A4


async def _abrir_navegador(p):
    try:
        return await p.chromium.launch(channel="chrome", headless=True)  # Chrome instalado no Mac
    except Exception:
        return await p.chromium.launch(headless=True)  # Chromium do Playwright


async def _aceitar_cookies(page):
    for rotulo in ("Aceitar", "Aceito", "Concordo", "Entendi", "Prosseguir", "Ok, entendi", "OK"):
        try:
            await page.get_by_role("button", name=re.compile(f"^{rotulo}", re.I)).first.click(timeout=700)
            await page.wait_for_timeout(300)
            return
        except Exception:
            pass


async def capturar_prints(materias, pasta, modo="a4", paginas_max=3, log=print, somente_url=False):
    """Abre cada matéria, segue o redirecionamento do Google Notícias até o site do jornal,
    limpa banners/cookies e salva o(s) print(s) em JPEG. Erros ficam registrados por matéria."""
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        for m in materias:
            m["erro_print"] = "Playwright não instalado (veja o README)."
        return materias
    os.makedirs(pasta, exist_ok=True)
    async with async_playwright() as p:
        browser = await _abrir_navegador(p)
        ctx = await browser.new_context(viewport={"width": LARG, "height": ALT}, locale="pt-BR",
                                        timezone_id="America/Fortaleza", user_agent=UA)
        for m in materias:
            if m.get("tipo") == "impresso":
                continue
            page = await ctx.new_page()
            try:
                await page.goto(m["link"], wait_until="domcontentloaded", timeout=45000)
                if "news.google." in page.url:
                    try:
                        await page.wait_for_url(lambda u: "news.google." not in u, timeout=25000)
                    except Exception:
                        pass
                if "news.google." in page.url:
                    raise RuntimeError("não foi possível chegar ao site do jornal")
                m["url"] = page.url
                if m.get("caminho") and m["caminho"] not in urllib.parse.urlparse(page.url).path + "/":
                    m["fora_do_caminho"] = True  # ex.: G1 nacional quando o pedido é G1 Ceará
                    continue
                if somente_url:
                    continue
                try:
                    await page.wait_for_load_state("networkidle", timeout=12000)
                except Exception:
                    pass
                await _aceitar_cookies(page)
                await page.evaluate("window.scrollTo(0, 1600)")
                await page.wait_for_timeout(900)
                await page.evaluate("window.scrollTo(0, 0)")
                await page.wait_for_timeout(500)
                await page.evaluate(JS_LIMPAR)
                await page.wait_for_timeout(300)
                base = os.path.join(pasta, m["id"])
                if modo == "inteira":
                    altura = await page.evaluate("document.documentElement.scrollHeight")
                    altura = int(min(altura, ALT * int(paginas_max or 3)))
                    arq = base + "_full.jpg"
                    await page.screenshot(path=arq, type="jpeg", quality=80, full_page=True,
                                          clip={"x": 0, "y": 0, "width": LARG, "height": altura})
                    m["prints"] = _fatiar(arq, ALT)
                else:
                    arq = base + ".jpg"
                    await page.screenshot(path=arq, type="jpeg", quality=80)
                    m["prints"] = [arq]
                log(f"[print] ok: {m['veiculo']} - {m['titulo'][:60]}")
            except Exception as e:
                m["erro_print"] = str(e).splitlines()[0][:160]
                log(f"[print] falhou: {m.get('titulo', '')[:60]} -> {e}")
            finally:
                await page.close()
        await browser.close()
    return [m for m in materias if not m.get("fora_do_caminho")]


def _fatiar(arquivo, altura_pagina):
    try:
        from PIL import Image
    except ImportError:
        return [arquivo]
    img = Image.open(arquivo)
    partes = []
    for i, y in enumerate(range(0, img.height, altura_pagina)):
        if img.height - y < 200 and i > 0:  # sobra muito pequena: descarta
            break
        arq = arquivo.replace("_full.jpg", f"_p{i + 1}.jpg")
        img.crop((0, y, img.width, min(y + altura_pagina, img.height))).save(arq, quality=80)
        partes.append(arq)
    return partes


# ---------------------------------------------------------------- PDF
def _cor(hexa):
    from reportlab.lib.colors import HexColor
    return HexColor(hexa)


def _escrever(c, texto, x, y, largura, fonte="Helvetica", tam=10, entrelinha=None, cor="#1F2933", max_linhas=None):
    from reportlab.lib.utils import simpleSplit
    entrelinha = entrelinha or tam * 1.35
    c.setFont(fonte, tam)
    c.setFillColor(_cor(cor))
    linhas = simpleSplit(str(texto or ""), fonte, tam, largura)
    if max_linhas and len(linhas) > max_linhas:
        linhas = linhas[:max_linhas]
        linhas[-1] = linhas[-1].rstrip()[:-1] + "…"
    for ln in linhas:
        c.drawString(x, y, ln)
        y -= entrelinha
    return y


def _fmt_pub(m):
    if m.get("tipo") == "impresso":
        return f"edição impressa · p. {m.get('pagina', 0) + 1}"
    try:
        d = dt.datetime.fromisoformat(m["publicado_em"])
        return f"{d:%d/%m/%Y} às {d:%H:%M}"
    except Exception:
        return ""


def _paginas_conteudo(c, materias, titulo_indice, sintese, cor_destaque):
    from reportlab.lib.pagesizes import A4
    W, H = A4
    M = 42
    # --- índice / síntese
    c.setFillColor(_cor("#FFFFFF"))
    c.rect(0, 0, W, H, fill=1, stroke=0)
    c.setFillColor(_cor(cor_destaque))
    c.rect(M, H - 64, 36, 4, fill=1, stroke=0)
    y = _escrever(c, titulo_indice, M, H - 90, W - 2 * M, "Helvetica-Bold", 20, cor="#111827")
    if sintese:
        y = _escrever(c, "SÍNTESE DO DIA", M, y - 10, W - 2 * M, "Helvetica-Bold", 8.5, cor=cor_destaque)
        y = _escrever(c, sintese, M, y - 2, W - 2 * M, "Helvetica", 10, 14.5, cor="#374151", max_linhas=16)
        y -= 8
    y -= 6
    for n, m in enumerate(materias, 1):
        bloco = 58 if m.get("resumo") else 40
        if y < M + bloco:
            c.showPage()
            y = H - M
        c.setFillColor(_cor(cor_destaque))
        c.setFont("Helvetica-Bold", 9)
        c.drawString(M, y, f"{n:02d}")
        _escrever(c, f"{m['veiculo'].upper()}  •  {_fmt_pub(m)}", M + 24, y, W - 2 * M - 24, "Helvetica-Bold", 7.5, cor="#6B7280")
        y2 = _escrever(c, m["titulo"], M + 24, y - 12, W - 2 * M - 24, "Helvetica-Bold", 10.5, 13.5, cor="#111827", max_linhas=2)
        url = m.get("url") or m.get("link")
        if url:
            c.linkURL(url, (M + 24, y2 + 2, W - M, y - 2), relative=0)
        if m.get("resumo"):
            y2 = _escrever(c, m["resumo"], M + 24, y2 - 1, W - 2 * M - 24, "Helvetica", 8.8, 12, cor="#4B5563", max_linhas=3)
        y = y2 - 10
    c.showPage()

    # --- uma folha por print
    total = len(materias)
    for n, m in enumerate(materias, 1):
        imagens = m.get("prints") or [None]
        for k, img in enumerate(imagens):
            c.setFillColor(_cor("#FFFFFF"))
            c.rect(0, 0, W, H, fill=1, stroke=0)
            c.setFillColor(_cor("#111827"))
            c.rect(0, H - 52, W, 52, fill=1, stroke=0)
            c.setFillColor(_cor(cor_destaque))
            c.rect(0, H - 52, 6, 52, fill=1, stroke=0)
            sufixo = f"  ({k + 1}/{len(imagens)})" if len(imagens) > 1 else ""
            _escrever(c, f"{n:02d}/{total:02d}  •  {m['veiculo'].upper()}  •  {_fmt_pub(m)}{sufixo}",
                      22, H - 20, W - 44, "Helvetica-Bold", 7.5, cor="#D1D5DB")
            url = m.get("url") or m.get("link") or ""
            impresso = m.get("tipo") == "impresso"
            rotulo = "VER PDF DA EDIÇÃO >" if impresso else "ABRIR MATÉRIA NO SITE >"
            _escrever(c, m["titulo"], 22, H - 36, W - 44 - (150 if url else 0), "Helvetica-Bold", 10, cor="#FFFFFF", max_linhas=1)
            if url:  # botão de link visível em toda folha: se o print vier cortado, o leitor abre a matéria
                c.setFillColor(_cor(cor_destaque))
                c.roundRect(W - 168, H - 44, 150, 20, 4, fill=1, stroke=0)
                c.setFillColor(_cor("#FFFFFF"))
                c.setFont("Helvetica-Bold", 7.5)
                c.drawCentredString(W - 93, H - 37, rotulo)
                c.linkURL(url, (W - 168, H - 44, W - 18, H - 24), relative=0)
            area_top, area_bot = H - 60, 34
            if impresso:
                m["_pagina_destino"] = c.getPageNumber() - 1  # a página do jornal entra aqui depois (vetorial)
                m["_area"] = (12, area_bot, W - 24, area_top - area_bot)
            elif img and os.path.exists(img):
                from reportlab.lib.utils import ImageReader
                ir = ImageReader(img)
                iw, ih = ir.getSize()
                escala = min((W - 24) / iw, (area_top - area_bot) / ih)
                w, h = iw * escala, ih * escala
                x = (W - w) / 2
                c.drawImage(ir, x, area_top - h, w, h)
                c.setStrokeColor(_cor("#E5E7EB"))
                c.rect(x, area_top - h, w, h, fill=0, stroke=1)
            else:
                y = _escrever(c, m["titulo"], 42, H - 110, W - 84, "Times-Bold", 20, 25, cor="#111827")
                if m.get("resumo") or m.get("trecho"):
                    y = _escrever(c, m.get("resumo") or m.get("trecho"), 42, y - 8, W - 84, "Helvetica", 11, 16, cor="#374151")
                _escrever(c, "Print indisponível para esta matéria" + (f" ({m['erro_print']})" if m.get("erro_print") else "") +
                          ". Acesse pelo link abaixo.", 42, y - 14, W - 84, "Helvetica-Oblique", 9, cor="#9CA3AF")
            c.setFont("Helvetica", 7)
            c.setFillColor(_cor("#6B7280"))
            if impresso and not url:
                url_txt = f"edição impressa (arquivo {os.path.basename(m.get('arquivo_pdf', ''))})"
            else:
                url_txt = url
            fonte_txt = "Fonte: " + (url_txt if len(url_txt) < 120 else url_txt[:117] + "...")
            c.drawString(22, 16, fonte_txt)
            if url:
                c.linkURL(url, (22, 12, W - 60, 24), relative=0)
            c.drawRightString(W - 22, 16, f"{c.getPageNumber()}")
            c.showPage()


def gerar_pdf(caminho_pdf, materias, capa, titulo_indice="Matérias desta edição", sintese="",
              cor_destaque="#0E7C66"):
    """capa = {'tipo': 'arquivo', 'pdf': ..., 'data': {...}} ou {'tipo': 'propria', ...}"""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    os.makedirs(os.path.dirname(caminho_pdf) or ".", exist_ok=True)
    tmp_conteudo = caminho_pdf + ".conteudo.tmp.pdf"
    c = canvas.Canvas(tmp_conteudo, pagesize=A4)
    c.setTitle(titulo_indice)
    if capa.get("tipo") == "propria":
        _capa_propria(c, capa)
    _paginas_conteudo(c, materias, titulo_indice, sintese, cor_destaque)
    c.save()
    _inserir_paginas_impressas(tmp_conteudo, materias)
    if capa.get("tipo") == "arquivo" and capa.get("pdf") and os.path.exists(capa["pdf"]):
        _juntar_com_capa(capa, tmp_conteudo, caminho_pdf)
        os.remove(tmp_conteudo)
    else:
        os.replace(tmp_conteudo, caminho_pdf)
    return caminho_pdf


def _inserir_paginas_impressas(conteudo_pdf, materias):
    """Coloca a página original do jornal (vetorial, sem perder qualidade) na folha reservada."""
    impressos = [m for m in materias if m.get("tipo") == "impresso" and "_pagina_destino" in m]
    if not impressos:
        return
    from pypdf import PdfReader, PdfWriter, Transformation
    destino = PdfReader(conteudo_pdf)
    w = PdfWriter()
    w.append(destino)
    leitores = {}
    for m in impressos:
        try:
            if m["arquivo_pdf"] not in leitores:
                leitores[m["arquivo_pdf"]] = PdfReader(m["arquivo_pdf"])
            src = leitores[m["arquivo_pdf"]].pages[m["pagina"]]
            caixa = src.cropbox
            sw, sh = float(caixa.width), float(caixa.height)
            x0, y0, aw, ah = m["_area"]
            esc = min(aw / sw, ah / sh)
            dx = x0 + (aw - sw * esc) / 2 - float(caixa.left) * esc
            dy = y0 + (ah - sh * esc) / 2 - float(caixa.bottom) * esc
            w.pages[m["_pagina_destino"]].merge_transformed_page(src, Transformation().scale(esc).translate(dx, dy))
        except Exception as e:
            m["erro_print"] = f"página do PDF indisponível ({e})"
    tmp = conteudo_pdf + ".imp"
    with open(tmp, "wb") as f:
        w.write(f)
    os.replace(tmp, conteudo_pdf)


def _juntar_com_capa(capa, conteudo_pdf, saida):
    """Carimba a data por extenso na capa oficial (PDF) e junta com o conteúdo."""
    import io
    from pypdf import PdfReader, PdfWriter
    from reportlab.pdfgen import canvas
    leitor = PdfReader(capa["pdf"])
    pagina = leitor.pages[0]
    W, H = float(pagina.mediabox.width), float(pagina.mediabox.height)
    d = capa.get("data", {})
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(W, H))
    if d.get("apagar"):
        x, y, w, h = d["apagar"]
        c.setFillColor(_cor(d.get("cor_fundo", "#FFFFFF")))
        c.rect(x, y, w, h, fill=1, stroke=0)
    c.setFillColor(_cor(d.get("cor", "#4A5568")))
    c.setFont(d.get("fonte", "Times-Roman"), float(d.get("tamanho", 18)))
    texto = d.get("texto") or data_extenso(agora())
    xc = float(d.get("x", W / 2))
    c.drawCentredString(xc, float(d.get("y", 385)), texto)
    c.save()
    buf.seek(0)
    pagina.merge_page(PdfReader(buf).pages[0])
    w = PdfWriter()
    w.add_page(pagina)
    for p in PdfReader(conteudo_pdf).pages:
        w.add_page(p)
    with open(saida, "wb") as f:
        w.write(f)


def _capa_propria(c, capa):
    """Capa editorial do agente: tema, período, veículos e data."""
    from reportlab.lib.pagesizes import A4
    W, H = A4
    tinta, papel, destaque = "#13202E", "#F6F2EA", capa.get("cor_destaque", "#E8A33D")
    c.setFillColor(_cor(papel))
    c.rect(0, 0, W, H, fill=1, stroke=0)
    c.setFillColor(_cor(tinta))
    c.rect(0, H * 0.42, W, H * 0.58, fill=1, stroke=0)
    c.setFillColor(_cor(destaque))
    c.rect(48, H - 92, 44, 5, fill=1, stroke=0)
    _escrever(c, "CLIPAGEM DE IMPRENSA", 48, H - 118, W - 96, "Helvetica-Bold", 11, cor=destaque)
    y = _escrever(c, capa.get("tema", "Clipagem"), 48, H - 175, W - 96, "Times-Bold", 40, 44, cor="#FFFFFF", max_linhas=4)
    if capa.get("palavras"):
        _escrever(c, capa["palavras"], 48, y - 10, W - 96, "Helvetica", 10, 14, cor="#AAB6C4", max_linhas=3)
    # faixa inferior da área escura com o período
    c.setFillColor(_cor(destaque))
    c.rect(48, H * 0.42 + 64, 4, 52, fill=1, stroke=0)
    _escrever(c, "PERÍODO", 62, H * 0.42 + 104, 300, "Helvetica-Bold", 8, cor="#AAB6C4")
    _escrever(c, capa.get("periodo", ""), 62, H * 0.42 + 80, W - 110, "Times-Roman", 22, cor="#FFFFFF")
    # bloco claro
    y = H * 0.42 - 56
    for rotulo, valor in (("VEÍCULOS", capa.get("veiculos", "")),
                          ("MATÉRIAS", str(capa.get("total", "")))):
        _escrever(c, rotulo, 48, y, 200, "Helvetica-Bold", 8, cor="#7A8796")
        y = _escrever(c, valor, 48, y - 18, W - 96, "Helvetica", 13, 18, cor=tinta, max_linhas=4) - 22
    c.setStrokeColor(_cor("#D9D2C5"))
    c.line(48, 74, W - 48, 74)
    _escrever(c, f"Gerado em {data_extenso(agora())}", 48, 54, 300, "Helvetica", 9, cor="#7A8796")
    c.setFont("Helvetica-Bold", 9)
    c.setFillColor(_cor(tinta))
    c.drawRightString(W - 48, 54, capa.get("assinatura", "Agente de Clipagem"))
    c.showPage()


def abrir_arquivo(caminho):
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["open", caminho])
        elif os.name == "nt":
            os.startfile(caminho)  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", caminho])
    except Exception:
        pass


def extrair_json(texto: str):
    """Extrai o primeiro objeto JSON de uma resposta de LLM (tolera ```json ... ```)."""
    if not texto:
        return None
    texto = re.sub(r"```(?:json)?", "", str(texto))
    ini, fim = texto.find("{"), texto.rfind("}")
    if ini < 0 or fim <= ini:
        return None
    try:
        return json.loads(texto[ini:fim + 1])
    except Exception:
        return None


def links_markdown(materias) -> str:
    linhas, atual = [], None
    for m in materias:
        if m["veiculo"] != atual:
            atual = m["veiculo"]
            linhas.append(f"\n**{atual}**")
        url = m.get("url") or m.get("link")
        if m.get("tipo") == "impresso":
            extra = f" (termos: {', '.join(m.get('termos', []))})"
            linhas.append(f"- [{m['titulo']}]({url}){extra}" if url else f"- {m['titulo']}{extra} — no PDF da clipagem")
        else:
            linhas.append(f"- [{m['titulo']}]({url}) — {_fmt_pub(m)}")
    return "\n".join(linhas).strip()
# ======================= fim do motor =======================
