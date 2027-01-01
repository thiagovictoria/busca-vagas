-- Etiquetas da aba de estudo (ex.: "Machine learning" por descricao); o tema continua sendo o do titulo.
alter table public.garimpo_estudo add column if not exists tags text[] not null default '{}';
update public.garimpo_estudo
   set tags = array['Machine learning']
 where tags = '{}'
   and lower(coalesce(titulo,'') || ' ' || coalesce(descricao,'')) ~ '(machine learning|aprendizado de m[aá]quina|mlops|ml engineer|\mml\M)';
create index if not exists garimpo_estudo_tags on public.garimpo_estudo using gin (tags);
