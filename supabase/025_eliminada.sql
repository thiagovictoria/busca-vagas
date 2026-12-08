-- Situacao "eliminada": voce confirmou a eliminacao feita pela maquina (filtro ou IA).
-- Diferente de "descartada" (indicacao que voce recusou): eliminada fica fora de todas as contas
-- (Encontradas, Desconsideradas, Inscricoes). Se voce aceitar a vaga (Inscrever), ela entra no funil.
begin;

alter table public.garimpo_candidaturas drop constraint candidaturas_status_check;
alter table public.garimpo_candidaturas add constraint candidaturas_status_check check (status in (
  'nova','aprovada','descartada','eliminada','inscrita','em_analise','case','entrevista','proposta',
  'contratado','reprovado','sem_retorno'));

-- passado: vagas eliminadas pela maquina que voce "descartou" passam a "eliminada"
update public.garimpo_candidaturas c
   set status = 'eliminada'
  from public.garimpo_vagas v
 where v.chave_unica = c.chave_unica
   and c.status = 'descartada'
   and v.match_recomendacao = 'eliminado';

commit;
