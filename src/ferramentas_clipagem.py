from langchain_core.tools import StructuredTool
from lfx.custom import Component
from lfx.io import BoolInput, DropdownInput, IntInput, MessageTextInput, MultilineInput, Output
from pydantic import BaseModel, Field


class _ArgsBuscar(BaseModel):
    tema: str = Field(description="Tema da clipagem, ex.: 'eventos culturais em Fortaleza'.")
    palavras_chave: list[str] = Field(description="3 a 12 termos de busca em português ligados ao tema "
                                                  "(sinônimos, nomes próprios, expressões usadas pela imprensa).")
    jornais: list[str] = Field(description="Veículos pedidos pelo usuário, por nome ('O Povo', 'Opinião') ou "
                                           "domínio ('opovo.com.br'). Use ['todos'] para todo o catálogo.")
    data_inicio: str = Field(description="Data inicial no formato AAAA-MM-DD.")
    data_fim: str | None = Field(default=None, description="Data final AAAA-MM-DD. Omitir quando for um único dia.")


class _ArgsGerar(BaseModel):
    busca_id: str = Field(description="Código retornado por buscar_materias. Use 'ultima' para a busca mais recente.")
    ids: list[str] | None = Field(default=None, description="IDs das matérias a incluir (ex.: ['m1','m4','p2']). "
                                                            "Omitir para incluir todas.")


class FerramentasClipagem(Component):
    display_name = "Ferramentas de Clipagem"
    description = ("Ferramentas para o agente: data de hoje (Fortaleza), catálogo de jornais, "
                   "buscar matérias por tema/veículo/data (sites e edições em PDF) e gerar a clipagem: "
                   "PDF com o print de cada matéria + link para a matéria completa.")
    icon = "Newspaper"
    name = "FerramentasClipagem"

    inputs = [
        MessageTextInput(name="pasta_saida", display_name="Pasta de saída", value="~/Desktop/Clipagens"),
        MultilineInput(name="catalogo", display_name="Catálogo de veículos (Nome | domínio)", value=CATALOGO_PADRAO,
                       info="Acrescente uma linha por veículo. Um caminho após o domínio restringe a seção (ex.: g1.globo.com/ce)."),
        IntInput(name="max_materias", display_name="Máximo de matérias por busca", value=30),
        DropdownInput(name="modo_print", display_name="Formato dos prints",
                      options=["Primeira tela (1 página A4 por matéria)", "Página inteira (até 3 páginas por matéria)"],
                      value="Primeira tela (1 página A4 por matéria)"),
        BoolInput(name="buscar_edicoes", display_name="Buscar também nas edições em PDF (jornal impresso)", value=True),
        MessageTextInput(name="pasta_edicoes", display_name="Pasta das edições em PDF", value="~/Desktop/Clipagens/Edicoes",
                         info="Solte aqui PDFs de jornais de assinatura com o nome do jornal e a data no arquivo "
                              "(ex.: OPovo_12-11-2026.pdf). PDFs abertos no site do jornal são baixados sozinhos."),
        BoolInput(name="abrir_pdf", display_name="Abrir o PDF ao terminar", value=True),
        MessageTextInput(name="cor_destaque", display_name="Cor de destaque da capa", value="#E8A33D", advanced=True),
    ]
    outputs = [Output(display_name="Ferramentas", name="ferramentas", method="montar_ferramentas", types=["Tool"])]

    # ---------------------------------------------------------- utilidades
    def _pasta(self):
        return os.path.expanduser(self.pasta_saida or "~/Desktop/Clipagens")

    def _cache(self, busca_id):
        pasta = os.path.join(self._pasta(), ".buscas")
        os.makedirs(pasta, exist_ok=True)
        if busca_id in (None, "", "ultima", "última"):
            arquivos = sorted((os.path.join(pasta, a) for a in os.listdir(pasta) if a.endswith(".json")),
                              key=os.path.getmtime)
            return arquivos[-1] if arquivos else None
        return os.path.join(pasta, f"{re.sub(r'[^A-Za-z0-9-]', '', busca_id)}.json")

    # ---------------------------------------------------------- ferramentas
    async def _data_de_hoje(self) -> str:
        return data_hoje_texto()

    async def _listar_jornais(self) -> str:
        cat = ler_catalogo(CATALOGO_PADRAO)
        cat.update(ler_catalogo(self.catalogo))
        return "Veículos disponíveis:\n" + "\n".join(f"- {v['nome']} ({v['dominio']}{v['caminho'].rstrip('/')})"
                                                    for v in cat.values())

    async def _buscar(self, tema, palavras_chave, jornais, data_inicio, data_fim=None) -> str:
        try:
            inicio, fim, aviso = janela_por_datas(data_inicio, data_fim)
        except ValueError as e:
            return f"ERRO: {e}"
        veiculos, nao_reconhecidos = resolver_jornais(jornais, self.catalogo)
        if not veiculos:
            return ("ERRO: nenhum veículo reconhecido em " + ", ".join(nao_reconhecidos or ["(vazio)"]) +
                    ". Peça ao usuário o nome ou o site do jornal. " + await self._listar_jornais())
        termos = limpar_termos(palavras_chave) or [tema]
        materias = await buscar_materias(termos, veiculos, inicio, fim, self.max_materias, log=self.log)
        busca_id = uuid.uuid4().hex[:6]
        impressos, relatorio = [], []
        d_ini = interpretar_data(data_inicio)
        d_fim = min(interpretar_data(data_fim) or d_ini, agora().date())
        datas_ed = [d_ini + dt.timedelta(days=i) for i in range(min((d_fim - d_ini).days + 1, 7))]
        if self.buscar_edicoes:
            pasta_ed = os.path.expanduser(self.pasta_edicoes or os.path.join(self._pasta(), "Edicoes"))
            os.makedirs(pasta_ed, exist_ok=True)
            relatorio = []
            impressos = await asyncio.to_thread(buscar_edicoes, termos, veiculos, datas_ed, pasta_ed,
                                                os.path.join(self._pasta(), ".buscas", busca_id, "edicoes"), self.log,
                                                20, relatorio)
        dados = {"busca_id": busca_id, "tema": tema, "palavras_chave": termos, "veiculos": veiculos,
                 "inicio": inicio.isoformat(), "fim": fim.isoformat(), "datas": [d.isoformat() for d in datas_ed],
                 "materias": materias + impressos}
        with open(self._cache(busca_id), "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False, indent=2)
        periodo = (f"edição de {d_ini:%d/%m/%Y}" if d_ini == d_fim else f"edições de {d_ini:%d/%m/%Y} a {d_fim:%d/%m/%Y}")
        linhas = [f"busca_id: {busca_id}",
                  f"Período: {periodo} (matérias publicadas de {inicio:%d/%m %H:%M} até {fim:%d/%m %H:%M}; "
                  "o jornal do dia é fechado na noite anterior e publicado na madrugada/manhã)",
                  f"Veículos: {', '.join(v['nome'] for v in veiculos)}",
                  f"Termos usados: {', '.join(termos)}"]
        if aviso:
            linhas.append(f"AVISO: {aviso}")
        if nao_reconhecidos:
            linhas.append(f"AVISO: veículos não reconhecidos e ignorados: {', '.join(nao_reconhecidos)}")
        linhas.append(f"{len(materias)} matéria(s) nos sites:")
        for m in materias:
            linhas.append(f"[{m['id']}] {m['veiculo']} | {_fmt_pub(m)} | {m['titulo']} | trecho: {m['trecho'][:160]}")
        if self.buscar_edicoes:
            linhas.append(f"{len(impressos)} página(s) de edições impressas (PDF) citando os termos:")
            for m in impressos:
                linhas.append(f"[{m['id']}] {m['veiculo']} | {m['titulo']} | termos: {', '.join(m['termos'])} | "
                              f"trecho: {m['trecho'][:200]}")
            if relatorio:
                linhas.append("Situação das edições em PDF: " + " | ".join(dict.fromkeys(relatorio)))
        if not materias and not impressos:
            linhas.append("Nada encontrado. Sugira ao usuário ampliar o período, trocar termos ou veículos.")
        return "\n".join(linhas)

    async def _gerar(self, busca_id, ids=None) -> str:
        arq = self._cache(busca_id)
        if not arq or not os.path.exists(arq):
            return "ERRO: busca não encontrada. Rode buscar_materias novamente."
        with open(arq, encoding="utf-8") as f:
            dados = json.load(f)
        materias = dados["materias"]
        if ids:
            pedidos = {str(i).strip() for i in ids}
            materias = [m for m in materias if m["id"] in pedidos]
        if not materias:
            return "ERRO: nenhuma matéria selecionada."
        inicio = dt.datetime.fromisoformat(dados["inicio"])
        fim = dt.datetime.fromisoformat(dados["fim"])
        trabalho = os.path.join(self._pasta(), ".buscas", dados["busca_id"])
        modo = "inteira" if "inteira" in self.modo_print.lower() else "a4"
        materias = await capturar_prints(materias, trabalho, modo, log=self.log)
        datas = [dt.date.fromisoformat(d) for d in dados.get("datas", [])] or [fim.date()]
        periodo = (f"Edição de {data_extenso(datas[0])}" if len(datas) == 1
                   else f"Edições de {datas[0]:%d/%m/%Y} a {datas[-1]:%d/%m/%Y}")
        capa = {"tipo": "propria", "tema": dados["tema"][:1].upper() + dados["tema"][1:],
                "palavras": " • ".join(dados["palavras_chave"][:12]), "periodo": periodo,
                "veiculos": ", ".join(sorted({m["veiculo"] for m in materias})),
                "total": len(materias), "cor_destaque": self.cor_destaque or "#E8A33D"}
        slug = re.sub(r"[^a-z0-9]+", "-", norm(dados["tema"]))[:40].strip("-") or "clipagem"
        pdf = os.path.join(self._pasta(), f"Clipagem_{slug}_{datas[0]:%Y-%m-%d}_{agora():%H%M}.pdf")
        gerar_pdf(pdf, materias, capa, "Matérias desta clipagem")
        if self.abrir_pdf:
            abrir_arquivo(pdf)
        sem_print = [m for m in materias if m.get("tipo") != "impresso" and not m.get("prints")]
        return (f"PDF gerado: {pdf}\n{len(materias)} item(ns) no PDF, cada um com o print e o link para a matéria"
                + (f"; {len(sem_print)} sem print (entraram como ficha com o link)" if sem_print else "")
                + ".\nLinks (mostre ao usuário exatamente assim):\n" + links_markdown(materias))

    def montar_ferramentas(self):
        return [
            StructuredTool.from_function(
                coroutine=self._data_de_hoje, name="data_de_hoje",
                description="Retorna a data e a hora atuais em Fortaleza. Use antes de interpretar datas "
                            "relativas (hoje, ontem, sexta passada) e para checar se uma data é futura."),
            StructuredTool.from_function(
                coroutine=self._listar_jornais, name="listar_jornais",
                description="Lista os jornais/portais do catálogo com seus domínios."),
            StructuredTool.from_function(
                coroutine=self._buscar, name="buscar_materias", args_schema=_ArgsBuscar,
                description="Busca matérias da edição do dia (ou período) nos sites dos veículos e nas edições "
                            "impressas em PDF. Rejeita datas futuras. Retorna um busca_id e a lista de candidatas "
                            "(m* = sites, p* = páginas de edição impressa)."),
            StructuredTool.from_function(
                coroutine=self._gerar, name="gerar_clipagem", args_schema=_ArgsGerar,
                description="Gera a clipagem de uma busca: PDF com capa, índice, o print de cada matéria "
                            "(ou a página da edição impressa) e o link de cada uma; devolve também a lista de links. "
                            "Demora ~10 s por matéria de site."),
        ]
