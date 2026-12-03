# Possible next steps

These are ideas for review, not implemented features or delivery commitments:

1. Guided recovery of a partial transition: show actual AD/proxy/Mailcow/state differences, require owner checks and propose a reviewable repair while preserving the journal.
2. A concrete before/after preview in the dashboard, including authentication source, permissions, app-password revocation and expected side effects before Apply.
3. An explicit address-selection policy so an administrator can decide which `proxyAddresses` become independent mailboxes and which stay aliases or exclusions.
4. Administrative roles separating read-only monitoring, individual transitions and automation configuration, with an audit trail.
5. A reproducible Linux integration lab with synthetic AD/LDAP and Mailcow instances, protocol authentication tests, injected failures and installer/rollback exercises.

## Русский

Возможные улучшения, ещё не реализованные и без обещанных сроков: пошаговое восстановление незавершённых переходов, подробный предпросмотр «до/после», политика выбора адресов из `proxyAddresses`, роли администраторов и воспроизводимый Linux-стенд для интеграционных испытаний. Каждый пункт требует отдельной проверки безопасности и сохранения данных.
