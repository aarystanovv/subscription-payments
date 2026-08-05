-- Пользователи с активной подпиской, не посещавшие встречи последние 30 дней.
--
-- NOT EXISTS, а не NOT IN: NOT IN возвращает пустой результат, если в подзапросе
-- встретится хотя бы один NULL. И не LEFT JOIN ... IS NULL: планировщик умеет
-- останавливать anti-join на первом совпадении, а LEFT JOIN материализует все
-- строки посещений перед фильтрацией.
--
-- Активность подписки = status + непросроченный expires_at. Полагаться только на
-- status нельзя: в expired его переводит не транзакция оплаты, а фоновый процесс,
-- которого здесь нет — актуальность вычисляется на чтении.
--
-- Индексы, на которые опирается план:
--   subscriptions (status, expires_at)      -- ix_subscriptions_status_expires_at
--   meetings_attendance (user_id, date)     -- ix_meetings_attendance_user_id_date
--
-- План на объёмах ~1M подписок: Index Scan по subscriptions -> Nested Loop
-- Anti Join с Index Only Scan по meetings_attendance.

SELECT u.id,
       u.email,
       s.expires_at
FROM users AS u
JOIN subscriptions AS s ON s.user_id = u.id
WHERE s.status = 'active'
  AND s.expires_at > now()
  AND NOT EXISTS (
        SELECT 1
        FROM meetings_attendance AS ma
        WHERE ma.user_id = u.id
          AND ma.date >= CURRENT_DATE - 30
  )
ORDER BY s.expires_at;
