-- Vagas repetidas entre plataformas (ver robo/repetidas.py).
-- repetida_de: chave da vaga original (esta copia some do painel, das contas e do Telegram).
-- repetida_origem: 'auto' (robo), 'manual' (voce juntou) ou 'desfeita' (voce separou: o robo nao junta de novo).
-- possivel_repetida_de: sugestao para voce confirmar ("É a mesma") ou dispensar ("Não é" = '-').
alter table public.garimpo_candidaturas
  add column if not exists repetida_de text,   -- sem chave estrangeira: uma 2a ligacao com garimpo_vagas quebra o painel (embed ambiguo)
  add column if not exists repetida_origem text,
  add column if not exists possivel_repetida_de text;
create index if not exists candidaturas_repetida_de on public.garimpo_candidaturas (repetida_de);
