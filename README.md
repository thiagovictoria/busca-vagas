# busca-vagas

Robo que busca vagas na Gupy de hora em hora e grava no Supabase.

```
busca-vagas/
├── robo/
│   ├── coletar_vagas.py          coleta (roda no GitHub Actions)
│   ├── banco.py                  acesso ao Supabase e conversoes
│   └── match.py                  nota de match (0-100) com IA (Gemini)
├── perfil/perfil.md              regras do match (preferencias, ingles, vagas que nao interessam); quem voce e vem do cerebro (Supabase)
├── supabase/                     SQL: tabelas, despertador e colunas do match
├── .github/workflows/gupy-coleta.yml      coleta Gupy + nota da IA (despertador do Supabase)
├── .github/workflows/linkedin-coleta.yml  coleta LinkedIn (despertador do Supabase, em paralelo)
└── requirements.txt

## Arquivos de saida de cada ciclo

Cada execucao guarda 4 arquivos (todas, aprovadas, novas, relatorio) como anexo
"saida_AAAAMMDD_HHMM", por 30 dias: aba Actions > Gupy · Coleta de vagas > execucao > Artifacts.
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

Feito em React + CSS, no repositório público `garimpo` (só o código da página; os dados ficam aqui no Supabase, com login).
No ar em https://thiagovictoria.github.io/garimpo/

## Aviso no Telegram

Ao final de cada coleta, o `robo/avisar.py` manda uma mensagem no Telegram com todas as vagas novas avaliadas pela IA (candidatar, avaliar e pular), menos as eliminadas, as encerradas e as descartadas no painel. Uma mensagem por vaga (maior nota primeiro), com os botões "Ver na Gupy" e "Abrir no painel"; sem vagas novas, nada é enviado. Usa os secrets `TELEGRAM_TOKEN` e `TELEGRAM_CHAT_ID`. Para conferir, rode o workflow **Teste do aviso no Telegram** em Actions.

### Botão "✅ Inscrito" no Telegram

Cada aviso tem os botões "Ver na Gupy" e "✅ Inscrito". O toque no "Inscrito" é recebido pela função `telegram` do Supabase (`supabase/functions/telegram`), que marca a vaga como **Em análise** (igual ao site; no histórico aparece "você · Telegram") e apaga a mensagem. Marcando a inscrição pelo site, o banco avisa a mesma função e a mensagem também some (`supabase/005_telegram.sql`). O Telegram só deixa apagar mensagens com até 48 h; as mais antigas são editadas para "✅ Inscrito" e perdem os botões.

Para publicar ou atualizar a função: Actions → **Publicar funcao do Telegram** → Run workflow. Precisa do secret `SUPABASE_ACCESS_TOKEN` (token pessoal do Supabase), além de `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID` e `SUPABASE_SECRET_KEY`.

## LinkedIn (tabela separada, ainda fora do painel)

- **Nuvem, sem login, com JobSpy** (`robo/linkedin_coletar.py`, job `linkedin` da Coleta): mesma lógica do garimpo — mesmos termos e locais, seg-sex 09h-21h de hora em hora, busca desde a última coleta que deu certo + 2 h de folga (mín. 3 h, máx. 72 h; o LinkedIn bloqueia se buscar 48 h toda hora), vaga presencial/híbrida fora de Rio/Curitiba/BH gravada mas eliminada (`local`), só "Tempo integral" e "Contrato". Grava descrição completa, senioridade, tipo de emprego, função e setores.
- **Notebook, logado** (`robo/acer/linkedin_links.py`, cron no Acer seg-sex 09h20-21h20): abre só as vagas aprovadas, via função `linkedin-fila` (o notebook só tem o `ACER_TOKEN`). Gupy → marca e esconde (registro mínimo, sem outra análise). Botão externo → link + hora de publicação + modalidade. Candidatura simplificada → hora + modalidade. Não clica em nada.
- Carga de dias específicos: Actions → Teste LinkedIn → script `linkedin_coletar`, `desde`/`ate`.
- Para conferir: view `linkedin_fora_gupy`.

### Alertas de saúde no Telegram (`robo/alertas.py`)

Cada tipo de aviso vai no máximo uma vez a cada 6 h (tabela `robo_alertas`):
- buscas do LinkedIn falhando (bloqueio) ou voltando vazias; vagas sem cargo/empresa (formato da lista mudou);
- páginas de vaga sem descrição ou sem tipo de botão reconhecível (formato da página mudou);
- notebook parado (vagas externas esperando o link há mais de 3 h, das 11h às 22h; aviso a cada 12 h);
- notebook sem reconhecer o botão ou a hora de publicação na maioria das vagas, com o login do LinkedIn expirado, ou com erro no script;
- coleta Gupy ou LinkedIn terminando com erro.
