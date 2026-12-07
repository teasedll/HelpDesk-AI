-- Готовый демонстрационный набор HelpDesk AI. Выполните этот файл целиком.
-- Создаёт 15 аккаунтов и 22 заявки. Существующие данные не удаляет и не обновляет.
-- Пароли здесь представлены только хешами Werkzeug; открытые пароли передаются отдельно.
-- Повторный запуск сохраняет пароли, статусы и комментарии уже созданных заявок.
-- Выполнять целиком после schema.sql и seed.sql в локальной базе.
begin;
set local lock_timeout = '2s';
set local statement_timeout = '30s';

do $demo$
declare
    person record;
    topic record;
    author_id bigint;
    worker_id bigint;
    ticket_key bigint;
    category_key integer;
    priority_key integer;
    current_status integer;
    previous_status integer;
    next_status integer;
    state_name text;
    step_name text;
    steps text[];
    student_mail text;
    title_text text;
    dorm text;
    room_text text;
    started timestamp;
    touched timestamp;
    finished timestamp;
    event_time timestamp;
    item integer;
    topic_number integer;
    file_name_text text;
    file_size_bytes integer;
    status_names text[] := array['NEW','IN_PROGRESS','WAITING','RESOLVED','CLOSED'];
    dorms text[] := array['1','2','4','5','6','7','8','9','11'];
begin
    if not pg_try_advisory_xact_lock(140313327, 20261207) then
        raise exception 'Этот демонстрационный набор уже загружается. Попробуйте позже.';
    end if;
    if not exists (select 1 from information_schema.columns
                   where table_schema='public' and table_name='users' and column_name='is_active')
       or not exists (select 1 from information_schema.columns
                      where table_schema='public' and table_name='tickets' and column_name='dorm_number') then
        raise exception 'Сначала выполните schema.sql и seed.sql либо миграции 001–003 для существующей базы.';
    end if;
    if (select count(*) from public.roles where name in ('USER','SUPPORT')) <> 2
       or (select count(*) from public.statuses where name = any(status_names)) <> 5
       or (select count(*) from public.priorities where name in ('LOW','MEDIUM','HIGH','CRITICAL')) <> 4
       or (select count(*) from public.categories where name in ('Network','Hardware','Software','Account','Other')) <> 5
       or (select count(*) from public.dormitories where number = any(dorms)) <> 9 then
        raise exception 'Не хватает значений справочников. Сначала выполните database/seed.sql.';
    end if;

    for person in
        select * from (values
        ('Анна Лебедева', 'hdai-demo-v1-student-01@example.test', 'USER', 'scrypt:32768:8:1$upXvMwniH6MEbsOw$fc68c0d9c907dd54f66f6c94364270d328bd38e406c847cd5649a73fbd277b612e7d15fe32d16f0cb7c8907ce51676fbec1582c51a59689d0e6ac2af4c813ebe'),
        ('Илья Орлов', 'hdai-demo-v1-student-02@example.test', 'USER', 'scrypt:32768:8:1$zDSGE5kxWVyb4L85$8cf9410a667b8ceba080b72dbe58a2bfd20a3570c8e62098aebba3e0f33b7df5089facff55acddb1421f6c0d41ea9d48ab489c4f5e4bdf81ce69deaff65f3549'),
        ('Мария Белова', 'hdai-demo-v1-student-03@example.test', 'USER', 'scrypt:32768:8:1$LwCuyq7RAzuys51z$785bf283087a7e1324c3ec390d7bd30f377ab91ceeea6f2ebfb58324fba9b7ea6decb59415f7dc90fd6814d51d68930a3e8b79e0806b9e0202ac7e761f8a9ed3'),
        ('Денис Крылов', 'hdai-demo-v1-student-04@example.test', 'USER', 'scrypt:32768:8:1$LpgX6HawdLqxegA5$163987430d6d655a957cfe3864af7d377e6c2ca68c3d45703f5ccb6594bbff278e0c453ded5f44c605d0299a408e8f10f71a3d1d2569037e893625264185c196'),
        ('Софья Власова', 'hdai-demo-v1-student-05@example.test', 'USER', 'scrypt:32768:8:1$ZeO8iQ1T7MVG92i8$a24a259a329d0cd4891ac87570e3503796d1397245dd77a2c05ed02285e96138caaae8707c73607e470ec647034cb238fa95cdbcc87c70597af36bfe549175ae'),
        ('Павел Ершов', 'hdai-demo-v1-student-06@example.test', 'USER', 'scrypt:32768:8:1$959RJgdxyckXTuk9$c8cc6eff95319047c89cf702d604ad3c4ba00f6acaaa939295d69e3449f9f979a2c4c9717c44d8db6e52d702ef7a91ddfba3deb56b162397ac9d331080c2d78a'),
        ('Алина Волкова', 'hdai-demo-v1-student-07@example.test', 'USER', 'scrypt:32768:8:1$erEMCTplZ31XfDkD$29ea7a5de1ec075ba1a0256b2406f9bb58fe1873e29ac2b530a0610cec64b664c5b6a1cce80dd35e08b5f3af266ca77fb5c6da1e15667088bb3a5bc42887c8ec'),
        ('Кирилл Лапин', 'hdai-demo-v1-student-08@example.test', 'USER', 'scrypt:32768:8:1$oAuIBwUGcT7yQ6cJ$26e32767e331745e208d6a1395e82efcbca8ba962b47359414f980b97a7160e2011f5c7746b88df5268eda78e318cd9a83f57da47e8032fb22232020df3f4741'),
        ('Елена Морозова', 'hdai-demo-v1-student-09@example.test', 'USER', 'scrypt:32768:8:1$nDCAUZTGfSiSCHlZ$81a6ff4f8ee29ab07fcfba4f5386da4aaaf956f27fd7f121b7049c1115129efdd999aa70de3b6d63ea1286d07e4d04829dced672654b8396d9bcebea563de9ca'),
        ('Никита Соколов', 'hdai-demo-v1-student-10@example.test', 'USER', 'scrypt:32768:8:1$UHBKqUztVpdCMm5w$f05bef7f3a7ba8461d08b16a44efdfd7b91ce7f7824f00a190a7641737ef17082e94d020e5d13d17d2ab0223c7876c66f291acd1c43531d2bc76dccdf8f33025'),
        ('Вера Котова', 'hdai-demo-v1-student-11@example.test', 'USER', 'scrypt:32768:8:1$j3IZK4cQobJmi0EM$878132c577ec0060e3d37f15a7974114cc5e5f1bdb39365896923273260cdcae12200f50f0476ae6ff471329acdd385251b069145923b7ccb95cc7b1ae147c64'),
        ('Олег Миронов', 'hdai-demo-v1-support-01@example.test', 'SUPPORT', 'scrypt:32768:8:1$vBGEhBSwf7hmGOUQ$490abeb044c95491c71e40e0a5701e2517b8d81a702f5ae3a911ebbe0cab2307a72b724369033073ea03bad904e4732e5661b9dd936014d7851eec7f48141444'),
        ('Дарья Макарова', 'hdai-demo-v1-support-02@example.test', 'SUPPORT', 'scrypt:32768:8:1$C1YBsqCLc6p6DLCb$3fd0f2fe8f28b02b03f24f18773a42232de12bfb0a6192dcf0badb310cc833fcf5765407e14a34f3fff2abaf7a27708ef8afb7a0fa9b2c47150615d6453f44a0'),
        ('Артём Громов', 'hdai-demo-v1-support-03@example.test', 'SUPPORT', 'scrypt:32768:8:1$1tFh4eozvrdtb326$8b95ab8b18d21237e96f5cf30be6bae0423f9fe330c89d8d403d17e59f37a46490a30ca35247ba96d5b8f395d5ac0b138717ca9ecb8ec5e043676d4559905f5c'),
        ('Юлия Савина', 'hdai-demo-v1-support-04@example.test', 'SUPPORT', 'scrypt:32768:8:1$RSekdKz1fPmxbXl2$eb1b41a6899ef3a53129737e6c86ed8da3a554716a85b26473c19863558b10376dfd4aa827e10b97f1fbb5cae99ae07c623a1f30cf27e0815d91a2e25e1e92fe')
        ) as accounts(full_name, email, role_name, password_hash)
    loop
        insert into public.users (name, email, password_hash, role_id, is_active, created_at)
        select person.full_name, person.email, person.password_hash, r.role_id, true,
               timestamp '2026-11-20 09:00'
        from public.roles r
        where r.name = person.role_name
          and not exists (select 1 from public.users u where lower(u.email) = person.email);

        select u.user_id into author_id
        from public.users u join public.roles r on r.role_id = u.role_id
        where lower(u.email) = person.email and u.name = person.full_name
          and u.password_hash = person.password_hash and r.name = person.role_name and u.is_active;
        if not found then
            raise exception 'Адрес % уже занят, отключён или изменён. Ничего не перезаписано.', person.email;
        end if;
    end loop;

    for item in 1..22 loop
        student_mail := format('hdai-demo-v1-student-%s@example.test', lpad(((item - 1) % 11 + 1)::text, 2, '0'));
        select user_id into strict author_id from public.users where email = student_mail;
        title_text := format('[DEMO-V1-%s] ', lpad(item::text, 2, '0'));
        -- Если заявку уже создали, её историю и последующие правки сохраняем.
        if exists (select 1 from public.tickets where user_id=author_id and left(title,13)=title_text) then
            continue;
        end if;

        topic_number := ((item - 1) % 11 + ((item - 1) / 11) * 5) % 11 + 1;
        select * into topic from (values
            (1, 'Не работает Wi-Fi', 'Сеть видна, но сайты не открываются на телефоне и ноутбуке.', 'Network', 'HIGH'),
            (2, 'Течёт кран в умывальной', 'После закрытия крана продолжает капать вода. Нужна проверка смесителя.', 'Hardware', 'HIGH'),
            (3, 'Не горит лампа', 'Лампа у рабочего стола не включается, выключатель работает нестабильно.', 'Hardware', 'MEDIUM'),
            (4, 'Не получается войти в личный кабинет', 'После ввода почты личный кабинет сообщает об ошибке входа.', 'Account', 'MEDIUM'),
            (5, 'Стиральная машина не завершает цикл', 'На первом этаже машина останавливается перед отжимом.', 'Hardware', 'MEDIUM'),
            (6, 'Не закрывается окно', 'Ручка поворачивается, но створка не прижимается и в комнате сквозняк.', 'Other', 'LOW'),
            (7, 'Не устанавливается учебная программа', 'Установка программы завершается сообщением об отсутствии компонента.', 'Software', 'LOW'),
            (8, 'Не работает электронный пропуск', 'Пропуск перестал открывать вход, при этом на стойке он читается.', 'Account', 'HIGH'),
            (9, 'Нагревается розетка', 'При подключении зарядного устройства розетка нагревается. Пользоваться ей прекратили.', 'Hardware', 'CRITICAL'),
            (10, 'Нужна уборка общего коридора', 'После ремонтных работ в общем коридоре осталась строительная пыль.', 'Other', 'LOW'),
            (11, 'Ошибка в форме записи', 'Форма записи на обслуживание показывает ошибку при отправке.', 'Software', 'MEDIUM')
        ) as topics(n, title, description, category, priority) where n = topic_number;
        title_text := title_text || topic.title;
        state_name := status_names[(item - 1) % 5 + 1];
        dorm := dorms[(item - 1) % 9 + 1];
        room_text := (100 + (item * 17) % 500)::text;
        started := timestamp '2026-11-24 09:00' + (item - 1) * interval '12 hours';
        touched := started;
        finished := null;
        worker_id := null;
        if state_name <> 'NEW' then
            select user_id into strict worker_id from public.users
            where email = format('hdai-demo-v1-support-%s@example.test', lpad(((item - 1) % 4 + 1)::text, 2, '0'));
        end if;
        steps := case state_name
            when 'NEW' then array['NEW']
            when 'IN_PROGRESS' then array['NEW','IN_PROGRESS']
            when 'WAITING' then array['NEW','IN_PROGRESS','WAITING']
            when 'RESOLVED' then array['NEW','IN_PROGRESS','RESOLVED']
            else array['NEW','IN_PROGRESS','RESOLVED','CLOSED'] end;
        touched := started + (cardinality(steps) - 1) * interval '1 hour';
        if state_name in ('RESOLVED','CLOSED') then finished := touched; end if;
        select category_id into strict category_key from public.categories where name=topic.category;
        select priority_id into strict priority_key from public.priorities where name=topic.priority;
        select status_id into strict current_status from public.statuses where name=state_name;
        insert into public.tickets (user_id, category_id, priority_id, status_id, assigned_to,
            title, description, dorm_number, room, contact, created_at, updated_at, closed_at)
        values (author_id, case when item % 7 = 0 then null else category_key end,
            priority_key, current_status, worker_id, title_text,
            topic.description || ' Это вымышленная заявка для демонстрации.', dorm, room_text,
            format('@hdai_demo_student_%s', (item - 1) % 11 + 1), started, touched, finished)
        returning ticket_id into ticket_key;

        previous_status := null;
        event_time := started;
        foreach step_name in array steps loop
            select status_id into strict next_status from public.statuses where name=step_name;
            insert into public.ticket_history (ticket_id, old_status_id, new_status_id, changed_by, changed_at)
            values (ticket_key, previous_status, next_status, coalesce(worker_id, author_id), event_time);
            previous_status := next_status;
            event_time := event_time + interval '1 hour';
        end loop;
        if worker_id is not null then
            insert into public.comments (ticket_id, user_id, text, created_at)
            values (ticket_key, worker_id,
                case when state_name in ('RESOLVED','CLOSED')
                     then 'Проверили обращение и устранили причину. Пожалуйста, подтвердите результат.'
                     when state_name='WAITING' then 'Обращение принято. Ожидаем необходимые материалы для ремонта.'
                     else 'Обращение принято в работу. Уточняем причину и время посещения.' end,
                started + interval '45 minutes');
        end if;
        if item % 3 = 0 then
            insert into public.comments (ticket_id, user_id, text, created_at)
            values (ticket_key, author_id, 'Спасибо! Для связи можно использовать Telegram из заявки.',
                    started + interval '50 minutes');
        end if;
        -- Уверенность и версия ниже — учебные значения, не результат обученной модели.
        if item % 3 <> 0 then
            insert into public.ml_predictions (ticket_id, predicted_category_id, confidence, model_version, created_at)
            values (ticket_key, category_key, 0.68 + (item % 7) * 0.04, 'demo-fixture-v1', started + interval '1 minute');
        end if;
        if item <= 3 then
            file_name_text := (array['network-check.txt','tap-description.txt','lamp-description.txt'])[item];
            file_size_bytes := octet_length((array[
                E'Учебное вложение. Wi-Fi виден, но страницы не открываются. Проверено на двух устройствах.\n',
                E'Учебное вложение. После закрытия крана продолжает капать вода.\n',
                E'Учебное вложение. Лампа у рабочего стола не включается.\n'])[item]);
            insert into public.attachments (ticket_id, user_id, file_name, file_path, file_type, file_size, uploaded_at)
            values (ticket_key, author_id, file_name_text, 'demo-v1/' || file_name_text,
                    'text/plain', file_size_bytes, started + interval '2 minutes');
        end if;
    end loop;
    raise notice 'Готово: 15 аккаунтов (11 USER, 4 SUPPORT), 22 заявки. Существующие записи сохранены.';
end
$demo$;
commit;

-- Проверка результата: должно быть 11 USER и 4 SUPPORT.
select r.name as role, count(*) as accounts
from public.users u join public.roles r on r.role_id=u.role_id
where u.email ~ '^hdai-demo-v1-(student-(0[1-9]|1[01])|support-0[1-4])@example[.]test$'
group by r.name order by r.name;
