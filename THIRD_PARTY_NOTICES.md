# Third-party components and names

Copyright © 2026 `aleksander3711` applies to the project's authored source and documentation, licensed under [MIT](LICENSE). No third-party source files or dependency binaries are vendored in this repository. Runtime dependencies are fetched from their own distributions and retain their own copyright and license terms.

| Component | Role | License/reference |
| --- | --- | --- |
| Flask | Dashboard web framework | [BSD-3-Clause](https://github.com/pallets/flask/blob/main/LICENSE.txt) |
| Requests | Mailcow HTTPS client | [Apache-2.0](https://github.com/psf/requests/blob/main/LICENSE) |
| ldap3 | AD/proxy LDAP client | [LGPL-3.0; upstream licensing explanation](https://ldap3.readthedocs.io/en/latest/welcome.html#license) |
| Gunicorn | Linux dashboard server | [MIT](https://github.com/benoitc/gunicorn/blob/master/LICENSE) |
| OpenLDAP | LDAP proxy server | [OpenLDAP Public License](https://www.openldap.org/software/release/license.html) |
| Cyrus SASL | Delegated password verification | [Upstream source and licensing](https://github.com/cyrusimap/cyrus-sasl) |
| Debian packages/container base | Runtime system components | [Debian copyright-file guidance](https://www.debian.org/doc/debian-policy/ch-docs.html#copyright-information); installed `/usr/share/doc/*/copyright` |

Dependency use does not relicense those projects under MIT. This repository imports libraries and describes a locally built container; it does not publish bundled dependency binaries. If distributing a built image or modified dependency later, retain the applicable upstream notices and satisfy its source/licensing obligations. Include transitive dependencies in that review.

Mailcow, OpenLDAP and Microsoft Active Directory are names of their respective projects/owners. This bridge is an independent integration and does not imply endorsement. Mailcow API/schema behavior is referenced through links in the operations guide; Mailcow source code is not copied into this repository.

## Русский

MIT относится к авторскому коду и документации проекта. Сторонние исходники и двоичные зависимости в репозиторий не включены; библиотеки и системные пакеты сохраняют собственные лицензии. При последующем распространении готовых контейнеров или изменённых зависимостей требуется сохранить их уведомления и выполнить соответствующие лицензионные обязанности. Названия сторонних продуктов не означают их одобрение проекта.
