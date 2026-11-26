-- Botao "Inscrito" no Telegram + mensagem some quando a vaga e marcada como inscrita.
-- 1) Guarda o numero de cada mensagem enviada no Telegram (para apagar/editar depois).
-- 2) Historico passa a registrar origem 'telegram' quando a mudanca vem do botao.
-- 3) Ao marcar inscrita (ou etapa seguinte) pelo site, avisa a funcao 'telegram' para limpar a mensagem.

create table if not exists public.telegram_avisos (
  chave_unica  text primary key references public.vagas(chave_unica) on delete cascade,
  chat_id      text not null,
  message_id   bigint not null,
  enviado_em   timestamptz not null default now()
);
alter table public.telegram_avisos enable row level security;  -- sem politicas: so o robo (chave secreta) acessa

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
    insert into public.historico (chave_unica, status_anterior, status_novo, origem, alterado_em)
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

create or replace function public.limpar_aviso_telegram()
returns trigger
language plpgsql
security definer
set search_path = public, extensions
as $$
begin
  if old.status in ('nova', 'aprovada')
     and new.status not in ('nova', 'aprovada', 'descartada')
     and exists (select 1 from public.telegram_avisos a where a.chave_unica = new.chave_unica) then
    perform net.http_post(
      url := 'https://mjayohnvehotudjdmbwt.supabase.co/functions/v1/telegram',
      body := jsonb_build_object('tipo', 'limpar', 'chave_unica', new.chave_unica),
      headers := jsonb_build_object('Content-Type', 'application/json'));
  end if;
  return null;
end;
$$;

revoke execute on function public.limpar_aviso_telegram() from public, anon, authenticated;

drop trigger if exists trg_candidaturas_telegram on public.candidaturas;
create trigger trg_candidaturas_telegram
  after update of status on public.candidaturas
  for each row execute function public.limpar_aviso_telegram();
