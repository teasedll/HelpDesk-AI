-- Выполнить целиком после 001_dormitories.sql.
-- Применение отключает вход учебных аккаунтов и завершает их доступ к сайту.
begin;

alter table public.dormitories
    add column if not exists address varchar(300),
    add column if not exists vk_url varchar(300);

insert into public.dormitories (number, address, vk_url) values
('1', 'г. Нижний Новгород, просп. Гагарина, 23/4 (подъезд 2)', 'https://vk.com/album-11163281_307722883'),
('2', 'г. Нижний Новгород, улица Ульянова, 37', 'https://vk.com/album-11163281_307720702'),
('4', 'г. Нижний Новгород, просп. Гагарина, 23/4 (подъезд 1)', 'https://vk.com/album-11163281_259603504'),
('6', 'г. Нижний Новгород, Деловая ул., 9, корп. 1 (подъезд 1)', 'https://vk.com/album-11163281_259603643'),
('7', 'г. Нижний Новгород, просп. Ленина, 25А (подъезд 1)', 'https://vk.com/album-11163281_259616212'),
('9', 'г. Нижний Новгород, просп. Гагарина, 23, корп. 9', 'https://vk.com/album-11163281_265400588'),
('11', 'г. Балахна, ул. Дзержинского, 40', 'https://vk.com/album-11163281_307721836')
on conflict (number) do update
set address = excluded.address, vk_url = excluded.vk_url;

alter table public.users add column if not exists is_active boolean not null default true;

-- Только исходные 15 аккаунтов из test_data.sql; другие адреса не отключаем.
update public.users set is_active = false
where email ~* '^hdai-lab-v1-([1-9]|1[0-5])@example[.]test$' and is_active;

create table if not exists public.login_attempts (
    bucket varchar(64) primary key,
    attempts integer not null,
    window_started timestamp with time zone not null
);

create table if not exists public.audit_events (
    event_id bigserial primary key,
    actor_id bigint not null references public.users(user_id),
    ticket_id bigint not null references public.tickets(ticket_id),
    action varchar(30) not null check (action in ('status_changed', 'assignee_changed')),
    old_value bigint,
    new_value bigint,
    created_at timestamp with time zone not null default current_timestamp
);
create index if not exists idx_audit_events_ticket on public.audit_events(ticket_id, event_id);
create index if not exists idx_login_attempts_window on public.login_attempts(window_started);
commit;
