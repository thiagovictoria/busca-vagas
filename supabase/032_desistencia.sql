-- Desistencia: voce se candidatou e depois decidiu sair do processo (teste/entrevista fora do perfil etc).
-- O status continua 'reprovado' (coluna "Nao avancou"); estas colunas dizem QUEM encerrou e POR QUE.
-- Linhas antigas ficam com encerrada_por nulo = tratadas como recusa da empresa.
alter table public.garimpo_candidaturas
  add column if not exists encerrada_por text,
  add column if not exists motivo_saida  text;

alter table public.garimpo_candidaturas drop constraint if exists candidaturas_encerrada_por_check;
alter table public.garimpo_candidaturas add constraint candidaturas_encerrada_por_check
  check (encerrada_por is null or encerrada_por in ('empresa','eu'));
