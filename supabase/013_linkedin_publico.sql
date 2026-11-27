-- LinkedIn no Acer, etapa 1 (sem login): o que a pagina PUBLICA da vaga mostra sobre o botao de candidatura.
-- Teste: se a maioria das vagas trouxer o link aqui, a etapa logada (etapa 2) deixa de ser necessaria.
alter table public.linkedin_vagas
  add column if not exists link_publico     text,   -- link do botao lido sem login (null = nao veio)
  add column if not exists dominio_publico  text,
  add column if not exists e_gupy_publico   boolean,
  add column if not exists botao_publico    text,   -- texto do botao na pagina publica (ex.: "Candidatar-se")
  add column if not exists ha_quanto        text;   -- "ha 3 horas" (hora aproximada, pagina publica)
select count(*) from public.linkedin_vagas;
