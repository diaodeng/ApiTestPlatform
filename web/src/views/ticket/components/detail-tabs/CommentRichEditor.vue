<template>
  <div class="comment-rich-editor" :class="{ 'is-disabled': disabled }">
    <div v-if="!internal" class="editor-toolbar">
      <button type="button" class="editor-tool-btn" :disabled="disabled || imageCount >= maxImages" @click="triggerFileSelect">
        <el-icon><Picture /></el-icon>
        {{ $t('ticketMain.editor.addImage') }}
      </button>
      <button type="button" class="editor-tool-btn" :disabled="disabled || files.length >= maxFiles" @click="triggerFileAttachmentSelect">
        <el-icon><Paperclip /></el-icon>
        {{ $t('ticketMain.editor.addFile') }}
      </button>
      <span class="editor-toolbar-tip">{{ $t('ticketMain.editor.toolbarTip', { images: maxImages, files: maxFiles }) }}</span>
    </div>
    <div class="editor-body">
      <editor-content :editor="editor" class="editor-content-host" />
      <span v-if="showPlaceholder" class="editor-placeholder">{{ placeholder }}</span>
    </div>
    <!-- 文件附件区：文件不能与正文/图片合并为一条消息（飞书 post 不支持 file 元素），发送时拆分为独立文件消息 -->
    <div v-if="files.length" class="editor-file-attachments">
      <div v-for="(item, idx) in files" :key="item.fileKey || item.previewId" class="editor-file-chip" :class="{ 'is-uploading': item.uploading }">
        <el-icon class="editor-file-chip-icon"><Document /></el-icon>
        <span class="editor-file-chip-name" :title="item.fileName">{{ item.fileName }}</span>
        <span v-if="item.uploading" class="editor-file-chip-status">{{ $t('ticketMain.editor.uploading') }}</span>
        <span v-else-if="hasMixedContent" class="editor-file-chip-status is-mixed">{{ $t('ticketMain.editor.willSplit') }}</span>
        <button type="button" class="editor-file-chip-remove" :disabled="disabled" @click="removeFile(idx)">×</button>
      </div>
    </div>
    <input ref="fileInputRef" type="file" accept=".jpg,.jpeg,.png,.webp,.bmp,.gif" multiple hidden @change="handleFileInputChange" />
    <input ref="fileAttachmentInputRef" type="file" multiple hidden @change="handleFileAttachmentInputChange" />
  </div>
</template>

<script setup name="CommentRichEditor">
  import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue';
  import { Editor, EditorContent } from '@tiptap/vue-3';
  import StarterKit from '@tiptap/starter-kit';
  import Mention from '@tiptap/extension-mention';
  import { Node } from '@tiptap/core';
  import { ElMessage, ElMessageBox } from 'element-plus';
  import { Document, Paperclip, Picture } from '@element-plus/icons-vue';
  import { useI18n } from 'vue-i18n';
  import { uploadTicketCommentFile, uploadTicketCommentImage } from '@/api/ticket/ticket';
  import { searchTicketGroupMembers } from '@/api/ticket/sync';

  const { t } = useI18n();

  const props = defineProps({
    // 内部评论：不支持图片（隐藏插图入口，已有图片由父组件调用 removeImages 清除）
    internal: { type: Boolean, default: false },
    disabled: { type: Boolean, default: false },
    placeholder: { type: String, default: '' },
    maxImages: { type: Number, default: 9 },
    maxFiles: { type: Number, default: 9 },
    maxLength: { type: Number, default: 4000 },
    // 工单 ID：传给群成员搜索接口解析锚点群，@ 候选展示"不在本群"标识（可选）
    ticketId: { type: [Number, String], default: undefined },
  });
  const emit = defineEmits(['submit', 'state-change']);

  const MAX_IMAGE_BYTES = 10 * 1024 * 1024;
  // 与后端 TicketCommentFileService.MAX_FILE_BYTES 对齐：本地先拦截，避免超限/不支持文件白传飞书
  const MAX_FILE_BYTES = 30 * 1024 * 1024;
  const editor = shallowRef(null);
  const fileInputRef = ref(null);
  const fileAttachmentInputRef = ref(null);
  const isEmpty = ref(true);
  const imageCount = ref(0);
  const uploadingCount = ref(0);
  const textLength = ref(0);
  // 文件附件列表：[{fileKey, fileName, fileType, uploading, previewId}]，
  // 与正文/图片分离承载（飞书 post 富文本不支持 file 元素，发送时拆分独立消息）
  const files = ref([]);
  // 编辑器内图片节点引用的本地预览地址（节点删除/清空时统一回收，避免 objectURL 泄漏）
  const activePreviews = new Set();
  let filePreviewSeq = 0;
  let mentionSearchTimer = null;

  const showPlaceholder = computed(() => isEmpty.value && !props.disabled);
  // 混排判定：有文件且（有正文文本/图片/@）→ 发送时拆分为多条消息，附件芯片持续提示
  const hasMixedContent = computed(
    () => files.value.length > 0 && (!isEmpty.value || imageCount.value > 0)
  );

  // ===== 自定义图片节点：块级、独立成行（与列表展示、飞书回帖的"图文换行"形态一致），
  // 携带飞书 imageKey 与本地预览地址，上传完成原位回填 =====
  const CommentImage = Node.create({
    name: 'commentImage',
    inline: false,
    group: 'block',
    atom: true,
    draggable: true,
    addAttributes() {
      return {
        imageKey: { default: '' },
        preview: { default: '' },
        uploading: { default: false },
      };
    },
    parseHTML() {
      return [{ tag: 'img[data-comment-image]' }];
    },
    renderHTML({ node }) {
      return [
        'img',
        {
          src: node.attrs.preview,
          'data-comment-image': node.attrs.imageKey,
          class: `editor-comment-image${node.attrs.uploading ? ' is-uploading' : ''}`,
        },
      ];
    },
  });

  // ===== @人联想：数据源同群成员缓存搜索（含 openId），普通 DOM 弹层 =====
  function createMentionSuggestion() {
    let popup = null;
    let currentProps = null;
    // onKeyDown 回调收到的 props 只有 {view, event, range}（@tiptap/suggestion 约定），
    // 不含 command；command 仅在 onStart/onUpdate 的 props 里，须缓存供 Enter 选中使用
    // （2026-11-02 用户实锤：回车选中 @ 人从未生效，props.command undefined 抛 TypeError
    //  中断事件链，弹层不关、mention 不插入，只能鼠标点选）
    let currentCommand = null;
    let items = [];
    let selectedIndex = 0;

    const closePopup = () => {
      if (popup) {
        popup.remove();
        popup = null;
      }
      currentProps = null;
      currentCommand = null;
      items = [];
      selectedIndex = 0;
    };
    const renderItems = () => {
      if (!popup) return;
      popup.innerHTML = '';
      if (!items.length) {
        const empty = document.createElement('div');
        empty.className = 'tc-mention-popup-empty';
        empty.textContent = currentProps && String(currentProps.query || '').trim() ? t('ticketMain.editor.noMemberMatch') : t('ticketMain.editor.searchMemberHint');
        popup.appendChild(empty);
        return;
      }
      items.forEach((item, idx) => {
        const item_el = document.createElement('div');
        item_el.className = `tc-mention-popup-item${idx === selectedIndex ? ' is-active' : ''}`;
        // 列表展示"姓名（邮箱）"便于同名区分；插入正文的仍是 @姓名（label）
        // inAnchorChat=false 附加"不在本群"提示：该人不在工单锚点群，@ 了群内无红点提醒
        let text = item.display || item.label;
        if (item.inAnchorChat === false) {
          text += `　${t('ticketMain.editor.notInGroup')}`;
        }
        item_el.textContent = text;
        item_el.addEventListener('mousedown', (event) => {
          // mousedown 避免 blur 先于 click 触发导致联想中断
          event.preventDefault();
          currentProps.command(item);
        });
        popup.appendChild(item_el);
      });
    };
    return {
      char: '@',
      // 任意字符前的 @ 都唤起联想（默认仅空白符前触发，"文字后紧跟@"不生效）；与 App 端行为一致
      allowedPrefixes: null,
      items: async ({ query }) => {
        const keyword = String(query || '').trim();
        if (!keyword) return [];
        if (mentionSearchTimer) clearTimeout(mentionSearchTimer);
        return await new Promise((resolve) => {
          mentionSearchTimer = setTimeout(async () => {
            try {
              const params = { keyword, limit: 20 };
              if (props.ticketId !== undefined && props.ticketId !== null && props.ticketId !== '') {
                params.ticketId = props.ticketId;
              }
              const response = await searchTicketGroupMembers(params);
              const rows = (response.data && response.data.rows) || [];
              resolve(
                rows
                  .map((row) => ({
                    id: String(row.openId || ''),
                    label: String(row.name || ''),
                    email: String(row.email || ''),
                    display: String(row.name || '') + (row.email ? `（${row.email}）` : ''),
                    inAnchorChat: typeof row.inAnchorChat === 'boolean' ? row.inAnchorChat : undefined,
                  }))
                  .filter((item) => item.id && item.label)
              );
            } catch (e) {
              resolve([]);
            }
          }, 300);
        });
      },
      render: () => ({
        onStart: (props) => {
          currentProps = props;
          currentCommand = props.command || null;
          items = props.items || [];
          popup = document.createElement('div');
          popup.className = 'tc-mention-popup';
          document.body.appendChild(popup);
          const rect = props.clientRect ? props.clientRect() : null;
          if (rect) {
            popup.style.left = `${rect.left}px`;
            popup.style.top = `${rect.bottom + 4}px`;
          }
          renderItems();
        },
        onUpdate: (props) => {
          currentProps = props;
          currentCommand = props.command || null;
          items = props.items || [];
          selectedIndex = 0;
          const rect = props.clientRect ? props.clientRect() : null;
          if (popup && rect) {
            popup.style.left = `${rect.left}px`;
            popup.style.top = `${rect.bottom + 4}px`;
          }
          renderItems();
        },
        onKeyDown: (props) => {
          // IME 组合期（拼音候选未确认）按键不参与 @ 联想导航：
          // 此时回车是"确认拼音"（标准输入法行为），若被联想消费会把半截拼音
          // 直接变成 @人（2026-11-02 用户实锤）；event.isComposing 由
          // prosemirror-view 原生事件透传，组合期统一放行给输入法
          if (props.event.isComposing || props.event.keyCode === 229) {
            return false;
          }
          if (props.event.key === 'ArrowDown' && items.length) {
            selectedIndex = (selectedIndex + 1) % items.length;
            renderItems();
            return true;
          }
          if (props.event.key === 'ArrowUp' && items.length) {
            selectedIndex = (selectedIndex - 1 + items.length) % items.length;
            renderItems();
            return true;
          }
          if (props.event.key === 'Enter' && items.length) {
            if (currentCommand) {
              currentCommand(items[selectedIndex]);
              return true;
            }
            return false;
          }
          if (props.event.key === 'Escape') {
            // 删除 @查询串并关闭弹层（标准做法：deleteRange 后联想自动 Exit）
            props.editor.chain().focus().deleteRange(props.range).run();
            closePopup();
            return true;
          }
          return false;
        },
        onExit: () => closePopup(),
      }),
    };
  }

  const emitState = () => {
    const result = serialize();
    isEmpty.value = result.isEmpty;
    imageCount.value = result.imageKeys.length;
    uploadingCount.value = result.uploadingCount;
    textLength.value = result.textLength;
    emit('state-change', {
      isEmpty: result.isEmpty,
      uploadingCount: result.uploadingCount,
      textLength: result.textLength,
      imageCount: result.imageKeys.length,
      fileCount: files.value.length,
      fileUploadingCount: files.value.filter((item) => item.uploading).length,
      hasFileMixed: files.value.length > 0 && (!result.isEmpty || result.imageKeys.length > 0),
    });
  };

  /**
   * 序列化编辑器文档为结构化数据（发布提交用）。
   * 段落间以换行连接；mention 序列化为 "@姓名"、图片序列化为 "[图片]" 占位，
   * 与后端 segments 位置感知构建约定一致。
   * @returns {object} { segments, content, imageKeys, mentions, uploadingCount, textLength, isEmpty }
   */
  function serialize() {
    const segments = [];
    let content = '';
    const imageKeys = [];
    const mentions = [];
    let uploadingCount = 0;
    if (!editor.value) {
      return { segments, content, imageKeys, mentions, uploadingCount, textLength: 0, isEmpty: true };
    }
    editor.value.state.doc.forEach((node, offset, index) => {
      if (node.type.name === 'commentImage') {
        const key = String(node.attrs.imageKey || '');
        if (!key) {
          uploadingCount += 1;
        } else {
          segments.push({ type: 'image', imageKey: key });
          content += '[图片]';
          imageKeys.push(key);
        }
      } else if (node.type.name === 'paragraph') {
        node.forEach((inline) => {
          if (inline.isText && inline.text) {
            segments.push({ type: 'text', text: inline.text });
            content += inline.text;
          } else if (inline.type.name === 'mention') {
            const name = String(inline.attrs.label || '');
            const openId = String(inline.attrs.id || '');
            if (!name || !openId) return;
            segments.push({ type: 'mention', text: `@${name}`, name, openId });
            content += `@${name}`;
            mentions.push({ name, openId });
          } else if (inline.type.name === 'commentImage') {
            const key = String(inline.attrs.imageKey || '');
            if (!key) {
              uploadingCount += 1;
              return;
            }
            segments.push({ type: 'image', imageKey: key });
            content += '[图片]';
            imageKeys.push(key);
          }
        });
      }
      // 块与块之间补换行（最后一块由下方去尾处理）
      if (index < editor.value.state.doc.childCount - 1) {
        segments.push({ type: 'text', text: '\n' });
        content += '\n';
      }
    });
    // 去掉末尾多余换行；空文本片段剔除
    while (segments.length && segments[segments.length - 1].text === '\n') {
      segments.pop();
      content = content.replace(/\n$/, '');
    }
    const cleaned = segments.filter((seg) => seg.type !== 'text' || seg.text !== '');
    const trimmedContent = content.replace(/^\n+/, '').replace(/\n+$/, '');
    const commentFiles = files.value
      .filter((item) => item.fileKey)
      .map((item) => ({ fileKey: item.fileKey, fileName: item.fileName, fileType: item.fileType || 'stream' }));
    return {
      segments: cleaned,
      content: trimmedContent,
      imageKeys,
      mentions,
      commentFiles,
      uploadingCount,
      textLength: trimmedContent.length,
      isEmpty: !trimmedContent.trim() && imageKeys.length === 0 && commentFiles.length === 0,
    };
  }

  /** 遍历文档定位首个匹配预览地址的图片节点并执行操作（更新/删除）。 */
  function mutateImageNode(preview, mutate) {
    if (!editor.value) return false;
    let done = false;
    const state = editor.value.state;
    const targets = [];
    state.doc.descendants((node, pos) => {
      if (done) return false;
      if (node.type.name === 'commentImage' && node.attrs.preview === preview) {
        targets.push({ node, pos });
        done = true;
        return false;
      }
      return true;
    });
    if (!targets.length) return false;
    const { node, pos } = targets[0];
    mutate(node, pos);
    return true;
  }

  function updateImageNode(preview, attrs) {
    mutateImageNode(preview, (node, pos) => {
      editor.value.view.dispatch(editor.value.state.tr.setNodeMarkup(pos, undefined, { ...node.attrs, ...attrs }));
    });
  }

  function removeImageNode(preview) {
    mutateImageNode(preview, (node, pos) => {
      editor.value.view.dispatch(editor.value.state.tr.delete(pos, pos + node.nodeSize));
      if (activePreviews.has(preview)) {
        URL.revokeObjectURL(preview);
        activePreviews.delete(preview);
      }
    });
  }

  function revokeAllPreviews() {
    activePreviews.forEach((preview) => URL.revokeObjectURL(preview));
    activePreviews.clear();
  }

  /**
   * 插入并上传一张图片：节点先以本地预览占位（上传中），成功后原位回填 imageKey，
   * 失败自动删除节点（request 层已有错误提示，这里静默清理避免重复弹窗）。
   * @param {File|Blob} file 图片文件。
   * @returns {Promise<void>}
   */
  async function insertImageFile(file) {
    if (!file || !editor.value) return;
    if (props.internal) {
      ElMessage.warning(t('ticketMain.editor.msgInternalNoImage'));
      return;
    }
    if (imageCount.value >= props.maxImages) {
      ElMessage.warning(t('ticketMain.editor.msgImageLimit', { n: props.maxImages }));
      return;
    }
    if (!String(file.type || '').startsWith('image/')) {
      ElMessage.warning(t('ticketMain.editor.msgImageFormat'));
      return;
    }
    if (Number(file.size || 0) > MAX_IMAGE_BYTES) {
      ElMessage.warning(t('ticketMain.editor.msgImageTooLarge'));
      return;
    }
    const preview = URL.createObjectURL(file);
    activePreviews.add(preview);
    editor.value.chain().focus().insertContent({ type: 'commentImage', attrs: { imageKey: '', preview, uploading: true } }).run();
    emitState();
    try {
      const response = await uploadTicketCommentImage(file);
      const imageKey = String(response.data?.imageKey || '');
      if (!imageKey) throw new Error(t('ticketMain.editor.msgMissingImageKey'));
      updateImageNode(preview, { imageKey, uploading: false });
    } catch (e) {
      removeImageNode(preview);
    }
    emitState();
  }

  function triggerFileSelect() {
    if (fileInputRef.value) fileInputRef.value.click();
  }

  function handleFileInputChange(event) {
    const files = Array.from(event.target?.files || []);
    files.forEach((file) => insertImageFile(file));
    event.target.value = '';
  }

  // ===== 文件附件：类型/大小前端预校验通过后才上传（避免不支持文件白传飞书）；
  // 与正文/图片混排时先确认（文件不能合并进 post 富文本，发送将拆分多条消息） =====

  function triggerFileAttachmentSelect() {
    if (fileAttachmentInputRef.value) fileAttachmentInputRef.value.click();
  }

  function handleFileAttachmentInputChange(event) {
    const selected = Array.from(event.target?.files || []);
    event.target.value = '';
    if (!selected.length) return;
    if (props.internal) {
      ElMessage.warning(t('ticketMain.editor.msgInternalNoFile'));
      return;
    }
    const remain = props.maxFiles - files.value.length;
    if (selected.length > remain) {
      ElMessage.warning(t('ticketMain.editor.msgFileLimit', { n: props.maxFiles }));
    }
    selected.slice(0, Math.max(remain, 0)).forEach((file) => insertCommentFile(file));
  }

  /**
   * 添加一个文件附件：先本地预校验名称与大小（不支持的文件不上传），混排时先确认，
   * 再上传飞书换 file_key，成功后回填；失败从附件区移除（request 层已有错误提示）。
   * @param {File} file 任意类型文件。
   * @returns {Promise<void>}
   */
  async function insertCommentFile(file) {
    if (!file) return;
    const fileName = String(file.name || '').trim();
    if (!fileName || fileName.startsWith('.')) {
      ElMessage.warning(t('ticketMain.editor.msgFileNameEmpty'));
      return;
    }
    if (Number(file.size || 0) > MAX_FILE_BYTES) {
      ElMessage.warning(t('ticketMain.editor.msgFileTooLarge', { name: fileName }));
      return;
    }
    // 混排确认：文件无法与文字/图片合并为一条消息，发送时将拆分为多条（用户确认或取消，
    // 取消则不上传，避免已传 file_key 后放弃造成无用存储）
    if (hasMixedContent.value) {
      try {
        await ElMessageBox.confirm(
        t('ticketMain.editor.confirmSplitFile', { name: fileName }),
        t('ticketMain.editor.splitFileTitle'),
        { confirmButtonText: t('ticketMain.editor.keepAdding'), cancelButtonText: t('ticketMain.common.cancel'), type: 'warning' }
        );
      } catch (e) {
        return;
      }
    }
    const previewId = `file_local_${Date.now()}_${filePreviewSeq}`;
    filePreviewSeq += 1;
    files.value.push({ fileKey: '', fileName, fileType: '', uploading: true, previewId });
    emitState();
    try {
      const response = await uploadTicketCommentFile(file);
      const fileKey = String(response.data?.fileKey || '');
      const fileType = String(response.data?.fileType || 'stream');
      if (!fileKey) throw new Error(t('ticketMain.editor.msgMissingFileKey'));
      const target = files.value.find((item) => item.previewId === previewId);
      if (target) {
        target.fileKey = fileKey;
        target.fileType = fileType;
        target.uploading = false;
      }
    } catch (e) {
      files.value = files.value.filter((item) => item.previewId !== previewId);
    }
    emitState();
  }

  /** 移除一个文件附件（已上传的 file_key 不作废，飞书侧无成本）。 */
  function removeFile(index) {
    files.value.splice(index, 1);
    emitState();
  }

  /**
   * 粘贴/拖拽的剪贴板文件处理：
   * 1) 非图片文件（csv/word/excel 等，来自资源管理器复制文件）→ 进附件链路，文件优先于文本；
   * 2) 纯图片无文本 → 插入正文图片（截图粘贴主场景；Word/网页富文本复制夹带的位图
   *    因随文本一起出现，不采集，防误传）。
   * @param {DataTransfer} dataTransfer 剪贴板/拖拽数据。
   * @param {Event} event 原生事件。
   * @returns {boolean} 是否已接管（true 阻止编辑器默认行为）。
   */
  function handleClipboardFiles(dataTransfer, event) {
    const allFiles = Array.from(dataTransfer?.files || []);
    const imageFiles = allFiles.filter((file) => file.type && file.type.startsWith('image/'));
    const otherFiles = allFiles.filter((file) => !(file.type && file.type.startsWith('image/')));
    if (!imageFiles.length && !otherFiles.length) return false;
    if (otherFiles.length) {
      // 非图片文件走附件链路：与文件选择入口保持一致（内部评论不支持、数量上限、混排确认都在 insertCommentFile/入口层处理）
      if (props.internal) {
        ElMessage.warning(t('ticketMain.editor.msgInternalNoFile'));
        return false;
      }
      const remain = props.maxFiles - files.value.length;
      if (otherFiles.length > remain) {
        ElMessage.warning(t('ticketMain.editor.msgFileLimit', { n: props.maxFiles }));
      }
      event.preventDefault();
      otherFiles.slice(0, Math.max(remain, 0)).forEach((file) => insertCommentFile(file));
      return true;
    }
    const text = String(dataTransfer?.getData?.('text/plain') || '').trim();
    if (text) return false;
    event.preventDefault();
    imageFiles.forEach((file) => insertImageFile(file));
    return true;
  }

  onMounted(() => {
    editor.value = new Editor({
      content: '',
      editable: !props.disabled,
      extensions: [
        // 仅保留段落/文本/撤销重做：评论不需要标题、列表、加粗等富文本标记
        StarterKit.configure({
          heading: false,
          bold: false,
          italic: false,
          strike: false,
          code: false,
          codeBlock: false,
          blockquote: false,
          bulletList: false,
          orderedList: false,
          listItem: false,
          horizontalRule: false,
          hardBreak: false,
        }),
        CommentImage,
        Mention.configure({
          HTMLAttributes: { class: 'editor-mention' },
          suggestion: createMentionSuggestion(),
        }),
      ],
      editorProps: {
        attributes: { class: 'ticket-comment-prosemirror' },
        handlePaste: (view, event) => handleClipboardFiles(event.clipboardData, event),
        handleDrop: (view, event, slice, moved) => {
          if (moved) return false;
          return handleClipboardFiles(event.dataTransfer, event);
        },
        handleKeyDown: (view, event) => {
          if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
            event.preventDefault();
            emit('submit');
            return true;
          }
          return false;
        },
      },
      onUpdate: () => emitState(),
    });
    emitState();
  });

  onBeforeUnmount(() => {
    if (mentionSearchTimer) clearTimeout(mentionSearchTimer);
    if (editor.value) {
      editor.value.destroy();
      editor.value = null;
    }
    revokeAllPreviews();
  });

  watch(
    () => props.disabled,
    (disabled) => {
      if (editor.value) editor.value.setEditable(!disabled);
    }
  );

  /** 清空编辑器内容（评论成功/切换工单时调用）。 */
  function clear() {
    if (editor.value) {
      editor.value.commands.clearContent(true);
      revokeAllPreviews();
      files.value = [];
      emitState();
    }
  }

  /** 移除全部图片节点与文件附件（勾选内部评论时调用，内部评论不支持图片与文件）。 */
  function removeImages() {
    if (!editor.value) return;
    const previews = [];
    editor.value.state.doc.descendants((node) => {
      if (node.type.name === 'commentImage' && node.attrs.preview) previews.push(node.attrs.preview);
      return true;
    });
    previews.forEach((preview) => removeImageNode(preview));
    if (files.value.length) {
      files.value = [];
      ElMessage.warning(t('ticketMain.editor.msgFileRemovedInternal'));
    }
    emitState();
  }

  function focus() {
    if (editor.value) editor.value.commands.focus();
  }

  /**
   * 在光标位置插入纯文本（按换行拆分为多个段落，供建议回复草稿注入）。
   * 编辑器未初始化时静默忽略；插入后刷新序列化状态。
   * @param {string} text 待插入的纯文本（可含换行）
   * @returns {void}
   */
  function insertTextAtCursor(text) {
    if (!editor.value) return;
    const content = String(text || '').replace(/\r\n/g, '\n').trim();
    if (!content) return;
    const paragraphs = content
      .split('\n')
      .map((line) => line.trim())
      .filter((line) => line.length > 0)
      .map((line) => ({ type: 'paragraph', content: [{ type: 'text', text: line }] }));
    if (!paragraphs.length) return;
    editor.value.chain().focus().insertContent(paragraphs).run();
    emitState();
  }

  defineExpose({ serialize, clear, removeImages, focus, insertTextAtCursor });
</script>

<style scoped>
  .comment-rich-editor {
    border: 1px solid #dcdfe6;
    border-radius: 6px;
    background: #ffffff;
  }

  .comment-rich-editor:focus-within {
    border-color: #409eff;
  }

  .comment-rich-editor.is-disabled {
    background: #f5f7fa;
    cursor: not-allowed;
  }

  .editor-toolbar {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 6px 10px;
    border-bottom: 1px solid #f0f2f5;
  }

  .editor-tool-btn {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 4px 10px;
    color: #606266;
    font-size: 12px;
    background: #f5f7fa;
    border: 1px solid #e4e7ed;
    border-radius: 4px;
    cursor: pointer;
  }

  .editor-tool-btn:hover:not(:disabled) {
    color: #409eff;
    border-color: #c6e2ff;
    background: #f0f7ff;
  }

  .editor-tool-btn:disabled {
    cursor: not-allowed;
    opacity: 0.6;
  }

  .editor-toolbar-tip {
    color: #a8abb2;
    font-size: 12px;
  }

  .editor-body {
    position: relative;
  }

  .editor-content-host :deep(.ticket-comment-prosemirror) {
    min-height: 84px;
    max-height: 260px;
    overflow-y: auto;
    padding: 8px 10px;
    font-size: 14px;
    line-height: 1.65;
    color: #303133;
    outline: none;
    word-break: break-word;
  }

  .editor-content-host :deep(.ticket-comment-prosemirror p) {
    margin: 0 0 4px;
  }

  .editor-content-host :deep(.ticket-comment-prosemirror p:last-child) {
    margin-bottom: 0;
  }

  .editor-content-host :deep(.editor-mention) {
    padding: 0 3px;
    color: #409eff;
    background: #f0f7ff;
    border-radius: 3px;
  }

  .editor-content-host :deep(.editor-comment-image) {
    display: block;
    max-width: 240px;
    max-height: 160px;
    margin: 4px 0;
    border: 1px solid #e4e7ed;
    border-radius: 6px;
  }

  .editor-content-host :deep(.editor-comment-image.is-uploading) {
    opacity: 0.5;
  }

  .editor-placeholder {
    position: absolute;
    top: 8px;
    left: 10px;
    color: #a8abb2;
    font-size: 14px;
    pointer-events: none;
  }

  /* 文件附件区：文件芯片（图标+文件名+状态+移除），与正文分离承载 */
  .editor-file-attachments {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    padding: 6px 10px;
    border-top: 1px solid #f0f2f5;
  }

  .editor-file-chip {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    max-width: 260px;
    padding: 3px 8px;
    font-size: 12px;
    color: #606266;
    background: #f5f7fa;
    border: 1px solid #e4e7ed;
    border-radius: 4px;
  }

  .editor-file-chip.is-uploading {
    opacity: 0.6;
  }

  .editor-file-chip-icon {
    color: #909399;
    flex-shrink: 0;
  }

  .editor-file-chip-name {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .editor-file-chip-status {
    color: #a8abb2;
    flex-shrink: 0;
  }

  .editor-file-chip-status.is-mixed {
    color: #e6a23c;
  }

  .editor-file-chip-remove {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 16px;
    height: 16px;
    padding: 0;
    color: #909399;
    font-size: 14px;
    line-height: 1;
    background: transparent;
    border: none;
    border-radius: 3px;
    cursor: pointer;
    flex-shrink: 0;
  }

  .editor-file-chip-remove:hover {
    color: #f56c6c;
    background: #fef0f0;
  }
</style>

<style>
  /* @人联想弹层：渲染在 body 下的普通 DOM，不能用 scoped */
  .tc-mention-popup {
    position: fixed;
    z-index: 3000;
    min-width: 240px;
    max-width: 400px;
    max-height: 240px;
    overflow-y: auto;
    background: #ffffff;
    border: 1px solid #e4e7ed;
    border-radius: 6px;
    box-shadow: 0 4px 12px rgba(0, 0, 0, 0.12);
  }

  .tc-mention-popup-item {
    padding: 6px 12px;
    color: #303133;
    font-size: 13px;
    cursor: pointer;
  }

  .tc-mention-popup-item:hover,
  .tc-mention-popup-item.is-active {
    color: #409eff;
    background: #f0f7ff;
  }

  .tc-mention-popup-empty {
    padding: 10px 12px;
    color: #a8abb2;
    font-size: 13px;
  }
</style>
