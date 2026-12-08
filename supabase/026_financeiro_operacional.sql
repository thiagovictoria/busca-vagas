-- Rotina financeira operacional passa a ser eliminatoria (regra nova da IA em robo/match.py).
-- Passado: vagas "pular" em que a IA ja apontou rotina financeira operacional no motivo e deu
-- ate 10/25 em "area" viram "eliminado". As que voce tinha descartado viram "eliminada"
-- (fora das contas). Pendentes ficam na revisao; inscritas seguem como estao.
begin;
create temp table fin_op on commit drop as
select v.chave_unica from garimpo_vagas v
 where v.match_recomendacao = 'pular' and v.match_eliminatorio is null
   and (v.match_criterios->>'area')::int <= 10
   and lower(coalesce(v.motivo_match,'')) ~ '(contas a|cobran|faturamento|tesouraria|concilia|cont[aá]bil|contabilidade|fiscal|administrativo-financeir|rotinas? financeir|financeiro operacional|operacional financeir)';
update garimpo_vagas v set match_recomendacao = 'eliminado',
       match_eliminatorio = 'Rotina financeira operacional (contas a pagar/receber, cobrança, conciliação, tesouraria)'
  from fin_op f where f.chave_unica = v.chave_unica;
update garimpo_candidaturas c set status = 'eliminada' from fin_op f where f.chave_unica = c.chave_unica and c.status = 'descartada';
commit;
