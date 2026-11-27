-- Estado simples dos robos (ex.: ultima coleta do LinkedIn que deu certo)
create table if not exists public.robo_estado (
  chave          text primary key,
  valor          text,
  atualizado_em  timestamptz not null default now()
);
alter table public.robo_estado enable row level security;  -- sem politicas: so o robo acessa
