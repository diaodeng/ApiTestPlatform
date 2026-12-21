"""飞书多维表格记录的底层异步批量读写 API。"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterable
from typing import Any
from urllib.parse import quote

import httpx

from modules.ticket.entity.domain.ticket_bitable_record import (
    BitableApiError,
    BitableReadResult,
    BitableRecord,
    BitableTarget,
    BitableUpdate,
    BitableWriteResult,
    cell_text,
)


class BitableRecordService:
    """在单个 async context 中复用一个 HTTP 客户端与租户访问令牌。"""

    BASE_URL = "https://open.feishu.cn/open-apis"
    DATA_NOT_READY_CODE = 1254607
    DATA_NOT_READY_RETRY_DELAYS_SEC = (2, 5, 10)
    MAX_WRITE_ATTEMPTS = 4
    MAX_SEARCH_PAGES = 200
    MAX_FIELD_PAGES = 100
    ABSENT_CODE = 1254043
    PERMISSION_CODES = {1254003, 99991663, 99991664}
    TYPE_ERROR_CODES = {1254100, 1254101, 1254102, 1254103, 1254104}
    MAX_BISECTION_DEPTH = 6

    def __init__(self, target: BitableTarget, *, stop_checker: Any = None) -> None:
        """初始化目标与可选的协作式停止检查器。"""
        if not isinstance(target, BitableTarget):
            raise TypeError("target 必须是 BitableTarget")
        self.target = target
        self.stop_checker = stop_checker
        self.request_count = 0
        self.elapsed_seconds = 0.0
        self._client: httpx.AsyncClient | None = None
        self._token = ""
        self._started_at = 0.0
        self._closed = True

    async def __aenter__(self) -> BitableRecordService:
        """建立一个 HTTP 客户端并在本 context 获取一次租户令牌。"""
        if self._client is not None:
            raise RuntimeError("BitableRecordService context 已打开")
        if not self.target.app_id or not self.target.app_secret:
            raise ValueError("飞书应用 app_id/app_secret 未配置")
        self.request_count = 0
        self.elapsed_seconds = 0.0
        self._started_at = time.monotonic()
        self._closed = False
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0))
        try:
            self._check_stop()
            self.request_count += 1
            try:
                response = await self._client.post(
                    f"{self.BASE_URL}/auth/v3/tenant_access_token/internal",
                    json={"app_id": self.target.app_id, "app_secret": self.target.app_secret},
                )
                body = response.json()
            except (httpx.HTTPError, ValueError, TypeError) as exc:
                raise BitableApiError("飞书令牌请求失败", uncertain=False) from exc
            if not isinstance(body, dict) or response.status_code >= 400 or self._error_code(body) != 0:
                raise BitableApiError(
                    f"飞书令牌请求失败: http_status={response.status_code}, code="
                    f"{self._error_code(body) if isinstance(body, dict) else -1}",
                    code=self._error_code(body) if isinstance(body, dict) else -1,
                    http_status=response.status_code,
                )
            self._token = str(body.get("tenant_access_token") or "").strip()
            if not self._token:
                raise BitableApiError("飞书令牌响应缺少 tenant_access_token")
            return self
        except BaseException:
            await self._client.aclose()
            self._client = None
            self._closed = True
            self.elapsed_seconds = time.monotonic() - self._started_at
            raise

    async def __aexit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        """关闭上下文客户端并固定本次 context 的耗时指标。"""
        if self._client is not None:
            await self._client.aclose()
        self._client = None
        self._token = ""
        self._closed = True
        self.elapsed_seconds = time.monotonic() - self._started_at if self._started_at else 0.0

    def _check_stop(self) -> None:
        """在网络请求或退避前检查上层停止标记。"""
        if self.stop_checker is None:
            return
        stopped = self.stop_checker() if callable(self.stop_checker) else self.stop_checker.is_stopped()
        if stopped:
            raise InterruptedError("多维表格批量操作已请求停止")

    def _table_url(self, suffix: str) -> str:
        """构造经过 URL 编码的表格级 API 地址。"""
        app_token = quote(self.target.app_token, safe="")
        table_id = quote(self.target.table_id, safe="")
        return f"{self.BASE_URL}/bitable/v1/apps/{app_token}/tables/{table_id}/{suffix}"

    async def _request_json(
        self,
        method: str,
        url: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        authenticated: bool = True,
        write: bool = False,
    ) -> dict[str, Any]:
        """发送一次请求并统一校验 HTTP 与飞书业务响应。"""
        self._check_stop()
        if self._client is None:
            raise RuntimeError("请先进入 BitableRecordService async context")
        headers = {"Authorization": f"Bearer {self._token}"} if authenticated else {}
        self.request_count += 1
        try:
            response = await self._client.request(method, url, json=json, params=params, headers=headers)
        except InterruptedError:
            raise
        except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError) as exc:
            raise BitableApiError(
                f"飞书请求连接异常: {type(exc).__name__}",
                http_status=0,
                uncertain=write,
            ) from exc
        except httpx.HTTPError as exc:
            raise BitableApiError(f"飞书请求异常: {type(exc).__name__}", http_status=0, uncertain=write) from exc
        try:
            body = response.json()
        except (ValueError, TypeError) as exc:
            raise BitableApiError(
                f"飞书响应不是有效 JSON: http_status={response.status_code}",
                http_status=response.status_code,
                uncertain=write and response.status_code < 500,
            ) from exc
        if not isinstance(body, dict):
            raise BitableApiError(
                f"飞书响应结构无效: http_status={response.status_code}",
                http_status=response.status_code,
                uncertain=write,
            )
        if response.status_code >= 500:
            raise BitableApiError(
                f"飞书服务端错误: http_status={response.status_code}",
                code=self._error_code(body),
                http_status=response.status_code,
                uncertain=write,
            )
        if response.status_code >= 400:
            raise BitableApiError(
                f"飞书 HTTP 请求失败: http_status={response.status_code}, code={self._error_code(body)}",
                code=self._error_code(body),
                http_status=response.status_code,
            )
        code = self._error_code(body)
        if code != 0:
            raise BitableApiError(f"飞书 API 返回错误: code={code}", code=code, http_status=response.status_code)
        if "data" not in body or not isinstance(body["data"], dict):
            raise BitableApiError(
                f"飞书成功响应缺少 data: http_status={response.status_code}",
                http_status=response.status_code,
                uncertain=write,
            )
        return body["data"]

    @staticmethod
    def _error_code(body: dict[str, Any]) -> int:
        """提取并校验飞书数字错误码。"""
        raw = body.get("code", 0)
        try:
            return int(raw or 0)
        except (TypeError, ValueError):
            return -1

    @staticmethod
    def _parse_record(raw: Any) -> BitableRecord | None:
        """从 API 记录对象读取记录 ID、完整字段和分享链接。"""
        if not isinstance(raw, dict):
            return None
        record_id = str(raw.get("record_id") or raw.get("recordId") or "").strip()
        fields = raw.get("fields")
        if not record_id or not isinstance(fields, dict):
            return None
        shared_url = str(raw.get("shared_url") or raw.get("sharedUrl") or raw.get("record_url") or "").strip()
        return BitableRecord(record_id=record_id, fields=fields, shared_url=shared_url)

    async def get_records(self, record_ids: list[str]) -> BitableReadResult:
        """最多每批 100 条按 ID 读取，并返回互斥的已读/缺失/拒绝/未知集合。

        实现过程：去重输入后分批请求；响应重复、越界或状态重叠均视为协议错误，
        不将未确认的缺失记录误标为 absent。
        """
        requested = self._normalize_ids(record_ids)
        records: dict[str, BitableRecord] = {}
        absent: set[str] = set()
        forbidden: set[str] = set()
        unknown: set[str] = set()
        for batch in self._chunks(requested, 100):
            try:
                data = await self._request_json(
                    "POST", self._table_url("records/batch_get"), json={"record_ids": batch, "with_shared_url": True}
                )
            except BitableApiError as exc:
                if exc.code == self.ABSENT_CODE:
                    absent.update(batch)
                elif exc.code in self.PERMISSION_CODES:
                    forbidden.update(batch)
                else:
                    unknown.update(batch)
                continue
            raw_records = data.get("records")
            if not isinstance(raw_records, list):
                unknown.update(batch)
                continue
            seen: set[str] = set()
            invalid = False
            parsed_records: dict[str, BitableRecord] = {}
            for raw in raw_records:
                record = self._parse_record(raw)
                if record is None or record.record_id not in batch or record.record_id in seen:
                    invalid = True
                    break
                seen.add(record.record_id)
                parsed_records[record.record_id] = record
            if invalid:
                unknown.update(batch)
                continue
            records.update(parsed_records)
            absent.update(set(batch) - seen)
        return BitableReadResult(records=records, absent=absent, forbidden=forbidden, unknown=unknown)

    async def search_records(
        self,
        field_name: str,
        values: list[str],
        *,
        field_names: list[str] | None = None,
        nonempty: bool = False,
    ) -> list[BitableRecord]:
        """按字段值分组执行 OR 搜索，穷尽分页并拒绝越界结果。"""
        field = str(field_name or "").strip()
        requested = list(dict.fromkeys(str(value).strip() for value in values if str(value).strip()))
        if not field:
            raise ValueError("field_name 不能为空")
        if nonempty:
            # 对账只投影编号和客户状态，包含客户状态为空的行。
            requested = [field]
        if not requested:
            return []
        found: dict[str, BitableRecord] = {}
        for group in self._chunks(requested, 50):
            group_set = set(group)
            page_token = ""
            seen_tokens: set[str] = set()
            for page_index in range(self.MAX_SEARCH_PAGES):
                self._check_stop()
                filter_data: dict[str, Any] = {
                    "conjunction": "or",
                    "conditions": [{"field_name": field, "operator": "is", "value": [value]} for value in group],
                }
                if nonempty:
                    filter_data["conditions"] = [{"field_name": field, "operator": "isNotEmpty", "value": []}]
                params: dict[str, Any] = {"page_size": 500, "with_shared_url": "true", "view_type": "raw"}
                if page_token:
                    params["page_token"] = page_token
                body: dict[str, Any] = {"filter": filter_data, "automatic_fields": True}
                if field_names is not None:
                    # 候选筛选仅投影定位列及过滤列，普通记录定位仍读取全部字段。
                    body["field_names"] = list(dict.fromkeys([field, *field_names]))
                    body.pop("automatic_fields")
                    params.pop("with_shared_url", None)
                data = await self._request_json(
                    "POST",
                    self._table_url("records/search"),
                    json=body,
                    params=params,
                )
                items = data.get("items")
                if not isinstance(items, list):
                    raise BitableApiError("飞书搜索响应缺少 items 列表")
                page_ids: set[str] = set()
                for raw in items:
                    record = self._parse_record(raw)
                    if record is None:
                        raise BitableApiError("飞书搜索返回无效记录")
                    normalized = cell_text(record.fields.get(field)).strip()
                    if not nonempty and normalized not in group_set:
                        raise BitableApiError("飞书搜索返回请求范围外记录")
                    if record.record_id in page_ids or record.record_id in found:
                        raise BitableApiError("飞书搜索分页返回重复记录")
                    page_ids.add(record.record_id)
                    found[record.record_id] = record
                has_more = bool(data.get("has_more"))
                next_token = str(data.get("page_token") or "").strip()
                if not has_more:
                    break
                if not next_token or next_token in seen_tokens or page_index + 1 >= self.MAX_SEARCH_PAGES:
                    raise BitableApiError("飞书搜索分页令牌缺失、重复或超过页数上限")
                seen_tokens.add(next_token)
                page_token = next_token
        return list(found.values())

    async def list_fields(self) -> list[dict[str, Any]]:
        """分页读取该表全部字段元数据，检测重复或不完整分页。"""
        fields: list[dict[str, Any]] = []
        page_token = ""
        seen_tokens: set[str] = set()
        for page_index in range(self.MAX_FIELD_PAGES):
            params: dict[str, Any] = {"page_size": 100}
            if page_token:
                params["page_token"] = page_token
            data = await self._request_json("GET", self._table_url("fields"), params=params)
            items = data.get("items")
            if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
                raise BitableApiError("飞书字段响应缺少有效 items 列表")
            fields.extend(items)
            if not data.get("has_more"):
                return fields
            next_token = str(data.get("page_token") or "").strip()
            if not next_token or next_token in seen_tokens or page_index + 1 >= self.MAX_FIELD_PAGES:
                raise BitableApiError("飞书字段分页令牌缺失、重复或超过页数上限")
            seen_tokens.add(next_token)
            page_token = next_token
        raise BitableApiError("飞书字段分页超过页数上限")

    async def update_records(self, updates: list[BitableUpdate]) -> dict[str, BitableWriteResult]:
        """最多每批 50 条串行更新，核对部分响应并以受限重试处理不确定结果。"""
        normalized: list[BitableUpdate] = []
        for update in updates:
            if not isinstance(update, BitableUpdate):
                raise TypeError("updates 元素必须是 BitableUpdate")
            record_id = str(update.record_id or "").strip()
            if not record_id or not isinstance(update.fields, dict):
                raise ValueError("每个更新必须包含 record_id 和 fields 字典")
            normalized.append(BitableUpdate(record_id, update.fields))
        if len({item.record_id for item in normalized}) != len(normalized):
            raise ValueError("updates 中 record_id 不得重复")
        results: dict[str, BitableWriteResult] = {}
        for chunk in self._chunks(normalized, 50):
            await self._update_chunk(chunk, results, depth=0)
        return results

    async def _update_chunk(
        self, updates: list[BitableUpdate], results: dict[str, BitableWriteResult], *, depth: int
    ) -> None:
        """执行一组更新，读回核验不完整/不确定结果，必要时限深拆分。"""
        if not updates:
            return
        pending = list(updates)
        for attempt in range(self.MAX_WRITE_ATTEMPTS):
            self._check_stop()
            try:
                data = await self._request_json(
                    "POST",
                    self._table_url("records/batch_update"),
                    json={"records": [{"record_id": item.record_id, "fields": item.fields} for item in pending]},
                    write=True,
                )
                returned = data.get("records")
                if not isinstance(returned, list):
                    raise BitableApiError("写入成功响应缺少 records 列表", uncertain=True)
                returned_ids: list[str] = []
                for item in returned:
                    record = self._parse_record(item)
                    if record is None:
                        raise BitableApiError("写入成功响应包含无效记录", uncertain=True)
                    returned_ids.append(record.record_id)
                if len(returned_ids) != len(set(returned_ids)) or not set(returned_ids).issubset(
                    {item.record_id for item in pending}
                ):
                    raise BitableApiError("写入成功响应记录 ID 重复或越界", uncertain=True)
                for record_id in returned_ids:
                    results[record_id] = BitableWriteResult(record_id, updated=True)
                missing = [item for item in pending if item.record_id not in set(returned_ids)]
                if not missing:
                    return
                pending = await self._readback_unconfirmed(missing, results)
                if not pending:
                    return
            except InterruptedError:
                raise
            except BitableApiError as exc:
                if exc.code == self.ABSENT_CODE:
                    check = await self.get_records([item.record_id for item in pending])
                    survivors = []
                    for item in pending:
                        if item.record_id in check.absent:
                            results[item.record_id] = BitableWriteResult(item.record_id, reason="record_absent")
                        elif item.record_id in check.records:
                            survivors.append(item)
                        else:
                            results[item.record_id] = BitableWriteResult(item.record_id, error=self._format_error(exc))
                    pending = survivors
                elif self._is_type_error(exc) and len(pending) > 1 and depth < self.MAX_BISECTION_DEPTH:
                    midpoint = len(pending) // 2
                    await self._update_chunk(pending[:midpoint], results, depth=depth + 1)
                    await self._update_chunk(pending[midpoint:], results, depth=depth + 1)
                    return
                elif exc.uncertain:
                    pending = await self._readback_unconfirmed(pending, results)
                    if not pending:
                        return
                elif exc.code == self.DATA_NOT_READY_CODE:
                    pass
                else:
                    if len(pending) == 1:
                        item = pending[0]
                        results[item.record_id] = BitableWriteResult(item.record_id, error=self._format_error(exc))
                        return
                    # 稳定的系统级拒绝对整个批次一致，不做拆分或重复请求。
                    for item in pending:
                        results[item.record_id] = BitableWriteResult(item.record_id, error=self._format_error(exc))
                    return
            if attempt + 1 < self.MAX_WRITE_ATTEMPTS:
                delays = self.DATA_NOT_READY_RETRY_DELAYS_SEC
                delay = delays[min(attempt, len(delays) - 1)]
                await self._sleep(delay)
        for item in pending:
            results.setdefault(
                item.record_id,
                BitableWriteResult(item.record_id, error="写入确认失败: 重试次数已耗尽"),
            )

    async def _readback_unconfirmed(
        self, updates: list[BitableUpdate], results: dict[str, BitableWriteResult]
    ) -> list[BitableUpdate]:
        """读取未确认记录并用完整字段比较，区分已写、缺失与仍需重试。"""
        current = await self.get_records([item.record_id for item in updates])
        pending: list[BitableUpdate] = []
        for item in updates:
            record = current.records.get(item.record_id)
            if record is not None and all(record.fields.get(key) == value for key, value in item.fields.items()):
                results[item.record_id] = BitableWriteResult(item.record_id, updated=True)
            elif item.record_id in current.absent:
                results[item.record_id] = BitableWriteResult(item.record_id, reason="record_absent")
            else:
                pending.append(item)
        return pending

    async def _sleep(self, delay_seconds: int) -> None:
        """检查停止标记后执行可被任务取消的重试退避。"""
        self._check_stop()
        await asyncio.sleep(delay_seconds)

    @staticmethod
    def _is_type_error(error: BitableApiError) -> bool:
        """判断是否属于可通过逐行拆分定位的字段/单元格类型错误。"""
        if error.code in BitableRecordService.TYPE_ERROR_CODES:
            return True
        message = str(error).lower()
        terms = ("field type", "invalid field value", "cell value", "字段类型", "字段值类型")
        return any(term in message for term in terms)

    @staticmethod
    def _format_error(error: BitableApiError) -> str:
        """格式化错误码与 HTTP 状态，错误详情不包含请求凭证或字段值。"""
        return f"{error} (code={error.code}, http_status={error.http_status}, uncertain={error.uncertain})"

    @staticmethod
    def _normalize_ids(record_ids: Iterable[str]) -> list[str]:
        """规范化并稳定去重记录 ID。"""
        if not isinstance(record_ids, list):
            raise TypeError("record_ids 必须是列表")
        normalized = [str(value).strip() for value in record_ids if str(value).strip()]
        return list(dict.fromkeys(normalized))

    @staticmethod
    def _chunks(items: list[Any], size: int) -> Iterable[list[Any]]:
        """按固定最大大小切分序列。"""
        for start in range(0, len(items), size):
            yield items[start : start + size]
