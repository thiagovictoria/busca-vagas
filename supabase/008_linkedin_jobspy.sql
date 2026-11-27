-- LinkedIn v2: JobSpy na nuvem (sem login) + Acer logado (botao e hora exata).
-- Recria a tabela do zero (apaga todas as vagas do LinkedIn; o garimpo/Gupy nao e tocado).
drop view if exists public.linkedin_fora_gupy;
drop table if exists public.linkedin_vagas;

create table public.linkedin_vagas (
  job_id            text primary key,
  -- nuvem (JobSpy)
  titulo            text,
  empresa           text,
  cidade            text,
  estado            text,
  local_texto       text,
  remoto            boolean not null default false,   -- encontrada na busca de vagas remotas
  publicado_dia     date,                             -- o LinkedIn publico so informa o dia
  descricao         text,
  senioridade       text,
  tipo_emprego      text,
  funcao            text,
  setores           text,
  termos_busca      text[],
  consultas         text[],
  link_linkedin     text not null,
  passou_filtro     boolean not null default true,    -- mesma logica do garimpo
  motivo_descarte   text,                             -- 'local' = presencial/hibrida fora de Rio/Curitiba/BH
  encontrado_em     timestamptz not null default now(),
  -- Acer (logado)
  tipo_botao        text check (tipo_botao in ('gupy', 'externa', 'easy_apply', 'desconhecida')),
  link_candidatura  text,
  dominio           text,
  e_gupy            boolean,                          -- true: registro minimo, fora de tudo
  publicado_em      timestamptz,                      -- hora de publicacao lida logado
  hora_fonte        text,                             -- 'exata' | 'aproximada'
  modalidade        text,                             -- Presencial | Hibrido | Remoto (lido logado)
  tentativas        int not null default 0,
  erro              text,
  acer_lido_em      timestamptz
);
create index linkedin_vagas_encontrado on public.linkedin_vagas (encontrado_em desc);
create index linkedin_vagas_fila on public.linkedin_vagas (encontrado_em) where acer_lido_em is null;
alter table public.linkedin_vagas enable row level security;  -- sem politicas: so o robo acessa

-- Para conferir: vagas aprovadas que NAO sao da Gupy
create view public.linkedin_fora_gupy with (security_invoker = true) as
select job_id, titulo, empresa, cidade, coalesce(modalidade, case when remoto then 'Remoto' end) as modalidade,
       coalesce(publicado_em, publicado_dia::timestamptz) as publicado,
       case tipo_botao when 'easy_apply' then 'Candidatura simplificada' else dominio end as onde_candidatar,
       coalesce(link_candidatura, link_linkedin) as link
from public.linkedin_vagas
where passou_filtro and coalesce(e_gupy, false) = false
order by encontrado_em desc;
