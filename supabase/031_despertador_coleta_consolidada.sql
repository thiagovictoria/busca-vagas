-- Os 7 workflows de coleta separados (Gupy, Solides, Greenhouse, Ashby, Lever, Indeed, Firjan)
-- viraram um unico workflow "coleta-consolidada.yml" em 15/12/2026, pra reduzir de 7 jobs
-- faturados (minimo 1 min cada, mesmo quando a execucao real leva poucos segundos) para 1 job
-- por ciclo. O disparo e o mecanismo de repescagem (disparar_workflow / coleta_disparos /
-- repescar_coleta) continuam identicos - so muda a lista de workflows chamados.
create or replace function public.disparar_coleta() returns bigint
language plpgsql security definer set search_path to 'public', 'extensions' as $f$
declare pedido bigint;
begin
  pedido := public.disparar_workflow('coleta-consolidada.yml', 1);
  return pedido;
end; $f$;
