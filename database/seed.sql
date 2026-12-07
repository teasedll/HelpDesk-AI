INSERT INTO roles(name,description) VALUES ('USER','Обычный пользователь'),('SUPPORT','Сотрудник поддержки'),('ADMIN','Администратор') ON CONFLICT (name) DO NOTHING;
INSERT INTO categories(name,description) VALUES ('Network','Сеть и интернет'),('Hardware','Оборудование'),('Software','Программное обеспечение'),('Account','Учётные записи'),('Other','Прочее') ON CONFLICT (name) DO NOTHING;
INSERT INTO priorities(name,level,description) VALUES ('LOW',1,'Низкий'),('MEDIUM',2,'Средний'),('HIGH',3,'Высокий'),('CRITICAL',4,'Критический') ON CONFLICT (name) DO NOTHING;
INSERT INTO statuses(name,description) VALUES ('NEW','Новая'),('IN_PROGRESS','В работе'),('WAITING','Ожидание'),('RESOLVED','Решена'),('CLOSED','Закрыта') ON CONFLICT (name) DO NOTHING;

INSERT INTO dormitories (number)
VALUES ('1'), ('2'), ('4'), ('5'), ('6'), ('7'), ('8'), ('9')
ON CONFLICT (number) DO NOTHING;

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

insert into public.dormitories (number, contact_phone)
values ('5', '+7 (831) 465-47-96')
on conflict (number) do update set contact_phone = excluded.contact_phone;

insert into public.dormitories (number, vk_url)
values ('8', 'https://vk.ru/8obsh')
on conflict (number) do update set vk_url = excluded.vk_url;
