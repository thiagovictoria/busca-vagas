-- Busca de vagas: estrutura inicial (23/11/2026)

create table public.execucoes (
  ciclo                            timestamptz primary key,
  busca_inicio                     timestamptz,
  executado_em                     timestamptz,
  terminado_em                     timestamptz,
  varredura_completa               boolean,
  sucesso                          boolean,
  chamadas_feitas                  int,
  erros                            int,
  consultas_falhas                 int,
  vagas_brutas                     int,
  vagas_unicas_no_periodo          int,
  adiadas_para_proximo_ciclo       int,
  ignoradas_fora_do_periodo        int,
  descartadas_local                int,
  aprovadas                        int,
  novas_no_ciclo                   int,
  novas_aprovadas                  int,
  aprovadas_dentro_janela_do_ciclo int,
  encontradas_tarde                int,
  encontradas_na_varredura         int,
  encerradas_detectadas            int,
  total_no_banco                   int,
  aprovadas_por_consulta           jsonb,
  aprovadas_por_termo              jsonb,
  ciclos_do_dia                    jsonb,
  novas_chaves                     text[],
  rastreio                         jsonb
);

create table public.vagas (
  chave_unica              text primary key,
  plataforma               text not null,
  id_externo               bigint,
  titulo                   text,
  empresa                  text,
  empresa_id               bigint,
  cidade                   text,
  estado                   text,
  pais                     text,
  modalidade               text,
  tipo_contrato            text,
  salario_status           text,
  salario_label            text,
  salario_min              numeric,
  salario_max              numeric,
  descricao                text,
  publicado_em             timestamptz,
  janela_publicacao        timestamptz,
  prazo_inscricao          date,
  link                     text,
  senioridade_titulo       text,
  passou_filtro            boolean,
  motivo_descarte          text,
  termos_busca             text[],
  consulta_local           text[],
  ciclo_primeiro_visto     timestamptz,
  primeiro_visto_em        timestamptz,
  ultimo_visto_ciclo       timestamptz,
  ultimo_visto_em          timestamptz,
  vezes_vista              int default 1,
  atraso_minutos           int,
  encontrada_tarde         boolean default false,
  encontrada_na_varredura  boolean default false,
  encerrada_na_plataforma  boolean default false,
  encerrada_detectada_em   timestamptz,
  nota_match               smallint check (nota_match between 0 and 100),
  motivo_match             text,
  match_avaliado_em        timestamptz
);

create table public.candidaturas (
  chave_unica     text primary key references public.vagas(chave_unica) on delete cascade,
  status          text not null default 'nova' check (status in (
                    'nova','aprovada','descartada','inscrita','em_analise','case',
                    'entrevista','proposta','contratado','reprovado','sem_retorno')),
  etapa           text,
  inscrito_por    text check (inscrito_por in ('voce','ia')),
  data_inscricao  timestamptz,
  observacoes     text,
  atualizado_em   timestamptz not null default now()
);

create table public.historico (
  id               bigint generated always as identity primary key,
  chave_unica      text not null references public.candidaturas(chave_unica) on delete cascade,
  status_anterior  text,
  status_novo      text not null,
  origem           text not null,
  alterado_em      timestamptz not null default now()
);

create index on public.vagas (publicado_em desc);
create index on public.vagas (nota_match desc);
create index on public.candidaturas (status);
create index on public.historico (chave_unica, alterado_em);

-- Historico automatico: grava cada criacao/mudanca de status.
-- origem = 'usuario' quando vem do dashboard (usuario logado); senao 'robo'.
create or replace function public.marcar_atualizacao()
returns trigger
language plpgsql
as $$
begin
  new.atualizado_em := now();
  return new;
end;
$$;

create trigger trg_candidaturas_atualizado
  before update on public.candidaturas
  for each row execute function public.marcar_atualizacao();

create or replace function public.registrar_historico()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  if tg_op = 'INSERT' or new.status is distinct from old.status then
    insert into public.historico (chave_unica, status_anterior, status_novo, origem, alterado_em)
    values (
      new.chave_unica,
      case when tg_op = 'UPDATE' then old.status end,
      new.status,
      case when coalesce(auth.role(), '') = 'authenticated' then 'usuario' else 'robo' end,
      now()
    );
  end if;
  return null;
end;
$$;

create trigger trg_candidaturas_historico
  after insert or update on public.candidaturas
  for each row execute function public.registrar_historico();

-- Seguranca: RLS ligado; so usuario logado le (e muda candidaturas).
-- O robo usa a chave secreta (service role), que ignora RLS.
alter table public.execucoes    enable row level security;
alter table public.vagas        enable row level security;
alter table public.candidaturas enable row level security;
alter table public.historico    enable row level security;

create policy "logado le execucoes"    on public.execucoes    for select to authenticated using (true);
create policy "logado le vagas"        on public.vagas        for select to authenticated using (true);
create policy "logado le candidaturas" on public.candidaturas for select to authenticated using (true);
create policy "logado muda candidaturas" on public.candidaturas for update to authenticated using (true) with check (true);
create policy "logado le historico"    on public.historico    for select to authenticated using (true);
