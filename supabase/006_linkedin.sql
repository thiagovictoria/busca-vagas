-- Vagas do LinkedIn (separadas do painel por enquanto).
-- Nuvem (GitHub, sem login): grava as vagas e o tipo do botao.
-- Notebook (logado): le o link do botao "Candidatar-se no site da empresa" e grava via funcao linkedin-fila.
create table if not exists public.linkedin_vagas (
  job_id            text primary key,
  titulo            text,
  empresa           text,
  local             text,
  remoto            boolean not null default false,
  publicado_em      timestamptz,
  termo             text,
  consulta          text,
  link_linkedin     text not null,
  tipo_botao        text check (tipo_botao in ('easy_apply', 'externa', 'desconhecida')),
  link_candidatura  text,
  dominio           text,
  e_gupy            boolean,
  tentativas        int not null default 0,
  erro              text,
  encontrado_em     timestamptz not null default now(),
  link_lido_em      timestamptz
);
create index if not exists linkedin_vagas_encontrado on public.linkedin_vagas (encontrado_em desc);
create index if not exists linkedin_vagas_fila on public.linkedin_vagas (tipo_botao) where link_candidatura is null;
alter table public.linkedin_vagas enable row level security;  -- sem politicas: so o robo acessa

-- Para conferir: vagas que NAO sao da Gupy (o que interessa)
create or replace view public.linkedin_fora_gupy with (security_invoker = true) as
select job_id, titulo, empresa, local, publicado_em,
       case when tipo_botao = 'easy_apply' then 'Candidatura simplificada' else dominio end as onde_candidatar,
       coalesce(link_candidatura, link_linkedin) as link
from public.linkedin_vagas
where coalesce(e_gupy, false) = false
  and (tipo_botao = 'easy_apply' or link_candidatura is not null)
order by encontrado_em desc;
