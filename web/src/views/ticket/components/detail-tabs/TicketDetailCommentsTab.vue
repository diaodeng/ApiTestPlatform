<script setup name="TicketDetailCommentsTab">
  import { nextTick, ref, watch } from 'vue';
  import { getCurrentInstance } from 'vue';
  import { useI18n } from 'vue-i18n';
  import { Document } from '@element-plus/icons-vue';
  import { addTicketComment, buildTicketAttachmentUrl, buildTicketCommentMediaUrl, buildTicketSgAttachmentUrl, getTicketAttachments, getTicketComments } from '@/api/ticket/ticket';
  import CommentRichEditor from './CommentRichEditor.vue';

  const { t } = useI18n();

  const props = defineProps({
    ticketId: {
      type: [Number, String],
      required: true,
    },
    active: {
      type: Boolean,
      default: false,
    },
    // 只读模式：隐藏评论提交区，仅保留评论列表查看
    readOnly: {
      type: Boolean,
      default: false,
    },
    // 待插入编辑器的文本（建议回复草稿）；父级持有，注入完成后 emit inserted 清空
    insertText: {
      type: String,
      default: '',
    },
  });

  const emit = defineEmits(['changed', 'inserted']);
  const { proxy } = getCurrentInstance();

  const commentLoading = ref(false);
  const commentSubmitting = ref(false);
  const commentLoaded = ref(false);
  const commentList = ref([]);
  // 多维表格附件字段（按来源字段分组，懒加载：首次进入评论页才请求）
  const ticketAttachmentGroups = ref([]);
  const ticketAttachmentsLoading = ref(false);
  const ticketAttachmentsLoaded = ref(false);
  const commentForm = ref({
    content: '',
    isInternal: false,
  });

  // === 评论编辑器（M3：Tiptap 行内图文，@人/图片为结构化节点，粘贴/拖拽由编辑器接管；文件附件为编辑器外挂芯片） ===
  const editorRef = ref(null);
  const editorState = ref({ isEmpty: true, uploadingCount: 0, textLength: 0, imageCount: 0, fileCount: 0, fileUploadingCount: 0 });

  /**
   * 编辑器状态回调：维护发布按钮禁用条件（空内容/图片或文件上传中）。
   * @param {object} state { isEmpty, uploadingCount, textLength, imageCount, fileCount, fileUploadingCount }。
   * @returns {void}
   */
  function handleEditorState(state) {
    editorState.value = state;
  }

  /**
   * 判断评论是否来自一线回复字段（l1Response）。
   * @param {object} item 评论对象。
   * @returns {boolean} 是否一线回复。
   */
  function isL1ResponseComment(item) {
    return String(item?.sourceField || '') === 'l1Response';
  }

  /**
   * 从评论附件中提取附件文件列表。
   * attachments 可能形如 { comment_attachments: [...] }（记录评论）或
   * { content_segments: [...] }（排查过程富文本，无文件），只取文件类附件。
   * @param {object|Array} attachments 评论附件字段。
   * @returns {Array} 附件文件列表 [{fileToken,name,size,type}]。
   */
  function extractCommentFiles(attachments) {
    let files = [];
    if (Array.isArray(attachments)) {
      files = attachments;
    } else if (attachments && typeof attachments === 'object') {
      files = Array.isArray(attachments.comment_attachments) ? attachments.comment_attachments : [];
    }
    return (files || []).filter((file) => file && file.fileToken);
  }

  /**
   * 构建附件临时链接地址（后端 302 跳转飞书临时下载链接）。
   * @param {object} file 附件对象。
   * @returns {string} 临时链接地址。
   */
  function attachmentSrc(file) {
    return buildTicketAttachmentUrl(props.ticketId, file.fileToken);
  }

  /**
   * 判断评论是否包含群消息媒体（图片/文件，来自飞书群消息同步）。
   * attachments.message_type 标识消息类型，media_content 保存原始内容键。
   * 注意：attachments 为 JSON 列，内层键保持 snake_case 原样（transform_result
   * 只转换第一层键），故这里同时兼容两种拼写。
   * @param {object} item 评论对象。
   * @returns {boolean} 是否含群消息媒体。
   */
  function hasCommentMedia(item) {
    const att = item?.attachments || {};
    const type = String(att.messageType || att.message_type || '');
    // post 富文本消息内嵌媒体（post_media 列表）也算媒体评论
    if (Array.isArray(att.postMedia) && att.postMedia.length) return true;
    const mediaContent = att.mediaContent || att.media_content;
    if (typeof mediaContent === 'string' && mediaContent.includes('post_media')) return true;
    return ['image', 'file', 'media', 'audio'].includes(type);
  }

  /**
   * 提取评论的媒体展示列表：统一为 [{ src, isImage, fileName }] 结构。
   * 独立媒体消息（message_type=image/file 等）生成单条；
   * post 富文本内嵌媒体（media_content.post_media）生成多条。
   * fileName 来源：本地评论发布归一化的 comment_files（file_key→file_name 映射），
   * 下载链接据此还原原始文件名；入站群消息文件无该映射回退空（调用方给默认文案）。
   * @param {object} item 评论对象。
   * @returns {Array<{src: string, isImage: boolean, fileName: string}>} 媒体展示列表。
   */
  function commentMediaItems(item) {
    const att = item?.attachments || {};
    const type = String(att.messageType || att.message_type || '');
    const mediaContent = att.mediaContent || att.media_content;
    let parsed = {};
    if (typeof mediaContent === 'string' && mediaContent) {
      try {
        parsed = JSON.parse(mediaContent) || {};
      } catch (e) {
        parsed = {};
      }
    } else if (mediaContent && typeof mediaContent === 'object') {
      parsed = mediaContent;
    }
    // 本地评论文件名映射：comment_files 的 file_key → file_name（发布归一化持久化）
    const fileNameMap = new Map();
    if (Array.isArray(att.commentFiles)) {
      for (const f of att.commentFiles) {
        const key = String(f?.fileKey || f?.file_key || '');
        if (key) fileNameMap.set(key, String(f?.fileName || f?.file_name || ''));
      }
    } else if (Array.isArray(att.comment_files)) {
      for (const f of att.comment_files) {
        const key = String(f?.file_key || f?.fileKey || '');
        if (key) fileNameMap.set(key, String(f?.file_name || f?.fileName || ''));
      }
    }
    const postMedia = Array.isArray(att.postMedia) && att.postMedia.length
      ? att.postMedia
      : (Array.isArray(parsed.post_media) ? parsed.post_media : []);
    if (postMedia.length) {
      return postMedia
        .map((m, index) => {
          const imageKey = String(m?.imageKey || m?.image_key || '');
          const fileKey = String(m?.fileKey || m?.file_key || '');
          const isImage = Boolean(imageKey);
          if (!isImage && !fileKey) return null;
          return {
            src: buildTicketCommentMediaUrl(item.id, index),
            isImage,
            fileName: isImage ? '' : fileNameMap.get(fileKey) || '',
          };
        })
        .filter(Boolean);
    }
    if (!['image', 'file', 'media', 'audio'].includes(type)) return [];
    return [{ src: buildTicketCommentMediaUrl(item.id), isImage: type === 'image', fileName: '' }];
  }

  /**
   * 收集整条评论列表的所有图片地址（按评论顺序），用于预览层全量切换。
   * el-image 预览层传入同一份列表后，左右箭头即可在当前工单全部图片间切换，
   * 缩略图各自通过 initial-index 定位到自己的位置，不复制图片数据、无额外请求。
   * @returns {Array<string>} 全部图片地址。
   */
  function allPreviewImages() {
    const urls = [];
    for (const item of commentList.value) {
      for (const media of commentMediaItems(item)) {
        if (media.isImage) urls.push(media.src);
      }
    }
    return urls;
  }

  /**
   * 收集工单附件区全部图片地址（跨字段分组按顺序），预览层全量切换。
   * @returns {Array<string>} 全部附件图片地址。
   */
  function allAttachmentPreviewImages() {
    const urls = [];
    for (const group of ticketAttachmentGroups.value) {
      // SG 条目没有 fileToken，混合预览时必须按来源生成专用地址。
      if (isSgAttachmentGroup(group)) {
        urls.push(...allSgPreviewImages(group));
        continue;
      }
      for (const file of group.files) {
        if (file.fileToken && isImageFile(file)) urls.push(ticketAttachmentSrc(file));
      }
    }
    return urls;
  }

  // === SG（OTRS）拉取附件：独立分组形态（name/mediaKey|url），走 SG 专用查看端点 ===

  /**
   * 判断附件分组是否为 SG 拉取附件（后端 sg_otrs_attachments 分组）。
   * @param {object} group 附件分组 {fieldLabel, files}。
   * @returns {boolean} 是否 SG 分组。
   */
  function isSgAttachmentGroup(group) {
    return String(group.fieldLabel || '') === 'sg_otrs_attachments';
  }

  /**
   * 构建 SG 附件查看地址（mediaKey 后端流式代理 / url 后端 302 直链）。
   * @param {number} index 附件在 SG 分组内的下标（后端按 index 取条目）。
   * @returns {string} 查看地址。
   */
  function sgAttachmentSrc(index) {
    return buildTicketSgAttachmentUrl(props.ticketId, index);
  }

  /**
   * SG 附件分组标签（i18n；sg_otrs_attachments 为逻辑键不直接展示）。
   * @param {object} group 附件分组。
   * @returns {string} 展示标签。
   */
  function attachmentGroupLabel(group) {
    if (isSgAttachmentGroup(group)) return t('ticketMain.comments.sgAttachmentGroup');
    return group.fieldLabel;
  }

  /**
   * SG 附件是否图片（按持久化 contentType 与文件名后缀判断；流式响应头不可靠）。
   * @param {object} file SG 附件条目 {name, contentType, mediaKey|url}。
   * @returns {boolean} 是否图片。
   */
  function isSgImageFile(file) {
    const type = String(file.contentType || '').toLowerCase();
    const name = String(file.name || '').toLowerCase();
    return type.includes('image') || /\.(png|jpe?g|gif|bmp|webp|svg)$/.test(name);
  }

  /**
   * 收集 SG 附件分组全部图片地址（按顺序），预览层全量切换。
   * @param {object} sgGroup SG 附件分组。
   * @returns {Array<string>} SG 附件图片地址。
   */
  function allSgPreviewImages(sgGroup) {
    const files = sgGroup?.files || [];
    return files.map((file, index) => (isSgImageFile(file) ? sgAttachmentSrc(index) : '')).filter(Boolean);
  }
  const COMMENT_MEDIA_PLACEHOLDERS = new Set(['[图片]', '[文件]', '[视频]', '[音频]']);

  /**
   * 提取评论的 @人元信息（按出现顺序去重）。
   * 来源（按优先级）：
   * 1) 新本地评论 attachments.segments / 入站评论 attachments.content_segments 的 mention 片段；
   * 2) 入站评论 attachments.mentions 数组兜底（存量 post 媒体消息的 content_segments
   *    是整段 text 无 mention 片段，mention 元信息只在该数组中）。
   * @param {object} item 评论对象。
   * @returns {Array<{name: string, openId: string}>} @人元信息。
   */
  function commentMentionMeta(item) {
    const att = item?.attachments || {};
    const meta = [];
    const seen = new Set();
    const pushMeta = (name, openId) => {
      const trimmed = String(name || '').trim();
      if (!trimmed || seen.has(trimmed)) return;
      seen.add(trimmed);
      meta.push({ name: trimmed, openId: String(openId || '') });
    };
    for (const source of [att.segments, att.contentSegments || att.content_segments]) {
      if (!Array.isArray(source)) continue;
      for (const seg of source) {
        if (String(seg?.type || '') !== 'mention') continue;
        pushMeta(seg.name, seg.openId);
      }
    }
    // mentions 数组兜底：飞书原始 mention 元数据（key/name/openId），segments 无 mention 片段时启用
    if (Array.isArray(att.mentions)) {
      for (const mention of att.mentions) {
        if (!mention || typeof mention !== 'object') continue;
        pushMeta(mention.name, mention.openId || mention.open_id);
      }
    }
    return meta;
  }

  /**
   * 把文本按 @姓名（长名优先）拆为 text/mention 节点（仅用于着色，不做身份解析）。
   * @param {string} text 文本。
   * @param {Array<{name: string}>} mentionMeta @人元信息。
   * @returns {Array<{type: string, text: string, name?: string}>} 节点。
   */
  function splitTextByMentions(text, mentionMeta) {
    const source = String(text || '');
    if (!source || !mentionMeta.length) return source ? [{ type: 'text', text: source }] : [];
    const names = mentionMeta.map((m) => m.name).sort((a, b) => b.length - a.length);
    const nodes = [];
    let buffer = '';
    let rest = source;
    while (rest) {
      let hitIdx = -1;
      let hitName = '';
      for (const name of names) {
        const idx = rest.indexOf(`@${name}`);
        if (idx >= 0 && (hitIdx < 0 || idx < hitIdx)) {
          hitIdx = idx;
          hitName = name;
        }
      }
      if (hitIdx < 0) {
        buffer += rest;
        break;
      }
      buffer += rest.slice(0, hitIdx);
      if (buffer) {
        nodes.push({ type: 'text', text: buffer });
        buffer = '';
      }
      nodes.push({ type: 'mention', text: `@${hitName}` });
      rest = rest.slice(hitIdx + hitName.length + 1);
    }
    if (buffer) nodes.push({ type: 'text', text: buffer });
    return nodes;
  }

  /**
   * 评论穿插展示节点（null = 走 legacy"文上图下"渲染）。
   * 三级回退：
   * 1) attachments.segments（新本地评论，text/mention/image 全量穿插）；
   * 2) content 按 [图片]/[文件] 等占位符拆分 + media_content.post_media 按序嵌回
   *    （入站群消息富文本评论、一期本地评论；占位符数与媒体数不一致则回退）；
   * 3) 无媒体但有 @人元信息 → 纯文本着色；
   * 4) null。
   * @param {object} item 评论对象。
   * @returns {Array|null} 节点数组 [{type:'text'|'mention'|'image'|'file', ...}]。
   */
  function commentDisplayNodes(item) {
    const att = item?.attachments || {};
    const mentionMeta = commentMentionMeta(item);
    const nodes = [];
    if (Array.isArray(att.segments) && att.segments.length) {
      let imageIndex = 0;
      for (const seg of att.segments) {
        const type = String(seg?.type || '');
        if (type === 'image') {
          const key = String(seg.imageKey || seg.image_key || '').trim();
          if (!key) continue;
          nodes.push({ type: 'image', src: buildTicketCommentMediaUrl(item.id, imageIndex), isImage: true });
          imageIndex += 1;
        } else if (type === 'mention') {
          nodes.push({ type: 'mention', text: String(seg.text || `@${seg.name || ''}`) });
        } else if (String(seg?.text || '')) {
          nodes.push(...splitTextByMentions(String(seg.text), mentionMeta));
        }
      }
      // 文件附件不进 segments（飞书 post 不支持 file 元素，发送时独立成条），
      // 展示时按 post_media 序号追加在正文/图片之后（mediaItems 中非图片项即本地文件，序号已含图前缀）
      for (const media of commentMediaItems(item)) {
        if (!media.isImage) {
          nodes.push({ type: 'file', src: media.src, isImage: false, fileName: media.fileName || '' });
        }
      }
      return nodes.length ? nodes : null;
    }
    const mediaItems = commentMediaItems(item);
    const content = String(item.content || '');
    if (mediaItems.length && content) {
      const parts = content.split(/(\[图片\]|\[文件\]|\[视频\]|\[音频\])/);
      const placeholderCount = parts.filter((part) => COMMENT_MEDIA_PLACEHOLDERS.has(part)).length;
      if (placeholderCount === mediaItems.length) {
        let mediaIdx = 0;
        for (const part of parts) {
          if (COMMENT_MEDIA_PLACEHOLDERS.has(part)) {
            const media = mediaItems[mediaIdx];
            mediaIdx += 1;
            if (media) {
              nodes.push({
                type: media.isImage ? 'image' : 'file',
                src: media.src,
                isImage: Boolean(media.isImage),
                fileName: media.fileName || '',
              });
            }
          } else if (part) {
            nodes.push(...splitTextByMentions(part, mentionMeta));
          }
        }
        return nodes.length ? nodes : null;
      }
    }
    if (mentionMeta.length && content) {
      return splitTextByMentions(content, mentionMeta);
    }
    return null;
  }

  /**
   * 媒体下载链接显示名（文件类媒体无内置名称，按类型给默认文案）。
   * @param {object} item 评论对象。
   * @returns {string} 显示名。
   */
  function mediaDisplayName(item) {
    const type = String(item?.attachments?.messageType || item?.attachments?.message_type || '');
    const labels = {
      file: t('ticketMain.comments.downloadGroupFile'),
      media: t('ticketMain.comments.viewGroupVideo'),
      audio: t('ticketMain.comments.playGroupAudio'),
    };
    if (labels[type]) return labels[type];
    // post 富文本内嵌文件无独立 message_type，统一给文件文案
    return t('ticketMain.comments.viewGroupMedia');
  }

  /**
   * 判断附件是否为图片类型（用于决定内联展示或链接下载）。
   * @param {object} file 附件对象。
   * @returns {boolean} 是否图片。
   */
  function isImageFile(file) {
    const type = String(file.type || '').toLowerCase();
    const name = String(file.name || '').toLowerCase();
    return type.includes('image') || /\.(png|jpe?g|gif|bmp|webp|svg)$/.test(name);
  }

  /**
   * 构建工单附件（多维表格附件字段）临时下载链接。
   * @param {object} file 附件对象。
   * @returns {string} 临时链接地址。
   */
  function ticketAttachmentSrc(file) {
    return buildTicketAttachmentUrl(props.ticketId, file.fileToken);
  }

  /**
   * 加载工单附件分组（多维表格附件字段），懒加载只请求一次。
   * @param {boolean} force 是否强制刷新。
   * @returns {Promise<void>} 加载完成 Promise。
   */
  function loadTicketAttachments(force = false) {
    if (!props.ticketId || ticketAttachmentsLoading.value || (ticketAttachmentsLoaded.value && !force)) {
      return Promise.resolve();
    }
    ticketAttachmentsLoading.value = true;
    return getTicketAttachments(props.ticketId)
      .then((response) => {
        const groups = response.data?.attachments || {};
        ticketAttachmentGroups.value = Object.entries(groups).map(([fieldLabel, files]) => ({
          fieldLabel,
          files: files || [],
        }));
        ticketAttachmentsLoaded.value = true;
      })
      .catch(() => {
        ticketAttachmentGroups.value = [];
      })
      .finally(() => {
        ticketAttachmentsLoading.value = false;
      });
  }

  /**
   * 获取当前工单评论列表，组件内部维护加载状态和缓存。
   * @param {boolean} force 是否强制刷新已加载数据。
   * @returns {Promise<void>} 评论加载完成 Promise。
   */
  function loadComments(force = false) {
    if (!props.ticketId || commentLoading.value || (commentLoaded.value && !force)) {
      return Promise.resolve();
    }
    commentLoading.value = true;
    return getTicketComments(props.ticketId)
      .then((response) => {
        commentList.value = response.data || [];
        commentLoaded.value = true;
      })
      .finally(() => {
        commentLoading.value = false;
      });
  }

  /**
   * 提交评论并刷新评论列表（M3：编辑器序列化为 content + 结构化附件）。
   * 后端按 content 占位符与 mentions 位置感知构建 segments；图片/文件上传未完成时拦截；
   * 允许纯图/纯文件评论；内部评论不支持图片与文件（勾选时编辑器已移除，此处兜底拦截）；
   * 文件与文字/图片混排时先确认（飞书 post 富文本不支持 file 元素，发送拆分为多条消息）。
   * @returns {void}
   */
  function submitComment() {
    if (commentSubmitting.value) return;
    if (!editorRef.value) return;
    const result = editorRef.value.serialize();
    const fileUploading = (result.commentFiles || []).length !== editorState.value.fileCount;
    if (result.uploadingCount > 0 || fileUploading) {
      proxy.$modal.msgWarning(t('ticketMain.comments.msgUploading'));
      return;
    }
    if (result.isEmpty) {
      proxy.$modal.msgWarning(t('ticketMain.comments.msgEmptyContent'));
      return;
    }
    if (result.textLength > 4000) {
      proxy.$modal.msgWarning(t('ticketMain.comments.msgExceedLimit', { n: result.textLength }));
      return;
    }
    if (commentForm.value.isInternal && (result.imageKeys.length || (result.commentFiles || []).length)) {
      proxy.$modal.msgWarning(t('ticketMain.comments.msgInternalNoAttachment'));
      return;
    }
    const commentFiles = result.commentFiles || [];
    payloadAttachmentsThenSubmit(result, commentFiles);
  }

  /**
   * 组装 attachments 并提交；文件与正文/图片混排时先弹最终确认（拆分发送说明），
   * 取消则回到编辑态（已上传 file_key 保留在附件区，不丢失）。
   * @param {object} result 编辑器序列化结果。
   * @param {Array<{fileKey:string, fileName:string, fileType:string}>} commentFiles 文件附件。
   * @returns {void}
   */
  function payloadAttachmentsThenSubmit(result, commentFiles) {
    const doSubmit = () => {
      const payload = { ...commentForm.value, content: result.content };
      // 编辑器 mention 节点即用户插入实体，按 name+openId 去重后提交（后端归一化再按正文出现过滤兜底）
      const uniqueMentions = [];
      const seenMention = new Set();
      for (const m of result.mentions) {
        const key = `${m.name}|${m.openId}`;
        if (!seenMention.has(key)) {
          seenMention.add(key);
          uniqueMentions.push({ name: m.name, openId: m.openId });
        }
      }
      if (result.imageKeys.length || uniqueMentions.length || commentFiles.length) {
        payload.attachments = {};
        if (result.imageKeys.length) {
          payload.attachments.comment_images = result.imageKeys.map((key) => ({ image_key: key }));
        }
        if (commentFiles.length) {
          payload.attachments.comment_files = commentFiles.map((item) => ({
            file_key: item.fileKey,
            file_name: item.fileName,
            file_type: item.fileType,
          }));
        }
        if (uniqueMentions.length) {
          payload.attachments.mentions = uniqueMentions;
        }
      }
      commentSubmitting.value = true;
      addTicketComment(props.ticketId, payload).then(() => {
        proxy.$modal.msgSuccess(t('ticketMain.comments.msgCommentSuccess'));
        commentForm.value = { content: '', isInternal: false };
        editorRef.value?.clear();
        return loadComments(true);
      }).then(() => {
        emit('changed');
      }).finally(() => {
        commentSubmitting.value = false;
      });
    };
    if (!commentFiles.length) {
      doSubmit();
      return;
    }
    // 混排最终确认：文件与正文/图片/@同时存在时，飞书话题将收到多条消息（正文 post 一条 + 文件各一条）；
    // 纯文件无正文直接发送。同步未开启时拆分自然不发生，提示文案按通用场景描述。
    const hasOther = Boolean(String(result.content || '').trim()) || result.imageKeys.length > 0;
    if (!hasOther) {
      doSubmit();
      return;
    }
    proxy.$modal
      .confirm(
        t('ticketMain.comments.confirmSplitSend', { n: 1 + commentFiles.length })
      )
      .then(doSubmit)
      .catch(() => {});
  }

  // 勾选内部评论时移除编辑器内图片节点与文件附件（内部评论语义为仅系统内可见，不支持图片与文件）
  watch(
    () => commentForm.value.isInternal,
    (isInternal) => {
      if (isInternal && (editorState.value.imageCount > 0 || editorState.value.fileCount > 0)) {
        editorRef.value?.removeImages();
        proxy.$modal.msgWarning(t('ticketMain.comments.msgInternalAttachmentRemoved'));
      }
    }
  );

  watch(
    () => props.ticketId,
    () => {
    commentLoaded.value = false;
    commentList.value = [];
    commentForm.value = { content: '', isInternal: false };
    editorRef.value?.clear();
    ticketAttachmentsLoaded.value = false;
      ticketAttachmentGroups.value = [];
      if (props.active) {
        loadComments(true);
        loadTicketAttachments(true);
      }
    }
  );

  watch(
    () => props.active,
    (active) => {
      if (active) {
        loadComments();
        loadTicketAttachments();
      }
    },
    { immediate: true }
  );

  /**
   * 建议回复插入：父级（详情弹窗）从相似面板生成草稿后切到本 tab，
   * insertText 非空即注入编辑器（追加在现有内容之后，不覆盖），完成后回传 inserted。
   * active 由 false 转 true 时编辑器可能尚未挂载，用 nextTick 等待 DOM 更新后再注入。
   */
  watch(
    () => props.insertText,
    (text) => {
      const insertContent = String(text || '').trim();
      if (!insertContent) return;
      nextTick(() => {
        if (editorRef.value?.insertTextAtCursor) {
          editorRef.value.insertTextAtCursor(insertContent);
          editorRef.value?.focus?.();
          emit('inserted');
        } else {
          // 编辑器未就绪（极少见）：提示人工粘贴，同时清空父级待插入文本防悬挂
          proxy.$modal.msgWarning(t('ticketMain.comments.msgEditorNotReady'));
          emit('inserted');
        }
      });
    }
  );
</script>

<template>
  <div class="comments-tab">
    <section
      v-if="!readOnly"
      class="comment-composer"
    >
      <div class="composer-heading">
        <div>
          <div class="composer-title">{{ $t('ticketMain.comments.composerTitle') }}</div>
          <div class="composer-caption">{{ $t('ticketMain.comments.composerCaption') }}</div>
        </div>
        <el-tag v-if="commentForm.isInternal" size="small" type="warning" effect="plain">{{ $t('ticketMain.comments.internalVisible') }}</el-tag>
      </div>
      <!-- M3 行内图文编辑器：图片/@人 为结构化节点，粘贴截图/拖拽图片由编辑器接管 -->
      <comment-rich-editor
        ref="editorRef"
        :internal="commentForm.isInternal"
        :disabled="commentSubmitting"
        :ticket-id="ticketId"
        :placeholder="$t('ticketMain.comments.editorPlaceholder')"
        @state-change="handleEditorState"
        @submit="submitComment"
      />
      <div class="comment-composer-footer">
        <el-checkbox v-model="commentForm.isInternal" :disabled="commentSubmitting">
          {{ $t('ticketMain.comments.internalComment') }}
        </el-checkbox>
        <el-button
          v-hasPermi="['ticket:comment:add']"
          type="primary"
          icon="Promotion"
          :loading="commentSubmitting"
          :disabled="commentSubmitting || editorState.isEmpty || editorState.uploadingCount > 0 || editorState.fileUploadingCount > 0"
          @click="submitComment"
        >
          {{ $t('ticketMain.comments.submitComment') }}
        </el-button>
      </div>
    </section>

    <!-- 工单附件区（多维表格附件字段 + SG拉取附件）：图片缩略图点击遮罩预览，文件点击直接下载 -->
    <section v-if="ticketAttachmentGroups.length" v-loading="ticketAttachmentsLoading" class="ticket-attachments-panel">
      <div class="comment-list-heading">
        <span>{{ $t('ticketMain.comments.ticketAttachments') }}</span>
        <span class="comment-count">{{ $t('ticketMain.comments.countUnit', { n: ticketAttachmentGroups.reduce((n, g) => n + g.files.length, 0) }) }}</span>
      </div>
      <div v-for="group in ticketAttachmentGroups" :key="group.fieldLabel" class="attachment-group">
        <div class="attachment-group-label">{{ attachmentGroupLabel(group) }}</div>
        <!-- SG 拉取附件：条目无 fileToken，走 SG 专用查看端点（mediaKey 流式代理 / url 302） -->
        <div v-if="isSgAttachmentGroup(group)" class="attachment-group-files">
          <template v-for="(file, fileIdx) in group.files" :key="`${file.name}-${fileIdx}`">
            <el-image
              v-if="isSgImageFile(file)"
              class="attachment-file-image"
              :src="sgAttachmentSrc(fileIdx)"
              :preview-src-list="allAttachmentPreviewImages()"
              :initial-index="Math.max(allAttachmentPreviewImages().indexOf(sgAttachmentSrc(fileIdx)), 0)"
              preview-teleported
              fit="cover"
              :alt="file.name"
            />
            <a v-else class="attachment-file-link" :href="sgAttachmentSrc(fileIdx)" :download="file.name">
              <el-icon><Document /></el-icon>
              <span class="attachment-file-name">{{ file.name }}</span>
            </a>
          </template>
        </div>
        <!-- 多维表格附件字段：fileToken 换临时链接 -->
        <div v-else class="attachment-group-files">
          <template v-for="file in group.files" :key="file.fileToken">
            <!-- 工单附件图片：不加 lazy（理由同评论图片），预览层同样切换全量附件图片 -->
            <el-image
              v-if="isImageFile(file)"
              class="attachment-file-image"
              :src="ticketAttachmentSrc(file)"
              :preview-src-list="allAttachmentPreviewImages()"
              :initial-index="Math.max(allAttachmentPreviewImages().indexOf(ticketAttachmentSrc(file)), 0)"
              preview-teleported
              fit="cover"
              :alt="file.name"
            />
            <a v-else class="attachment-file-link" :href="ticketAttachmentSrc(file)" :download="true">
              <el-icon><Document /></el-icon>
              <span class="attachment-file-name">{{ file.name }}</span>
            </a>
          </template>
        </div>
      </div>
    </section>

    <section v-loading="commentLoading" class="comment-list-panel">
      <div class="comment-list-heading">
        <span>{{ $t('ticketMain.comments.commentRecords') }}</span>
        <span class="comment-count">{{ $t('ticketMain.comments.countUnit', { n: commentList.length }) }}</span>
      </div>
      <el-empty v-if="!commentList.length" :description="$t('ticketMain.comments.noComments')" />
      <div v-else class="comment-list">
        <article v-for="item in commentList" :key="item.id" class="comment-item">
          <div class="comment-meta">
            <strong>{{ item.userName || '-' }}</strong>
            <el-tag v-if="item.isInternal" size="small" type="warning" effect="plain">{{ $t('ticketMain.comments.internalTag') }}</el-tag>
            <el-tag v-if="isL1ResponseComment(item)" size="small" type="success" effect="plain">{{ $t('ticketMain.comments.l1ResponseTag') }}</el-tag>
            <span class="comment-time">{{ parseTime(item.createTime) }}</span>
          </div>
          <!-- 穿插展示：结构化片段/占位符+媒体可解析时按原文顺序行内穿插（@人着色、图片行内预览）；否则 legacy 文上图下 -->
          <div v-if="commentDisplayNodes(item)" class="comment-content comment-content-rich">
            <template v-for="(node, nodeIdx) in commentDisplayNodes(item)" :key="nodeIdx">
              <span v-if="node.type === 'mention'" class="comment-mention">{{ node.text }}</span>
              <el-image
                v-else-if="node.type === 'image'"
                class="comment-inline-image"
                :src="node.src"
                :preview-src-list="allPreviewImages()"
                :initial-index="Math.max(allPreviewImages().indexOf(node.src), 0)"
                preview-teleported
                fit="cover"
                :alt="$t('ticketMain.comments.commentImageAlt')"
              />
              <a v-else-if="node.type === 'file'" class="comment-media-link" :href="node.src" :download="true" :title="node.fileName || ''">
                <el-icon><Document /></el-icon>
                {{ node.fileName || $t('ticketMain.comments.viewGroupFile') }}
              </a>
              <span v-else>{{ node.text }}</span>
            </template>
          </div>
          <div v-else class="comment-content">{{ item.content || '-' }}</div>
          <div v-if="!commentDisplayNodes(item) && commentMediaItems(item).length" class="comment-media">
            <template v-for="(media, mediaIdx) in commentMediaItems(item)" :key="media.src">
              <!-- 图片：内联缩略图 + 点击透明遮罩预览大图。
                   预览列表传全工单所有图片（allPreviewImages），可在预览层左右切换；
                   不加 lazy：详情页滚动容器内 IntersectionObserver 不触发会导致图片永不加载（实测坑），
                   媒体数量少且后端/浏览器双层缓存兜底，直接加载。 -->
              <el-image
                v-if="media.isImage"
                class="comment-media-image"
                :src="media.src"
                :preview-src-list="allPreviewImages()"
                :initial-index="Math.max(allPreviewImages().indexOf(media.src), 0)"
                preview-teleported
                fit="cover"
                :alt="$t('ticketMain.comments.groupImageAlt')"
              />
              <!-- 文件类媒体：点击直接下载（本地评论文件按 comment_files 还原原始文件名） -->
              <a
                v-else
                class="comment-media-link"
                :href="media.src"
                :download="true"
                :title="media.fileName || ''"
              >
                <el-icon><Document /></el-icon>
                {{ media.fileName || (mediaDisplayName(item) + (commentMediaItems(item).length > 1 ? ` ${mediaIdx + 1}` : '')) }}
              </a>
            </template>
          </div>
          <div v-if="extractCommentFiles(item.attachments).length" class="comment-files">
            <template v-for="file in extractCommentFiles(item.attachments)" :key="file.fileToken">
              <!-- 图片附件：内联缩略图 + 点击遮罩预览（同样不加 lazy，理由同上） -->
              <el-image
                v-if="isImageFile(file)"
                class="comment-file-image"
                :src="attachmentSrc(file)"
                :preview-src-list="[attachmentSrc(file)]"
                :initial-index="0"
                preview-teleported
                fit="cover"
                :alt="file.name"
              />
              <a v-else class="comment-file-link" :href="attachmentSrc(file)" :download="true">
                <el-icon><Document /></el-icon>
                {{ file.name }}
              </a>
            </template>
          </div>
        </article>
      </div>
    </section>
  </div>
</template>

<style scoped>
  .comments-tab {
    display: flex;
    flex-direction: column;
    gap: 14px;
  }

  .comment-composer,
  .comment-list-panel,
  .ticket-attachments-panel {
    padding: 14px;
    border: 1px solid #e4e7ed;
    border-radius: 10px;
    background: #fff;
  }

  .comment-composer {
    background: #fbfcfe;
    transition: border-color 0.2s ease, box-shadow 0.2s ease;
  }

  .comment-composer:focus-within {
    border-color: #409eff;
    box-shadow: 0 0 0 2px rgb(64 158 255 / 12%);
  }

  .composer-heading,
  .comment-composer-footer,
  .comment-list-heading,
  .comment-meta {
    display: flex;
    align-items: center;
  }

  .composer-heading,
  .comment-list-heading {
    justify-content: space-between;
    gap: 12px;
  }

  .composer-title,
  .comment-list-heading {
    color: #303133;
    font-size: 14px;
    font-weight: 600;
  }

  .composer-caption,
  .comment-count {
    color: #909399;
    font-size: 12px;
    font-weight: 400;
  }

  .composer-caption {
    margin-top: 4px;
  }

  .comment-composer-footer {
    justify-content: space-between;
    gap: 12px;
    margin-top: 8px;
  }

  .comment-list-heading {
    padding-bottom: 10px;
    border-bottom: 1px solid #f0f2f5;
  }

  .comment-list {
    display: flex;
    flex-direction: column;
  }

  .comment-item {
    padding: 12px 2px;
    border-bottom: 1px solid #f0f2f5;
  }

  .comment-item:last-child {
    border-bottom: 0;
  }

  .comment-meta {
    gap: 8px;
    color: #606266;
    font-size: 12px;
  }

  .comment-time {
    margin-left: auto;
    color: #a8abb2;
  }

  .comment-content {
    padding: 8px 10px;
    margin-top: 7px;
    color: #303133;
    line-height: 1.65;
    white-space: pre-wrap;
    word-break: break-word;
    background: #f8fafc;
    border-radius: 6px;
  }

  /* 穿插展示：行内图片与 @人着色 */
  .comment-content-rich {
    line-height: 1.8;
  }

  .comment-mention {
    padding: 0 3px;
    color: #409eff;
    background: #f0f7ff;
    border-radius: 3px;
  }

  .comment-inline-image {
    display: block;
    width: 200px;
    max-width: 100%;
    height: 140px;
    margin: 4px 0;
    border: 1px solid #e4e7ed;
    border-radius: 6px;
    cursor: zoom-in;
  }

  .comment-files {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-top: 8px;
  }

  .comment-media {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-start;
    gap: 8px;
    margin-top: 8px;
  }

  .comment-media-image {
    width: 240px;
    max-width: 100%;
    height: 160px;
    border: 1px solid #e4e7ed;
    border-radius: 6px;
    display: block;
    background: #f8fafc;
    cursor: zoom-in;
  }

  .comment-media-link {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 4px 8px;
    color: #409eff;
    font-size: 12px;
    background: #f0f7ff;
    border-radius: 4px;
  }

  .comment-file-image {
    width: 180px;
    height: 120px;
    border: 1px solid #e4e7ed;
    border-radius: 6px;
    display: block;
    cursor: zoom-in;
  }

  .comment-file-link {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 4px 8px;
    color: #409eff;
    font-size: 12px;
    background: #f0f7ff;
    border-radius: 4px;
  }

  /* 工单附件分组（多维表格附件字段） */
  .attachment-group {
    padding: 10px 0 4px;
    border-bottom: 1px solid #f0f2f5;
  }

  .attachment-group:last-child {
    border-bottom: 0;
  }

  .attachment-group-label {
    margin-bottom: 8px;
    color: #909399;
    font-size: 12px;
  }

  .attachment-group-files {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }

  .attachment-file-image {
    width: 180px;
    height: 120px;
    border: 1px solid #e4e7ed;
    border-radius: 6px;
    display: block;
    cursor: zoom-in;
  }

  .attachment-file-link {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    max-width: 320px;
    padding: 6px 10px;
    color: #409eff;
    font-size: 12px;
    background: #f0f7ff;
    border-radius: 4px;
  }

  .attachment-file-name {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
</style>

<style scoped>
  .record-head {
    display: flex;
    gap: 12px;
    align-items: center;
    margin-bottom: 8px;
    color: #606266;
    font-size: 13px;
  }
</style>
