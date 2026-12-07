# Documentação — Clipagem Sob Demanda (Chat)

## Problematização

Clipagem de imprensa é uma tarefa de comunicação que se repete todos os dias: percorrer vários jornais, achar as matérias sobre um assunto, descartar as que não interessam e montar um arquivo de leitura com o registro de cada uma.

As dificuldades são sempre as mesmas:

- **Volume:** vários veículos, cada um com site próprio.
- **Recorte de data:** só interessa a edição pedida. Matérias antigas que reaparecem na busca precisam sair.
- **Relevância:** busca por palavra-chave traz homônimos e menções de passagem.
- **Formato:** o resultado precisa ser um PDF com o print de cada matéria, não só uma lista de títulos.
- **Acesso:** parte do conteúdo fica atrás de paywall ou de banners.

O projeto começou com um agente fixo, que roda todo dia às 07:30 com a pauta de uma secretaria de governo. Mas surgem também pedidos pontuais, com outros temas, jornais e datas, como *"eventos culturais publicados no O Povo, Opinião, O Estado e Diário do Nordeste em 06 de novembro"*. Este repositório traz a versão geral: um agente que recebe esses pedidos por chat.

## Arquitetura

O fluxo tem quatro nós no Langflow. A mensagem chega ao agente Gemini, que decide sozinho quando chamar cada uma das quatro ferramentas de clipagem e responde no chat. Não há uma sequência fixa: o agente pode repetir uma busca antes de gerar o PDF.

```mermaid
flowchart TD
    E["1. Entrada do chat"] --> A["2. Clipador (Agente Gemini)"]
    A <-->|chama / recebe| F
    A --> S["4. Saída do chat"]
    subgraph F["3. Ferramentas de Clipagem"]
        T1["data_de_hoje"]
        T2["listar_jornais"]
        T3["buscar_materias"]
        T4["gerar_clipagem"]
    end
```

## Os nós

### 1. Entrada do chat

Componente padrão *Chat Input*. Recebe o pedido digitado no Playground.

### 2. Clipador (Agente Gemini)

Componente padrão *Agent*, com o modelo Google Gemini.

- **Prompt:** [`src/prompt_clipador.md`](../src/prompt_clipador.md). Define a persona (cordial e objetiva), descreve as ferramentas e quando usar cada uma, ensina a interpretar datas como edição do dia, manda recusar datas futuras, pede uma única pergunta para o que faltar, orienta a escolher palavras-chave específicas e proíbe inventar matérias ou links.
- **Memória:** últimas 30 mensagens, para a conversa ter continuidade.
- **Iterações:** até 12 passos de raciocínio e chamada de ferramenta por pedido.
- **Ferramentas padrão de data e calculadora:** desligadas. A data vem de `data_de_hoje`, no fuso de Fortaleza.

### 3. Ferramentas de Clipagem

Componente personalizado em Python ([`src/ferramentas_clipagem.py`](../src/ferramentas_clipagem.py) + [`src/motor.py`](../src/motor.py)), ligado à entrada *Ferramentas* do agente.

#### `data_de_hoje`

Devolve dia da semana, data e hora atuais em America/Fortaleza. O prompt manda chamá-la antes de qualquer data e antes da primeira busca.

#### `listar_jornais`

Devolve o catálogo de veículos (`Nome | domínio`).

#### `buscar_materias(tema, palavras_chave, jornais, data_inicio, data_fim?)`

1. **Valida a data.** Data futura → `ERRO: DATA_FUTURA` com a data de hoje. Período que termina no futuro é cortado até hoje, com aviso. Limite de 31 dias.
2. **Calcula a janela da edição:** das 20h do dia anterior ao fim do último dia (ou até agora).
3. **Resolve os jornais:** nomes, apelidos ("Estado", "Opinião", "Diário", "todos") ou domínios. Avisa quais não reconheceu.
4. **Busca nos sites:** uma consulta ao Google Notícias por jornal, com os termos e `site:`. Só aceita a matéria se a fonte for o domínio pedido e a publicação estiver dentro da janela. Remove duplicadas e divide o limite de matérias entre os jornais.
5. **Busca nas edições impressas:** encontra o PDF da edição (download automático no site do jornal ou arquivo deixado na pasta de edições), extrai o texto de cada página e separa as que citam os termos.
6. **Devolve** um `busca_id` e as candidatas: `m1, m2…` (sites) e `p1, p2…` (páginas impressas), com veículo, data, título e trecho, além da situação das edições em PDF.

#### `gerar_clipagem(busca_id, ids?)`

1. Recupera a busca salva e filtra pelos `ids` que o agente escolheu.
2. Abre cada matéria num Chrome sem janela (Playwright), segue o redirecionamento do Google Notícias até o site do jornal, aceita o aviso de cookies, remove banners e pop-ups e tira o print em 1240 × 1754 pixels (A4).
3. Monta o PDF:
   - **capa própria** com tema, termos, edição, veículos e total de matérias;
   - **índice clicável**;
   - **uma folha A4 por matéria**, com veículo, data, título, o botão "Abrir matéria no site" e o link no rodapé;
   - **páginas da edição impressa** na qualidade original do PDF do jornal.
4. Devolve o caminho do PDF e a lista de links agrupada por jornal.

### 4. Saída do chat

Componente padrão *Chat Output*. Mostra a resposta do agente.

## Testes realizados

| Teste | Resultado |
| --- | --- |
| Pedido de data futura | A ferramenta recusou com `DATA_FUTURA` e informou a data de hoje. |
| Jornal fora do catálogo ("Jornal Xpto") | Ignorado, com aviso; os demais foram buscados. |
| Busca com termos genéricos ("Ceará", "efeitos") | Um único jornal ocupou as 30 vagas. Correção: limite dividido entre os jornais e orientação no prompt para evitar termos genéricos. |
| Edição impressa (PDF de 5 páginas) | As páginas que citavam os termos foram encontradas e inseridas no PDF. |
| Prints em site com paywall | O aviso de assinatura pode cobrir a matéria. Correção: botão de link em toda folha. |
| Fluxo no motor do Langflow (lfx 1.13) | Carregou, conectou e gerou o PDF. |
