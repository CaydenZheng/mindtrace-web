"""
utils.py — 通用工具函数
"""
from typing import Optional
from datetime import datetime


def fmt_datetime(dt: Optional[datetime]) -> str:
    """
    格式化 datetime 为 ISO 字符串，并显式带上 +00:00 时区。
    SQLite 存储的是 naive datetime（UTC 语义），
    但 JS 会把无时区的 ISO 字符串当本地时间解析，导致日期偏移。
    这个函数确保前端始终以 UTC 解析。
    """
    if dt is None:
        return ""
    # 统一补上 +00:00 时区标记
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%f") + "+00:00"
