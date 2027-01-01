-- O que o Thiago ja sabe (lido da aba Estudo para ordenar "por onde comecar"). nivel: usa = ja uso/usei; estudou = curso ou certificacao.
create table if not exists public.garimpo_repertorio (
  ferramenta text primary key,
  nivel      text not null check (nivel in ('usa','estudou')),
  origem     text,
  criado_em  timestamptz not null default now()
);
alter table public.garimpo_repertorio enable row level security;
create policy "logado le repertorio" on public.garimpo_repertorio for select to authenticated using (true);
insert into public.garimpo_repertorio (ferramenta, nivel, origem) values
 ('Python','usa','perfil.md: competencias tecnicas'),
 ('SQL','usa','perfil.md: SQL Server e T-SQL'),
 ('Git','usa','perfil.md: Git e GitHub'),
 ('Power BI','usa','perfil.md: Power BI, DAX, Power Query'),
 ('ETL / ELT','usa','perfil.md: ETL e modelagem de dados'),
 ('Modelagem dimensional','usa','perfil.md: modelagem de dados'),
 ('AWS','estudou','perfil.md: bootcamp AWS re/Start'),
 ('Databricks','estudou','perfil.md: certificacao Databricks Fundamentals')
on conflict (ferramenta) do nothing;
