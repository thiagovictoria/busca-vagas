-- "Mandar para estudo": tira uma vaga "Para avaliar" (status nova, inclusive eliminada pela maquina) do garimpo e
-- a grava em garimpo_estudo. So vale para status nova: nada de candidatura/historico e perdido.
-- O botao "Desfazer" do painel usa garimpo_estudo_enviar (volta como nova).
create or replace function public.garimpo_estudo_receber(p_chave text, p_tema text)
returns boolean language plpgsql security definer set search_path = public as $$
declare v public.garimpo_vagas%rowtype;
begin
  if auth.role() <> 'authenticated' then raise exception 'sem acesso'; end if;
  if p_tema not in ('Engenharia de dados','Ciência de dados','Machine learning','IA') then raise exception 'tema invalido'; end if;
  if not exists (select 1 from public.garimpo_candidaturas where chave_unica = p_chave and status = 'nova') then return false; end if;
  select * into v from public.garimpo_vagas where chave_unica = p_chave;
  if not found then return false; end if;
  insert into public.garimpo_estudo (chave_unica, plataforma, id_externo, titulo, empresa, cidade, estado, pais, modalidade,
      tipo_contrato, salario_label, salario_min, salario_max, descricao, publicado_em, link, senioridade_titulo, tema,
      ultimo_visto_em, encerrada)
  values (v.chave_unica, v.plataforma, v.id_externo, v.titulo, v.empresa, v.cidade, v.estado, v.pais, v.modalidade,
      v.tipo_contrato, v.salario_label, v.salario_min, v.salario_max, v.descricao, v.publicado_em, v.link, v.senioridade_titulo,
      p_tema, v.ultimo_visto_em, coalesce(v.encerrada_na_plataforma, false))
  on conflict (chave_unica) do update set tema = excluded.tema;
  update public.garimpo_candidaturas set repetida_de = null where repetida_de = p_chave;
  update public.garimpo_candidaturas set possivel_repetida_de = null where possivel_repetida_de = p_chave;
  delete from public.garimpo_vagas where chave_unica = p_chave;
  return true;
end $$;
revoke all on function public.garimpo_estudo_receber(text, text) from public, anon;
grant execute on function public.garimpo_estudo_receber(text, text) to authenticated;
