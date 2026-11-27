"""M3 数据层：SQLite 连接、迁移、DAO。数据库是唯一事实来源。

迁移脚本作为子模块运行（``python -m roadpms.database.migrate``），
故此处不 import migrate，避免 runpy 的重复导入告警。
"""

from roadpms.database.connection import connect, transactional

__all__ = ["connect", "transactional"]
