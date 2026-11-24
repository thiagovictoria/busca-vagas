# busca-vagas

Robo que busca vagas na Gupy de hora em hora e grava no Supabase.

```
busca-vagas/
├── robo/
│   ├── coletar_vagas.py          coleta (roda no GitHub Actions)
│   ├── banco.py                  acesso ao Supabase e conversoes
│   └── match.py                  nota de match (0-100) com IA (Gemini)
├── perfil/perfil.md              perfil usado pela IA (editar e rodar "reavaliar_match")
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
