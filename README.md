# busca-vagas

Robo que busca vagas na Gupy de hora em hora e grava no Supabase.

```
busca-vagas/
├── robo/
│   ├── coletar_vagas.py          coleta (roda no GitHub Actions)
│   ├── banco.py                  acesso ao Supabase e conversoes
│   └── match.py                  nota de match (0-100) com IA (Gemini)
├── perfil/perfil.md              perfil usado pela IA (ao editar, aumente "Versao do perfil")
├── supabase/                     SQL: tabelas, despertador e colunas do match
├── .github/workflows/coleta.yml  coleta (disparada pelo despertador do Supabase)
└── requirements.txt

## Arquivos de saida de cada ciclo

Cada execucao guarda 4 arquivos (todas, aprovadas, novas, relatorio) como anexo
"saida_AAAAMMDD_HHMM", por 30 dias: aba Actions > Coleta Gupy > execucao > Artifacts.
```

## Segredos (Settings > Secrets and variables > Actions)

- `SUPABASE_SECRET_KEY`: chave secreta do projeto Supabase `busca-vagas`.
- `GEMINI_API_KEY`: chave do Google AI Studio (projeto com creditos do Google AI Pro).

## Tabelas

- `vagas`: preenchida pelo robo (inclui `nota_match` para o match com IA).
- `candidaturas`: criada pelo robo com status `nova`; depois so o usuario altera.
- `historico`: automatica, uma linha a cada mudanca de status (origem robo/usuario).
- `execucoes`: um registro por ciclo, com o relatorio e o rastreio.

## Match com IA

- Cada vaga e avaliada uma unica vez (abertas ou encerradas). Mudancas no perfil ou nos
  criterios valem so para as vagas novas; `match_perfil_versao` mostra a versao usada
  (ex.: c1-p1-5d870795ed = criterios 1, perfil 1, codigo do conteudo do perfil).
- Recomendacoes: candidatar, avaliar, pular, eliminado (requisito obrigatorio nao atendido,
  salario abaixo do minimo ou local fora das preferencias).

## Painel

Feito em React + CSS, no repositório público `busca-vagas-painel` (só o código da página; os dados ficam aqui no Supabase, com login).
No ar em https://thiagovictoria.github.io/busca-vagas-painel/

## Aviso no Telegram

Ao final de cada coleta, o `robo/avisar.py` manda uma mensagem no Telegram com todas as vagas novas avaliadas pela IA (candidatar, avaliar e pular), menos as eliminadas, as encerradas e as descartadas no painel. Uma mensagem por vaga (maior nota primeiro), com os botões "Ver na Gupy" e "Abrir no painel"; as "pular" chegam sem som; sem vagas novas, nada é enviado. Usa os secrets `TELEGRAM_TOKEN` e `TELEGRAM_CHAT_ID`. Para conferir, rode o workflow **Teste do aviso no Telegram** em Actions.
