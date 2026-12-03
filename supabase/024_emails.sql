-- Respostas de recrutadores lidas do Gmail (item 2).
-- O Google Apps Script (na conta Gmail do Thiago) envia cada e-mail com o marcador "garimpo" para a funcao
-- "email-resposta", que classifica com a Cloudflare Workers AI, tenta achar a candidatura e manda no Telegram
-- uma sugestao com botoes. Nada muda na candidatura sem o toque em "Aplicar".
create table if not exists public.garimpo_emails (
  id                uuid primary key default gen_random_uuid(),
  message_id        text not null unique,          -- id do Gmail (evita processar duas vezes)
  recebido_em       timestamptz,
  remetente         text,
  assunto           text,
  trecho            text,                          -- inicio do texto (para conferencia)
  categoria         text,                          -- confirmacao, teste, entrevista, proposta, recusa, outro
  motivo            text,                          -- explicacao curta da IA
  chave_unica       text,                          -- candidatura identificada (pode ser nula)
  status_sugerido   text,                          -- status que o botao aplicaria
  situacao          text not null default 'pendente', -- pendente, aplicado, ignorado, sem_acao
  origem            text,                          -- ia ou regras
  telegram_message_id bigint,
  criado_em         timestamptz not null default now(),
  resolvido_em      timestamptz
);
create index if not exists garimpo_emails_chave on public.garimpo_emails (chave_unica);
alter table public.garimpo_emails enable row level security;
drop policy if exists "logado le garimpo_emails" on public.garimpo_emails;
create policy "logado le garimpo_emails" on public.garimpo_emails for select to authenticated using (true);
