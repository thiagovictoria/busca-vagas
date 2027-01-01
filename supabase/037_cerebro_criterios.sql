-- Regras de decisao do garimpo, no cerebro (fonte unica). So service_role acessa.
-- Ja aplicado no banco (migration cerebro_criterios). Este arquivo e o registro.
create table if not exists cerebro.criterios (
  id          uuid primary key default gen_random_uuid(),
  chave       text not null unique,
  area        text not null,
  tipo        text not null check (tipo in ('lista','numero','texto','tabela')),
  valor       jsonb not null,
  fase        text not null default 'ambas' check (fase in ('fase1','fase2','ambas','muse','sistema')),
  descricao   text,
  vetorizar   boolean not null default false,   -- padrao nao; ligar so em regras em texto, quando o projeto fechar
  ativo       boolean not null default true,
  updated_at  timestamptz not null default now(),
  updated_by  text
);
create table if not exists cerebro.criterios_historico (
  id bigint generated always as identity primary key,
  chave text not null, valor_anterior jsonb, valor_novo jsonb,
  alterado_em timestamptz not null default now(), alterado_por text, motivo text
);
create index if not exists criterios_historico_chave_idx on cerebro.criterios_historico (chave, alterado_em desc);
alter table cerebro.criterios enable row level security;
alter table cerebro.criterios_historico enable row level security;
revoke all on cerebro.criterios, cerebro.criterios_historico from anon, authenticated, public;

-- Funcoes (todas so para service_role):
--   public.cerebro_criterios()                                  lista os criterios ativos
--   public.cerebro_criterio_registrar(chave, valor, tipo, area, fase, descricao, por, motivo)
--                                                               grava/atualiza e guarda o historico
--   public.cerebro_criterio_desfazer(chave, por)                volta ao valor anterior
-- (definicoes completas: ver migration cerebro_criterios no Supabase)
