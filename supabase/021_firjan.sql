-- Firjan/i-Hunter: tabela de execuções e inclusão no despertador do Supabase.
create table if not exists public.firjan_execucoes (
  ciclo                      timestamptz primary key,
  busca_inicio               timestamptz,
  executado_em               timestamptz,
  terminado_em               timestamptz,
  sucesso                    boolean,
  erros                      int,
  vagas_abertas              int,
  vagas_com_termos           int,
  vagas_unicas_no_periodo    int,
  descartadas_fim_de_semana  int,
  descartadas_local           int,
  novas_no_ciclo               int,
  novas_aprovadas              int,
  encerradas_detectadas       int,
  novas_chaves                 text[],
  rastreio                     jsonb
);
alter table public.firjan_execucoes enable row level security;
drop policy if exists "logado le firjan_execucoes" on public.firjan_execucoes;
create policy "logado le firjan_execucoes" on public.firjan_execucoes for select to authenticated using (true);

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
  foreach wf in array array['gupy-coleta.yml', 'solides-coleta.yml', 'greenhouse-coleta.yml', 'ashby-coleta.yml', 'lever-coleta.yml', 'indeed-coleta.yml', 'firjan-coleta.yml'] loop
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
