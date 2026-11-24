-- Despertador: o Supabase pede ao GitHub para rodar a "Coleta Gupy" de hora em hora.
-- Seg-sex, 09:01 a 21:01 de Brasilia. pg_cron usa UTC (Brasilia = UTC-3):
--   12:01-23:01 UTC seg-sex  = 09:01-20:01 Brasilia
--   00:01 UTC ter-sab        = 21:01 Brasilia do dia anterior
-- A chave do GitHub fica no Vault com o nome 'github_token'.

create extension if not exists pg_cron;
create extension if not exists pg_net;

create or replace function public.disparar_coleta()
returns bigint
language plpgsql
security definer
set search_path = public, extensions
as $$
declare
  tok text;
  pedido bigint;
begin
  select decrypted_secret into tok from vault.decrypted_secrets where name = 'github_token';
  if tok is null then
    raise exception 'Chave github_token nao encontrada no Vault';
  end if;
  select net.http_post(
    url := 'https://api.github.com/repos/thiagovictoria/busca-vagas/actions/workflows/coleta.yml/dispatches',
    body := jsonb_build_object('ref', 'main'),
    headers := jsonb_build_object(
      'Authorization', 'Bearer ' || tok,
      'Accept', 'application/vnd.github+json',
      'X-GitHub-Api-Version', '2022-11-28',
      'User-Agent', 'supabase-despertador-busca-vagas',
      'Content-Type', 'application/json')
  ) into pedido;
  return pedido;
end;
$$;

revoke execute on function public.disparar_coleta() from public, anon, authenticated;

select cron.schedule('coleta-gupy-09-20h', '1 12-23 * * 1-5', 'select public.disparar_coleta()');
select cron.schedule('coleta-gupy-21h',    '1 0 * * 2-6',     'select public.disparar_coleta()');

select jobname, schedule, active, current_setting('cron.timezone', true) as fuso_cron from cron.job order by jobname;
