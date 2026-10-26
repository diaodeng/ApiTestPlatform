"""
工单评论结构化片段服务：把发布评论的 @人（封闭集合）与图片归一为有序 segments。

设计要点：
- 前端选中 @ 人时即持有 openId（群成员搜索接口返回），随评论提交 attachments.mentions
  （[{name, openId}]，按插入顺序）；content 保持 "@姓名" 纯文本，列表兜底展示/搜索/导出不受影响；
- 发布归一化在**封闭集合**（提交的 mentions）内按长名优先把正文拆为 text/mention 片段，
  并把 comment_images 追加为尾部 image 片段 → 存 attachments.segments；
- 封闭集合切分不做开放世界正则猜测：正文里未选中的 @文本 保持原样，
  "@zhang test 一下"（实际人名 zhang）在集合内命中 "@zhang"、" test 一下" 留为文本；
- 发布归一化按**位置感知**方式构建有序片段：mention 封闭集合（提交的 mentions，含
  openId）与 "[图片]" 占位符（按序消费 comment_images）在正文原位穿插；图片多于
  占位符（App 端选图模式/一期旧数据）尾部追加；
- 出站同步读到 segments 时直接用 openId 构建真实 at、按片段顺序行内混排
  （跳过 extract→search→match 猜测链路），展示端读到 segments 时按片段穿插渲染
  并给 @人着色；无 segments 走既有回退，旧数据零迁移；
- 已知边界：同名成员（两个"张三"）在纯文本+封闭集合下不可区分，彻底解决依赖编辑器
  mention 节点（wiki/features/ticket-comment-interleave-mention.md M3）。
"""
from typing import Any

from utils.log_util import logger


class TicketCommentSegmentService:
    """工单评论 text/mention/image 结构化片段归一化（发布链路入口）。"""

    @classmethod
    def normalize_comment_mentions(cls, *, content: str, mentions: Any) -> list[dict[str, Any]]:
        """
        校验并过滤前端提交的 @人列表（纯校验，无副作用）。

        实现过程：仅保留 name/openId 均非空的条目，按 (name, openId) 去重，
        再过滤掉正文中实际未出现的 @姓名（用户选完又删掉的场景）。

        :param content: 评论正文。
        :param mentions: 前端提交的 mentions（[{name, openId}] 或兼容 open_id）。
        :return: 有效 mention 列表 [{"name", "openId"}]；无有效项返回空列表。
        """
        text = str(content or "")
        if not isinstance(mentions, list):
            return []
        result: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for item in mentions:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            open_id = str(item.get("openId") or item.get("open_id") or "").strip()
            if not name or not open_id:
                continue
            if f"@{name}" not in text:
                continue
            key = (name, open_id)
            if key in seen:
                continue
            seen.add(key)
            result.append({"name": name, "openId": open_id})
        return result

    @classmethod
    def build_comment_segments(
        cls,
        *,
        content: str,
        mentions: list[dict[str, Any]],
        image_keys: list[str],
    ) -> list[dict[str, Any]]:
        """
        按正文顺序构建 text/mention/image 片段（位置感知，M3 编辑器行内图文的核心）。

        实现过程（单趟扫描，取"最早出现的命中"）：
        1. mention 封闭集合（提交选定的成员）按 "@姓名" 命中，长名优先由调用方保证
           （同名条目已在 mentions 归一化去重）；命中即生成 mention 片段（含 openId）；
        2. "[图片]" 占位符按出现顺序消费 image_keys，生成 image 片段——编辑器行内插图
           的位置由此精确保留；
        3. 占位符多于图片（异常场景）：多余占位符保留为普通文本；图片多于占位符
           （App 端选图模式/一期旧数据，正文无占位符）：尾部追加 image 片段；
        4. 未命中的 @文本（如 "@zhang test" 未选中形态）保持原样为 text 片段。

        :param content: 评论正文（可含 "@姓名" 与 "[图片]" 占位符）。
        :param mentions: 封闭集合 [{"name", "openId"}]。
        :param image_keys: 有序图片内容键。
        :return: 片段列表，text/mention/image 三类；空正文且无图片返回空列表。
        """
        text = str(content or "")
        if not text:
            return [{"type": "image", "imageKey": key} for key in image_keys]
        if not mentions and not image_keys:
            return [{"type": "text", "text": text}]
        mention_tokens: dict[str, dict[str, Any]] = {
            f"@{str(item.get('name') or '').strip()}": item for item in mentions if str(item.get("name") or "").strip()
        }
        segments: list[dict[str, Any]] = []
        pos = 0
        img_idx = 0
        while pos < len(text):
            hit_idx = -1
            hit_kind = ""
            hit_token = ""
            hit_mention: dict[str, Any] = {}
            for token, mention in mention_tokens.items():
                idx = text.find(token, pos)
                if idx >= 0 and (hit_idx < 0 or idx < hit_idx or (idx == hit_idx and len(token) > len(hit_token))):
                    hit_idx, hit_kind, hit_token, hit_mention = idx, "mention", token, mention
            placeholder_idx = text.find("[图片]", pos)
            if placeholder_idx >= 0 and (hit_idx < 0 or placeholder_idx < hit_idx):
                hit_idx, hit_kind, hit_token = placeholder_idx, "image", "[图片]"
            if hit_idx < 0:
                break
            if hit_idx > pos:
                segments.append({"type": "text", "text": text[pos : hit_idx]})
            if hit_kind == "mention":
                segments.append(
                    {
                        "type": "mention",
                        "text": hit_token,
                        "name": str(hit_mention.get("name") or "").strip(),
                        "openId": str(hit_mention.get("openId") or "").strip(),
                    }
                )
            else:
                if img_idx < len(image_keys):
                    segments.append({"type": "image", "imageKey": image_keys[img_idx]})
                    img_idx += 1
                else:
                    segments.append({"type": "text", "text": "[图片]"})
            pos = hit_idx + len(hit_token)
        if pos < len(text):
            segments.append({"type": "text", "text": text[pos:]})
        while img_idx < len(image_keys):
            segments.append({"type": "image", "imageKey": image_keys[img_idx]})
            img_idx += 1
        return [item for item in segments if item.get("type") != "text" or str(item.get("text") or "")]

    @classmethod
    def normalize_comment_attachments(
        cls,
        *,
        attachments: dict[str, Any] | list[dict[str, Any]] | None,
        content: str,
    ) -> dict[str, Any] | list[dict[str, Any]] | None:
        """
        归一化评论 attachments 的 @人 mentions 并派生 segments（发布链路入口）。

        实现过程：
        1. 校验过滤 mentions（正文未出现的剔除、去重）；
        2. build_comment_segments 位置感知切分：mention 封闭集合 + "[图片]" 占位符按
           原文顺序穿插，图片多于占位符（App 端/旧客户端无占位符）尾部追加；
        3. 形成单一有序数组供出站与展示消费；
        4. 无 mentions 且无图片时原样返回，不影响纯文本与外部同步 attachments。

        :param attachments: 图片归一化后的评论 attachments。
        :param content: 评论正文。
        :return: 归一化后的 attachments（有提及/图片时含 segments）；否则原样返回。
        """
        if not isinstance(attachments, dict):
            return attachments
        mentions = cls.normalize_comment_mentions(content=content, mentions=attachments.get("mentions"))
        image_keys = cls._extract_image_keys(attachments)
        if not mentions and not image_keys:
            return attachments
        segments = cls.build_comment_segments(content=content, mentions=mentions, image_keys=image_keys)
        normalized = dict(attachments)
        if mentions:
            normalized["mentions"] = mentions
        normalized["segments"] = segments
        logger.info(f"评论结构化片段归一化完成: mentions={len(mentions)}, images={len(image_keys)}")
        return normalized

    @classmethod
    def _extract_image_keys(cls, attachments: dict[str, Any]) -> list[str]:
        """
        读取图片归一化产物 comment_images 的 image_key 列表（去重保序）。
        :param attachments: 评论 attachments。
        :return: image_key 列表。
        """
        images = attachments.get("comment_images")
        if not isinstance(images, list):
            return []
        keys: list[str] = []
        for item in images:
            if not isinstance(item, dict):
                continue
            key = str(item.get("image_key") or item.get("imageKey") or "").strip()
            if key and key not in keys:
                keys.append(key)
        return keys
