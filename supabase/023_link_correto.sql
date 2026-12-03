-- Links de inscricao:
-- 1) campo manual "link correto" na candidatura (o painel grava; os robos nunca mexem). O painel abre
--    link_correto quando preenchido, senao o link da vaga.
alter table public.garimpo_candidaturas add column if not exists link_correto text;
alter table public.garimpo_candidaturas add column if not exists link_corrigido_em timestamptz;

-- 2) correcao unica das vagas "Empresa confidencial" da Solides gravadas com o link que cai na pagina inicial
--    (solides.jobs/vacancies/{id}); daqui para frente o robo ja grava vagas.solides.com.br/vaga/{id}.
update public.garimpo_vagas
   set link = 'https://vagas.solides.com.br/vaga/' || id_externo
 where plataforma = 'solides'
   and id_externo is not null
   and (link is null or link like '%solides.jobs/vacancies/%');
