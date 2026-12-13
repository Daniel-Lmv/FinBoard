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
| Qwen3:8b | Modelo de linguagem utilizado nas investigações |
| Ollama | Execução do modelo de linguagem |
| Google Colab | Ambiente com GPU utilizado para a inferência nos experimentos |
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

A aplicação foi publicada no Streamlit Community Cloud. O backend Python é executado junto com a interface, enquanto o modelo de linguagem é executado separadamente por meio do Ollama.

Durante os experimentos e a demonstração, utilizamos o Google Colab como ambiente de inferência remota. Como a sessão do Colab é temporária, a execução de novas investigações depende da disponibilidade do servidor de inferência. Os resultados publicados do benchmark podem ser consultados sem utilizar o modelo.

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

Foram cadastrados seis casos com diferentes níveis de complexidade. No benchmark apresentado a seguir, selecionamos três deles, executados uma vez por arquitetura, totalizando nove investigações.

| Caso | Complexidade | Objetivo |
| --- | --- | --- |
| C02 | Baixa | Analisar o desempenho da VALE3 em outubro de 2026 |
| C03 | Média | Investigar o desempenho da PETR4 e notícias em novembro de 2026 |
| C06 | Alta | Investigar a VALE3, notícias, histórico diário e indicadores econômicos em outubro de 2026 |

### 8.2. Métricas utilizadas

- **Latência:** tempo total necessário para realizar a investigação e gerar o relatório.
- **Tokens:** quantidade de tokens de entrada e saída consumidos pelo modelo.
- **Chamadas de ferramentas:** quantidade de solicitações realizadas durante a investigação.
- **Cobertura:** proporção das ferramentas e indicadores esperados que foram coletados no período solicitado.
- **Acurácia dos dados:** correspondência entre os dados estruturados coletados e os valores de referência cadastrados.
- **Validade das referências:** proporção das referências encontradas na análise que correspondem a evidências existentes.
- **Custo estimado:** cálculo opcional a partir do consumo de tokens e de tarifas informadas ao benchmark.

Como o modelo foi executado pelo Ollama no Colab, não utilizamos uma tarifa por token nesse experimento. Portanto, o custo monetário não foi calculado. O consumo de tokens foi utilizado como indicador do esforço de processamento.

### 8.3. Resultados

Resultados do benchmark `20261213_193839_551770`, realizado em 13 de dezembro de 2026:

| Métrica | Workflow | Agente único | Multiagente |
| --- | ---: | ---: | ---: |
| Investigações avaliadas | 3 | 3 | 3 |
| Latência média | 82,51 s | 146,55 s | 294,78 s |
| Média de tokens | 5.804 | 10.286 | 35.847 |
| Média de chamadas de ferramentas | 6,00 | 3,00 | 9,67 |
| Cobertura média medida | 100% | 100% | 100% |
| Acurácia dos dados de referência (C03) | 100% | 100% | 100% |
| Investigações com interpretação disponível | 3/3 | 3/3 | 2/3 |
| Falhas em consultas financeiras | 3 | 0 | 1 |

A latência por nível de complexidade foi a seguinte:

| Caso | Workflow | Agente único | Multiagente |
| --- | ---: | ---: | ---: |
| C02 (baixa) | 74,62 s | 88,82 s | 156,10 s |
| C03 (média) | 73,97 s | 170,16 s | 345,43 s |
| C06 (alta) | 98,93 s | 180,67 s | 382,80 s |

O avaliador registrou sucesso de execução nas nove investigações, pois todas produziram evidências e um relatório. Entretanto, o workflow teve três falhas de coleta no caso C02, e a interpretação do multiagente foi retida pelo guardrail de saída no caso C06. Por isso, a taxa de sucesso de execução não deve ser confundida com a entrega de uma análise completa.

A acurácia numérica de 100% refere-se somente ao caso C03, que possuía valores de referência cadastrados a partir de coletas anteriores. Os casos C02 e C06 não possuíam esses valores. A cobertura também mede a presença das ferramentas e indicadores esperados, não a relevância de todas as notícias ou a correção do texto gerado.

### 8.4. Análise dos resultados

O workflow apresentou o menor tempo médio e o menor consumo de tokens. Como suas etapas já estão definidas, o modelo não precisa decidir repetidamente quais ferramentas utilizar. Em contrapartida, ele realizou seis consultas até mesmo no caso mais simples, em que apenas uma ferramenta era necessária.

O agente único apresentou um comportamento mais adaptável: utilizou uma ferramenta no caso simples, duas no intermediário e seis no complexo. Isso mostra que conseguiu ajustar a quantidade de consultas de acordo com o objetivo da investigação.

O multiagente apresentou o maior consumo de recursos. Apesar disso, conseguimos observar o funcionamento do compartilhamento de informações: nos três casos, foram registrados nove reaproveitamentos de consultas pelo cache. No caso C03, também ocorreram duas leituras explícitas de evidências de outro agente.

No caso C06, o multiagente solicitou 12 chamadas financeiras, mas apenas seis foram iniciadas externamente, pois as outras seis foram atendidas pelo cache. Mesmo com essa reutilização, não houve vantagem de latência sobre as outras arquiteturas. Também não conseguimos demonstrar uma divisão de tarefas consistentemente superior.

Durante a revisão dos relatórios, encontramos problemas que não são identificados pelas métricas automáticas. Por exemplo, o agente único e o multiagente associaram uma queda da PETR4 em 4 de novembro a uma notícia publicada em 11 de novembro, sem evidências que sustentassem essa associação. No caso C06, o workflow pesquisou um termo genérico de notícias corporativas, trazendo resultados pouco relacionados à VALE3, e confundiu os preços extremos do período com os preços inicial e final na interpretação.

Esses resultados mostram que coletar os dados corretos ou citar uma evidência existente não garante uma interpretação correta. Também demonstram que uma arquitetura mais complexa não necessariamente produz melhores resultados para todos os tipos de solicitação.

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
- Ollama com o modelo Qwen3:8b, localmente ou em um servidor remoto autorizado.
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

Para utilizar o modelo localmente, instale o [Ollama](https://ollama.com/) e baixe o Qwen3:8b:

```bash
ollama pull qwen3:8b
```

Certifique-se de que o servidor Ollama esteja ativo. Se necessário, utilize `ollama serve` em outro terminal.

Crie um arquivo `.env` na raiz do projeto, utilizando o `.env.example` como referência:

```dotenv
MODEL=ollama:qwen3:8b
OLLAMA_BASE_URL=http://localhost:11434
ENABLE_LIVE_INFERENCE=true
```

Para utilizar um servidor remoto, substitua `OLLAMA_BASE_URL` pelo endereço do servidor autorizado. No Streamlit Community Cloud, essas configurações devem ser informadas nos Secrets da aplicação, e não no repositório público.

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
python -m evaluation.benchmark --case C02 C03 C06 --repetitions 1
```

Para executar todos os seis casos, uma vez por arquitetura:

```bash
python -m evaluation.benchmark --architecture all --repetitions 1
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

- Dependência da disponibilidade do servidor de inferência e das fontes externas de dados.
- Possibilidade de interpretações incorretas, mesmo com dados estruturados e referências válidas.
- A coleta de títulos de notícias não permite verificar completamente o contexto dos acontecimentos.
- O cache e o Blackboard evitam parte das consultas repetidas, mas não garantem uma divisão eficiente de atividades entre os agentes.
- O benchmark apresentado possui apenas uma execução por caso e utiliza fontes externas que podem variar. Além disso, nem todos os casos possuem referências numéricas independentes. Os resultados devem ser interpretados como uma comparação exploratória.

Como melhorias futuras, pretendemos ampliar o conjunto de avaliações, realizar mais repetições, armazenar conjuntos fixos de dados para melhorar a reprodução dos experimentos e desenvolver verificações mais completas da interpretação dos relatórios. Também seria interessante investigar estratégias de coordenação que reduzam a repetição de atividades no sistema multiagente.

## 12. Conclusão

O desenvolvimento do FinBoard permitiu aplicar os conceitos estudados na disciplina em um problema prático, desde a integração de modelos e ferramentas até a construção de agentes, workflows, mecanismos de coordenação e guardrails.

Nos casos avaliados, o workflow foi a alternativa mais eficiente em tempo de execução e consumo de tokens. O agente único apresentou um equilíbrio entre autonomia e utilização de recursos, enquanto o multiagente permitiu explorar o compartilhamento de conhecimento, embora com um custo computacional maior e sem ganhos claros de qualidade nos testes realizados.

A principal conclusão é que a escolha de uma arquitetura deve considerar as características do problema. A utilização de múltiplos agentes não é necessariamente uma melhoria em relação a uma solução mais simples, principalmente quando o conjunto de tarefas já é conhecido.

## Referências

- [Material da disciplina — Agentic AI](https://github.com/silvaan/agentic-ai)
- [LangChain e LangGraph](https://docs.langchain.com/)
- [Ollama — Qwen3](https://ollama.com/library/qwen3)
- [Streamlit](https://docs.streamlit.io/)
- [Yahoo Finance](https://finance.yahoo.com/)
- [Google News](https://news.google.com/)
- [Banco Central — Sistema Gerenciador de Séries Temporais](https://www3.bcb.gov.br/sgspub/)

---

Projeto desenvolvido para fins acadêmicos. O FinBoard não fornece recomendações de investimento.
