-- Estudo: vagas de engenharia/ciencia de dados, machine learning e IA ficam FORA do garimpo (sem IA, sem
-- candidatura, sem aviso), para estudar as ferramentas mais pedidas. O robo grava aqui; o painel le e pode
-- "mandar para o garimpo" (funcao abaixo).
create table if not exists public.garimpo_estudo (
  chave_unica        text primary key,
  plataforma         text,
  id_externo         bigint,
  titulo             text,
  empresa            text,
  cidade             text,
  estado             text,
  pais               text,
  modalidade         text,
  tipo_contrato      text,
  salario_label      text,
  salario_min        numeric,
  salario_max        numeric,
  descricao          text,
  publicado_em       timestamptz,
  link               text,
  senioridade_titulo text,
  tema               text,
  ultimo_visto_em    timestamptz,
  encerrada          boolean not null default false,
  criado_em          timestamptz not null default now()
);
create index if not exists garimpo_estudo_tema on public.garimpo_estudo (tema);
alter table public.garimpo_estudo enable row level security;
drop policy if exists "logado le estudo" on public.garimpo_estudo;
create policy "logado le estudo" on public.garimpo_estudo for select to authenticated using (true);

-- Manda uma vaga do estudo para o garimpo: copia para garimpo_vagas, cria a candidatura "nova" (a IA avalia no
-- proximo ciclo) e tira do estudo. Atomica.
create or replace function public.garimpo_estudo_enviar(p_chave text)
returns boolean language plpgsql security definer set search_path = public as $$
declare e public.garimpo_estudo%rowtype;
begin
  if auth.role() <> 'authenticated' then raise exception 'sem acesso'; end if;
  select * into e from public.garimpo_estudo where chave_unica = p_chave;
  if not found then return false; end if;
  insert into public.garimpo_vagas (chave_unica, plataforma, id_externo, titulo, empresa, cidade, estado, pais, modalidade,
      tipo_contrato, salario_label, salario_min, salario_max, descricao, publicado_em, link, senioridade_titulo,
      passou_filtro, primeiro_visto_em, ultimo_visto_em, vezes_vista, encerrada_na_plataforma)
  values (e.chave_unica, e.plataforma, e.id_externo, e.titulo, e.empresa, e.cidade, e.estado, e.pais, e.modalidade,
      e.tipo_contrato, e.salario_label, e.salario_min, e.salario_max, e.descricao, e.publicado_em, e.link, e.senioridade_titulo,
      true, now(), coalesce(e.ultimo_visto_em, now()), 1, e.encerrada)
  on conflict (chave_unica) do nothing;
  insert into public.garimpo_candidaturas (chave_unica, status) values (e.chave_unica, 'nova') on conflict do nothing;
  delete from public.garimpo_estudo where chave_unica = p_chave;
  return true;
end $$;
revoke all on function public.garimpo_estudo_enviar(text) from public, anon;
grant execute on function public.garimpo_estudo_enviar(text) to authenticated;
