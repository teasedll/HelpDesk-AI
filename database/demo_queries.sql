-- 10 учебных запросов для HelpDesk AI. PostgreSQL, схема public.
-- Только чтение. В DBeaver выделяйте один запрос и нажимайте Ctrl+Enter.
-- Сложность растёт от простой выборки до подзапросов.

-- 1. Вывести номера, названия и даты создания всех заявок.
select ticket_id, title, created_at
from public.tickets
order by ticket_id;

-- 2. Найти активных студентов: вывести имя, фамилию и почту.
select u.name, u.email
from public.users u
join public.roles r on r.role_id = u.role_id
where r.name = 'USER' and u.is_active = true
order by u.name;

-- 3. Найти заявки, в названии которых упоминается Wi-Fi.
select ticket_id, title
from public.tickets
where title ilike '%wi-fi%'
   or title ilike '%вайфай%'
   or title ilike '%вай фай%'
order by ticket_id;

-- 4. Найти заявки, которым ещё не назначили исполнителя.
select ticket_id, title, dorm_number
from public.tickets
where assigned_to is null
order by created_at;

-- 5. Вывести заявки общежитий №4 и №8.
select ticket_id, title, dorm_number, room
from public.tickets
where dorm_number in ('4', '8')
order by dorm_number, ticket_id;

-- 6. Показать автора и текущий статус каждой заявки.
select t.ticket_id, t.title, u.name as student, s.name as status
from public.tickets t
join public.users u on u.user_id = t.user_id
join public.statuses s on s.status_id = t.status_id
order by t.ticket_id;

-- 7. Посчитать число заявок в каждом статусе, включая статусы без заявок.
select s.name as status, count(t.ticket_id) as ticket_count
from public.statuses s
left join public.tickets t on t.status_id = s.status_id
group by s.status_id, s.name
order by s.status_id;

-- 8. Найти студентов, создавших больше одной заявки.
select u.user_id, u.name, count(t.ticket_id) as ticket_count
from public.users u
join public.roles r on r.role_id = u.role_id
join public.tickets t on t.user_id = u.user_id
where r.name = 'USER'
group by u.user_id, u.name
having count(t.ticket_id) > 1
order by ticket_count desc, u.user_id;

-- 9. Найти заявки с приоритетом выше среднего уровня в справочнике.
select t.ticket_id, t.title, p.name as priority
from public.tickets t
join public.priorities p on p.priority_id = t.priority_id
where p.level > (select avg(level) from public.priorities)
order by p.level desc, t.ticket_id;

-- 10. Найти заявки, к которым ещё не оставили ни одного комментария.
select t.ticket_id, t.title
from public.tickets t
where not exists (
    select 1
    from public.comments c
    where c.ticket_id = t.ticket_id
)
order by t.ticket_id;
