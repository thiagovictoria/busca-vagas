-- Foto do perfil do painel: Storage PRIVADO (bucket "perfil"), arquivo <id do usuario>/avatar.jpg.
-- So o proprio usuario logado le, grava, troca e apaga a sua foto. Ate 1 MB; JPEG, PNG ou WEBP.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('perfil', 'perfil', false, 1048576, array['image/jpeg', 'image/png', 'image/webp'])
on conflict (id) do nothing;

create policy "perfil: dono le"     on storage.objects for select to authenticated
  using (bucket_id = 'perfil' and (storage.foldername(name))[1] = auth.uid()::text);
create policy "perfil: dono grava"  on storage.objects for insert to authenticated
  with check (bucket_id = 'perfil' and (storage.foldername(name))[1] = auth.uid()::text);
create policy "perfil: dono troca"  on storage.objects for update to authenticated
  using (bucket_id = 'perfil' and (storage.foldername(name))[1] = auth.uid()::text)
  with check (bucket_id = 'perfil' and (storage.foldername(name))[1] = auth.uid()::text);
create policy "perfil: dono apaga"  on storage.objects for delete to authenticated
  using (bucket_id = 'perfil' and (storage.foldername(name))[1] = auth.uid()::text);

select id, public, file_size_limit from storage.buckets where id = 'perfil';
