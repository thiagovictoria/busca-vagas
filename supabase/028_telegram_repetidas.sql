-- Aviso do Telegram some tambem quando a vaga e juntada como repetida (painel ou Telegram),
-- e perde os botoes "É a mesma/Não é" quando voce diz "Não é" no painel.
create or replace function public.limpar_aviso_telegram() returns trigger language plpgsql security definer
set search_path to 'public', 'extensions' as $f$
declare tipo text;
begin
  if (old.status in ('nova','aprovada') and new.status not in ('nova','aprovada'))
     or (old.repetida_de is null and new.repetida_de is not null) then
    tipo := 'limpar';
  elsif new.possivel_repetida_de = '-' and old.possivel_repetida_de is distinct from '-' then
    tipo := 'sem_repetida';
  end if;
  if tipo is not null and exists (select 1 from public.telegram_mensagens a where a.chave_unica = new.chave_unica) then
    perform net.http_post(
      url := 'https://mjayohnvehotudjdmbwt.supabase.co/functions/v1/telegram',
      body := jsonb_build_object('tipo', tipo, 'chave_unica', new.chave_unica),
      headers := jsonb_build_object('Content-Type', 'application/json'));
  end if;
  return null;
end; $f$;
drop trigger if exists trg_candidaturas_telegram on public.garimpo_candidaturas;
create trigger trg_candidaturas_telegram after update of status, repetida_de, possivel_repetida_de
  on public.garimpo_candidaturas for each row execute function public.limpar_aviso_telegram();
