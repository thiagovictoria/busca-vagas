-- Colunas do match com IA (preenchidas so por robo/match.py; a coleta nunca mexe nelas)
alter table public.vagas
  add column if not exists match_criterios      jsonb,
  add column if not exists match_pontos_fortes  text[],
  add column if not exists match_lacunas        text[],
  add column if not exists match_recomendacao   text check (match_recomendacao in ('candidatar','avaliar','pular')),
  add column if not exists match_eliminatorio   text,
  add column if not exists match_perfil_versao  text,
  add column if not exists match_modelo         text;

select column_name, data_type from information_schema.columns
 where table_schema = 'public' and table_name = 'vagas' and column_name like '%match%' order by 1;
