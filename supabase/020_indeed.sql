-- Indeed (JobSpy) no garimpo: tabela de execucoes e despertador com a 6a coleta.
create table if not exists public.indeed_execucoes (
  ciclo                         timestamptz primary key,
  busca_inicio                  timestamptz,
  executado_em                  timestamptz,
  terminado_em                  timestamptz,
  sucesso                       boolean,
  buscas_feitas                 int,
  buscas_falhas                 int,
  erros                         int,
  vagas_brutas                  int,
  vagas_unicas                  int,
  vagas_com_termos              int,
  vagas_unicas_no_periodo       int,
  descartadas_fim_de_semana     int,
  repetidas_outras_plataformas  int,
  descartadas_local             int,
  novas_no_ciclo                int,
  novas_aprovadas               int,
  novas_chaves                  text[],
  rastreio                      jsonb
);
alter table public.indeed_execucoes enable row level security;
drop policy if exists "logado le indeed_execucoes" on public.indeed_execucoes;
create policy "logado le indeed_execucoes" on public.indeed_execucoes for select to authenticated using (true);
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
  foreach wf in array array['gupy-coleta.yml', 'solides-coleta.yml', 'greenhouse-coleta.yml', 'ashby-coleta.yml', 'lever-coleta.yml', 'indeed-coleta.yml'] loop   -- 'linkedin-coleta.yml' pausado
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
