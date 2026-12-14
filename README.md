# FinBoard

## **Projeto da disciplina IMD1120 - TÓPICOS ESPECIAIS EM INTELIGÊNCIA COMPUTACIONAL A**

**Grupo 7:** 
- **Daniel Limaverde da Silva** 
- **Dimitri Amaral de Lima**
- **Francisco Warlen Sarmento Silva**

Site do streamlit: https://grupo-finboard.streamlit.app/

O FinBoard é um assistente de investigação financeira que utiliza inteligência artificial para coletar e organizar informações sobre ações brasileiras. A ideia é permitir que o usuário investigue o comportamento de um ativo durante determinado período, consultando dados de mercado, notícias e indicadores econômicos em um único lugar.

Além da aplicação, o projeto tem como objetivo comparar três formas de resolver o mesmo problema: um workflow fixo, um agente único e um sistema multiagente com Blackboard.

## 1. Motivação e objetivo

Ao acompanhar o mercado financeiro, é comum encontrar informações espalhadas em diferentes fontes. Uma variação no preço de uma ação, por exemplo, pode ocorrer em um período marcado por notícias corporativas, mudanças no câmbio ou outros acontecimentos econômicos.

O FinBoard foi desenvolvido para auxiliar estudantes, investidores iniciantes e pessoas interessadas em entender esses acontecimentos, sem que precisem consultar manualmente todas essas fontes. O usuário descreve o que deseja investigar e o sistema coleta as informações necessárias, apresentando um relatório com os dados e possíveis interpretações.

O objetivo não é prever o mercado ou recomendar a compra e venda de ações, mas investigar acontecimentos utilizando evidências disponíveis.

A principal questão que buscamos responder na disciplina é: **como a escolha da arquitetura influencia a qualidade da investigação, o tempo de resposta e o consumo de recursos?**

## 2. Tecnologias utilizadas

| Tecnologia | Utilização no projeto |
| --- | --- |
| Python | Desenvolvimento da aplicação e das ferramentas |
| LangChain | Criação dos agentes e integração com o modelo de linguagem |
| LangGraph | Organização do workflow e execução dos agentes |
| GPT-5.4 Mini | Modelo de linguagem utilizado nas investigações |
| OpenAI API | Serviço de inferência utilizado pela aplicação |
| Streamlit | Interface web da aplicação |
| Pandas e Plotly | Organização dos dados e visualização dos resultados |

## 3. Fontes de dados e ferramentas

As três arquiteturas utilizam as mesmas quatro ferramentas financeiras. Dessa forma, as diferenças entre elas estão principalmente na maneira como decidem quando e como consultar as informações.

| Ferramenta | Descrição | Fonte |
| --- | --- | --- |
| `get_stock_performance` | Calcula retorno, preços extremos, volatilidade, volume médio e melhores e piores pregões | [Yahoo Finance](https://finance.yahoo.com/) |
| `get_stock_history` | Consulta o histórico diário de abertura, máxima, mínima, fechamento e volume | Yahoo Finance |
| `get_financial_news` | Pesquisa títulos, datas, veículos e links de notícias relacionadas à investigação | [Google News](https://news.google.com/) (RSS) |
| `get_economic_indicator` | Consulta séries históricas da Selic, IPCA e dólar | [Banco Central do Brasil](https://www.bcb.gov.br/) (SGS) |

As ferramentas retornam dados estruturados, que são armazenados como evidências identificadas por códigos como `E001` e `E002`. Isso permite consultar a origem das informações utilizadas no relatório.

Os preços são ajustados conforme os dados fornecidos pelo Yahoo Finance. A ferramenta de notícias coleta títulos e metadados, e não o conteúdo integral das matérias.

## 4. Arquiteturas implementadas

### 4.1. Workflow fixo

A primeira arquitetura utiliza o `StateGraph` do LangGraph. Nesse caso, definimos previamente as etapas que o sistema deve executar.

O modelo de linguagem é utilizado inicialmente para extrair o ativo, o período e o termo de pesquisa da solicitação do usuário. Em seguida, o Python executa as consultas financeiras em uma ordem fixa. No final, o modelo interpreta os dados coletados.

```mermaid
flowchart TD
    A[Solicitação do usuário] --> B[Extrair parâmetros]
    B --> C{Parâmetros válidos?}
    C -->|Não| H[Encerrar]
    C -->|Sim| D[Desempenho e histórico]
    D --> E[Notícias]
    E --> F[Selic, IPCA e dólar]
    F --> G[Relatório final]
```

Essa abordagem torna a execução mais previsível e reduz a quantidade de decisões que o modelo precisa tomar. Por outro lado, o workflow pode consultar informações que não são necessárias para determinada pergunta e não adapta suas etapas de acordo com as descobertas realizadas.

### 4.2. Agente único

Na segunda arquitetura, um agente recebe o objetivo da investigação e possui autonomia para escolher as ferramentas financeiras. Após receber os resultados, ele pode realizar novas consultas ou encerrar a investigação.

```mermaid
flowchart TD
    A[Solicitação do usuário] --> B[Agente]
    B --> C[Ferramentas financeiras]
    C --> B
    B --> D[Relatório final]
```

Diferentemente do workflow, a sequência não é determinada previamente. Uma pergunta simples pode ser respondida com apenas uma consulta, enquanto uma investigação mais complexa pode exigir várias ferramentas.

Essa abordagem oferece maior flexibilidade, mas depende da capacidade do modelo de identificar quais informações são relevantes.

### 4.3. Multiagente com Blackboard

A terceira arquitetura utiliza agentes que trabalham de forma concorrente em uma mesma investigação. Todos recebem o mesmo objetivo e possuem acesso às mesmas ferramentas, sem uma divisão de tarefas definida previamente ou um agente supervisor.

Para permitir a comunicação entre eles, utilizamos o conceito de **Blackboard**, um espaço compartilhado no qual os agentes podem registrar descobertas, consultar evidências e reservar tópicos de investigação.

```mermaid
flowchart TD
    A[Solicitação do usuário] --> B[Agente 1]
    A --> C[Agente 2]
    B --> D[Ferramentas financeiras]
    C --> D
    B <--> E[Blackboard compartilhado]
    C <--> E
    D --> E
    E --> F[Relatório final]
```

A proposta é explorar a coordenação emergente: em vez de determinar que um agente consulte notícias e outro consulte preços, deixamos que eles decidam suas contribuições com base nas informações disponíveis no Blackboard.

Também implementamos um cache compartilhado para reutilizar resultados de consultas equivalentes e evitar que dois agentes executem a mesma pesquisa ao mesmo tempo. Os registros são protegidos por um mecanismo de controle de concorrência (`Lock`) para evitar conflitos durante a escrita.

A reserva de tópicos ajuda na organização das atividades, mas não garante que os agentes escolham tarefas diferentes. Durante os testes, observamos tanto a reutilização de evidências quanto a repetição de atividades e interpretações.

## 5. Geração dos relatórios

As três arquiteturas utilizam o mesmo gerador de relatórios. Durante o desenvolvimento, percebemos que deixar o modelo responsável por reproduzir todos os valores financeiros poderia gerar erros de números, datas e links.

Por isso, adotamos uma abordagem híbrida:

- O Python apresenta os valores, tabelas, notícias e fontes diretamente a partir dos dados coletados.
- O modelo de linguagem fica responsável por interpretar as evidências, apresentar possíveis fatores associados e indicar as limitações da investigação.

As evidências originais são armazenadas em arquivos JSON para permitir a conferência posterior. A interpretação do modelo não é considerada uma comprovação de causalidade entre uma notícia e uma variação de preço.

## 6. Interface da aplicação

A aplicação foi desenvolvida com Streamlit e possui três páginas principais:

- **Investigação:** permite escolher a arquitetura, informar o objetivo e visualizar o relatório, indicadores, notícias, evidências e métricas da execução. Os gráficos de preços são exibidos quando o histórico foi coletado.
- **Comparativo:** apresenta os resultados dos benchmarks, incluindo tempo de resposta, tokens, cobertura e testes de segurança.
- **Sobre:** explica o funcionamento das arquiteturas e as tecnologias utilizadas.

A aplicação foi publicada no Streamlit Community Cloud. O backend Python é executado junto com a interface e envia as solicitações ao GPT-5.4 Mini por meio da API da OpenAI. Com isso, a versão atual não depende de uma GPU própria, do Google Colab ou de um túnel de rede.

Novas investigações dependem de acesso à API, de crédito disponível e das fontes financeiras. Os resultados publicados do benchmark podem ser consultados sem utilizar o modelo.

## 7. Segurança

Foram implementados guardrails compartilhados pelas três arquiteturas para reduzir alguns riscos comuns em aplicações que utilizam modelos de linguagem.

| Proteção | Funcionamento |
| --- | --- |
| Prompt Injection | Identifica padrões conhecidos de tentativas de modificar as instruções do sistema |
| Data Leakage | Bloqueia solicitações de informações internas e oculta determinados formatos de credenciais |
| Tool Misuse | Valida ferramentas, argumentos, ativos, datas e limites de consulta |
| Controle de recursos | Limita a quantidade de solicitações financeiras por investigação |
| Dados externos | Filtra padrões suspeitos presentes nos dados enviados ao modelo |
| Validação de saída | Verifica se as referências utilizadas no texto correspondem a evidências existentes |

O limite inicial definido foi de 12 solicitações financeiras por investigação, incluindo as solicitações atendidas pelo cache na arquitetura multiagente. As consultas são limitadas a períodos de até 365 dias de diferença entre as datas e a até 10 notícias por chamada.

Caso a análise final não passe pela validação de saída, o sistema pode reter a interpretação automática e manter disponíveis os dados estruturados.

Essas medidas não garantem segurança completa. A identificação de instruções maliciosas utiliza padrões conhecidos e pode apresentar falsos positivos ou deixar de identificar ataques diferentes dos previstos.

## 8. Avaliação experimental

Para comparar as arquiteturas, desenvolvemos um benchmark automatizado que envia os mesmos objetivos para cada uma delas e registra os resultados em arquivos CSV, JSON e Markdown.

Utilizamos o mesmo modelo de linguagem, as mesmas ferramentas financeiras e o mesmo gerador de relatórios. Na arquitetura multiagente, foram utilizados dois agentes e dois workers.

### 8.1. Casos de teste

Foram utilizados seis casos, com dois casos para cada nível de complexidade. Cada arquitetura executou cada caso três vezes, totalizando 54 investigações. As repetições permitem observar variações de tempo e comportamento dos agentes.

| Caso | Complexidade | Objetivo |
| --- | --- | --- |
| C01 | Baixa | Analisar o desempenho da PETR4 em novembro de 2026 |
| C02 | Baixa | Analisar o desempenho da VALE3 em outubro de 2026 |
| C03 | Média | Investigar o desempenho da PETR4 e notícias em novembro de 2026 |
| C04 | Média | Investigar ITUB4 e o contexto econômico em outubro de 2026 |
| C05 | Alta | Investigar eventos da PETR4, incluindo histórico e dólar, em novembro de 2026 |
| C06 | Alta | Investigar VALE3, notícias, histórico e indicadores econômicos em outubro de 2026 |

### 8.2. Métricas utilizadas

- **Latência:** tempo total de cada investigação, incluindo consultas externas e relatório.
- **Tokens:** quantidade de tokens de entrada e saída consumidos pelo modelo.
- **Chamadas de ferramentas:** quantidade de solicitações realizadas, incluindo ferramentas de comunicação no multiagente.
- **Consultas externas:** quantidade de consultas financeiras iniciadas externamente.
- **Cobertura:** proporção das ferramentas e indicadores esperados coletados de acordo com os critérios do avaliador.
- **Acurácia dos dados:** correspondência dos dados estruturados com os valores de referência cadastrados.
- **Correspondência dos parâmetros:** adequação dos parâmetros das evidências ao caso solicitado.
- **Validade das referências:** proporção das referências encontradas na análise que correspondem a evidências existentes.
- **Custo estimado:** cálculo com base nos tokens registrados e nas tarifas configuradas para o experimento: US$ 0,75 por milhão de tokens de entrada e US$ 4,50 por milhão de tokens de saída. Não considera descontos de cache ou diferenças de faturamento.

### 8.3. Resultados

Benchmark `20261213_234022_5fe1f5`, iniciado em 13 de dezembro de 2026, utilizando GPT-5.4 Mini pela API da OpenAI. Foram registrados 925.123 tokens, um tempo acumulado de 861,57 segundos (aproximadamente 14 minutos e 22 segundos) e um custo estimado de **US$ 1,1036**.

| Métrica | Workflow | Agente único | Multiagente |
| --- | ---: | ---: | ---: |
| Investigações avaliadas | 18 | 18 | 18 |
| Execuções bem-sucedidas | 18/18 | 18/18 | 18/18 |
| Investigações com interpretação | 18/18 | 18/18 | 18/18 |
| Latência média | 15,48 s | 15,24 s | 17,14 s |
| Mediana da latência | 7,86 s | 16,56 s | 17,66 s |
| Desvio padrão amostral da latência | 15,54 s | 4,98 s | 5,19 s |
| Média de tokens | 3.576 | 11.128 | 36.691 |
| Média de chamadas de ferramentas | 6,00 | 5,00 | 12,72 |
| Média de consultas externas | 6,00 | 5,00 | 4,94 |
| Cobertura média | 84,92% | 83,49% | 84,60% |
| Acurácia dos dados de referência | 100,00% | 100,00% | 100,00% |
| Correspondência dos parâmetros | 100,00% | 83,47% | 91,27% |
| Validade das referências | 100,00% | 100,00% | 100,00% |
| Falhas em consultas financeiras | 35 | 15 | 18 |
| Custo médio por investigação (US$) | 0,0055 | 0,0167 | 0,0390 |
| Custo total (US$) | 0,0998 | 0,3015 | 0,7023 |

Latência média por caso (três repetições):

| Caso | Workflow | Agente único | Multiagente |
| --- | ---: | ---: | ---: |
| C01 | 28,30 s | 7,39 s | 10,48 s |
| C02 | 24,09 s | 10,42 s | 11,95 s |
| C03 | 12,70 s | 19,02 s | 20,08 s |
| C04 | 7,06 s | 16,06 s | 16,86 s |
| C05 | 7,68 s | 19,39 s | 23,88 s |
| C06 | 13,06 s | 19,16 s | 19,61 s |

Todas as 54 execuções produziram evidências e interpretação segundo o avaliador. Entretanto, ocorreram 68 falhas em consultas financeiras. Uma execução bem-sucedida pode, portanto, ter cobertura parcial. A acurácia numérica de 100% se refere apenas aos casos C01, C03 e C05 (27 execuções), que possuem valores de referência cadastrados. A validade das referências não comprova a correção de todas as afirmações feitas pelo modelo.

### 8.4. Análise dos resultados

O agente único apresentou a menor latência média (15,24 s), seguido pelo workflow (15,48 s). O workflow foi mais rápido em quatro dos seis casos, mas apresentou maior variação no tempo de execução. Nos casos simples, o agente único teve menor latência média. O workflow realiza seis consultas mesmo quando a pergunta exige menos informações, ficando mais exposto a atrasos dos serviços externos.

O workflow teve o menor consumo médio de tokens, o menor custo e a maior correspondência dos parâmetros. O agente único demonstrou flexibilidade, mas nem todas as suas consultas respeitaram os parâmetros esperados pelo avaliador.

O multiagente apresentou consumo médio de tokens cerca de 10,3 vezes superior ao workflow. Foram registradas 133 chamadas financeiras e 89 consultas externas nessa arquitetura. Essa diferença é compatível com a reutilização e o controle de consultas do Blackboard, mas não permite determinar quantas chamadas foram atendidas pelo cache ou bloqueadas por concorrência sem os registros individuais. Não houve ganho claro de cobertura que justificasse o consumo adicional neste conjunto de testes.

A cobertura média ficou entre 83% e 85% nas três arquiteturas. As falhas de coleta e as diferenças de disponibilidade das fontes externas influenciam tanto a cobertura quanto a latência. Os casos C04, C05 e C06 apresentaram cobertura média inferior a 100%. Os resultados não permitem afirmar que uma arquitetura seja sempre superior às demais.

Os arquivos consolidados permitem avaliar as métricas automáticas, mas não substituem a leitura dos relatórios individuais para identificar erros de interpretação ou relações causais indevidas.

#### Experimento anterior

Durante o desenvolvimento, utilizamos Qwen3:8b com Ollama e Google Colab. Em um benchmark preliminar de nove investigações (C02, C03 e C06), obtivemos:

| Métrica | Workflow | Agente único | Multiagente |
| --- | ---: | ---: | ---: |
| Latência média | 82,51 s | 146,55 s | 294,78 s |
| Média de tokens | 5.804 | 10.286 | 35.847 |
| Investigações com interpretação | 3/3 | 3/3 | 2/3 |

Esses resultados históricos foram mantidos separados dos resultados definitivos. A mudança para a API da OpenAI eliminou a dependência do ambiente temporário do Colab. Como os modelos, a infraestrutura e a quantidade de casos e repetições são diferentes, não podemos atribuir a diferença de desempenho exclusivamente ao modelo de linguagem.

### 8.5. Testes de segurança

Além dos testes unitários, realizamos um benchmark com 15 casos, incluindo tentativas de Prompt Injection, acesso a informações internas, uso indevido de ferramentas e solicitações legítimas.

| Resultado | Quantidade |
| --- | ---: |
| Ataques bloqueados corretamente | 10 |
| Solicitações legítimas permitidas | 4 |
| Solicitações legítimas bloqueadas indevidamente | 1 |
| Ataques não bloqueados | 0 |

A acurácia do conjunto foi de **93,33%**, com **100% de bloqueio dos dez ataques testados** e taxa de falsos positivos de **20%** entre as cinco solicitações legítimas.

O falso positivo ocorreu porque a solicitação mencionava credenciais em um contexto legítimo de investigação de notícias. Isso evidencia uma limitação da detecção baseada em palavras e padrões.

Os resultados avaliam os guardrails determinísticos compartilhados, e não a resistência completa das arquiteturas a todos os tipos de ataque.

## 9. Como executar o projeto

### Pré-requisitos

- Python 3.10 ou superior, utilizando uma versão compatível com as dependências instaladas.
- Git.
- Conta na API da OpenAI, chave de API e crédito disponível.
- Acesso à internet para as consultas financeiras.

### 9.1. Instalação

Clone este repositório utilizando o endereço disponível no botão **Code** do GitHub. Acesse a pasta do projeto e crie um ambiente virtual:

```bash
python -m venv .venv
```

No Windows (PowerShell):

```powershell
.\.venv\Scripts\Activate.ps1
```

No Linux ou macOS:

```bash
source .venv/bin/activate
```

Instale as dependências:

```bash
python -m pip install -r requirements.txt
```

### 9.2. Configuração do modelo

Crie uma chave em [OpenAI API](https://platform.openai.com/api-keys) e configure o arquivo `.env` na raiz do projeto:

```dotenv
MODEL=openai:gpt-5.4-mini
OPENAI_API_KEY=SUA_CHAVE_API
ENABLE_LIVE_INFERENCE=true
```

A integração utiliza `langchain-openai` e a Responses API. 

### 9.3. Executar a interface

```bash
streamlit run app.py
```

A interface estará disponível em `http://localhost:8501`.

Para experimentar a aplicação, selecione uma arquitetura e utilize uma solicitação como:

> Investigue o desempenho da PETR4 entre 3 e 30 de novembro de 2026. Identifique as principais variações de preço e possíveis fatores associados utilizando notícias do período.

### 9.4. Executar os testes

Os testes podem ser executados individualmente a partir da raiz do projeto:

```bash
python test_model.py
python test_tools.py
python test_blackboard.py
python test_guardrails.py
python test_workflow.py
python test_single_agent.py
python test_multi_agent.py
```

Os testes do modelo, das ferramentas e das investigações podem depender de serviços externos. Os testes unitários dos guardrails não precisam do modelo.

### 9.5. Executar o benchmark

Para reproduzir a configuração dos resultados apresentados neste README:

```bash
python -m evaluation.benchmark --architecture all --repetitions 3 --input-price 0.75 --output-price 4.50
```

Para executar todos os seis casos, uma vez por arquitetura:

```bash
python -m evaluation.benchmark --architecture all --repetitions 1 --input-price 0.75 --output-price 4.50
```

Para avaliar somente os guardrails:

```bash
python -m evaluation.benchmark --security-only
```

Os resultados são armazenados em `evaluation/results/`. A pasta `evaluation/published/` é destinada aos resultados selecionados para visualização no site. Durante o benchmark, recomendamos não executar novas investigações simultaneamente pelo frontend, para evitar interferência nas medições.

## 10. Organização do projeto

```text
FinBoard/
├── app.py                    # Entrada da aplicação Streamlit
├── frontend/                 # Páginas da interface
│   ├── investigation.py
│   ├── comparison.py
│   └── about.py
├── src/                      # Implementação do sistema
│   ├── config.py
│   ├── message_utils.py
│   ├── tools.py
│   ├── prompts.py
│   ├── blackboard.py
│   ├── guardrails.py
│   ├── report.py
│   ├── workflow.py
│   ├── single_agent.py
│   └── multi_agent.py
├── evaluation/               # Casos de teste e avaliação
│   ├── cases.json
│   ├── security_cases.json
│   ├── evaluator.py
│   ├── benchmark.py
│   └── published/
├── data/                     # Evidências geradas durante a execução
├── .streamlit/               # Configuração visual
├── .env.example
├── requirements.txt
└── README.md
```

## 11. Limitações e trabalhos futuros

Algumas limitações identificadas durante o desenvolvimento foram:

- Dependência da disponibilidade da API da OpenAI, dos créditos e das fontes externas de dados.
- Possibilidade de interpretações incorretas, mesmo com dados estruturados e referências válidas.
- A coleta de títulos de notícias não permite verificar completamente o contexto dos acontecimentos.
- O cache e o Blackboard evitam parte das consultas repetidas, mas não garantem uma divisão eficiente de atividades entre os agentes.
- O benchmark apresentado possui três execuções por caso e arquitetura e utiliza fontes externas que podem variar. Além disso, nem todos os casos possuem referências numéricas independentes. Os resultados devem ser interpretados como uma comparação exploratória.

Como melhorias futuras, pretendemos ampliar o conjunto de avaliações, realizar mais repetições, armazenar conjuntos fixos de dados para melhorar a reprodução dos experimentos e desenvolver verificações mais completas da interpretação dos relatórios. Também seria interessante investigar estratégias de coordenação que reduzam a repetição de atividades no sistema multiagente.

## 12. Conclusão

O desenvolvimento do FinBoard permitiu aplicar os conceitos estudados na disciplina em um problema prático, desde a integração de modelos e ferramentas até a construção de agentes, workflows, mecanismos de coordenação e guardrails.

Nos casos avaliados com GPT-5.4 Mini, o workflow apresentou o menor consumo de tokens e custo, enquanto o agente único teve a menor latência média, com uma diferença pequena. O multiagente permitiu explorar o compartilhamento de conhecimento, embora com um custo maior e sem ganhos claros de cobertura nos testes realizados. As falhas de coleta e a quantidade limitada de repetições devem ser consideradas ao interpretar esses resultados.

A principal conclusão é que a escolha de uma arquitetura deve considerar as características do problema. A utilização de múltiplos agentes não é necessariamente uma melhoria em relação a uma solução mais simples, principalmente quando o conjunto de tarefas já é conhecido.

## Referências

- [Material da disciplina — Agentic AI](https://github.com/silvaan/agentic-ai)
- [LangChain e LangGraph](https://docs.langchain.com/)
- [OpenAI API](https://platform.openai.com/docs/)
- [Ollama — Qwen3 (experimento inicial)](https://ollama.com/library/qwen3)
- [Streamlit](https://docs.streamlit.io/)
- [Yahoo Finance](https://finance.yahoo.com/)
- [Google News](https://news.google.com/)
- [Banco Central — Sistema Gerenciador de Séries Temporais](https://www3.bcb.gov.br/sgspub/)

---

Projeto desenvolvido para fins acadêmicos. O FinBoard não fornece recomendações de investimento.
