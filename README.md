# Clipagem Sob Demanda — agente de clipagem de imprensa no Langflow

Agente de IA generativa que faz clipagem de jornais por conversa: você pede o tema, os jornais e a data no chat, e ele devolve um PDF com o print de cada matéria e o link para a matéria completa.

Construído no [Langflow](https://www.langflow.org/) com o modelo **Google Gemini**, como projeto final de um curso de IA generativa.

## O que ele faz

- Entende pedidos em linguagem natural, como *"clipagem dos eventos culturais no O Povo, Opinião, Estado e Diário do Nordeste de 06/11"*.
- Pergunta, numa única mensagem, o que estiver faltando (tema, jornais ou data).
- Cria as palavras-chave a partir do tema e diz quais usou.
- Busca as matérias da **edição do dia** nos sites dos jornais escolhidos e também na **edição impressa em PDF**, quando disponível.
- Descarta matérias fora do tema (homônimos, menções de passagem).
- **Recusa datas futuras** com uma mensagem cordial e oferece a edição de hoje.
- Entrega um **PDF** com capa própria, índice clicável, o print de cada matéria e o botão "Abrir matéria no site", além da lista de links no chat.

### Exemplo de conversa

> **Você:** Quero a clipagem de eventos culturais no O Povo, Opinião, Estado e Diário do Nordeste de amanhã.
>
> **Clipador:** Ainda não é possível: a edição de amanhã ainda não foi publicada. Hoje é quinta-feira, 12/11/2026. Posso fazer a clipagem da edição de hoje ou de algum dia anterior?
>
> **Você:** Então a de hoje.
>
> **Clipador:** Pronto! O PDF está em `~/Desktop/Clipagens`, com o print e o link de cada matéria. Usei os termos: show, festival, exposição, teatro, espetáculo, agenda cultural.

## Como funciona

```mermaid
flowchart LR
    A["1. Entrada do chat"] --> B["2. Clipador<br/>(Agente Gemini)"]
    B <-->|chama| C["3. Ferramentas de Clipagem"]
    B --> D["4. Saída do chat"]
    C --- T1["data_de_hoje"]
    C --- T2["listar_jornais"]
    C --- T3["buscar_materias"]
    C --- T4["gerar_clipagem"]
```

| Nó | O que faz |
| --- | --- |
| **1. Entrada do chat** | Recebe o pedido digitado no Playground do Langflow. |
| **2. Clipador (Agente Gemini)** | Conversa, entende tema, jornais e data, escolhe as palavras-chave e decide quando chamar cada ferramenta. Memória das últimas 30 mensagens, até 12 passos por pedido. Prompt em [`src/prompt_clipador.md`](src/prompt_clipador.md). |
| **3. Ferramentas de Clipagem** | Componente personalizado em Python que entrega quatro ferramentas ao agente (tabela abaixo). |
| **4. Saída do chat** | Mostra onde o PDF foi salvo, a lista de links por jornal e os termos usados. |

| Ferramenta | O que faz |
| --- | --- |
| `data_de_hoje` | Data e hora atuais em Fortaleza (America/Fortaleza). O agente chama antes de interpretar qualquer data. |
| `listar_jornais` | Lista o catálogo de veículos e domínios. |
| `buscar_materias` | Uma consulta ao Google Notícias por jornal, com filtro de domínio e de data de publicação; lê a edição impressa em PDF e separa as páginas que citam os termos. Recusa datas futuras (`DATA_FUTURA`) e períodos acima de 31 dias. |
| `gerar_clipagem` | Abre cada matéria num Chrome sem janela (Playwright), tira o print em proporção A4 e monta o PDF com capa, índice, prints, páginas impressas e links. |

Detalhes de cada etapa em [`docs/documentacao.md`](docs/documentacao.md).

### "Jornal de hoje" é a edição do dia

O jornal de um dia é fechado na noite anterior e publicado na madrugada ou de manhã. Por isso, um pedido para a data D busca o que foi publicado **a partir das 20h do dia anterior até o fim de D** (ou até agora, se D for hoje).

## Instalação

**Requisitos:** [Langflow](https://www.langflow.org/) 1.x (desktop ou `pip`), uma chave da API do Google Gemini e, de preferência, o Google Chrome instalado.

1. **Instale as dependências no mesmo Python em que o Langflow roda:**

   ```bash
   pip install -r requirements.txt
   python -m playwright install chromium   # só se não tiver o Google Chrome
   ```

   No Langflow Desktop para macOS, o Python fica em `~/.langflow/.langflow-venv/bin/python3`.

2. **Importe o fluxo:** no Langflow, *Novo fluxo → Importar* e escolha [`flows/Clipagem_Sob_Demanda_Chat.json`](flows/Clipagem_Sob_Demanda_Chat.json).

3. **Configure o Gemini:** no nó *Clipador*, selecione o modelo e informe a chave da API (ou crie a variável global `GOOGLE_API_KEY`). O fluxo vem sem nenhuma chave.

4. **Converse:** abra o **Playground** e faça o pedido.

## Configuração

No nó **Ferramentas de Clipagem**:

| Campo | Padrão | Para que serve |
| --- | --- | --- |
| Pasta de saída | `~/Desktop/Clipagens` | Onde os PDFs são salvos |
| Catálogo de veículos | Jornais do Ceará | Uma linha por veículo: `Nome \| domínio[/seção] [\| pdf: auto \| pdf: URL]` |
| Máximo de matérias por busca | 30 | Dividido entre os jornais, para nenhum ocupar todas as vagas |
| Formato dos prints | Primeira tela | Ou página inteira (até 3 folhas por matéria) |
| Buscar nas edições em PDF | Ligado | Lê a edição impressa do dia |
| Pasta das edições em PDF | `~/Desktop/Clipagens/Edicoes` | PDFs que você coloca à mão |
| Abrir o PDF ao terminar | Ligado | |

**Catálogo padrão:** Diário do Nordeste, O Povo, O Estado CE, O Otimista, G1 Ceará (`g1.globo.com/ce`), Opinião CE, Tribuna do Ceará e CN7. O agente entende apelidos ("Estado", "Opinião", "Diário") e domínios de outros sites. Para outra região, basta trocar o catálogo.

**Edições impressas em PDF:**

- `pdf: auto` tenta baixar a edição publicada abertamente no site do jornal (sites em WordPress).
- `pdf: https://…` indica a página onde o jornal lista as edições.
- Para jornais de assinatura, baixe a edição com o seu login e coloque o arquivo na pasta de edições, com o nome do jornal e a data no nome: `OPovo_12-11-2026.pdf`, ou `Edicoes/2026-11-12/OPovo.pdf`.

## Estrutura do repositório

```
flows/Clipagem_Sob_Demanda_Chat.json   fluxo pronto para importar no Langflow
src/motor.py                           busca, filtros de data e veículo, prints, edições em PDF e montagem do PDF
src/ferramentas_clipagem.py            componente do Langflow com as quatro ferramentas do agente
src/prompt_clipador.md                 prompt (instrução de sistema) do agente
tools/gerar_fluxo.py                   recria o JSON do fluxo a partir de src/
tools/modelo_gemini.json               modelo Gemini pré-selecionado no nó do agente
docs/documentacao.md                   problematização, arquitetura e funcionamento de cada nó
```

O código do componente no Langflow é `src/motor.py` seguido de `src/ferramentas_clipagem.py`. Depois de alterar o código ou o prompt, recrie o fluxo:

```bash
pip install lfx langchain-core
python tools/gerar_fluxo.py
```

## Limitações

- Sites com paywall podem mostrar o aviso de assinatura no print. Cada folha traz o link da matéria, e a edição impressa em PDF serve de caminho alternativo.
- O agente não contorna paywall nem usa login de terceiros. PDFs de jornais de assinatura dependem da assinatura de quem usa.
- Matérias publicadas de madrugada podem demorar a aparecer no Google Notícias.
- O modelo pode errar na seleção: revise o PDF antes de circular.
- Os prints e páginas são para clipagem interna, sempre com a fonte e o link do veículo.

## Sobre o projeto

Este agente é a versão geral de um agente de clipagem diária criado para a rotina de comunicação de uma secretaria de governo. A primeira versão foi prototipada com o Antigravity e depois revisada, reconstruída e testada com o Claude. Esta versão por chat atende pedidos livres de tema, jornal e data.

## Licença

[MIT](LICENSE)
