-- Vigia: a cada 15 min (seg-sex), o Supabase pergunta a funcao "telegram" se as coletas estao rodando.
-- A funcao so age seg-sex 09:45-22:15 de Brasilia e avisa no Telegram (no maximo 1 vez a cada 6 h):
--   sem_execucao: nenhuma coleta Gupy na ultima 1h15 (despertador, chave do GitHub ou GitHub fora)
--   li_parado:    nenhuma coleta valida do LinkedIn ha mais de 3 h
-- Quando volta ao normal, manda "✅ Resolvido".
select cron.schedule('vigia-coletas-a', '*/15 12-23 * * 1-5',
  $$select net.http_post(url := 'https://mjayohnvehotudjdmbwt.supabase.co/functions/v1/telegram',
                         body := '{"tipo":"vigia"}'::jsonb,
                         headers := '{"Content-Type":"application/json"}'::jsonb)$$);
select cron.schedule('vigia-coletas-b', '*/15 0-1 * * 2-6',
  $$select net.http_post(url := 'https://mjayohnvehotudjdmbwt.supabase.co/functions/v1/telegram',
                         body := '{"tipo":"vigia"}'::jsonb,
                         headers := '{"Content-Type":"application/json"}'::jsonb)$$);

select jobname, schedule, active from cron.job order by jobname;
