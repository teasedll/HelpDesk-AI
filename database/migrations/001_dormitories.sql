-- Выполните целиком в существующей базе HelpDesk AI.
BEGIN;

CREATE TABLE IF NOT EXISTS public.dormitories (
    number VARCHAR(10) PRIMARY KEY,
    commandant_phone VARCHAR(40),
    duty_phone VARCHAR(40)
);

INSERT INTO public.dormitories (number)
VALUES ('1'), ('2'), ('4'), ('5'), ('6'), ('7'), ('8'), ('9')
ON CONFLICT (number) DO NOTHING;

ALTER TABLE public.tickets
    ADD COLUMN IF NOT EXISTS dorm_number VARCHAR(10) REFERENCES public.dormitories(number),
    ADD COLUMN IF NOT EXISTS room VARCHAR(20),
    ADD COLUMN IF NOT EXISTS contact VARCHAR(60);

CREATE INDEX IF NOT EXISTS idx_tickets_dorm_number ON public.tickets(dorm_number);

-- Извлекаем только точный заголовок, который добавляла прежняя форма.
WITH legacy AS (
    SELECT ticket_id, description, regexp_match(description,
        E'^Общежитие №([0-9]+) · Комната ([[:alnum:]_/-]{1,20})\nСвязь: (@[A-Za-z0-9_]{5,32}|[+]?[0-9() -]{10,60})\n\n') AS fields
    FROM public.tickets
    WHERE dorm_number IS NULL AND room IS NULL AND contact IS NULL
)
UPDATE public.tickets AS ticket
SET dorm_number = dorm.number,
    room = legacy.fields[2],
    contact = legacy.fields[3],
    description = substr(legacy.description, char_length(
        format(E'Общежитие №%s · Комната %s\nСвязь: %s\n\n',
               legacy.fields[1], legacy.fields[2], legacy.fields[3])) + 1)
FROM legacy
JOIN public.dormitories AS dorm ON dorm.number = legacy.fields[1]
WHERE ticket.ticket_id = legacy.ticket_id
  AND ticket.description = legacy.description
  AND ticket.dorm_number IS NULL AND ticket.room IS NULL AND ticket.contact IS NULL;

COMMIT;
