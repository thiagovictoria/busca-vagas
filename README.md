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

## Painel (painel/index.html)

No ar em https://thiagovictoria.github.io/busca-vagas-painel/ (cópia no repositório público `busca-vagas-painel`; ao mudar o painel, atualize os dois).

Página única que lê e grava no Supabase (login com e-mail e senha; os dados ficam protegidos por RLS).
- **Para avaliar**: vagas novas abertas, com nota, recomendação e motivo. Botões "Quero me inscrever" e "Descartar" (com Desfazer).
- **Candidaturas**: agrupadas por situação (quero me inscrever → inscrita → em análise → case → entrevista → proposta → contratado).
- **Arquivo**: descartadas, reprovadas, sem retorno e vagas encerradas na Gupy antes de você agir.
- Clique no título para ver notas por critério, pontos fortes, lacunas, descrição, histórico e editar situação, data, etapa e observações.

A chave usada na página é a publicável (pode ser pública). Para ninguém mais entrar, o cadastro de novos usuários fica desligado no Supabase.
