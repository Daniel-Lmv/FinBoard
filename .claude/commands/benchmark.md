Rode o benchmark do FinBoard: $ARGUMENTS

1. Leia `INPUT_PRICE` e `OUTPUT_PRICE` do `.env`; se não existirem, pergunte ao usuário.
2. Se nenhuma arquitetura foi indicada, use `all`. Se o número de repetições não foi indicado, use 3.
3. Antes do benchmark completo, rode uma vez só com `--repetitions 1 --architecture multi_agent_emergent` e confira se não há erros. Estime o custo total e confirme com o usuário.
4. Rode `python -m evaluation.benchmark --architecture <arq> --repetitions <n> --input-price <in> --output-price <out>`.
5. Ao terminar, leia o `summary.csv` gerado em `evaluation/results/` e mostre uma tabela comparando as arquiteturas (latência, tokens, custo, cobertura, correspondência de parâmetros).
6. Destaque a comparação entre `multi_agent`, `multi_agent_asymmetric` e `multi_agent_emergent`.
