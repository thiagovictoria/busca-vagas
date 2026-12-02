-- Listas de empresas da Greenhouse, Ashby e Lever (antes fixas no codigo dos robos).
-- Os robos de coleta leem daqui (so ativo = true). O robo mensal empresas_atualizar.py inclui empresas novas
-- (origem 'auto'), corrige e marca paineis. Para tirar uma empresa: ativo = false (ela nao volta sozinha).
create table if not exists public.garimpo_empresas (
  plataforma           text not null,
  painel               text not null,
  nome                 text,
  ativo                boolean not null default true,
  origem               text not null default 'manual',
  incluida_em          timestamptz not null default now(),
  ultima_checagem      timestamptz,
  painel_ok            boolean,
  vagas_total          int,
  vagas_brasil         int,
  vagas_passam         int,
  ultima_vaga_brasil   timestamptz,
  primary key (plataforma, painel)
);
alter table public.garimpo_empresas enable row level security;
drop policy if exists "logado le garimpo_empresas" on public.garimpo_empresas;
create policy "logado le garimpo_empresas" on public.garimpo_empresas for select to authenticated using (true);

create table if not exists public.empresas_execucoes (
  executado_em   timestamptz primary key,
  terminado_em   timestamptz,
  sucesso        boolean,
  checadas       int,
  candidatas     int,
  incluidas      text[],
  paineis_falhos text[],
  sem_vagas      text[],
  rastreio       jsonb
);
alter table public.empresas_execucoes enable row level security;
drop policy if exists "logado le empresas_execucoes" on public.empresas_execucoes;
create policy "logado le empresas_execucoes" on public.empresas_execucoes for select to authenticated using (true);

insert into public.garimpo_empresas (plataforma, painel, nome, origem) values
  ('greenhouse', 'btgpactual', null, 'manual'),
  ('greenhouse', 'inter', null, 'manual'),
  ('greenhouse', 'c6bank', null, 'manual'),
  ('greenhouse', 'xpinc', null, 'manual'),
  ('greenhouse', 'assessoriadeinvestimentosxp', null, 'manual'),
  ('greenhouse', 'stone', null, 'manual'),
  ('greenhouse', 'ebanx', null, 'manual'),
  ('greenhouse', 'getnet', null, 'manual'),
  ('greenhouse', 'agibank', null, 'manual'),
  ('greenhouse', 'clara', null, 'manual'),
  ('greenhouse', 'sezzle', null, 'manual'),
  ('greenhouse', 'enforce', null, 'manual'),
  ('greenhouse', 'ifoodcarreiras', null, 'manual'),
  ('greenhouse', 'quintoandar', null, 'manual'),
  ('greenhouse', 'gympass', null, 'manual'),
  ('greenhouse', 'vtex', null, 'manual'),
  ('greenhouse', 'jusbrasil', null, 'manual'),
  ('greenhouse', 'wildlifestudios', null, 'manual'),
  ('greenhouse', 'hotmartcareersbr', null, 'manual'),
  ('greenhouse', 'rdstation', null, 'manual'),
  ('greenhouse', 'nuvem', null, 'manual'),
  ('greenhouse', 'incognia', null, 'manual'),
  ('greenhouse', 'blip-global', null, 'manual'),
  ('greenhouse', 'agilize', null, 'manual'),
  ('greenhouse', 'ilia', null, 'manual'),
  ('greenhouse', 'launchpadtechnologiesinc', null, 'manual'),
  ('greenhouse', 'arcoeducacao', null, 'manual'),
  ('greenhouse', 'abinbev', null, 'manual'),
  ('greenhouse', 'capco', null, 'manual'),
  ('greenhouse', 'wikimedia', null, 'manual'),
  ('ashby', 'nubank', 'Nubank', 'manual'),
  ('ashby', 'docplanner', 'Docplanner', 'manual'),
  ('ashby', 'doctoralia-brasil', 'Doctoralia', 'manual'),
  ('ashby', 'enter-ai', 'Enter', 'manual'),
  ('ashby', 'skydropx', 'Frenet (Skydropx)', 'manual'),
  ('ashby', 'belvo', 'Belvo', 'manual'),
  ('ashby', 'sardine', 'Sardine', 'manual'),
  ('ashby', 'canals', 'Canals', 'manual'),
  ('ashby', 'cambly', 'Cambly', 'manual'),
  ('ashby', 'hopper', 'Hopper', 'manual'),
  ('ashby', 'elevenlabs', 'ElevenLabs', 'manual'),
  ('ashby', 'halter', 'Halter', 'manual'),
  ('ashby', 'agent', 'Agent', 'manual'),
  ('ashby', 'oyster', 'Oyster', 'manual'),
  ('ashby', 'harvey', 'Harvey', 'manual'),
  ('ashby', 'airwallex', 'Airwallex', 'manual'),
  ('ashby', 'openai', 'OpenAI', 'manual'),
  ('ashby', 'supabase', 'Supabase', 'manual'),
  ('ashby', 'kraken.com', 'Kraken', 'manual'),
  ('ashby', 'trm-labs', 'TRM Labs', 'manual'),
  ('lever', 'jobgether', 'Jobgether (empresa parceira)', 'manual'),
  ('lever', 'ciandt', 'CI&T', 'manual'),
  ('lever', 'oowlish', 'Oowlish', 'manual'),
  ('lever', 'coderio', 'Coderio', 'manual'),
  ('lever', 'bluelightconsulting', 'Bluelight', 'manual'),
  ('lever', 'swile', 'Swile', 'manual'),
  ('lever', 'neon', 'Neon', 'manual'),
  ('lever', 'kavak', 'Kavak', 'manual'),
  ('lever', 'jumpcloud', 'JumpCloud', 'manual'),
  ('lever', 'toptal', 'Toptal', 'manual'),
  ('lever', 'base-flowa', 'Flowa', 'manual')
on conflict (plataforma, painel) do nothing;
