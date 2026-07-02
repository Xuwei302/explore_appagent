"""数据库校验模块 —— 连接 app 测试环境的数据库,执行只读查询做断言。

设计:
- 多库支持:按名字从 config 的 databases 段取连接(name -> DBConn)。
- 用 SQLAlchemy(支持 mysql/postgresql/sqlite),连接 URL 由 DBConn 拼出。
- **默认只读保护**:只允许 SELECT/SHOW/DESC 等查询语句,拒绝写操作,
  避免测试误改测试库数据。
- 延迟导入 SQLAlchemy,未安装时给出清晰报错(不影响其它功能)。

安全:仅在"飞书消息含'数据库'字样、需要校验"时才使用(见 skill 规则)。
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from config.settings import DBConn

# 允许的只读语句开头
_READONLY_RE = re.compile(r"^\s*(select|show|desc|describe|explain|with)\b", re.IGNORECASE)


class DBError(RuntimeError):
    pass


class DBClient:
    """按名字访问多个数据库,执行只读查询。"""

    def __init__(self, connections: Dict[str, DBConn], read_only: bool = True) -> None:
        self._conns = connections
        self._read_only = read_only
        self._engines: Dict[str, Any] = {}

    def names(self) -> List[str]:
        return list(self._conns)

    def describe(self) -> str:
        """列出可用数据库 + 备注,便于选库。"""
        if not self._conns:
            return "(未配置任何数据库)"
        return "\n".join(
            f"- {name}: {c.description or c.type+'://'+c.host+'/'+c.database}"
            for name, c in self._conns.items()
        )

    def _engine(self, name: str):
        if name not in self._conns:
            raise DBError(f"未知数据库: {name!r}。可用: {self.names()}")
        if name not in self._engines:
            try:
                from sqlalchemy import create_engine
            except ImportError as e:
                raise DBError(
                    "未安装 SQLAlchemy,请先: pip install SQLAlchemy PyMySQL"
                ) from e
            self._engines[name] = create_engine(
                self._conns[name].sqlalchemy_url(),
                pool_pre_ping=True,
            )
        return self._engines[name]

    def query(self, name: str, sql: str,
              params: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """执行只读查询,返回 list[dict]。"""
        if self._read_only and not _READONLY_RE.match(sql or ""):
            raise DBError(f"只读模式下拒绝执行非查询语句: {sql[:60]!r}")
        engine = self._engine(name)          # 先校验库名(未知库在此清晰报错)
        from sqlalchemy import text

        with engine.connect() as conn:
            rows = conn.execute(text(sql), params or {})
            return [dict(r._mapping) for r in rows]

    def scalar(self, name: str, sql: str,
               params: Optional[Dict[str, Any]] = None) -> Any:
        """返回第一行第一列(常用于 count/存在性校验)。"""
        rows = self.query(name, sql, params)
        if not rows:
            return None
        first = rows[0]
        return next(iter(first.values()))

    def dispose(self) -> None:
        for eng in self._engines.values():
            try:
                eng.dispose()
            except Exception:
                pass
        self._engines.clear()
