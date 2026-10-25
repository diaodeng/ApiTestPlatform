<script setup name="TicketDetailCommentsTab">
  import { ref, reactive, watch } from 'vue';
  import { getCurrentInstance } from 'vue';
  import { Document, Close } from '@element-plus/icons-vue';
  import { addTicketComment, buildTicketAttachmentUrl, buildTicketCommentMediaUrl, getTicketAttachments, getTicketComments, uploadTicketCommentImage } from '@/api/ticket/ticket';
  import { searchTicketGroupMembers } from '@/api/ticket/sync';

  // === 评论输入框 @ 人搜索（el-mention）===
  const memberMentionOptions = ref([]);
  const memberSearchLoading = ref(false);
  const memberSearchTimer = ref(null);
  // 选中的 @ 人（选中即捕获 openId，随评论提交做结构化 segments，出站不再靠文本猜测）
  const selectedMentions = ref([]);

  /**
   * @ 人搜索回调（el-mention）。
   * 300ms 防抖后调用本地群成员缓存搜索接口（姓名/拼音全拼/拼音首字母/邮箱模糊）。
   * @param {string} keyword @ 后的搜索串。
   * @returns {void}
   */
  function handleMemberMentionSearch(keyword) {
    const query = String(keyword || '').trim();
    if (memberSearchTimer.value) {
      clearTimeout(memberSearchTimer.value);
    }
    if (!query) {
      memberMentionOptions.value = [];
      return;
    }
    memberSearchTimer.value = setTimeout(() => {
      memberSearchLoading.value = true;
      searchTicketGroupMembers({ keyword: query, limit: 20 })
        .then((response) => {
          const rows = Array.isArray(response.data?.rows) ? response.data.rows : [];
          memberMentionOptions.value = rows.map((row) => ({
            value: row.name,
            label: `${row.name}${row.email ? `（${row.email}）` : ''}`,
            openId: row.openId,
          }));
        })
        .catch(() => {
          memberMentionOptions.value = [];
        })
        .finally(() => {
          memberSearchLoading.value = false;
        });
    }, 300);
  }

  /**
   * @ 人选中回调：记录 {name, openId}（提交时随评论走结构化 segments，出站直接用真实 openId）。
   * @param {object} option el-mention 选中的候选（含 value/openId）。
   * @returns {void}
   */
  function handleMentionSelect(option) {
    const name = String(option?.value || '').trim();
    const openId = String(option?.openId || '').trim();
    if (!name || !openId) return;
    if (selectedMentions.value.some((m) => m.name === name && m.openId === openId)) return;
    selectedMentions.value.push({ name, openId });
  }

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
  });

  const emit = defineEmits(['changed']);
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

  // === 评论图片上传（选择/粘贴/拖拽共用，即时转传飞书换 image_key，平台不落地文件） ===
  const commentImages = ref([]);
  // 单条评论图片上限（与后端归一化校验同值）
  const MAX_COMMENT_IMAGES = 9;
  // 单张图片大小上限（与后端/飞书接口同值：10MB）
  const MAX_IMAGE_BYTES = 10 * 1024 * 1024;

  /**
   * 判断文件是否为支持的图片（jpg/png/webp/bmp/gif，按 MIME 优先、扩展名兜底）。
   * @param {File|Blob} file 待检查文件。
   * @returns {boolean} 是否支持。
   */
  function isSupportedImage(file) {
    const type = String(file?.type || '').toLowerCase();
    if (type.startsWith('image/')) return true;
    return /\.(jpe?g|png|webp|bmp|gif)$/i.test(String(file?.name || ''));
  }

  /**
   * 上传单张评论图片到飞书（选择/粘贴/拖拽统一入口）。
   * 上传成功后缩略条记录 image_key，发布时随评论 attachments 一并提交；
   * 上传失败自动从缩略条移除（接口层已有错误提示，这里静默清理避免重复弹窗）。
   * @param {File|Blob} file 图片文件或剪贴板二进制。
   * @returns {void}
   */
  function uploadCommentImageFile(file) {
    if (!file) return;
    if (commentForm.value.isInternal) {
      proxy.$modal.msgWarning('内部评论暂不支持图片');
      return;
    }
    if (commentImages.value.length >= MAX_COMMENT_IMAGES) {
      proxy.$modal.msgWarning(`单条评论最多 ${MAX_COMMENT_IMAGES} 张图片`);
      return;
    }
    if (!isSupportedImage(file)) {
      proxy.$modal.msgWarning('仅支持 jpg/png/webp/bmp/gif 格式图片');
      return;
    }
    if (Number(file.size || 0) > MAX_IMAGE_BYTES) {
      proxy.$modal.msgWarning('图片不能超过 10MB');
      return;
    }
    // 必须用 reactive 包裹：本地引用与数组内元素为同一代理，上传完成的字段修改才能触发视图更新；
    // 直接改 push 前捕获的普通对象会绕过响应式代理，导致上传完成后缩略图状态不刷新
    const item = reactive({ imageKey: '', name: String(file.name || '图片'), url: URL.createObjectURL(file), uploading: true });
    commentImages.value.push(item);
    uploadTicketCommentImage(file)
      .then((response) => {
        const imageKey = String(response.data?.imageKey || '');
        if (!imageKey) throw new Error('缺少 imageKey');
        item.imageKey = imageKey;
      })
      .catch(() => {
        commentImages.value = commentImages.value.filter((img) => img !== item);
        URL.revokeObjectURL(item.url);
      })
      .finally(() => {
        item.uploading = false;
      });
  }

  /**
   * 处理 el-upload 自定义上传请求（图片选择入口）。
   * @param {object} options el-upload http-request 参数（含 file）。
   * @returns {void}
   */
  function handleUploaderRequest(options) {
    uploadCommentImageFile(options?.file);
  }

  /**
   * 评论输入区粘贴事件：剪贴板为纯图片（无文本）时采集上传。
   * 截图工具（微信/QQ/Snipaste/系统截图）复制的即为此形态；
   * 剪贴板同时含文本时不采集，避免 Word/网页富文本复制夹带的整页位图误传。
   * @param {ClipboardEvent} event 粘贴事件。
   * @returns {void}
   */
  function handleComposerPaste(event) {
    const clipboardData = event.clipboardData;
    if (!clipboardData) return;
    const text = String(clipboardData.getData('text/plain') || '').trim();
    if (text) return;
    const imageFiles = Array.from(clipboardData.items || [])
      .filter((item) => item.kind === 'file' && item.type && item.type.startsWith('image/'))
      .map((item) => item.getAsFile())
      .filter(Boolean);
    if (!imageFiles.length) return;
    event.preventDefault();
    imageFiles.forEach((file) => uploadCommentImageFile(file));
  }

  /**
   * 评论输入区拖拽释放事件：拖入的图片文件采集上传。
   * @param {DragEvent} event 拖拽事件。
   * @returns {void}
   */
  function handleComposerDrop(event) {
    const imageFiles = Array.from(event.dataTransfer?.files || []).filter(
      (file) => file.type && file.type.startsWith('image/')
    );
    if (!imageFiles.length) return;
    event.preventDefault();
    imageFiles.forEach((file) => uploadCommentImageFile(file));
  }

  /**
   * 移除一张已选评论图片并释放本地预览对象 URL。
   * @param {object} item 缩略条中的图片项。
   * @returns {void}
   */
  function removeCommentImage(item) {
    commentImages.value = commentImages.value.filter((img) => img !== item);
    URL.revokeObjectURL(item.url);
  }

  /**
   * 清空全部已选评论图片（切换为内部评论时调用）。
   * @returns {void}
   */
  function clearCommentImages() {
    commentImages.value.forEach((img) => URL.revokeObjectURL(img.url));
    commentImages.value = [];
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
   * 提取评论的媒体展示列表：统一为 [{ src, isImage }] 结构。
   * 独立媒体消息（message_type=image/file 等）生成单条；
   * post 富文本内嵌媒体（media_content.post_media）生成多条。
   * @param {object} item 评论对象。
   * @returns {Array<{src: string, isImage: boolean}>} 媒体展示列表。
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
    const postMedia = Array.isArray(att.postMedia) && att.postMedia.length
      ? att.postMedia
      : (Array.isArray(parsed.post_media) ? parsed.post_media : []);
    if (postMedia.length) {
      return postMedia
        .map((m, index) => {
          const isImage = Boolean(m?.imageKey || m?.image_key);
          if (!isImage && !m?.fileKey && !m?.file_key) return null;
          return { src: buildTicketCommentMediaUrl(item.id, index), isImage };
        })
        .filter(Boolean);
    }
    if (!['image', 'file', 'media', 'audio'].includes(type)) return [];
    return [{ src: buildTicketCommentMediaUrl(item.id), isImage: type === 'image' }];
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
      for (const file of group.files) {
        if (isImageFile(file)) urls.push(ticketAttachmentSrc(file));
      }
    }
    return urls;
  }

  // === 评论穿插展示：结构化片段 → 占位符+媒体 → legacy 三级回退 ===
  const COMMENT_MEDIA_PLACEHOLDERS = new Set(['[图片]', '[文件]', '[视频]', '[音频]']);

  /**
   * 提取评论的 @人元信息（按出现顺序去重）。
   * 来源：新本地评论 attachments.segments / 入站评论 attachments.content_segments。
   * @param {object} item 评论对象。
   * @returns {Array<{name: string, openId: string}>} @人元信息。
   */
  function commentMentionMeta(item) {
    const att = item?.attachments || {};
    const meta = [];
    const seen = new Set();
    for (const source of [att.segments, att.contentSegments || att.content_segments]) {
      if (!Array.isArray(source)) continue;
      for (const seg of source) {
        if (String(seg?.type || '') !== 'mention') continue;
        const name = String(seg.name || '').trim();
        if (!name || seen.has(name)) continue;
        seen.add(name);
        meta.push({ name, openId: String(seg.openId || '') });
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
              nodes.push({ type: media.isImage ? 'image' : 'file', src: media.src, isImage: Boolean(media.isImage) });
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
    const labels = { file: '下载群消息文件', media: '查看群消息视频', audio: '播放群消息音频' };
    if (labels[type]) return labels[type];
    // post 富文本内嵌文件无独立 message_type，统一给文件文案
    return '查看群消息媒体';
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
   * 提交评论并刷新评论列表。
   * 图片随 attachments.comment_images 提交（上传阶段已换好 image_key）；
   * 允许纯图评论（无文本但有图时放行），内部评论不允许带图。
   * @returns {void}
   */
  function submitComment() {
    if (commentSubmitting.value) return;
    const content = String(commentForm.value.content || '').trim();
    if (commentImages.value.some((img) => !img.imageKey)) {
      proxy.$modal.msgWarning('图片正在上传，请稍候');
      return;
    }
    if (!content && !commentImages.value.length) {
      proxy.$modal.msgWarning('请填写评论内容或添加图片');
      return;
    }
    if (commentForm.value.isInternal && commentImages.value.length) {
      proxy.$modal.msgWarning('内部评论暂不支持图片');
      return;
    }
    const payload = { ...commentForm.value, content };
    // mentions 按正文实际出现的 @姓名 过滤（用户选完又删掉的场景）；与图片合并进 attachments
    const usedMentions = selectedMentions.value.filter((m) => content.includes(`@${m.name}`));
    if (commentImages.value.length || usedMentions.length) {
      payload.attachments = {};
      if (commentImages.value.length) {
        payload.attachments.comment_images = commentImages.value.map((img) => ({ image_key: img.imageKey }));
      }
      if (usedMentions.length) {
        payload.attachments.mentions = usedMentions.map((m) => ({ name: m.name, openId: m.openId }));
      }
    }
    commentSubmitting.value = true;
    addTicketComment(props.ticketId, payload).then(() => {
      proxy.$modal.msgSuccess('评论成功');
      commentForm.value = { content: '', isInternal: false };
      selectedMentions.value = [];
      clearCommentImages();
      return loadComments(true);
    }).then(() => {
      emit('changed');
    }).finally(() => {
      commentSubmitting.value = false;
    });
  }

  // 勾选内部评论时清空已选图片（内部评论语义为仅系统内可见，不支持图片）
  watch(
    () => commentForm.value.isInternal,
    (isInternal) => {
      if (isInternal && commentImages.value.length) {
        clearCommentImages();
        proxy.$modal.msgWarning('内部评论不支持图片，已清空已选图片');
      }
    }
  );

  watch(
    () => props.ticketId,
    () => {
    commentLoaded.value = false;
    commentList.value = [];
    commentForm.value = { content: '', isInternal: false };
    selectedMentions.value = [];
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
</script>

<template>
  <div class="comments-tab">
    <section
      v-if="!readOnly"
      class="comment-composer"
      @paste.capture="handleComposerPaste"
      @dragover.prevent
      @drop.prevent="handleComposerDrop"
    >
      <div class="composer-heading">
        <div>
          <div class="composer-title">发表评论</div>
          <div class="composer-caption">用于工单沟通，不会触发 AI 分析</div>
        </div>
        <el-tag v-if="commentForm.isInternal" size="small" type="warning" effect="plain">内部可见</el-tag>
      </div>
      <el-mention
        v-model="commentForm.content"
        type="textarea"
        :rows="3"
        resize="none"
        maxlength="4000"
        show-word-limit
        placeholder="输入沟通评论；输入 @ 后继续输入可搜索群成员（姓名/拼音/邮箱）并插入 @ 标记，非内部评论会以真实 @ 回帖到工单群话题"
        :disabled="commentSubmitting"
        :options="memberMentionOptions"
        :loading="memberSearchLoading"
        class="comment-input"
        @search="handleMemberMentionSearch"
        @select="handleMentionSelect"
        @keydown.ctrl.enter.prevent="submitComment"
        @keydown.meta.enter.prevent="submitComment"
      />
      <!-- 评论图片条：选择/粘贴/拖拽共用，选图即传飞书；内部评论不支持图片，整条隐藏 -->
      <div v-if="!commentForm.isInternal" class="comment-image-strip">
        <div v-for="(img, idx) in commentImages" :key="img.url" class="comment-image-thumb">
          <el-image
            :src="img.url"
            fit="cover"
            :preview-src-list="commentImages.map((image) => image.url)"
            :initial-index="idx"
            preview-teleported
            :alt="img.name"
          />
          <div v-if="img.uploading" class="comment-image-mask">上传中…</div>
          <!-- 删除按钮常显：上传中也可移除（遮罩 pointer-events:none 不拦截点击） -->
          <el-icon class="comment-image-remove" title="移除图片" @click="removeCommentImage(img)">
            <Close />
          </el-icon>
        </div>
        <el-upload
          class="comment-image-uploader"
          :show-file-list="false"
          :auto-upload="true"
          :http-request="handleUploaderRequest"
          accept=".jpg,.jpeg,.png,.webp,.bmp,.gif"
          multiple
        >
          <el-button icon="Picture" :disabled="commentSubmitting">添加图片</el-button>
        </el-upload>
      </div>
      <div class="comment-composer-footer">
        <el-checkbox v-model="commentForm.isInternal" :disabled="commentSubmitting">
          内部评论
        </el-checkbox>
        <el-button
          v-hasPermi="['ticket:comment:add']"
          type="primary"
          icon="Promotion"
          :loading="commentSubmitting"
          :disabled="commentSubmitting || (!String(commentForm.content || '').trim() && !commentImages.length)"
          @click="submitComment"
        >
          提交评论
        </el-button>
      </div>
    </section>

    <!-- 多维表格附件字段（按来源字段分组）：图片缩略图点击遮罩预览，文件点击直接下载 -->
    <section v-if="ticketAttachmentGroups.length" v-loading="ticketAttachmentsLoading" class="ticket-attachments-panel">
      <div class="comment-list-heading">
        <span>工单附件</span>
        <span class="comment-count">{{ ticketAttachmentGroups.reduce((n, g) => n + g.files.length, 0) }} 个</span>
      </div>
      <div v-for="group in ticketAttachmentGroups" :key="group.fieldLabel" class="attachment-group">
        <div class="attachment-group-label">{{ group.fieldLabel }}</div>
        <div class="attachment-group-files">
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
        <span>评论记录</span>
        <span class="comment-count">{{ commentList.length }} 条</span>
      </div>
      <el-empty v-if="!commentList.length" description="暂无评论" />
      <div v-else class="comment-list">
        <article v-for="item in commentList" :key="item.id" class="comment-item">
          <div class="comment-meta">
            <strong>{{ item.userName || '-' }}</strong>
            <el-tag v-if="item.isInternal" size="small" type="warning" effect="plain">内部</el-tag>
            <el-tag v-if="isL1ResponseComment(item)" size="small" type="success" effect="plain">一线回复</el-tag>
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
                alt="评论图片"
              />
              <a v-else-if="node.type === 'file'" class="comment-media-link" :href="node.src" :download="true">
                <el-icon><Document /></el-icon>
                查看群消息文件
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
                alt="群消息图片"
              />
              <!-- 文件类媒体：点击直接下载 -->
              <a
                v-else
                class="comment-media-link"
                :href="media.src"
                :download="true"
              >
                <el-icon><Document /></el-icon>
                {{ mediaDisplayName(item) }}{{ commentMediaItems(item).length > 1 ? ` ${mediaIdx + 1}` : '' }}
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

  .comment-input {
    margin-top: 10px;
  }

  .comment-input :deep(.el-textarea__inner) {
    padding: 8px 10px;
    border-color: #dcdfe6;
    line-height: 1.6;
  }

  .comment-composer-footer {
    justify-content: space-between;
    gap: 12px;
    margin-top: 8px;
  }

  /* 评论图片条：缩略图 + 添加图片按钮（选择/粘贴/拖拽共用） */
  .comment-image-strip {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    margin-top: 8px;
  }

  .comment-image-thumb {
    position: relative;
    width: 72px;
    height: 72px;
    overflow: hidden;
    border: 1px solid #e4e7ed;
    border-radius: 6px;
  }

  .comment-image-thumb .el-image {
    display: block;
    width: 100%;
    height: 100%;
    cursor: zoom-in;
  }

  .comment-image-mask {
    position: absolute;
    inset: 0;
    display: flex;
    align-items: center;
    justify-content: center;
    color: #fff;
    font-size: 12px;
    background: rgba(0, 0, 0, 0.45);
    /* 上传中不拦截点击：点击缩略图仍可预览（删除按钮在其上层，不受影响） */
    pointer-events: none;
  }

  .comment-image-remove {
    position: absolute;
    top: 2px;
    right: 2px;
    padding: 2px;
    color: #fff;
    font-size: 14px;
    background: rgba(0, 0, 0, 0.5);
    border-radius: 50%;
    cursor: pointer;
  }

  .comment-image-uploader {
    display: inline-flex;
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
    width: 160px;
    max-width: 100%;
    height: 110px;
    margin: 2px 4px;
    vertical-align: middle;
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
