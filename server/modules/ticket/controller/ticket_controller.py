"""
工单 Webhook 控制器：飞书消息事件与卡片回调。
"""
import base64
import hashlib
import json

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from config.database import SessionLocal
from config.get_db import async_get_db
from modules.ticket.entity.vo.ticket_feishu_card_vo import FeishuCardCallback, FeishuCardResponse
from modules.ticket.service.collaboration.ticket_feishu_card_action_service import (
    TicketFeishuCardActionService,
)
from modules.ticket.service.collaboration.ticket_message_sync_service import TicketMessageSyncService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from utils.log_util import logger
from utils.response_util import ResponseUtil

ticketWebhookController = APIRouter(prefix="/ticket/webhook")


@ticketWebhookController.post("/feishu/message")
async def receive_feishu_message_event(request: Request, query_db: AsyncSession = Depends(async_get_db)):
    """
    接收飞书消息事件订阅回调接口。
    :param request: 请求对象，飞书会推送 challenge 或 im.message.receive_v1 事件体。
    :param query_db: 异步数据库会话。
    :return: 飞书 challenge 响应或消息同步处理摘要。
    """
    try:
        payload = await request.json()
        if not isinstance(payload, dict):
            return ResponseUtil.failure(msg="飞书事件请求体必须是 JSON 对象")
        result = await TicketMessageSyncService.handle_feishu_message_event_async(query_db, payload)
        if isinstance(result, dict) and "challenge" in result:
            return result
        return ResponseUtil.success(data=result)
    except Exception as e:
        await query_db.rollback()
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketWebhookController.post("/feishu/card", response_model_exclude_none=True)
async def receive_feishu_card_action(payload: FeishuCardCallback) -> FeishuCardResponse:
    """读取 HTTP 请求，回调的同步数据库访问与任务投递在工作线程执行。"""
    result = await run_in_threadpool(process_card_callback, payload.model_dump(exclude_none=True))
    return FeishuCardResponse.model_validate(result)


def process_card_callback(payload: object) -> dict:
    """
    接收飞书卡片按钮回调（card.action.trigger）HTTP 通道。

    通道说明：飞书平台侧同一应用的卡片回调只能在"长连接 / 回调地址"二选一；
    本路由是 HTTP 回调通道入口，与 ws 长连接通道（listener 注册的处理器）收敛到
    同一处理服务 TicketFeishuCardActionService，切通道不需要改代码。

    加解密约定：复用 messageSync.feishuWsEncryptKey / feishuWsVerificationToken
    （即飞书开放平台应用的事件 Encrypt Key / Verification Token，同一应用全局一套）：
    - 请求体带 encrypt 字段时按飞书加密协议解密（AES-256-CBC，key=sha256(encrypt_key)，
      iv=密文前 16 字节，PKCS7 去填充），解密失败直接拒绝（相当于验签）；
    - 未配置 Encrypt Key 时按明文 JSON 处理，并在 header.token 与已配置
      verification_token 间做可选校验。

    :param payload: 飞书 challenge 验证或卡片回调事件体。
    :return: 直接返回飞书要求的 JSON 响应（challenge 或 {"toast": ...} 回调响应），
             不使用 ResponseUtil 包装（飞书按原始 JSON 解析回调响应）。
    """
    try:
        if not isinstance(payload, dict):
            return {"code": 400, "msg": "请求体必须是 JSON 对象"}

        # 加密回调：按配置的 Encrypt Key 解密（含 challenge 验证也是加密体）
        with SessionLocal() as db:
            sync_config = TicketSyncConfigService.load_sync_config_sync(db)
        message_sync = sync_config.get("messageSync") if isinstance(sync_config.get("messageSync"), dict) else {}
        encrypt_key = str(message_sync.get("feishuWsEncryptKey") or "").strip()
        verification_token = str(message_sync.get("feishuWsVerificationToken") or "").strip()

        encrypted = isinstance(payload.get("encrypt"), str) and bool(payload["encrypt"])
        if encrypted:
            if not encrypt_key:
                logger.warning("飞书卡片HTTP回调被拒: 请求体已加密但未配置 Encrypt Key")
                return {"code": 403, "msg": "未配置加密密钥"}
            try:
                decoded = _decrypt_feishu_payload(payload["encrypt"], encrypt_key)
                payload = FeishuCardCallback.model_validate(decoded).model_dump(exclude_none=True)
            except Exception as exc:
                logger.warning(f"飞书卡片HTTP回调解密失败: error={exc}")
                return {"code": 403, "msg": "解密失败"}

        # challenge 验证（解密后的明文或未加密明文）：直接回 challenge
        if str(payload.get("type") or "") == "url_verification":
            challenge = str(payload.get("challenge") or "")
            logger.info("飞书卡片HTTP回调地址验证通过")
            return {"challenge": challenge}

        # 可选验签：明文回调且配置了 verification_token 时校验 header.token
        verified = encrypted
        if verification_token and not encrypted:
            header = payload.get("header") if isinstance(payload.get("header"), dict) else {}
            token = str(header.get("token") or "")
            if token and token != verification_token:
                logger.warning("飞书卡片HTTP回调被拒: verification token 校验失败")
                return {"code": 403, "msg": "token 校验失败"}

            verified = token == verification_token
        return TicketFeishuCardActionService.handle_card_action_payload(payload, verified=verified)
    except Exception as e:
        logger.exception(f"飞书卡片HTTP回调处理异常: error={e}")
        return {"code": 500, "msg": str(e)}


def _decrypt_feishu_payload(encrypt_text: str, encrypt_key: str) -> dict:
    """
    解密飞书加密回调请求体。

    实现过程：飞书加密协议为 AES-256-CBC——key = sha256(Encrypt Key) 32 字节，
    iv 取 base64 解码后密文的前 16 字节，解密结果按 PKCS7 去填充后 JSON 解析。
    :param encrypt_text: 请求体 encrypt 字段（base64 密文）
    :param encrypt_key: 应用 Encrypt Key
    :return: 明文 JSON dict
    """
    cipher_bytes = base64.b64decode(encrypt_text)
    key = hashlib.sha256(encrypt_key.encode("utf-8")).digest()
    iv, body = cipher_bytes[:16], cipher_bytes[16:]
    decryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    plain = decryptor.update(body) + decryptor.finalize()
    # PKCS7 去填充：填充长度为末字节值（1~16），越界按解密失败处理
    pad_len = plain[-1]
    if not 1 <= pad_len <= 16 or plain[-pad_len:] != bytes([pad_len]) * pad_len:
        raise ValueError("PKCS7 填充非法，Encrypt Key 可能不匹配")
    return json.loads(plain[:-pad_len].decode("utf-8"))
