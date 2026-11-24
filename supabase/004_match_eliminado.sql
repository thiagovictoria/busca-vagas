-- Recomendacao "eliminado" e versao legivel do perfil (24/11/2026)
alter table public.vagas drop constraint if exists vagas_match_recomendacao_check;
alter table public.vagas add constraint vagas_match_recomendacao_check
  check (match_recomendacao in ('candidatar','avaliar','pular','eliminado'));

-- Avaliacoes ja feitas: mesma avaliacao, so ajusta rotulos
update public.vagas set match_recomendacao = 'eliminado' where match_eliminatorio is not null;
update public.vagas set match_perfil_versao = 'c1-p1-5d870795ed' where match_perfil_versao = 'v1-5d870795ed';

select match_recomendacao, match_perfil_versao, count(*) from public.vagas group by 1, 2 order by 1, 2;
