-- Resumo semanal e atualizacao das listas de empresas passam a ser disparados pelo despertador do Supabase
-- (mesmo padrao das coletas: espera 20 s, repescagem 6 min depois) e ganham conferencia as 12h de Brasilia,
-- que avisa no Telegram se nao rodaram. Os workflows perderam o "schedule" do GitHub.
select cron.schedule('disparar-resumo',   '47 10 * * 1', $$select public.disparar_workflow('resumo-semanal.yml', 1)$$);
select cron.schedule('repescar-resumo',   '53 10 * * 1', 'select public.repescar_coleta()');
select cron.schedule('disparar-empresas', '13 9 1 * *',  $$select public.disparar_workflow('empresas-atualizar.yml', 1)$$);
select cron.schedule('repescar-empresas', '19 9 1 * *',  'select public.repescar_coleta()');
select cron.schedule('conferir-tarefas',  '0 15 * * *',
  $$select net.http_post(url := 'https://mjayohnvehotudjdmbwt.supabase.co/functions/v1/telegram',
                         body := '{"tipo":"tarefas"}'::jsonb,
                         headers := '{"Content-Type":"application/json"}'::jsonb)$$);
