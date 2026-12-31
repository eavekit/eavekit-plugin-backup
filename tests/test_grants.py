"""看授权判断能不能导出触发器，不用数据库。"""

import pytest

from eavekit_backup.mysql import _may_dump_triggers as may


@pytest.mark.parametrize("grants, ok", [
    (["GRANT USAGE ON *.* TO `a`@`%`", "GRANT SELECT, SHOW VIEW, TRIGGER ON `my_site`.* TO `a`@`%`"], True),
    (["GRANT USAGE ON *.* TO `a`@`%`", "GRANT SELECT, SHOW VIEW ON `my_site`.* TO `a`@`%`"], False),
    (["GRANT ALL PRIVILEGES ON *.* TO `a`@`%` IDENTIFIED BY PASSWORD 'x' WITH GRANT OPTION"], True),
    (["GRANT SELECT, TRIGGER, CREATE ROLE ON *.* TO `a`@`%`"], True),
    (["GRANT ALL PRIVILEGES ON `my\\_site`.* TO `a`@`%`"], True),
    (["GRANT ALL PRIVILEGES ON `my%`.* TO `a`@`%`"], True),
    (["GRANT ALL PRIVILEGES ON `my%`.* TO `a`@`%`", "GRANT SELECT ON `my_site`.* TO `a`@`%`"], False),
    (["GRANT ALL PRIVILEGES ON `other`.* TO `a`@`%`"], False),
    (["GRANT SELECT, TRIGGER ON `my_site`.`notes` TO `a`@`%`"], False),
    (["GRANT ALL PRIVILEGES ON *.* TO `a`@`%`", "REVOKE TRIGGER ON `my_site`.* FROM `a`@`%`"], False),
    (["GRANT `r`@`%` TO `a`@`%`"], False),
    ([], False),
])
def test_may_dump_triggers(grants, ok):
    assert may(grants, "my_site") is ok
