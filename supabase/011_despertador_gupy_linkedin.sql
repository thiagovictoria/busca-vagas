-- Despertador: agora dispara DOIS workflows separados, que rodam em paralelo e com travas proprias:
--   gupy-coleta.yml      (Gupy · Coleta de vagas + nota da IA)
--   linkedin-coleta.yml  (LinkedIn · Coleta de vagas (JobSpy))
-- Mesmo horario de antes (seg-sex 09:01 a 21:01 de Brasilia); os jobs do pg_cron nao mudam.
create or replace function public.disparar_coleta()
returns bigint
language plpgsql
security definer
set search_path = public, extensions
as $$
declare
  tok text;
  pedido bigint;
  wf text;
begin
  select decrypted_secret into tok from vault.decrypted_secrets where name = 'github_token';
  if tok is null then
    raise exception 'Chave github_token nao encontrada no Vault';
  end if;
  foreach wf in array array['gupy-coleta.yml', 'linkedin-coleta.yml'] loop
    select net.http_post(
      url := 'https://api.github.com/repos/thiagovictoria/busca-vagas/actions/workflows/' || wf || '/dispatches',
      body := jsonb_build_object('ref', 'main'),
      headers := jsonb_build_object(
        'Authorization', 'Bearer ' || tok,
        'Accept', 'application/vnd.github+json',
        'X-GitHub-Api-Version', '2022-11-28',
        'User-Agent', 'supabase-despertador-busca-vagas',
        'Content-Type', 'application/json')
    ) into pedido;
  end loop;
  return pedido;
end;
$$;

revoke execute on function public.disparar_coleta() from public, anon, authenticated;
