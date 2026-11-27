-- LinkedIn: descricao e criterios da vaga (para a IA, igual ao garimpo) + controle dos alertas no Telegram.
alter table public.linkedin_vagas
  add column if not exists descricao    text,
  add column if not exists senioridade  text,
  add column if not exists tipo_emprego text;

-- Ultimo envio de cada tipo de alerta (evita repetir o mesmo aviso a cada hora)
create table if not exists public.robo_alertas (
  tipo        text primary key,
  enviado_em  timestamptz not null default now(),
  texto       text
);
alter table public.robo_alertas enable row level security;  -- sem politicas: so o robo acessa
