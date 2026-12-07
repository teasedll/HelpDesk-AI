-- Дополнение контактов общежитий №5 и №8.
begin;
set local lock_timeout = '2s';

alter table public.dormitories
    add column if not exists contact_phone varchar(40);

insert into public.dormitories (number, contact_phone)
values ('5', '+7 (831) 465-47-96')
on conflict (number) do update set contact_phone = excluded.contact_phone;

insert into public.dormitories (number, vk_url)
values ('8', 'https://vk.ru/8obsh')
on conflict (number) do update set vk_url = excluded.vk_url;

commit;
