-- Despertador: dispara as coletas do garimpo (Gupy e Solides), em paralelo e com travas proprias.
-- LinkedIn continua pausado no GitHub (bloqueio 429).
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
  foreach wf in array array['gupy-coleta.yml', 'solides-coleta.yml'] loop   -- 'linkedin-coleta.yml' pausado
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
