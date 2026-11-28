-- Nomes das tabelas padronizados (28/11/2026). Rodar FORA do horario de coleta.
--   garimpo_*  : o que e do painel, de todas as plataformas (Gupy, Solides, ...) - coluna "plataforma"
--   gupy_* / solides_* / linkedin_* : o que e de cada coletor
--   telegram_* / sistema_* : avisos e controle dos robos
-- Os nomes antigos continuam funcionando por alguns dias (views de compatibilidade, com as
-- mesmas permissoes das tabelas: security_invoker). Apagar em 014b depois de conferir.
begin;

alter table public.vagas           rename to garimpo_vagas;
alter table public.candidaturas    rename to garimpo_candidaturas;
alter table public.historico       rename to garimpo_historico;
alter table public.execucoes       rename to gupy_execucoes;
alter table public.telegram_avisos rename to telegram_mensagens;
alter table public.robo_alertas    rename to sistema_alertas;
alter table public.robo_estado     rename to sistema_estado;

create index if not exists garimpo_vagas_plataforma on public.garimpo_vagas (plataforma);

-- Execucoes dos coletores novos (mesmo modelo da Gupy, so com o que cada um usa)
create table if not exists public.solides_execucoes (
  ciclo                      timestamptz primary key,
  busca_inicio               timestamptz,
  executado_em               timestamptz,
  terminado_em               timestamptz,
  sucesso                    boolean,
  chamadas_feitas            int,
  erros                      int,
  consultas_falhas           int,
  vagas_brutas               int,
  vagas_unicas_no_periodo    int,
  descartadas_fim_de_semana  int,
  descartadas_local          int,
  aprovadas                  int,
  novas_no_ciclo             int,
  novas_aprovadas            int,
  encerradas_detectadas      int,
  total_no_banco             int,
  novas_chaves               text[],
  rastreio                   jsonb
);
create table if not exists public.linkedin_execucoes (
  ciclo                      timestamptz primary key,
  origem                     text,          -- 'acer' ou 'github'
  busca_inicio               timestamptz,
  terminado_em               timestamptz,
  sucesso                    boolean,
  paginas_busca              int,
  buscas_falhas              int,
  vagas_unicas               int,
  novas                      int,
  aprovadas                  int,
  eliminadas                 int,
  paginas_vaga_lidas         int,
  bloqueado                  boolean,
  erro                       text
);
alter table public.solides_execucoes  enable row level security;
alter table public.linkedin_execucoes enable row level security;
create policy "logado le solides_execucoes"  on public.solides_execucoes  for select to authenticated using (true);
create policy "logado le linkedin_execucoes" on public.linkedin_execucoes for select to authenticated using (true);

-- Funcoes do banco com os nomes novos
create or replace function public.registrar_historico()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
declare
  cab text := nullif(current_setting('request.headers', true), '');
  via text := case when cab is not null then cab::json ->> 'x-origem' end;
begin
  if tg_op = 'INSERT' or new.status is distinct from old.status then
    insert into public.garimpo_historico (chave_unica, status_anterior, status_novo, origem, alterado_em)
    values (
      new.chave_unica,
      case when tg_op = 'UPDATE' then old.status end,
      new.status,
      case when via = 'telegram' then 'telegram'
           when coalesce(auth.role(), '') = 'authenticated' then 'usuario'
           else 'robo' end,
      now()
    );
  end if;
  return null;
end;
$$;

-- Mensagem do Telegram some quando a vaga sai de "para avaliar": inscrita (e etapas seguintes) OU descartada
create or replace function public.limpar_aviso_telegram()
returns trigger
language plpgsql
security definer
set search_path = public, extensions
as $$
begin
  if old.status in ('nova', 'aprovada')
     and new.status not in ('nova', 'aprovada')
     and exists (select 1 from public.telegram_mensagens a where a.chave_unica = new.chave_unica) then
    perform net.http_post(
      url := 'https://mjayohnvehotudjdmbwt.supabase.co/functions/v1/telegram',
      body := jsonb_build_object('tipo', 'limpar', 'chave_unica', new.chave_unica),
      headers := jsonb_build_object('Content-Type', 'application/json'));
  end if;
  return null;
end;
$$;
revoke execute on function public.limpar_aviso_telegram() from public, anon, authenticated;

-- Compatibilidade (nomes antigos) por alguns dias
create view public.vagas           with (security_invoker = true) as select * from public.garimpo_vagas;
create view public.candidaturas    with (security_invoker = true) as select * from public.garimpo_candidaturas;
create view public.historico       with (security_invoker = true) as select * from public.garimpo_historico;
create view public.execucoes       with (security_invoker = true) as select * from public.gupy_execucoes;
create view public.telegram_avisos with (security_invoker = true) as select * from public.telegram_mensagens;
create view public.robo_alertas    with (security_invoker = true) as select * from public.sistema_alertas;
create view public.robo_estado     with (security_invoker = true) as select * from public.sistema_estado;

commit;

select table_name, table_type from information_schema.tables
where table_schema = 'public' order by table_type, table_name;
