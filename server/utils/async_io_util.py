"""异步 IO 包装工具。

为不提供异步实现的阻塞调用（paramiko/py7zr/openpyxl/quickjs/bcrypt/psutil 等本地 C 库与文件 IO）
提供统一的事件循环友好包装。核心原则：

- HTTP 进程内：一律通过 run_blocking / read_file / write_file 走 asyncio.to_thread，
  避免阻塞事件循环；
- 不允许在 async 接口中直接调用这些同步实现，ruff 无法静态发现，需 code review 保证。
"""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

T = TypeVar("T")


async def run_blocking(func: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """
    把同步阻塞函数放到默认线程执行器中运行，避免阻塞事件循环。

    适用对象：本地 CPU 密集或阻塞 IO 且无异步实现的库
    （paramiko、py7zr、openpyxl、quickjs、bcrypt、psutil、zipfile、shutil 等）。

    注意：传给本函数的可调用如果内部再访问数据库会话，请确保该会话是同步会话，
    且调用方清楚该会话的生命周期归属。

    :param func: 同步阻塞函数
    :param args: 位置参数
    :param kwargs: 关键字参数
    :return: 函数返回值
    """
    return await asyncio.to_thread(func, *args, **kwargs)


def is_async_callable(func: Callable[..., Any]) -> bool:
    """
    判断一个可调用对象是否为异步函数（含 bound method 的 unwrap）。
    :param func: 待判断的可调用对象
    :return: 是否为协程函数
    """
    while hasattr(func, "__func__"):
        func = func.__func__
    return inspect.iscoroutinefunction(func)


async def read_file(path: str | Path, encoding: str = "utf-8") -> str:
    """
    异步读取文本文件内容。
    :param path: 文件路径
    :param encoding: 文本编码，默认 utf-8
    :return: 文件文本内容
    """
    return await asyncio.to_thread(Path(path).read_text, encoding)


async def write_file(path: str | Path, content: str, encoding: str = "utf-8") -> None:
    """
    异步写入文本文件内容。
    :param path: 文件路径
    :param content: 文本内容
    :param encoding: 文本编码，默认 utf-8
    """
    await asyncio.to_thread(Path(path).write_text, content, encoding)


async def read_bytes(path: str | Path) -> bytes:
    """
    异步读取二进制文件内容。
    :param path: 文件路径
    :return: 文件字节内容
    """
    return await asyncio.to_thread(Path(path).read_bytes)
