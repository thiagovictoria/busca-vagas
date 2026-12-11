-- Disparo das coletas mais resistente: o GitHub as vezes demora > 5 s para responder e o pedido se perdia
-- (11/12, 10h: a Sólides ficou sem rodar). Agora: espera ate 20 s e, 5 min depois, repete so o que falhou.
create table if not exists public.coleta_disparos (
  pedido bigint primary key,
  workflow text not null,
  tentativa int not null default 1,
  criado_em timestamptz not null default now()
);
alter table public.coleta_disparos enable row level security;

create or replace function public.disparar_workflow(wf text, tentativa int default 1) returns bigint
language plpgsql security definer set search_path to 'public', 'extensions' as $f$
declare tok text; pedido bigint;
begin
  select decrypted_secret into tok from vault.decrypted_secrets where name = 'github_token';
  if tok is null then raise exception 'Chave github_token nao encontrada no Vault'; end if;
  select net.http_post(
    url := 'https://api.github.com/repos/thiagovictoria/busca-vagas/actions/workflows/' || wf || '/dispatches',
    body := jsonb_build_object('ref', 'main'),
    headers := jsonb_build_object('Authorization', 'Bearer ' || tok, 'Accept', 'application/vnd.github+json',
      'X-GitHub-Api-Version', '2022-11-28', 'User-Agent', 'supabase-despertador-busca-vagas',
      'Content-Type', 'application/json'),
    timeout_milliseconds := 20000) into pedido;
  insert into public.coleta_disparos (pedido, workflow, tentativa) values (pedido, wf, tentativa);
  delete from public.coleta_disparos where criado_em < now() - interval '3 days';
  return pedido;
end; $f$;

create or replace function public.disparar_coleta() returns bigint
language plpgsql security definer set search_path to 'public', 'extensions' as $f$
declare wf text; pedido bigint;
begin
  foreach wf in array array['gupy-coleta.yml', 'solides-coleta.yml', 'greenhouse-coleta.yml', 'ashby-coleta.yml',
                            'lever-coleta.yml', 'indeed-coleta.yml', 'firjan-coleta.yml'] loop
    pedido := public.disparar_workflow(wf, 1);
  end loop;
  return pedido;
end; $f$;

-- Repescagem: repete (uma vez) o disparo que nao recebeu "204" do GitHub nos ultimos 15 min
create or replace function public.repescar_coleta() returns int
language plpgsql security definer set search_path to 'public', 'extensions' as $f$
declare d record; n int := 0;
begin
  for d in
    select c.workflow from public.coleta_disparos c
      left join net._http_response r on r.id = c.pedido
     where c.criado_em > now() - interval '15 minutes' and c.tentativa = 1
       and coalesce(r.status_code, 0) <> 204
       and not exists (select 1 from public.coleta_disparos c2
                        where c2.workflow = c.workflow and c2.tentativa = 2 and c2.criado_em > c.criado_em)
  loop
    perform public.disparar_workflow(d.workflow, 2);
    n := n + 1;
  end loop;
  return n;
end; $f$;

select cron.schedule('repescar-coleta-a', '6 12-23 * * 1-5', 'select public.repescar_coleta()');
select cron.schedule('repescar-coleta-b', '6 0 * * 2-6', 'select public.repescar_coleta()');
