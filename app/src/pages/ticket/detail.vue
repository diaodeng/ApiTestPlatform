<template>
  <view class="detail-page">
    <!-- 骨架加载态 -->
    <view v-if="loading && !ticket" class="loading-box">
      <text class="loading-text">加载中…</text>
    </view>

    <template v-if="ticket">
      <!-- 基本信息卡片 -->
      <view class="section-card">
        <view class="card-top">
          <text class="ticket-no" selectable>{{ ticket.ticketNo }}</text>
          <view class="status-tag" :class="`tag-${statusColorType(ticket.status)}`">
            <text>{{ statusLabel(ticket.status) }}</text>
          </view>
        </view>
        <text class="ticket-title" selectable>{{ ticket.title }}</text>
        <view class="info-grid">
          <view class="info-item">
            <text class="info-label">内部优先级</text>
            <text class="info-value" :style="{ color: priorityColor(ticket.internalPriority) }">
              {{ ticket.internalPriority || '-' }}
            </text>
          </view>
          <view class="info-item">
            <text class="info-label">当前处理人</text>
            <text class="info-value">{{ ticket.currentAssigneeName || '未分配' }}</text>
          </view>
          <view class="info-item">
            <text class="info-label">模块</text>
            <text class="info-value">{{ ticket.moduleName || '-' }}</text>
          </view>
          <view class="info-item">
            <text class="info-label">商家</text>
            <text class="info-value">{{ ticket.merchantName || '-' }}</text>
          </view>
          <view class="info-item">
            <text class="info-label">提单人</text>
            <text class="info-value">{{ ticket.reporterName || '-' }}</text>
          </view>
          <view class="info-item">
            <text class="info-label">提交时间</text>
            <text class="info-value">{{ formatTime(ticket.submitTime) }}</text>
          </view>
        </view>
        <!-- 全部字段入口：打开字段查看弹层（summary 全量字段分组展示，不影响常显内容） -->
        <view class="info-more-btn" @click="fieldViewerVisible = true">
          <text>查看全部字段</text>
          <text class="info-more-arrow">▸</text>
        </view>
      </view>

      <!-- 描述卡片：原文/译文双 Tab + 翻译按钮 + 可收起 -->
      <view class="section-card">
        <view class="desc-head">
          <view class="desc-tabs">
            <view
              class="desc-tab"
              :class="{ active: descTab === 'original' }"
              @click="descTab = 'original'"
            >
              <text>原文</text>
            </view>
            <view
              class="desc-tab"
              :class="{ active: descTab === 'translation' }"
              @click="descTab = 'translation'"
            >
              <text>译文{{ aiTranslationText ? '' : '（无）' }}</text>
            </view>
          </view>
          <view class="desc-actions">
            <text
              v-if="externalTicketUrl"
              class="desc-action-btn"
              @click="openExternalTicket"
            >飞书详情</text>
            <text class="desc-action-btn" :class="{ translating: translating }" @click="handleTranslate">
              {{ translating ? '翻译中…' : '翻译' }}
            </text>
            <text class="desc-action-btn" @click="copyDescription">复制</text>
            <text class="desc-action-btn" @click="descCollapsed = !descCollapsed">
              {{ descCollapsed ? '展开' : '收起' }}
            </text>
          </view>
        </view>
        <text v-if="!descCollapsed" class="desc-text" selectable>
          {{ descTab === 'original' ? (ticket.description || '（无描述）') : (aiTranslationText || '暂无译文，点击右上角“翻译”生成') }}
        </text>
        <text v-else class="desc-collapsed-tip">内容已收起</text>
      </view>

      <!-- Tab：评论 / 协同消息 / 日志拉取 / AI分析 -->
      <view class="tab-bar">
        <view
          v-for="tab in tabs"
          :key="tab.key"
          class="tab-item"
          :class="{ active: activeTab === tab.key }"
          @click="switchTab(tab.key)"
        >
          <text>{{ tab.label }}</text>
        </view>
      </view>

      <!-- 评论 Tab -->
      <view v-if="activeTab === 'comments'" class="tab-content">
        <!-- 工单附件（多维表格附件字段，按来源字段分组；图片点击预览可滑动切换，文件点击下载） -->
        <view v-if="ticketAttachmentGroups.length" class="ticket-attachments-panel">
          <view class="panel-heading">
            <text class="panel-heading-text">工单附件</text>
            <text class="panel-heading-count">{{ ticketAttachmentGroups.reduce((n, g) => n + g.files.length, 0) }} 个</text>
          </view>
          <view v-for="group in ticketAttachmentGroups" :key="group.fieldLabel" class="attachment-group">
            <text class="attachment-group-label">{{ group.fieldLabel }}</text>
            <view class="attachment-group-files">
              <template v-for="file in group.files" :key="file.fileToken">
                <image
                  v-if="isImageFile(file)"
                  class="attachment-file-image"
                  :src="buildTicketAttachmentUrl(ticketId, file.fileToken)"
                  mode="aspectFill"
                  @click="previewAttachmentImage(file)"
                />
                <view v-else class="attachment-file-link" @click="openMediaUrl(buildTicketAttachmentUrl(ticketId, file.fileToken), file.name)">
                  <text class="attachment-file-icon">📄</text>
                  <text class="attachment-file-name">{{ file.name }}</text>
                </view>
              </template>
            </view>
          </view>
        </view>
        <view v-if="tabLoading.comments" class="tab-loading-box">
          <text class="tab-loading-text">加载中…</text>
        </view>
        <template v-else>
          <view v-for="(item, index) in comments" :key="index" class="comment-item">
            <view class="comment-head">
              <text class="comment-user">{{ item.userName || item.createBy || '匿名' }}</text>
              <view v-if="item.isInternal" class="internal-tag">
                <text class="internal-tag-text">内部</text>
              </view>
              <text class="comment-time">{{ formatTime(item.createTime) }}</text>
            </view>
            <!-- 块级交替展示：结构化片段/占位符+媒体可解析时按原文顺序交替（@人着色、图片点击预览）；否则 legacy -->
            <view v-if="commentBlocks(item)" class="comment-content-blocks">
              <template v-for="(block, blockIdx) in commentBlocks(item)" :key="blockIdx">
                <text v-if="block.type === 'text'" class="comment-content" selectable :user-select="true">
                  <text
                    v-for="(part, partIdx) in block.parts"
                    :key="partIdx"
                    :class="part.mention ? 'comment-mention-text' : ''"
                  >{{ part.text }}</text>
                </text>
                <image
                  v-else-if="block.type === 'image'"
                  class="comment-block-image"
                  :src="block.src"
                  mode="widthFix"
                  @click="previewCommentImage(item, { src: block.src })"
                />
                <view v-else-if="block.type === 'file'" class="comment-media-link" @click="openMediaUrl(block.src)">
                  <text class="attachment-file-icon">📎</text>
                  <text class="comment-media-link-text">{{ block.fileName || '查看群消息媒体' }}</text>
                </view>
              </template>
            </view>
            <text v-else class="comment-content" selectable>{{ item.content }}</text>
            <!-- 评论内媒体（群消息图片/文件）：横向排列，图片点击预览（全工单图片滑动切换），文件点击下载打开 -->
            <view v-if="!commentBlocks(item) && hasCommentMedia(item)" class="comment-media">
              <template v-for="media in commentMediaItems(item)" :key="media.src">
                <image
                  v-if="media.isImage"
                  class="comment-media-image"
                  :src="media.src"
                  mode="aspectFill"
                  @click="previewCommentImage(item, media)"
                />
                <view v-else class="comment-media-link" @click="openMediaUrl(media.src)">
                  <text class="attachment-file-icon">📎</text>
                  <text class="comment-media-link-text">{{ media.fileName || '查看群消息媒体' }}</text>
                </view>
              </template>
            </view>
          </view>
          <view v-if="comments.length === 0" class="empty-box">
            <text class="empty-text">暂无评论</text>
          </view>
        </template>
      </view>

      <!-- 协同消息 Tab -->
      <view v-else-if="activeTab === 'messages'" class="tab-content">
        <view v-if="tabLoading.messages" class="tab-loading-box">
          <text class="tab-loading-text">加载中…</text>
        </view>
        <template v-else>
          <view v-for="(item, index) in messages" :key="index" class="comment-item">
            <view class="comment-head">
              <text class="comment-user">{{ messageRoleLabel(item.role) }}</text>
              <text class="comment-time">{{ formatTime(item.createTime) }}</text>
            </view>
            <text class="comment-content" selectable>{{ item.content }}</text>
          </view>
          <view v-if="messages.length === 0" class="empty-box">
            <text class="empty-text">暂无协同消息</text>
          </view>
          <view v-else-if="messagesHasMore" class="empty-box">
            <text class="empty-text">仅显示最近 20 条</text>
          </view>
        </template>
      </view>

      <!-- 日志拉取 Tab -->
      <view v-else-if="activeTab === 'logpull'" class="tab-content">
        <view v-if="tabLoading.logpull" class="tab-loading-box">
          <text class="tab-loading-text">加载中…</text>
        </view>
        <template v-else>
          <view v-for="item in logPulls" :key="item.id" class="record-item">
            <view class="comment-head">
              <text class="comment-user">{{ item.vendorId }} / {{ item.storeId }} / POS{{ item.posNo }}</text>
              <view class="status-tag" :class="`tag-${logPullColorType(item.status)}`">
                <text>{{ item.statusDesc || item.status }}</text>
              </view>
            </view>
            <text class="record-meta" selectable>
              数据类型：{{ item.commandDataType === 2 ? 'DB' : '日志' }} · 拉取参数：{{ formatPullParam(item) }}
            </text>
            <text v-if="item.errorMessage" class="record-error" selectable>{{ item.errorMessage }}</text>
            <!-- 高频主操作：查看日志（点击后按记录准备并搜索日志，对齐 web 查看日志能力） -->
            <view class="record-actions">
              <text class="record-action-btn" @click="openLogViewer(item)">查看日志</text>
            </view>
          </view>
          <view v-if="logPulls.length === 0" class="empty-box">
            <text class="empty-text">暂无日志拉取记录</text>
          </view>
          <button class="tab-action-btn" @click="openLogPullPopup">发起日志拉取</button>
        </template>
      </view>

      <!-- AI 分析 Tab -->
      <view v-else-if="activeTab === 'ai'" class="tab-content">
        <view v-if="tabLoading.ai" class="tab-loading-box">
          <text class="tab-loading-text">加载中…</text>
        </view>
        <template v-else>
          <view
            v-for="item in aiTasks"
            :key="item.id"
            class="record-item clickable"
            @click="openAiTaskDetail(item)"
          >
            <view class="comment-head">
              <text class="comment-user">{{ item.executor || item.agentCode || 'AI分析' }}</text>
              <view class="status-tag" :class="`tag-${aiTaskColorType(item.status)}`">
                <text>{{ item.statusDesc || item.status }}</text>
              </view>
            </view>
            <text class="record-meta" selectable>{{ formatTime(item.createTime) }} · 点击查看详情</text>
            <text v-if="item.errorMessage" class="record-error" selectable>{{ item.errorMessage }}</text>
          </view>
          <view v-if="aiTasks.length === 0" class="empty-box">
            <text class="empty-text">暂无 AI 分析任务</text>
          </view>
          <button class="tab-action-btn" @click="openAiPopup">发起 AI 分析</button>
        </template>
      </view>

      <!-- 相似工单 Tab：内容相似 + 处理案例相似，点击候选跳转对应工单详情 -->
      <view v-else-if="activeTab === 'similar'" class="tab-content">
        <view v-if="tabLoading.similar" class="tab-loading-box">
          <text class="tab-loading-text">加载中…</text>
        </view>
        <ticket-similar-panel
          v-else
          :symptom-tickets="similarTickets.symptomTickets"
          :case-tickets="similarTickets.caseTickets"
          :similarity-case="similarityCase"
          :similar-status="similarTickets.status"
          :similar-message="similarTickets.message"
        />
      </view>

      <!-- 底部占位，避免操作栏遮挡内容 -->
      <view class="bottom-placeholder" />
    </template>

    <!-- 底部操作栏 -->
    <view v-if="ticket" class="action-bar">
      <button class="action-btn" @click="openCommentInput">评论</button>
      <button class="action-btn" @click="openStatusPopup">流转</button>
      <button class="action-btn primary" @click="openAssignPopup">转派</button>
    </view>

    <!-- 状态流转弹层 -->
    <view v-if="statusPopupVisible" class="popup-mask" @click="statusPopupVisible = false">
      <view class="popup-body" @click.stop>
        <text class="popup-title">流转工单状态</text>
        <view class="status-grid">
          <view
            v-for="option in TICKET_STATUS_OPTIONS"
            :key="option.value"
            class="status-option"
            :class="{ selected: selectedStatus === option.value }"
            @click="selectedStatus = option.value"
          >
            <text>{{ option.label }}</text>
          </view>
        </view>
        <textarea
          v-model="statusComment"
          class="popup-textarea"
          placeholder="流转说明（可选）"
          :maxlength="500"
        />
        <view class="popup-actions">
          <button class="popup-btn" @click="statusPopupVisible = false">取消</button>
          <button class="popup-btn primary" :disabled="!selectedStatus || submitting" @click="submitStatus">
            确认流转
          </button>
        </view>
      </view>
    </view>

    <!-- 转派弹层 -->
    <view v-if="assignPopupVisible" class="popup-mask" @click="assignPopupVisible = false">
      <view class="popup-body" @click.stop>
        <text class="popup-title">转派工单</text>
        <view class="form-item">
          <text class="form-label">目标处理人ID</text>
          <input
            v-model="assignUserId"
            class="popup-input"
            type="number"
            placeholder="请输入目标处理人用户ID"
            placeholder-class="input-placeholder"
          />
        </view>
        <view class="form-item">
          <text class="form-label">目标处理人名称</text>
          <input
            v-model="assignUserName"
            class="popup-input"
            placeholder="请输入目标处理人名称"
            placeholder-class="input-placeholder"
          />
        </view>
        <textarea
          v-model="assignReason"
          class="popup-textarea"
          placeholder="转派原因（可选）"
          :maxlength="500"
        />
        <view class="popup-actions">
          <button class="popup-btn" @click="assignPopupVisible = false">取消</button>
          <button
            class="popup-btn primary"
            :disabled="(!assignUserId && !assignUserName) || submitting"
            @click="submitAssign"
          >
            确认转派
          </button>
        </view>
      </view>
    </view>

    <!-- 评论输入弹层 -->
    <view v-if="commentPopupVisible" class="popup-mask" @click="commentPopupVisible = false">
      <view class="popup-body" @click.stop>
        <text class="popup-title">添加评论</text>
        <textarea
          v-model="commentContent"
          class="popup-textarea tall"
          placeholder="请输入评论内容；输入 @ 可唤起群成员选择（姓名/拼音/邮箱搜索）"
          :maxlength="2000"
          @input="handleCommentInput"
        />
        <!-- 评论图片条：选图后即时上传飞书换 image_key；内部评论不支持图片，整条隐藏 -->
        <view v-if="!commentInternal" class="comment-image-strip">
          <view v-for="(img, idx) in commentImages" :key="img.tempPath" class="comment-image-thumb">
            <image
              :src="img.tempPath"
              mode="aspectFill"
              class="comment-image-preview"
              @click="previewCommentImages(idx)"
            />
            <view v-if="img.uploading" class="comment-image-mask" @click="previewCommentImages(idx)">
              <text class="comment-image-mask-text">上传中</text>
            </view>
            <!-- 删除按钮常显：上传中也可移除（移除后该次上传结果写入孤立对象，无副作用） -->
            <view class="comment-image-remove" @click="removeCommentImage(idx)">
              <text class="comment-image-remove-icon">×</text>
            </view>
          </view>
          <view v-if="commentImages.length < MAX_COMMENT_IMAGES" class="comment-image-add" @click="chooseCommentImages">
            <text class="comment-image-add-icon">＋</text>
          </view>
          <view v-if="commentFiles.length < MAX_COMMENT_FILES" class="comment-file-add" @click="chooseCommentFiles">
            <text class="comment-file-add-icon">📎</text>
            <text class="comment-file-add-text">文件</text>
          </view>
        </view>
        <!-- 评论文件条：选文件后即时上传飞书换 file_key；内部评论不支持文件，整条隐藏。
             文件无法与文字/图片合并为一条消息（飞书 post 不支持 file 元素），发送时拆分为
             独立文件消息，芯片上持续显示"将拆分发送"提示 -->
        <view v-if="!commentInternal && commentFiles.length" class="comment-file-strip">
          <view v-for="(file, idx) in commentFiles" :key="file.previewId" class="comment-file-chip" :class="{ uploading: file.uploading }">
            <text class="comment-file-chip-icon">📄</text>
            <text class="comment-file-chip-name">{{ file.fileName }}</text>
            <text v-if="file.uploading" class="comment-file-chip-status">上传中</text>
            <text v-else-if="hasFileMixedContent" class="comment-file-chip-status mixed">将拆分发送</text>
            <view class="comment-file-chip-remove" @click="removeCommentFile(idx)">
              <text class="comment-image-remove-icon">×</text>
            </view>
          </view>
        </view>
        <view class="popup-check-row" @click="toggleCommentInternal">
          <view class="check-box" :class="{ checked: commentInternal }">
            <text v-if="commentInternal" class="check-mark">✓</text>
          </view>
          <text class="check-label">内部评论（仅内部人员可见）</text>
        </view>
        <view class="popup-actions">
          <button class="popup-btn" @click="commentPopupVisible = false">取消</button>
          <button
            class="popup-btn primary"
            :disabled="(!commentContent.trim() && !commentImages.length && !commentFiles.length) || commentImagesUploading || commentFilesUploading || submitting"
            @click="submitComment"
          >
            发布
          </button>
        </view>
      </view>
    </view>

    <!-- @ 人选择弹窗：评论中输入 @ 唤起，顶部搜索框 + 候选列表，点选回填 @姓名 后关闭 -->
    <view v-if="mentionPopupVisible" class="popup-mask" @click="cancelMentionPopup">
      <view class="popup-body" @click.stop>
        <text class="popup-title">选择@人员</text>
        <input
          v-model="mentionQuery"
          class="popup-input"
          placeholder="搜索群成员（姓名/拼音/邮箱）"
          placeholder-class="input-placeholder"
          confirm-type="search"
          :focus="true"
          @input="onMentionQueryInput"
        />
        <scroll-view class="mention-scroll" scroll-y>
          <view v-if="mentionLoading" class="mention-hint">搜索中...</view>
          <view v-else-if="!mentionOptions.length" class="mention-hint">
            {{ mentionQuery.trim() ? '未找到匹配的群成员' : '输入关键字搜索群成员' }}
          </view>
          <view
            v-for="(member, idx) in mentionOptions"
            :key="`${member.openId || member.name}-${idx}`"
            class="mention-item"
            @click="pickMention(member)"
          >
            <view class="mention-item-main">
              <text class="mention-name">{{ member.name }}</text>
              <text v-if="member.inAnchorChat === false" class="mention-not-in-chat">不在本群</text>
            </view>
            <text v-if="member.email" class="mention-email">{{ member.email }}</text>
          </view>
        </scroll-view>
        <view class="popup-actions">
          <button class="popup-btn" @click="cancelMentionPopup">取消</button>
        </view>
      </view>
    </view>

    <!-- 发起日志拉取弹层 -->
    <view v-if="logPullPopupVisible" class="popup-mask" @click="logPullPopupVisible = false">
      <view class="popup-body" @click.stop>
        <text class="popup-title">发起日志拉取</text>
        <view class="form-item">
          <text class="form-label">环境</text>
          <view class="option-row">
            <view
              v-for="env in ['PROD', 'UAT']"
              :key="env"
              class="status-option"
              :class="{ selected: logPullForm.environment === env }"
              @click="onEnvironmentChange(env)"
            >
              <text>{{ env }}</text>
            </view>
          </view>
        </view>
        <view class="form-item">
          <text class="form-label">商家（必填，点击搜索选择或手输编号）</text>
          <!-- 商家搜索选择：label 回显「编号 - 名称」，弹层内搜索过滤，allow-create 支持手输编号 -->
          <searchable-select
            v-model="logPullForm.vendorId"
            :options="vendorSelectOptions"
            placeholder="点击选择商家或手输编号"
            panel-title="选择商家"
            search-placeholder="搜索商家编号/名称"
            allow-create
            empty-text="未找到商家，可直接手输编号"
            @change="onVendorChange"
          />
        </view>
        <view class="form-item">
          <text class="form-label">门店（必填，门店 org_no，点击搜索选择或手输）</text>
          <!-- 门店搜索选择：label 回显「名称 [org_no] (sap)」，未选商家时禁用；描边透传命中状态 -->
          <searchable-select
            v-model="logPullForm.storeId"
            :options="storeSelectOptions"
            :disabled="!String(logPullForm.vendorId).trim()"
            :placeholder="String(logPullForm.vendorId).trim() ? '点击选择门店或手输 org_no' : '请先选择商家'"
            panel-title="选择门店"
            search-placeholder="搜索门店名称/org_no/sap"
            allow-create
            :trigger-class="logPullStoreMatchState === 'matched' ? 'ss-trigger-matched' : logPullStoreMatchState === 'unmatched' ? 'ss-trigger-unmatched' : ''"
            empty-text="未找到门店，可直接手输 org_no"
            @change="onStoreChange"
          />
          <view v-if="storeHint" class="store-hint" :class="storeHint.type === 'info' ? 'hint-info' : 'hint-warning'">
            <text>{{ storeHint.text }}</text>
          </view>
        </view>
        <view class="form-item">
          <text class="form-label">POS 编号 posNo（必填）</text>
          <input
            v-model="logPullForm.posNo"
            class="popup-input"
            type="number"
            placeholder="如 1"
            placeholder-class="input-placeholder"
          />
        </view>
        <view class="form-item">
          <text class="form-label">数据类型</text>
          <view class="option-row">
            <view
              class="status-option"
              :class="{ selected: logPullForm.commandDataType === 1 }"
              @click="onDataTypeChange(1)"
            >
              <text>日志</text>
            </view>
            <view
              class="status-option"
              :class="{ selected: logPullForm.commandDataType === 2 }"
              @click="onDataTypeChange(2)"
            >
              <text>DB</text>
            </view>
          </view>
        </view>
        <view class="form-item">
          <text class="form-label">拉取方式</text>
          <view class="option-row">
            <view
              class="status-option"
              :class="{ selected: logPullForm.pullMethod === 'time' }"
              @click="logPullForm.pullMethod = 'time'"
            >
              <text>按时间</text>
            </view>
            <view
              class="status-option"
              :class="{ selected: logPullForm.pullMethod === 'path' }"
              @click="logPullForm.pullMethod = 'path'"
            >
              <text>按路径</text>
            </view>
          </view>
        </view>
        <view v-if="logPullForm.pullMethod === 'time'" class="form-item">
          <text class="form-label">修改日期（外部平台按此日期生成命令）</text>
          <input
            v-model="logPullForm.modifyTime"
            class="popup-input"
            placeholder="格式 YYYY-MM-DD"
            placeholder-class="input-placeholder"
          />
        </view>
        <view v-else class="form-item">
          <text class="form-label">指定路径 path</text>
          <input
            v-model="logPullForm.path"
            class="popup-input"
            placeholder="如 /home/log/app.log"
            placeholder-class="input-placeholder"
          />
          <!-- 参数示例（平台配置，与 web 端同源）：按路径时展示，点击选择后把示例值填入 path -->
          <template v-if="pathParameterOptions.length">
            <text class="form-label param-example-label">参数示例</text>
            <searchable-select
              v-model="selectedParamExample"
              :options="pathParameterOptions"
              placeholder="选择示例填入 path"
              panel-title="选择参数示例"
              search-placeholder="搜索示例名称/值"
              :allow-create="false"
              empty-text="无匹配示例"
              @change="onParamExampleChange"
            />
          </template>
        </view>
        <view class="popup-check-row" @click="logPullForm.autoAiEnabled = !logPullForm.autoAiEnabled">
          <view class="check-box" :class="{ checked: logPullForm.autoAiEnabled }">
            <text v-if="logPullForm.autoAiEnabled" class="check-mark">✓</text>
          </view>
          <text class="check-label">拉取成功后自动发起 AI 分析</text>
        </view>
        <view class="popup-actions">
          <button class="popup-btn" @click="logPullPopupVisible = false">取消</button>
          <button class="popup-btn primary" :disabled="submitting" @click="submitLogPull">提交拉取</button>
        </view>
      </view>
    </view>

    <!-- 发起 AI 分析弹层（键盘避让由页面 softinputMode=adjustResize 的视口缩放原生完成） -->
    <view v-if="aiPopupVisible" class="popup-mask" @click="aiPopupVisible = false">
      <view class="popup-body" @click.stop>
        <text class="popup-title">发起 AI 分析</text>
        <view class="popup-tip-line">不填高级选项时后端按默认配置执行（Provider/Agent 取平台默认）</view>
        <view class="form-item">
          <text class="form-label">分析日志（默认使用最新成功日志）</text>
          <!-- 分析日志搜索选择：value=记录ID，不选择时提交不带 logPullRecordId，后端用最新成功日志 -->
          <searchable-select
            v-model="aiForm.logPullRecordId"
            :options="aiLogPullSelectOptions"
            placeholder="默认使用最新成功日志"
            panel-title="选择分析日志"
            search-placeholder="搜索记录ID/时间/门店"
            :allow-create="false"
            empty-text="该工单暂无拉取成功的日志"
            @change="onAiLogPullChange"
          />
          <view class="popup-tip-line">选择后本次分析只使用指定日志；不选择则使用最新成功日志。</view>
        </view>
        <view class="form-item">
          <text class="form-label">额外说明（可选）</text>
          <textarea
            v-model="aiForm.extraInstruction"
            class="popup-textarea"
            placeholder="补充给 AI 的分析要求"
            :maxlength="500"
          />
        </view>
        <view class="popup-check-row" @click="aiForm.forceRefresh = !aiForm.forceRefresh">
          <view class="check-box" :class="{ checked: aiForm.forceRefresh }">
            <text v-if="aiForm.forceRefresh" class="check-mark">✓</text>
          </view>
          <text class="check-label">强制重新分析（忽略缓存结果）</text>
        </view>
        <!-- 高级参数（默认收起）：Provider/Agent/模型 与 日志分析模式 -->
        <view class="popup-check-row" @click="toggleAiAdvanced">
          <view class="check-box" :class="{ checked: aiAdvancedVisible }">
            <text v-if="aiAdvancedVisible" class="check-mark">✓</text>
          </view>
          <text class="check-label">高级参数（执行器 / Provider / Agent / 模型 / 分析模式）</text>
        </view>
        <template v-if="aiAdvancedVisible">
          <view class="form-item">
            <text class="form-label">日志分析模式</text>
            <view class="option-row">
              <view
                v-for="mode in [{ label: '混合（推荐）', value: 'hybrid' }, { label: '仅已有日志', value: 'existing' }]"
                :key="mode.value"
                class="status-option"
                :class="{ selected: aiForm.logAnalysisMode === mode.value }"
                @click="aiForm.logAnalysisMode = mode.value"
              >
                <text>{{ mode.label }}</text>
              </view>
            </view>
          </view>
          <view class="form-item">
            <text class="form-label">执行器 Provider（可选）</text>
            <!-- Provider 搜索选择：label 回显「编码 - 名称」，弹层内搜索过滤，allow-create 支持手填编码 -->
            <searchable-select
              v-model="aiForm.aiProviderCode"
              :options="aiProviderSelectOptions"
              placeholder="点击选择 Provider 或手填编码"
              panel-title="选择执行器 Provider"
              search-placeholder="搜索 Provider 编码/名称"
              allow-create
              empty-text="未找到 Provider，可直接手填编码"
              @change="onAiProviderChange"
            />
          </view>
          <view class="form-item">
            <text class="form-label">Agent（可选，选 Provider 后自动带出绑定 Agent）</text>
            <!-- Agent 搜索选择：label 回显「名称 [编码]」，allow-create 支持手填编码 -->
            <searchable-select
              v-model="aiForm.agentCode"
              :options="aiAgentSelectOptions"
              placeholder="点击选择 Agent 或手填编码"
              panel-title="选择 Agent"
              search-placeholder="搜索 Agent 编码/名称"
              allow-create
              empty-text="未找到 Agent，可直接手填编码"
            />
          </view>
          <view class="form-item">
            <text class="form-label">模型（可选，选 Provider 后显示启用模型列表）</text>
            <!-- 模型搜索选择：选项来自所选 Provider 的启用模型目录；未选 Provider 时占位提示 -->
            <searchable-select
              v-model="aiForm.aiModelName"
              :options="aiModelSelectOptions"
              :placeholder="String(aiForm.aiProviderCode).trim() ? '留空使用 Provider 默认模型' : '请先选择 Provider'"
              panel-title="选择模型"
              search-placeholder="搜索模型名称"
              :allow-create="false"
              :disabled="!String(aiForm.aiProviderCode).trim()"
              empty-text="该 Provider 暂无启用模型，可留空使用默认模型"
            />
          </view>
        </template>
        <view class="popup-actions">
          <button class="popup-btn" @click="aiPopupVisible = false">取消</button>
          <button class="popup-btn primary" :disabled="submitting" @click="submitAiAnalysis">提交分析</button>
        </view>
      </view>
    </view>

    <!-- AI 任务详情弹层 -->
    <view v-if="aiDetailVisible" class="popup-mask" @click="aiDetailVisible = false">
      <view class="popup-body wide" @click.stop>
        <text class="popup-title">AI 任务详情</text>
        <template v-if="aiDetailTask">
          <view class="detail-grid">
            <view class="detail-row"><text class="detail-label">任务ID</text><text class="detail-value">{{ aiDetailTask.taskId || '-' }}</text></view>
            <view class="detail-row"><text class="detail-label">状态</text><text class="detail-value">{{ aiDetailTask.statusDesc || aiDetailTask.status || '-' }}</text></view>
            <view class="detail-row"><text class="detail-label">Agent</text><text class="detail-value">{{ aiDetailTask.agentCode || '-' }}</text></view>
            <view class="detail-row"><text class="detail-label">版本</text><text class="detail-value">{{ aiDetailTask.versionKey || aiDetailTask.versionName || '-' }}</text></view>
            <view class="detail-row"><text class="detail-label">提交时间</text><text class="detail-value">{{ formatTime(aiDetailTask.createTime) }}</text></view>
            <view class="detail-row"><text class="detail-label">完成时间</text><text class="detail-value">{{ formatTime(aiDetailTask.finishedAt || aiDetailTask.updateTime) }}</text></view>
            <view class="detail-row"><text class="detail-label">Token（入/出/总）</text><text class="detail-value">{{ aiDetailTask.inputTokenCount ?? '-' }} / {{ aiDetailTask.outputTokenCount ?? '-' }} / {{ aiDetailTask.totalTokenCount ?? '-' }}</text></view>
            <view class="detail-row"><text class="detail-label">仓库</text><text class="detail-value">{{ aiDetailTask.repoUrl || '-' }}{{ aiDetailTask.branchName ? ' @' + aiDetailTask.branchName : '' }}</text></view>
          </view>
          <view v-if="aiDetailTask.errorMessage" class="store-hint hint-warning">
            <text>{{ aiDetailTask.errorMessage }}</text>
          </view>
          <view class="ai-detail-section">
            <view class="ai-detail-sec-head">
              <text class="ai-detail-sec-title">提示词</text>
              <text class="ai-detail-copy-btn" @click="copyText(aiDetailTask.promptText)">复制</text>
            </view>
            <scroll-view class="ai-detail-scroll" scroll-y><text class="ai-detail-pre" selectable>{{ aiDetailTask.promptText || '（无）' }}</text></scroll-view>
          </view>
          <view class="ai-detail-section">
            <view class="ai-detail-sec-head">
              <text class="ai-detail-sec-title">原始输出</text>
              <text class="ai-detail-copy-btn" @click="copyText(aiDetailTask.rawOutput)">复制</text>
            </view>
            <scroll-view class="ai-detail-scroll" scroll-y><text class="ai-detail-pre" selectable>{{ aiDetailTask.rawOutput || '（无）' }}</text></scroll-view>
          </view>
          <view class="ai-detail-section">
            <view class="ai-detail-sec-head">
              <text class="ai-detail-sec-title">分析结果</text>
              <text class="ai-detail-copy-btn" @click="copyText(formatAiJson(aiDetailTask.analysisResult))">复制</text>
            </view>
            <!-- 结构化概览：核心结论平铺 + 长尾字段折叠分组，与 web 端分析概览同一字段口径；
                 无结构化结果（对象为空或解析失败）时回退原始 JSON 文本 -->
            <template v-if="aiResultOverview && aiResultOverview.hasContent">
              <view
                v-for="field in aiResultOverview.mainFields"
                :key="field.key"
                class="ai-ov-block"
              >
                <view class="ai-ov-block-title"><text>{{ field.label }}</text></view>
                <text class="ai-ov-text" selectable>{{ field.value }}</text>
              </view>
              <view
                v-for="section in aiResultOverview.extraSections"
                :key="section.title"
                class="ai-ov-section"
              >
                <view class="ai-ov-section-head" @click="toggleAiOvSection(section.title)">
                  <text class="ai-ov-section-title">{{ section.title }}</text>
                  <text class="ai-ov-section-arrow">{{ aiOvOpenSections.includes(section.title) ? '▲' : '▼' }}</text>
                </view>
                <view v-if="aiOvOpenSections.includes(section.title)" class="ai-ov-section-body">
                  <view v-for="item in section.items" :key="item.key" class="ai-ov-item">
                    <text v-if="section.items.length > 1" class="ai-ov-item-label">{{ item.label }}</text>
                    <text class="ai-ov-text" selectable>{{ item.value }}</text>
                  </view>
                </view>
              </view>
              <view class="ai-ov-section">
                <view class="ai-ov-section-head" @click="toggleAiOvSection('__raw__')">
                  <text class="ai-ov-section-title">原始JSON</text>
                  <text class="ai-ov-section-arrow">{{ aiOvOpenSections.includes('__raw__') ? '▲' : '▼' }}</text>
                </view>
                <view v-if="aiOvOpenSections.includes('__raw__')" class="ai-ov-section-body">
                  <scroll-view class="ai-detail-scroll" scroll-y><text class="ai-detail-pre" selectable>{{ formatAiJson(aiDetailTask.analysisResult) }}</text></scroll-view>
                </view>
              </view>
            </template>
            <template v-else>
              <scroll-view class="ai-detail-scroll" scroll-y><text class="ai-detail-pre" selectable>{{ formatAiJson(aiDetailTask.analysisResult) }}</text></scroll-view>
            </template>
          </view>
        </template>
        <view class="popup-actions">
          <button class="popup-btn" @click="aiDetailVisible = false">关闭</button>
        </view>
      </view>
    </view>

    <!-- 日志查看弹层：按拉取记录准备/搜索/异常摘要（独立组件，打开时自动执行准备流程） -->
    <log-viewer-dialog
      v-if="logViewerVisible"
      :ticket-id="ticketId"
      :record="logViewerRecord"
      @close="logViewerVisible = false"
    />

    <!-- 全部字段查看弹层：summary 全量字段分组展示（数据复用已加载的 ticket，零额外请求） -->
    <ticket-field-viewer
      :visible="fieldViewerVisible"
      :ticket="ticket"
      :workflow-status-options="workflowStatusOptions"
      @close="fieldViewerVisible = false"
    />
  </view>
</template>

<script setup>
/**
 * 工单详情页。
 * 提速口径：与 web 端一致，主数据走轻量概览接口 GET /ticket/{id}/summary
 * （不触发消息快照相似度提示词加载），替代原全量 bundle 接口（含同步外呼 embedding，慢环境分钟级）。
 * 功能：
 * - 基本信息、描述、评论（评论接口）/ 协同消息（由 summary 附带的最新摘要不展开，消息走轻量拉取）
 * - 日志拉取 Tab：记录列表 + 发起拉取（POST /ticket/{id}/log-pulls）+ 查看日志
 *   （log-viewer-dialog 组件：准备/进度轮询/关键字搜索/上下文/异常摘要，对齐 web LogViewerDialog 核心链路）
 * - AI 分析 Tab：任务列表 + 发起分析（POST /ticket/{id}/ai-analysis）
 * - 相似工单 Tab：内容相似 + 处理案例相似（GET /ticket/{id}/similar-tickets），
 *   只读展示，点击候选跳转对应工单详情（ticket-similar-panel 组件）
 * - 「查看全部字段」弹层（ticket-field-viewer 组件）：summary 全量字段按分组展示，
 *   空值默认隐藏、可切换；长文本展开收起；外部链接可跳转
 * - 评论、状态流转、转派三个底部操作
 * 注意：工单ID为后端 BIGINT，路由参数保持字符串传递，不做 Number() 转换。
 */
import { ref, reactive, computed } from 'vue'
import { onLoad, onUnload } from '@dcloudio/uni-app'
import {
  getTicketSummary,
  getTicketMessagesPage,
  getTicketComments,
  addTicketComment,
  uploadTicketCommentImage,
  uploadTicketCommentFile,
  searchTicketGroupMembers,
  getTicketAttachments,
  buildTicketAttachmentUrl,
  buildTicketCommentMediaUrl,
  changeTicketStatus,
  assignTicket,
  listTicketLogPulls,
  addTicketLogPull,
  listTicketAiAnalysisTasks,
  addTicketAiAnalysis,
  translateTicketDescription,
  getTicketWorkflow,
  listProjectVendorMapOptions,
  getLogPullVendorStoreOptions,
  listAiProviderOptions,
  listAgentAll,
  listAiProviderModelOptions,
  getTicketSimilarTickets,
  pickFirstFilled
} from '../../api/ticket'
import { resolveExternalTicketUrl, openExternalUrl } from '../../utils/ticket-link'
import { copyText } from '../../utils/clipboard'
import {
  TICKET_STATUS_OPTIONS,
  getTicketStatusLabel,
  getTicketStatusColorType,
  getPriorityColor
} from '../../constants'

const ticketId = ref('')
const ticket = ref(null)
const comments = ref([])
// 工单附件分组（多维表格附件字段）与附件加载状态：首次进入评论 Tab 懒加载一次
const ticketAttachmentGroups = ref([])
const ticketAttachmentsLoaded = ref(false)
const messages = ref([])
const logPulls = ref([])
const aiTasks = ref([])
const loading = ref(false)
const submitting = ref(false)
const activeTab = ref('comments')

// 工作流动态状态选项（与列表页同源）：[{ label, value, type }]，null 表示未加载/加载失败
const workflowStatusOptions = ref(null)

// 描述区块状态：原文/译文 Tab、收起标记、翻译进行中
const descTab = ref('original')
const descCollapsed = ref(false)
const translating = ref(false)

/**
 * 译文取值（与 web 端兜底链一致）。
 * 优先取顶层 aiTranslation（2026-10-03 后 summary/edit-detail 均已回填），
 * 旧后端未回填时从 extraData 的驼峰/下划线两处兜底，保证 App 连旧服务也能看到译文。
 */
const aiTranslationText = computed(() => {
  const t = ticket.value || {}
  const extra = t.extraData || t.extra_data || {}
  return String(t.aiTranslation || extra.aiTranslation || extra.ai_translation || '').trim()
})

/**
 * 外部工单（飞书）详情链接：解析逻辑统一在 utils/ticket-link（与 web 端 resolveTicketDetailUrl 顺序一致）。
 */
const externalTicketUrl = computed(() => resolveExternalTicketUrl(ticket.value))

/** 打开外部工单详情：App 用 plus.runtime，H5 新窗口，小程序不支持则提示 */
function openExternalTicket() {
  openExternalUrl(externalTicketUrl.value)
}

// Tab 定义（相似工单为只读查看 Tab，写操作请到 web 端）
const tabs = [
  { key: 'comments', label: '评论' },
  { key: 'messages', label: '消息' },
  { key: 'logpull', label: '日志拉取' },
  { key: 'ai', label: 'AI分析' },
  { key: 'similar', label: '相似工单' }
]

// Tab 是否已加载过（懒加载，切到才请求）
const tabLoaded = ref({ comments: false, messages: false, logpull: false, ai: false, similar: false })
// Tab 数据加载中标记（内容区显示加载提示，逐 Tab 独立）
const tabLoading = ref({ comments: false, messages: false, logpull: false, ai: false, similar: false })
// 协同消息是否还有更早记录（messages/page 接口 hasMore 返回）
const messagesHasMore = ref(false)

// 相似工单数据（similar-tickets 接口返回：状态/向量提示/两类候选）
const similarTickets = ref({ status: 'idle', message: '', symptomTickets: [], caseTickets: [] })

/**
 * 当前工单自身的相似处理案例摘要（summary 接口已附带）；
 * caseStatus 为 none 表示尚未形成案例，面板内不展示该区块。
 */
const similarityCase = computed(() => {
  const t = ticket.value || {}
  return t.similarityCase || t.similarity_case || null
})

// 日志查看弹层状态（record 为被查看的日志拉取记录行）
const logViewerVisible = ref(false)
// 「全部字段」查看弹层可见性（数据复用已加载的 ticket 概览）
const fieldViewerVisible = ref(false)
const logViewerRecord = ref(null)

// 状态流转弹层状态
const statusPopupVisible = ref(false)
const selectedStatus = ref('')
const statusComment = ref('')

// 转派弹层状态
const assignPopupVisible = ref(false)
const assignUserId = ref('')
const assignUserName = ref('')
const assignReason = ref('')

// 评论弹层状态
const commentPopupVisible = ref(false)
const commentContent = ref('')
const commentInternal = ref(false)
// 评论图片（一期 web 端同款能力）：选图后立即上传飞书换 image_key，平台不落地文件；
// 项结构 { tempPath: 本地预览路径, imageKey: 飞书内容键(上传成功后回填), uploading }
const commentImages = ref([])
// 单条评论图片上限（与后端归一化校验/web 端同值）
const MAX_COMMENT_IMAGES = 9
const commentImagesUploading = computed(() => commentImages.value.some((img) => img.uploading || !img.imageKey))
// 评论文件（二期）：选文件后立即上传飞书换 file_key，平台不落地文件；
// 项结构 { previewId: 本地标识, filePath: 上传用路径, fileKey, fileName, fileType, uploading }
const commentFiles = ref([])
// 单条评论文件上限（与后端归一化校验/web 端同值）
const MAX_COMMENT_FILES = 9
// 单文件大小上限 30MB（与后端 MAX_FILE_BYTES 同值，本地预校验避免不支持的文件白传飞书）
const MAX_COMMENT_FILE_BYTES = 30 * 1024 * 1024
const commentFilesUploading = computed(() => commentFiles.value.some((file) => file.uploading || !file.fileKey))
// 混排判定：有文件且（有正文文本/图片）→ 发送时拆分为多条消息，芯片持续提示
const hasFileMixedContent = computed(
  () => commentFiles.value.length > 0 && (Boolean(commentContent.value.trim()) || commentImages.value.length > 0)
)
let commentFileSeq = 0
// 选中的 @ 人（选中即捕获 openId，随评论提交做结构化 segments，出站不再靠文本猜测）
const commentMentions = ref([])
// 评论 @ 人状态：输入 @ 唤起独立选择弹窗（顶部搜索框 + 候选列表），
// 搜索词只在弹窗内输入，选中后整段替换为「@姓名 」，textarea 不残留搜索内容
const mentionOptions = ref([])
const mentionLoading = ref(false)
let mentionSearchTimer = null
/** @ 人选择弹窗可见性 */
const mentionPopupVisible = ref(false)
/** 弹窗内搜索词（防抖 300ms 查群成员缓存：姓名/拼音全拼/拼音首字母/邮箱模糊） */
const mentionQuery = ref('')
/** 待替换的 @ 片段范围（start=@ 下标，end=触发时光标位置），-1 表示无激活片段 */
let mentionRangeStart = -1
let mentionRangeEnd = -1
/** 用户已手动关闭弹窗的 @ 位置：同位置不再自动唤起（避免输入邮箱等含 @ 文本时反复打扰） */
let mentionDismissedAt = -1

// 日志拉取弹层状态
const logPullPopupVisible = ref(false)
const logPullForm = ref({
  environment: 'PROD',
  vendorId: '',
  storeId: '',
  posNo: '',
  commandDataType: 1,
  pullMethod: 'time',
  modifyTime: '',
  path: '',
  autoAiEnabled: false
})
// 门店联动选项与命中状态（对齐 web LogPullConfigFields 的匹配提示体验）
const logPullStoreOptions = ref([])
const logPullStoreLoading = ref(false)
// storeId 是否命中当前商家门店配置：matched=命中 / unmatched=未命中（提交需确认）/ empty=未填
const logPullStoreMatchState = ref('empty')

// 参数示例（平台配置 ticket.logPull.parameterExamples，web 端同源）：按路径拉取时提供示例一键填入 path
const logPullParameterExamples = ref([])
// 当前选中的参数示例（仅作选择器回显状态，path 值以输入框实际内容为准）
const selectedParamExample = ref('')

/**
 * 参数示例下拉选项：label =「name：value」（与 web 端拼接一致，name 缺失时直接展示 value），
 * 空 value 的配置项过滤掉。
 */
const pathParameterOptions = computed(() =>
  logPullParameterExamples.value
    .map((item) => {
      const value = String((item && item.value) || '').trim()
      const name = String((item && (item.name || item.label)) || '').trim()
      return value ? { value, label: name ? `${name}：${value}` : value } : null
    })
    .filter(Boolean)
)

/**
 * 选择参数示例：把示例值填入 path 输入框（语义与 web 端 handleParameterExampleChange 一致，
 * 会覆盖 path 当前值，因此仅作为快捷填充入口）。
 */
function onParamExampleChange(value) {
  const example = String(value || '').trim()
  if (example) logPullForm.value.path = example
}

/**
 * 切换数据类型：清空参数示例选中态（对齐 web 端 watch commandDataType 的行为，
 * 已填入 path 的值保留不动，避免误清用户输入）。
 */
function onDataTypeChange(type) {
  logPullForm.value.commandDataType = type
  selectedParamExample.value = ''
}

// AI 弹层状态
const aiPopupVisible = ref(false)
const aiForm = ref({
  extraInstruction: '',
  forceRefresh: false,
  logAnalysisMode: 'hybrid',
  agentCode: '',
  aiProviderCode: '',
  aiModelName: '',
  logPullRecordId: ''
})
// AI 高级参数选项（Provider/Agent/模型），展开高级区时才加载
const aiProviderOptions = ref([])
const aiAgentOptions = ref([])
const aiAdvancedVisible = ref(false)
/** 模型下拉选项：选择 Provider 后按编码拉取启用模型（对齐 web useAiProviderModelOptions） */
const aiModelOptions = ref([])
/** 分析日志下拉选项：当前工单拉取成功的日志记录，默认选最新一条（对齐 web loadAiAnalysisLogPullOptions） */
const aiLogPullOptions = ref([])
const aiLogPullLoading = ref(false)

/** Provider 搜索选择组件选项（value=编码，label=「编码 - 名称 - 默认模型」，对齐 web formatProviderOption） */
const aiProviderSelectOptions = computed(() =>
  aiProviderOptions.value.map((item) => {
    const code = String(item.providerCode || '').trim()
    const name = String(item.providerName || '').trim()
    const defaultModel = String(item.defaultModel || '').trim()
    return {
      value: code,
      label: [code, name, defaultModel ? `- ${defaultModel}` : ''].filter(Boolean).join(' - ')
    }
  })
)

/** Agent 搜索选择组件选项（value=编码，label=「名称 [编码]」，对齐 web 模板写法） */
const aiAgentSelectOptions = computed(() =>
  aiAgentOptions.value.map((item) => {
    const code = String(item.agentCode || '').trim()
    const name = String(item.agentName || '').trim()
    return { value: code, label: `${name || code} [${code}]` }
  })
)

/** 模型搜索选择组件选项（value=modelId，label=显示名或 modelId） */
const aiModelSelectOptions = computed(() =>
  aiModelOptions.value.map((item) => ({
    value: String(item.modelId || '').trim(),
    label: String(item.displayName || item.modelId || '').trim()
  }))
)

/**
 * 分析日志下拉选项 label：#记录ID · 时间 · 门店/POS（对齐 web formatAiAnalysisLogPullOption）。
 * id 为 BIGINT，字符串拼接展示不做 Number 转换。
 */
function formatAiLogPullOption(record) {
  if (!record) return '-'
  const timeText = record.modifyTime || record.finishedAt || record.createTime || '无时间'
  const posText = record.posNo ? `POS${record.posNo}` : ''
  const locationText = [record.storeId, posText].filter(Boolean).join(' / ')
  return `#${record.id} · ${timeText}${locationText ? ` · ${locationText}` : ''}`
}

/** 分析日志搜索选择组件选项（value=记录ID 字符串） */
const aiLogPullSelectOptions = computed(() =>
  aiLogPullOptions.value.map((item) => ({
    value: String(item.id),
    label: formatAiLogPullOption(item)
  }))
)
// AI 任务详情弹层
const aiDetailVisible = ref(false)
const aiDetailTask = ref(null)

/** 页面加载：从路由参数取工单ID，先拉轻量概览；状态标签配置并行加载 */
onLoad((options) => {
  ticketId.value = options.ticketId || ''
  fetchSummary()
  // 状态文案/配色与列表页共用同一 workflow 配置，失败静默回退本地枚举
  loadWorkflowStatus()
})

/**
 * 拉取轻量概览（提速关键）。
 * summary 接口只读已有摘要表，不触发日志/AI/向量计算，实测亚秒级返回。
 * 协同消息不在 summary 内，进入消息 Tab 时才懒加载全量详情兜底。
 */
async function fetchSummary() {
  if (!ticketId.value) return
  loading.value = true
  try {
    const result = await getTicketSummary(ticketId.value)
    ticket.value = result.data || result
    tabLoaded.value.comments = false
    tabLoaded.value.messages = false
    tabLoaded.value.logpull = false
    tabLoaded.value.ai = false
    tabLoaded.value.similar = false
    // 默认 Tab：评论
    loadTabData('comments')
  } catch (e) {
    uni.showToast({ title: e.message || '详情加载失败', icon: 'none' })
  } finally {
    loading.value = false
  }
}

/**
 * 按需加载 Tab 数据。
 * @param {string} key Tab 键
 */
function loadTabData(key) {
  if (tabLoaded.value[key]) return
  tabLoaded.value[key] = true
  if (key === 'comments') {
    fetchComments()
    // 工单附件与评论同域展示，进入评论 Tab 一并懒加载（独立幂等标记，失败不阻塞评论）
    fetchTicketAttachments()
  }
  else if (key === 'messages') fetchMessages()
  else if (key === 'logpull') fetchLogPulls()
  else if (key === 'ai') fetchAiTasks()
  else if (key === 'similar') fetchSimilarTickets()
}

/** 切换 Tab（懒加载对应数据） */
function switchTab(key) {
  if (activeTab.value === key) return
  activeTab.value = key
  loadTabData(key)
}

/** 拉取评论列表 */
async function fetchComments() {
  tabLoading.value.comments = true
  try {
    const result = await getTicketComments(ticketId.value)
    const data = result.data
    comments.value = Array.isArray(data) ? data : data && data.rows ? data.rows : []
  } catch (e) {
    console.warn('[detail] 评论加载失败', e)
  } finally {
    tabLoading.value.comments = false
  }
}

/**
 * 拉取工单附件分组（多维表格附件字段），评论 Tab 首次进入时调用一次。
 * 与评论媒体互不影响；加载失败静默降级为无附件（不阻塞评论列表展示）。
 */
async function fetchTicketAttachments() {
  if (ticketAttachmentsLoaded.value) return
  try {
    const result = await getTicketAttachments(ticketId.value)
    const groups = (result.data && result.data.attachments) || {}
    ticketAttachmentGroups.value = Object.keys(groups).map((fieldLabel) => ({
      fieldLabel,
      files: Array.isArray(groups[fieldLabel]) ? groups[fieldLabel] : []
    }))
    ticketAttachmentsLoaded.value = true
  } catch (e) {
    console.warn('[detail] 工单附件加载失败', e)
  }
}

/**
 * 从评论 attachments 中解析媒体展示列表（与 web 端 commentMediaItems 逻辑一致）。
 * attachments 第一层键已被后端转驼峰，但内层 JSON 列保持 snake_case，两种拼写都兼容。
 * fileName 来源：本地评论发布归一化的 comment_files（file_key→file_name 映射），
 * 下载链接据此还原原始文件名；入站群消息文件无该映射回退空（调用方给默认文案）。
 * @param {object} item 评论对象
 * @returns {Array<{src: string, isImage: boolean, fileName: string}>} 媒体列表；无媒体返回空数组
 */
function commentMediaItems(item) {
  const att = item && item.attachments ? item.attachments : {}
  const type = String(att.messageType || att.message_type || '')
  const mediaContent = att.mediaContent || att.media_content
  let parsed = {}
  if (typeof mediaContent === 'string' && mediaContent) {
    try {
      parsed = JSON.parse(mediaContent) || {}
    } catch (e) {
      parsed = {}
    }
  } else if (mediaContent && typeof mediaContent === 'object') {
    parsed = mediaContent
  }
  // 本地评论文件名映射：comment_files 的 file_key → file_name（发布归一化持久化）
  const fileNameMap = new Map()
  const rawFiles = Array.isArray(att.commentFiles) ? att.commentFiles : (Array.isArray(att.comment_files) ? att.comment_files : [])
  for (const f of rawFiles) {
    const key = String((f && (f.fileKey || f.file_key)) || '').trim()
    const name = String((f && (f.fileName || f.file_name)) || '').trim()
    if (key) fileNameMap.set(key, name)
  }
  const postMedia = Array.isArray(att.postMedia) && att.postMedia.length
    ? att.postMedia
    : (Array.isArray(parsed.post_media) ? parsed.post_media : [])
  if (postMedia.length) {
    return postMedia
      .map((m, index) => {
        const isImage = Boolean(m && (m.imageKey || m.image_key))
        const fileKey = String((m && (m.fileKey || m.file_key)) || '').trim()
        const isFile = Boolean(!isImage && fileKey)
        if (!isImage && !isFile) return null
        return {
          src: buildTicketCommentMediaUrl(item.id, index),
          isImage,
          fileName: isFile ? fileNameMap.get(fileKey) || '' : ''
        }
      })
      .filter(Boolean)
  }
  if (!['image', 'file', 'media', 'audio'].includes(type)) return []
  return [{ src: buildTicketCommentMediaUrl(item.id), isImage: type === 'image', fileName: '' }]
}

// === 评论块级交替展示：结构化片段 → 占位符+媒体 → legacy 三级回退 ===
const COMMENT_MEDIA_PLACEHOLDERS = new Set(['[图片]', '[文件]', '[视频]', '[音频]'])

/**
 * 提取评论的 @人元信息（按出现顺序去重）。
 * 来源（按优先级）：
 * 1) 新本地评论 attachments.segments / 入站评论 attachments.content_segments 的 mention 片段；
 * 2) 入站评论 attachments.mentions 数组兜底（存量 post 媒体消息的 content_segments
 *    是整段 text 无 mention 片段，mention 元信息只在该数组中）。
 * @param {object} item 评论对象
 * @returns {Array<{name: string, openId: string}>} @人元信息
 */
function commentMentionMeta(item) {
  const att = item && item.attachments ? item.attachments : {}
  const meta = []
  const seen = new Set()
  const pushMeta = (name, openId) => {
    const trimmed = String(name || '').trim()
    if (!trimmed || seen.has(trimmed)) return
    seen.add(trimmed)
    meta.push({ name: trimmed, openId: String(openId || '') })
  }
  for (const source of [att.segments, att.contentSegments || att.content_segments]) {
    if (!Array.isArray(source)) continue
    for (const seg of source) {
      if (String((seg && seg.type) || '') !== 'mention') continue
      pushMeta(seg && seg.name, seg && seg.openId)
    }
  }
  // mentions 数组兜底：飞书原始 mention 元数据（key/name/openId），segments 无 mention 片段时启用
  if (Array.isArray(att.mentions)) {
    for (const mention of att.mentions) {
      if (!mention || typeof mention !== 'object') continue
      pushMeta(mention.name, mention.openId || mention.open_id)
    }
  }
  return meta
}

/**
 * 把文本按 @姓名（长名优先）拆为 text/mention 小段（仅用于着色，不做身份解析）。
 * @param {string} text 文本
 * @param {Array<{name: string}>} mentionMeta @人元信息
 * @returns {Array<{text: string, mention: boolean}>} 小段列表
 */
function splitTextByMentions(text, mentionMeta) {
  const source = String(text || '')
  if (!source || !mentionMeta.length) return source ? [{ text: source, mention: false }] : []
  const names = mentionMeta.map((m) => m.name).sort((a, b) => b.length - a.length)
  const parts = []
  let buffer = ''
  let rest = source
  while (rest) {
    let hitIdx = -1
    let hitName = ''
    for (const name of names) {
      const idx = rest.indexOf(`@${name}`)
      if (idx >= 0 && (hitIdx < 0 || idx < hitIdx)) {
        hitIdx = idx
        hitName = name
      }
    }
    if (hitIdx < 0) {
      buffer += rest
      break
    }
    buffer += rest.slice(0, hitIdx)
    if (buffer) {
      parts.push({ text: buffer, mention: false })
      buffer = ''
    }
    parts.push({ text: `@${hitName}`, mention: true })
    rest = rest.slice(hitIdx + hitName.length + 1)
  }
  if (buffer) parts.push({ text: buffer, mention: false })
  return parts
}

/**
 * 评论块级交替展示块（null = legacy 渲染）。
 * 与 web 端 commentDisplayNodes 三级回退一致，差异仅在产出形态：
 * 文本块（内含着色 @人小段，保留长按复制）、图片块（独立 image，点击预览）、文件块（下载链接）。
 * @param {object} item 评论对象
 * @returns {Array|null} 块列表 [{type:'text'|'image'|'file', ...}]
 */
function commentBlocks(item) {
  const att = item && item.attachments ? item.attachments : {}
  const mentionMeta = commentMentionMeta(item)
  const blocks = []
  const flushText = () => {
    if (textBuffer.parts.length) {
      blocks.push(textBuffer)
      textBuffer = { type: 'text', parts: [] }
    }
  }
  let textBuffer = { type: 'text', parts: [] }
  if (Array.isArray(att.segments) && att.segments.length) {
    let imageIndex = 0
    for (const seg of att.segments) {
      const type = String((seg && seg.type) || '')
      if (type === 'image') {
        const key = String((seg && (seg.imageKey || seg.image_key)) || '').trim()
        if (!key) continue
        flushText()
        blocks.push({ type: 'image', src: buildTicketCommentMediaUrl(item.id, imageIndex) })
        imageIndex += 1
      } else if (type === 'mention') {
        textBuffer.parts.push({ text: String((seg && seg.text) || `@${(seg && seg.name) || ''}`), mention: true })
      } else if (String((seg && seg.text) || '')) {
        textBuffer.parts.push(...splitTextByMentions(String(seg.text), mentionMeta))
      }
    }
    flushText()
    // 文件附件不进 segments（飞书 post 不支持 file 元素，发送时独立成条），
    // 展示时按 post_media 序号追加在正文/图片之后（mediaItems 中非图片项即本地文件，序号已含图前缀）
    for (const media of commentMediaItems(item)) {
      if (!media.isImage) {
        blocks.push({ type: 'file', src: media.src, fileName: media.fileName || '' })
      }
    }
    return blocks.length ? blocks : null
  }
  const mediaItems = commentMediaItems(item)
  const content = String((item && item.content) || '')
  if (mediaItems.length && content) {
    const parts = content.split(/(\[图片\]|\[文件\]|\[视频\]|\[音频\])/)
    const placeholderCount = parts.filter((part) => COMMENT_MEDIA_PLACEHOLDERS.has(part)).length
    if (placeholderCount === mediaItems.length) {
      let mediaIdx = 0
      for (const part of parts) {
        if (COMMENT_MEDIA_PLACEHOLDERS.has(part)) {
          flushText()
          const media = mediaItems[mediaIdx]
          mediaIdx += 1
          if (media) {
            blocks.push({ type: media.isImage ? 'image' : 'file', src: media.src, fileName: media.fileName || '' })
          }
        } else if (part) {
          textBuffer.parts.push(...splitTextByMentions(part, mentionMeta))
        }
      }
      flushText()
      return blocks.length ? blocks : null
    }
  }
  if (mentionMeta.length && content) {
    return [{ type: 'text', parts: splitTextByMentions(content, mentionMeta) }]
  }
  return null
}

/**
 * 判断评论是否含可展示媒体（模板 v-if 用）。
 * @param {object} item 评论对象
 * @returns {boolean} 是否有媒体
 */
function hasCommentMedia(item) {
  return commentMediaItems(item).length > 0
}

/**
 * 判断附件是否为图片类型（决定 App 内预览还是下载）。
 * @param {object} file 附件对象 {fileToken,name,size,type}
 * @returns {boolean} 是否图片
 */
function isImageFile(file) {
  const type = String(file && file.type ? file.type : '').toLowerCase()
  const name = String(file && file.name ? file.name : '').toLowerCase()
  return type.includes('image') || /\.(png|jpe?g|gif|bmp|webp|svg)$/.test(name)
}

/**
 * 收集整条评论列表的所有图片地址（按评论顺序），uni.previewImage 全量切换用。
 * @returns {Array<string>} 全部评论图片直链
 */
function allCommentImageUrls() {
  const urls = []
  for (const item of comments.value) {
    for (const media of commentMediaItems(item)) {
      if (media.isImage) urls.push(media.src)
    }
  }
  return urls
}

/**
 * 收集工单附件区全部图片地址（跨分组按顺序），预览切换用。
 * @returns {Array<string>} 全部附件图片直链
 */
function allAttachmentImageUrls() {
  const urls = []
  for (const group of ticketAttachmentGroups.value) {
    for (const file of group.files) {
      if (isImageFile(file)) urls.push(buildTicketAttachmentUrl(ticketId.value, file.fileToken))
    }
  }
  return urls
}

/**
 * 预览评论中的图片：uni.previewImage 系统级遮罩层，支持左右滑动切换全工单图片。
 * @param {object} item 评论对象
 * @param {object} media 当前媒体项 {src, isImage}
 */
function previewCommentImage(item, media) {
  const urls = allCommentImageUrls()
  if (!urls.length) return
  const current = Math.max(urls.indexOf(media.src), 0)
  uni.previewImage({ urls, current })
}

/**
 * 预览工单附件图片：附件区全量图片间滑动切换。
 * @param {object} file 附件对象
 */
function previewAttachmentImage(file) {
  const urls = allAttachmentImageUrls()
  if (!urls.length) return
  const current = Math.max(urls.indexOf(buildTicketAttachmentUrl(ticketId.value, file.fileToken)), 0)
  uni.previewImage({ urls, current })
}

/**
 * 打开非图片媒体/附件：
 * 图片类走预览；文件类优先 uni.downloadFile 下载后用系统打开（App 端），
 * H5 无下载 API 时回退新窗口打开直链（浏览器自行处理预览/下载）。
 * @param {string} url 媒体直链
 * @param {string} [fileName] 文件名（H5 新窗口时仅提示用途）
 */
function openMediaUrl(url, fileName) {
  // #ifdef APP-PLUS
  uni.showLoading({ title: '下载中…' })
  uni.downloadFile({
    url,
    success: (res) => {
      uni.hideLoading()
      if (res.statusCode !== 200) {
        uni.showToast({ title: `下载失败（${res.statusCode}）`, icon: 'none' })
        return
      }
      uni.openDocument({
        filePath: res.tempFilePath,
        showMenu: true,
        fail: () => uni.showToast({ title: '无法打开此文件类型', icon: 'none' })
      })
    },
    fail: () => {
      uni.hideLoading()
      uni.showToast({ title: '下载失败', icon: 'none' })
    }
  })
  // #endif
  // #ifndef APP-PLUS
  window.open(url, '_blank')
  // #endif
}

/**
 * 拉取协同消息（web 端同款轻量分页接口，只查消息表，亚秒级返回）。
 * 仅在该 Tab 首次进入时调用一次；加载中在 Tab 内容区显示提示。
 */
async function fetchMessages() {
  tabLoading.value.messages = true
  try {
    const result = await getTicketMessagesPage(ticketId.value, 20)
    const data = result.data || {}
    messages.value = data.items || []
    messagesHasMore.value = !!data.hasMore
  } catch (e) {
    console.warn('[detail] 协同消息加载失败', e)
    uni.showToast({ title: e.message || '消息加载失败', icon: 'none' })
  } finally {
    tabLoading.value.messages = false
  }
}

/** 拉取日志拉取记录列表 */
async function fetchLogPulls() {
  tabLoading.value.logpull = true
  try {
    const result = await listTicketLogPulls(ticketId.value, { pageNum: 1, pageSize: 20 })
    logPulls.value = result.rows || []
  } catch (e) {
    console.warn('[detail] 日志拉取记录加载失败', e)
  } finally {
    tabLoading.value.logpull = false
  }
}

/** 拉取 AI 分析任务列表 */
async function fetchAiTasks() {
  tabLoading.value.ai = true
  try {
    const result = await listTicketAiAnalysisTasks(ticketId.value, { pageNum: 1, pageSize: 20 })
    aiTasks.value = result.rows || []
  } catch (e) {
    console.warn('[detail] AI 任务加载失败', e)
  } finally {
    tabLoading.value.ai = false
  }
}

/**
 * 拉取相似工单（web 端同款接口，limit=5 与 web 详情默认一致）。
 * status/message 为向量链路状态（ready/pending/missing/stale/error 等），
 * message 非空时面板以提示条展示但不隐藏已召回候选（与 web 口径一致）。
 */
async function fetchSimilarTickets() {
  tabLoading.value.similar = true
  try {
    const result = await getTicketSimilarTickets(ticketId.value, 5)
    const data = result.data || {}
    similarTickets.value = {
      status: String(data.status || 'ready'),
      message: String(data.message || ''),
      symptomTickets: Array.isArray(data.symptomTickets) ? data.symptomTickets : [],
      caseTickets: Array.isArray(data.caseTickets) ? data.caseTickets : []
    }
  } catch (e) {
    console.warn('[detail] 相似工单加载失败', e)
    similarTickets.value = {
      status: 'failed',
      message: e.message || '相似工单加载失败',
      symptomTickets: [],
      caseTickets: []
    }
  } finally {
    tabLoading.value.similar = false
  }
}

/**
 * 打开日志查看弹层（按记录维度准备并搜索该次拉取的日志）。
 * 仅成功落盘的记录可查看；其他状态点击后由准备接口返回具体失败原因。
 * @param {object} item 日志拉取记录行
 */
function openLogViewer(item) {
  if (!item || !item.id) {
    uni.showToast({ title: '当前记录缺少记录ID，无法查看日志', icon: 'none' })
    return
  }
  logViewerRecord.value = item
  logViewerVisible.value = true
}

/**
 * 加载工作流动态状态配置（与列表页 loadWorkflowStatus 同一归一化逻辑）。
 * 详情页右上角状态标签与列表共用同一数据源，保证两边文案/配色一致；
 * 失败时保持 null，回退本地默认枚举。
 */
async function loadWorkflowStatus() {
  try {
    const result = await getTicketWorkflow()
    const statuses = result.data && result.data.statuses ? result.data.statuses : []
    const options = statuses
      .map((item) => {
        const value = String(item.code || '').trim()
        if (!value) return null
        const fallback = TICKET_STATUS_OPTIONS.find((option) => option.value === value)
        return {
          label: String(item.name || (fallback && fallback.label) || value).trim(),
          value,
          type: (fallback && fallback.type) || 'info',
          orderNum: Number(item.orderNum != null ? item.orderNum : item.order_num || 0)
        }
      })
      .filter(Boolean)
      .sort((a, b) => a.orderNum - b.orderNum)
    workflowStatusOptions.value = options.length ? options : null
  } catch (e) {
    console.warn('[detail] 工作流配置加载失败，使用默认状态枚举', e)
    workflowStatusOptions.value = null
  }
}

/**
 * 状态编码转中文标签：优先动态 workflow 配置（与列表页同源），
 * 未命中回退默认枚举，仍无则显示原值兜底。
 */
function statusLabel(value) {
  const dynamic = workflowStatusOptions.value
  if (dynamic) {
    const found = dynamic.find((item) => item.value === value)
    if (found) return found.label
  }
  return getTicketStatusLabel(value)
}
/** 状态配色类名：先动态配置，回退默认映射 */
function statusColorType(value) {
  const dynamic = workflowStatusOptions.value
  if (dynamic) {
    const found = dynamic.find((item) => item.value === value)
    if (found && found.type) return found.type
  }
  return getTicketStatusColorType(value)
}
/** 优先级取色 */
function priorityColor(value) {
  return getPriorityColor(value)
}
/** 日志拉取状态配色：成功绿、失败红、中间态橙、其余灰 */
function logPullColorType(status) {
  const mapping = {
    success: 'success',
    failed: 'danger',
    exception: 'danger',
    cancelled: 'info'
  }
  return mapping[status] || 'warning'
}
/** AI 任务状态配色：完成绿、失败红、进行中橙、其余灰 */
function aiTaskColorType(status) {
  const mapping = {
    success: 'success',
    completed: 'success',
    failed: 'danger',
    cancelled: 'info'
  }
  return mapping[status] || 'warning'
}
/** 协同消息角色转中文 */
function messageRoleLabel(role) {
  const mapping = { user: '用户', ai: 'AI', developer: '开发', tester: '测试', system: '系统' }
  return mapping[role] || role || '未知'
}
/** 时间格式化为 YYYY-MM-DD HH:mm */
function formatTime(value) {
  if (!value) return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value)
  const pad = (n) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

/**
 * 日志拉取记录的拉取参数展示（对齐 web formatLogPullParameter）：
 * 按路径显示 path，按时间显示 modifyTime；都缺失时显示 -。
 */
function formatPullParam(row) {
  if (!row) return '-'
  const pullMethod = row.pullMethod || (String(row.path || '').trim() ? 'path' : 'time')
  if (pullMethod === 'path') {
    const path = String(row.path || '').trim()
    return path ? `路径 ${path}` : '-'
  }
  const modifyTime = String(row.modifyTime || '').trim()
  return modifyTime ? `时间 ${modifyTime}` : '-'
}

/**
 * 门店搜索选择选项 label（对齐 web buildStoreOptionLabel）：
 * 「门店名称 [org_no] (sap_org_no)」，缺失部分跳过。
 */
function formatStoreOptionLabel(store) {
  if (!store) return '-'
  const name = String(store.storeName || '').trim()
  const orgNo = String(store.storeCode || store.storeId || '').trim()
  const sapOrgNo = String(store.sapOrgNo || '').trim()
  return [name, orgNo ? `[${orgNo}]` : '', sapOrgNo ? `(${sapOrgNo})` : '']
    .filter(Boolean)
    .join(' ')
}

/** 商家搜索选择组件选项（value=编号，label=「编号 - 名称」） */
const vendorSelectOptions = computed(() =>
  logPullVendorOptions.value.map((item) => ({ value: item.venderNo, label: item.label }))
)

/** 门店搜索选择组件选项（value=org_no，label=「名称 [org_no] (sap)」） */
const storeSelectOptions = computed(() =>
  logPullStoreOptions.value.map((item) => ({
    value: String(item.storeId || '').trim(),
    label: formatStoreOptionLabel(item)
  }))
)

/** 打开评论弹层 */
function openCommentInput() {
  commentContent.value = ''
  commentInternal.value = false
  clearCommentImages()
  clearCommentFiles()
  commentMentions.value = []
  clearMentionState()
  mentionDismissedAt = -1
  commentPopupVisible.value = true
}

/**
 * 评论弹层选择图片（相册/拍摄），选图后逐张即时上传飞书换 image_key。
 * 上传失败自动从图片条移除（request 层已 toast 失败原因，这里静默清理避免重复提示）。
 */
function chooseCommentImages() {
  if (commentInternal.value) {
    uni.showToast({ title: '内部评论暂不支持图片', icon: 'none' })
    return
  }
  const remaining = MAX_COMMENT_IMAGES - commentImages.value.length
  if (remaining <= 0) {
    uni.showToast({ title: `单条评论最多 ${MAX_COMMENT_IMAGES} 张图片`, icon: 'none' })
    return
  }
  uni.chooseImage({
    count: remaining,
    sizeType: ['compressed'],
    success: (res) => {
      const paths = Array.isArray(res.tempFilePaths) ? res.tempFilePaths : []
      paths.forEach((tempPath) => uploadCommentImageAsync(tempPath))
    }
  })
}

/**
 * 上传单张评论图片：先在图片条占位（本地临时路径预览 + 上传中遮罩），
 * 成功后回填 image_key；失败从图片条移除。
 * @param {string} tempPath uni.chooseImage 返回的本地临时路径
 */
async function uploadCommentImageAsync(tempPath) {
  // 必须用 reactive 包裹：本地引用与数组内元素为同一代理，上传完成的字段修改才能触发视图更新；
  // 直接改 push 前捕获的普通对象会绕过响应式代理，表现为"最后一张一直显示上传中、发送按钮不可用"
  const item = reactive({ tempPath, imageKey: '', uploading: true })
  commentImages.value.push(item)
  try {
    const result = await uploadTicketCommentImage(tempPath)
    const imageKey = String((result && result.data && result.data.imageKey) || '').trim()
    if (!imageKey) throw new Error('缺少 imageKey')
    item.imageKey = imageKey
    item.uploading = false
  } catch (e) {
    commentImages.value = commentImages.value.filter((img) => img !== item)
  }
}

/**
 * 移除一张已选评论图片。
 * @param {number} index 图片条序号
 */
function removeCommentImage(index) {
  commentImages.value.splice(index, 1)
}

/**
 * 预览已选评论图片（发布前预览本地临时文件）。
 * @param {number} index 当前点击的图片序号
 */
function previewCommentImages(index) {
  const urls = commentImages.value.map((img) => img.tempPath)
  if (!urls.length) return
  uni.previewImage({ urls, current: index })
}

/** 清空全部已选评论图片（打开弹层/切换内部评论时调用） */
function clearCommentImages() {
  commentImages.value = []
}

/**
 * 评论弹层选择文件（二期）：
 * - App-Plus（Android/iOS）：uni.chooseFile 不支持，走 plus.gallery/plus.io 不可行，
 *   实际用 uni.chooseFile 仅 H5 可用——App 端用 plus.android 意图过重，收敛为
 *   条件编译：APP-PLUS 用 plus.io 选择器（ACTION_GET_CONTENT），H5 用 input[type=file]；
 * - 本地先预校验文件名与大小（≤30MB），不支持的文件不上传飞书；
 * - 文件与文字/图片混排时弹确认（发送时将拆分为多条消息），用户可取消。
 */
function chooseCommentFiles() {
  if (commentInternal.value) {
    uni.showToast({ title: '内部评论暂不支持文件', icon: 'none' })
    return
  }
  const remaining = MAX_COMMENT_FILES - commentFiles.value.length
  if (remaining <= 0) {
    uni.showToast({ title: `单条评论最多 ${MAX_COMMENT_FILES} 个文件`, icon: 'none' })
    return
  }
  // #ifdef APP-PLUS
  chooseCommentFilePlus(remaining)
  // #endif
  // #ifndef APP-PLUS
  chooseCommentFileH5(remaining)
  // #endif
}

// #ifdef APP-PLUS
/**
 * App 端文件选择：走系统文件选择器（ACTION_GET_CONTENT，mime 为"任意类型"通配，
 * 任意扩展名可选）。选取结果为 content:// 协议地址，需复制到应用临时目录
 * 才能被 uni.uploadFile 读取（plus.io 解析 content 协议）。
 * @param {number} remaining 剩余可选文件数
 */
function chooseCommentFilePlus(remaining) {
  if (remaining < 1) return
  if (typeof plus === 'undefined' || !plus || !plus.android) {
    uni.showToast({ title: '当前环境不支持选择文件', icon: 'none' })
    return
  }
  // 确保上传临时目录存在（convertLocalFileSystemURL 对不存在目录的 FileOutputStream 会抛 FileNotFoundException）
  plus.io.resolveLocalFileSystemURL('_doc/', (docEntry) => {
    docEntry.getDirectory('comment_upload', { create: true }, () => {
      const main = plus.android.runtimeMainActivity()
      const Intent = plus.android.importClass('android.content.Intent')
      const intent = new Intent(Intent.ACTION_GET_CONTENT)
      intent.setType('*/*')
      intent.addCategory(Intent.CATEGORY_OPENABLE)
      plus.android.importClass(intent)
      main.startActivityForResult(
        plus.android.invoke('android.content.Intent', 'createChooser', intent, '选择文件'),
        (event) => {
          const uri = event && event.uri
          if (!uri) return
          resolveContentUriToTemp(uri, (tempPath, fileName) => {
            if (tempPath) uploadCommentFileAsync(tempPath, fileName)
          })
        }
      )
    }, () => {
      uni.showToast({ title: '创建上传目录失败', icon: 'none' })
    })
  }, () => {
    uni.showToast({ title: '存储不可用', icon: 'none' })
  })
}

/**
 * 把 content:// 协议地址复制为应用临时文件（uni.uploadFile 只认本地路径）。
 * 文件名优先从查询参数 displayName 取，取不到用时间戳兜底（扩展名保留）。
 * @param {string} contentUri content:// 开头的系统文件地址
 * @param {Function} callback 回调 (tempPath, fileName)
 */
function resolveContentUriToTemp(contentUri, callback) {
  if (typeof plus === 'undefined' || !plus || !plus.android) {
    uni.showToast({ title: '当前环境不支持读取文件', icon: 'none' })
    callback(null, null)
    return
  }
  try {
    const Activity = plus.android.runtimeMainActivity()
    const resolver = Activity.getContentResolver()
    const JavaUri = plus.android.invoke('android.net.Uri', 'parse', contentUri)
    // 查询显示名
    let displayName = ''
    try {
      const cursor = resolver.query(JavaUri, null, null, null, null)
      if (cursor && cursor.moveToFirst()) {
        displayName = String(cursor.getString(cursor.getColumnIndex('_display_name')) || '')
      }
      if (cursor) cursor.close()
    } catch (e) {
      displayName = ''
    }
    if (!displayName) {
      const tail = String(contentUri).split('/').pop() || ''
      displayName = tail.includes('.') ? tail : `file_${Date.now()}`
    }
    // 打开输入流复制到临时目录
    const stream = resolver.openInputStream(JavaUri)
    const tempName = `comment_file_${Date.now()}_${displayName}`
    const savePath = `_doc/comment_upload/${tempName}`
    const outFile = plus.io.convertLocalFileSystemURL(savePath)
    const FileOutputStream = plus.android.invoke('java.io.FileOutputStream', 'new', outFile)
    const buffer = plus.android.invoke('java.lang.reflect.Array', 'newInstance', plus.android.invoke('java.lang.Byte', 'TYPE'), 8192)
    let len = 0
    // eslint-disable-next-line no-constant-condition
    while (true) {
      len = stream.read(buffer)
      if (len <= 0) break
      FileOutputStream.write(buffer, 0, len)
    }
    FileOutputStream.flush()
    FileOutputStream.close()
    stream.close()
    callback(savePath, displayName)
  } catch (e) {
    console.warn('content uri resolve failed', e)
    uni.showToast({ title: '读取文件失败，请重试', icon: 'none' })
    callback(null, null)
  }
}
// #endif

// #ifndef APP-PLUS
/**
 * H5 端文件选择：动态 input[type=file]，选择即上传（uni.uploadFile 兼容 H5 Blob 路径）。
 * @param {number} remaining 剩余可选文件数
 */
function chooseCommentFileH5(remaining) {
  if (remaining < 1) return
  const input = document.createElement('input')
  input.type = 'file'
  input.multiple = remaining > 1
  input.onchange = () => {
    const files = Array.from(input.files || []).slice(0, remaining)
    files.forEach((file) => {
      const path = URL.createObjectURL(file)
      uploadCommentFileAsync(path, file.name, () => URL.revokeObjectURL(path))
    })
  }
  input.click()
}
// #endif

/**
 * 上传一个评论文件：本地预校验名称与大小 → 混排确认 → 芯片占位上传中 →
 * 成功回填 file_key；失败从文件条移除（request 层已 toast 失败原因）。
 * @param {string} filePath 本地文件路径
 * @param {string} fileName 原始文件名（App 端由 content 协议解析，H5 端由 File.name 取）
 * @param {Function} [onCleanup] 上传结束后的本地资源清理回调（H5 revoke objectURL）
 */
async function uploadCommentFileAsync(filePath, fileName, onCleanup) {
  const cleanName = String(fileName || '').trim()
  if (!cleanName || cleanName.startsWith('.')) {
    uni.showToast({ title: '文件名不能为空，请重命名后再上传', icon: 'none' })
    if (onCleanup) onCleanup()
    return
  }
  const fileSize = await getCommentFileSize(filePath)
  if (fileSize > MAX_COMMENT_FILE_BYTES) {
    uni.showToast({ title: `「${cleanName}」超过 30MB，未上传`, icon: 'none' })
    if (onCleanup) onCleanup()
    return
  }
  if (hasFileMixedContent.value) {
    const confirmed = await new Promise((resolve) => {
      uni.showModal({
        title: '文件将拆分发送',
        content: `「${cleanName}」无法与文字/图片合并在同一条消息中，发送时将拆分为独立消息（正文一条、文件一条）。仍要添加吗？`,
        confirmText: '仍要添加',
        cancelText: '取消',
        success: (res) => resolve(Boolean(res.confirm)),
        fail: () => resolve(false)
      })
    })
    if (!confirmed) {
      if (onCleanup) onCleanup()
      return
    }
  }
  const previewId = `file_local_${Date.now()}_${commentFileSeq}`
  commentFileSeq += 1
  // 必须用 reactive 包裹（同图片上传：直接改普通对象绕过响应式代理会"最后上传的一直转圈"）
  const item = reactive({ previewId, filePath, fileKey: '', fileName: cleanName, fileType: '', uploading: true })
  commentFiles.value.push(item)
  try {
    const result = await uploadTicketCommentFile(filePath)
    const fileKey = String((result && result.data && result.data.fileKey) || '').trim()
    const fileType = String((result && result.data && result.data.fileType) || 'stream').trim()
    if (!fileKey) throw new Error('缺少 fileKey')
    item.fileKey = fileKey
    item.fileType = fileType || 'stream'
    item.uploading = false
  } catch (e) {
    commentFiles.value = commentFiles.value.filter((file) => file !== item)
  } finally {
    if (onCleanup) onCleanup()
  }
}

/**
 * 读取本地文件大小（字节）：H5 端 fetch Blob 取 size；App 端 plus.io 属性；
 * 取不到（环境不支持）返回 0 放行，交给后端 30MB 校验兜底。
 * @param {string} filePath 本地文件路径
 * @returns {Promise<number>} 文件字节数；取不到返回 0
 */
async function getCommentFileSize(filePath) {
  // #ifndef APP-PLUS
  try {
    const response = await fetch(filePath)
    const blob = await response.blob()
    return Number(blob.size || 0)
  } catch (e) {
    return 0
  }
  // #endif
  // #ifdef APP-PLUS
  try {
    return await new Promise((resolve) => {
      const plus = window.plus || (typeof plus !== 'undefined' ? plus : null)
      if (!plus) return resolve(0)
      plus.io.resolveLocalFileSystemURL(filePath, (entry) => {
        entry.file((fileInfo) => resolve(Number(fileInfo.size || 0)), () => resolve(0))
      }, () => resolve(0))
    })
  } catch (e) {
    return 0
  }
  // #endif
}

/**
 * 移除一个已选评论文件（已上传的 file_key 不作废，飞书侧无成本）。
 * @param {number} index 文件条序号
 */
function removeCommentFile(index) {
  commentFiles.value.splice(index, 1)
}

/** 清空全部已选评论文件（打开弹层/切换内部评论/提交成功时调用） */
function clearCommentFiles() {
  commentFiles.value = []
}

/**
 * 切换内部评论勾选：内部评论语义为仅系统内可见、不外发，
 * 不支持图片与文件（与 web 端口径一致），勾选时清空已选媒体并提示。
 */
function toggleCommentInternal() {
  commentInternal.value = !commentInternal.value
  if (commentInternal.value && (commentImages.value.length || commentFiles.value.length)) {
    clearCommentImages()
    clearCommentFiles()
    uni.showToast({ title: '内部评论不支持图片与文件，已清空', icon: 'none' })
  }
}

/**
 * 清空 @ 人选择状态（打开评论弹层/关闭弹层/选中后/片段结束复用）。
 * 不重置 mentionDismissedAt：手动关闭弹窗后同一位置的 @ 不再自动唤起，
 * 重新打开评论弹层或选中人员时才复位。
 */
function clearMentionState() {
  if (mentionSearchTimer) {
    clearTimeout(mentionSearchTimer)
    mentionSearchTimer = null
  }
  mentionOptions.value = []
  mentionLoading.value = false
  mentionQuery.value = ''
  mentionPopupVisible.value = false
  mentionRangeStart = -1
  mentionRangeEnd = -1
}

/**
 * 防抖搜索群成员（弹窗搜索框与 @ 触发时共用）。
 * 服务端已按 openId 聚合去重（同一人多群只返回一行，chats 汇总所在群），
 * 前端仅做 openId 兜底排重与无效行过滤，并携带 ticketId 获取"不在本群"标识。
 * @param {string} query 搜索关键字（空串时清空候选不搜索）
 */
function scheduleMentionSearch(query) {
  if (mentionSearchTimer) clearTimeout(mentionSearchTimer)
  if (!query) {
    mentionOptions.value = []
    mentionLoading.value = false
    return
  }
  mentionSearchTimer = setTimeout(() => {
    mentionSearchTimer = null
    mentionLoading.value = true
    searchTicketGroupMembers(query, { limit: 20, ticketId: ticketId.value })
      .then((result) => {
        const rows = (result && result.data && Array.isArray(result.data.rows)) ? result.data.rows : []
        // 按 openId 兜底排重（同名不同人是不同 open_id，保留区分；后端已按 openId 聚合，正常不会重复）
        const seen = new Set()
        mentionOptions.value = rows.filter((row) => {
          const openId = String(row.openId || '').trim()
          const name = String(row.name || '').trim()
          if (!name) return false
          // openId 缺失（异常数据）退化为按姓名排重
          const key = openId || `name:${name}`
          if (seen.has(key)) return false
          seen.add(key)
          return true
        })
      })
      .catch(() => {
        // 权限不足或未同步群成员时静默降级：不影响正常评论
        mentionOptions.value = []
      })
      .finally(() => {
        mentionLoading.value = false
      })
  }, 300)
}

/**
 * 评论输入事件：检测光标前最近的 @ 片段并唤起人员选择弹窗。
 * 交互：刚输入 @（片段为空）直接弹窗等待搜索；@ 后直接打字（弹窗外的旧输入习惯）
 * 则把片段带入弹窗搜索框。@ 后出现空白/标点等分隔符视为片段结束、关闭弹窗。
 * uni-app textarea 的 input 事件在 H5 有 cursor、小程序可能没有，
 * 无 cursor 时退化为从全文末尾往前找（多数场景等价）。
 * @param {object} event uni-app input 事件（event.detail.value / cursor）
 */
function handleCommentInput(event) {
  const detail = (event && event.detail) || {}
  const text = String(detail.value != null ? detail.value : commentContent.value || '')
  const cursor = typeof detail.cursor === 'number' ? detail.cursor : text.length
  // 光标前最近的一个 @：后一个 @ 出现会覆盖前一个片段（连续 @ 人场景）
  const before = text.slice(0, cursor)
  const atIdx = before.lastIndexOf('@')
  if (atIdx < 0) {
    clearMentionState()
    return
  }
  // @ 后到光标之间出现空白/逗号等分隔符视为片段结束，不再唤起
  const fragment = before.slice(atIdx + 1)
  if (/[\s，,。；;：:！!？?、]/.test(fragment)) {
    clearMentionState()
    return
  }
  // 同一位置的 @ 已被用户手动关闭（如正在输入含 @ 的普通文本），不再自动唤起
  if (atIdx === mentionDismissedAt) {
    return
  }
  mentionRangeStart = atIdx
  mentionRangeEnd = cursor
  mentionPopupVisible.value = true
  const query = fragment.trim()
  if (mentionQuery.value !== query) {
    mentionQuery.value = query
  }
  scheduleMentionSearch(query)
}

/**
 * 弹窗搜索框输入：按弹窗内的搜索词重新防抖搜索。
 */
function onMentionQueryInput() {
  scheduleMentionSearch(String(mentionQuery.value || '').trim())
}

/**
 * 关闭 @ 人选择弹窗（取消语义）：保留 textarea 中已输入的 @，
 * 记录该位置避免继续输入时同一 @ 反复唤起；选中人员或重开评论弹层时复位。
 */
function cancelMentionPopup() {
  mentionDismissedAt = mentionRangeStart
  clearMentionState()
}

/**
 * 点选 @ 候选：把「@ + 搜索片段」整段替换为「@姓名 」并关闭弹窗。
 * 服务端下发飞书前会按群成员缓存把 @姓名 解析为真实 at 标签（与 web 端同链路）。
 * 替换按片段范围（@ 起点 → 触发时光标）裁剪，textarea 中不残留搜索词。
 * @param {object} member 命中的群成员（name/email）
 */
function pickMention(member) {
  const name = String((member && member.name) || '').trim()
  if (!name || mentionRangeStart < 0) {
    clearMentionState()
    return
  }
  const text = String(commentContent.value || '')
  const end = Math.min(mentionRangeEnd, text.length)
  commentContent.value = `${text.slice(0, mentionRangeStart)}@${name} ${text.slice(end)}`
  const openId = String((member && member.openId) || '').trim()
  if (openId && !commentMentions.value.some((m) => m.name === name && m.openId === openId)) {
    commentMentions.value.push({ name, openId })
  }
  mentionDismissedAt = -1
  clearMentionState()
}

/**
 * 手动翻译工单描述。
 * 后端同步翻译并回写译文；成功后刷新 summary 拿最新译文，自动切到译文 Tab。
 */
async function handleTranslate() {
  if (translating.value) return
  translating.value = true
  try {
    await translateTicketDescription(ticketId.value)
    // 翻译成功后重新拉概览拿译文（只刷数据不重置 Tab 状态）
    const result = await getTicketSummary(ticketId.value)
    ticket.value = result.data || result
    descTab.value = 'translation'
    descCollapsed.value = false
    uni.showToast({ title: '翻译完成', icon: 'success' })
  } catch (e) {
    uni.showToast({ title: e.message || '翻译失败', icon: 'none' })
  } finally {
    translating.value = false
  }
}

/**
 * 复制描述区块当前 Tab 的内容（剪贴板能力统一在 utils/clipboard，AI 详情区块与日志查看等场景共用）：
 * 原文 Tab 复制工单描述，译文 Tab 复制 AI 译文。
 * 内容为空时提示原因（暂无描述/暂无译文），不把占位文案复制进剪贴板。
 */
function copyDescription() {
  const isOriginal = descTab.value === 'original'
  const text = isOriginal
    ? String((ticket.value && ticket.value.description) || '').trim()
    : aiTranslationText.value
  if (!text) {
    uni.showToast({ title: isOriginal ? '暂无描述' : '暂无译文', icon: 'none' })
    return
  }
  copyText(text)
}

/**
 * 提交评论。
 * 图片随 attachments.comment_images、文件随 attachments.comment_files 提交
 * （选图/选文件阶段已换好内容键）；允许纯图/纯文件评论（无文本有媒体放行），
 * 内部评论不支持图片与文件；
 * 文件与文字/图片混排时先弹最终确认（飞书 post 不支持 file 元素，
 * 发送时拆分为 1 条正文 + N 条文件消息），取消则留在编辑态。
 */
async function submitComment() {
  if (commentImagesUploading.value || commentFilesUploading.value) {
    uni.showToast({ title: '图片/文件正在上传，请稍候', icon: 'none' })
    return
  }
  if (commentInternal.value && (commentImages.value.length || commentFiles.value.length)) {
    uni.showToast({ title: '内部评论暂不支持图片与文件', icon: 'none' })
    return
  }
  const trimmedFiles = commentFiles.value.filter((file) => file.fileKey)
  const trimmedContent = commentContent.value.trim()
  const mixed = trimmedFiles.length > 0 && (Boolean(trimmedContent) || commentImages.value.length > 0)
  if (mixed) {
    const confirmed = await new Promise((resolve) => {
      uni.showModal({
        title: '文件将拆分发送',
        content: `文件附件无法与文字/图片合并在同一条消息中，发送时将拆分为 ${1 + trimmedFiles.length} 条消息（正文一条、文件各一条）。是否立即发送？`,
        confirmText: '立即发送',
        cancelText: '取消',
        success: (res) => resolve(Boolean(res.confirm)),
        fail: () => resolve(false)
      })
    })
    if (!confirmed) return
  }
  const payload = {
    content: trimmedContent,
    isInternal: commentInternal.value
  }
  // mentions 按正文实际出现的 @姓名 过滤（用户选完又删掉的场景）；与媒体合并进 attachments
  const contentText = String(payload.content || '')
  const usedMentions = commentMentions.value.filter((m) => contentText.includes(`@${m.name}`))
  if (commentImages.value.length || usedMentions.length || trimmedFiles.length) {
    payload.attachments = {}
    if (commentImages.value.length) {
      payload.attachments.comment_images = commentImages.value.map((img) => ({ image_key: img.imageKey }))
    }
    if (trimmedFiles.length) {
      payload.attachments.comment_files = trimmedFiles.map((file) => ({
        file_key: file.fileKey,
        file_name: file.fileName,
        file_type: file.fileType || 'stream'
      }))
    }
    if (usedMentions.length) {
      payload.attachments.mentions = usedMentions.map((m) => ({ name: m.name, openId: m.openId }))
    }
  }
  submitting.value = true
  try {
    await addTicketComment(ticketId.value, payload)
    uni.showToast({ title: '评论成功', icon: 'success' })
    commentPopupVisible.value = false
    clearCommentImages()
    clearCommentFiles()
    commentMentions.value = []
    clearMentionState()
    tabLoaded.value.comments = false
    fetchComments()
  } catch (e) {
    uni.showToast({ title: e.message || '评论失败', icon: 'none' })
  } finally {
    submitting.value = false
  }
}

/** 打开状态流转弹层 */
function openStatusPopup() {
  selectedStatus.value = ''
  statusComment.value = ''
  statusPopupVisible.value = true
}

/** 提交状态流转 */
async function submitStatus() {
  submitting.value = true
  try {
    await changeTicketStatus(ticketId.value, {
      toStatus: selectedStatus.value,
      comment: statusComment.value.trim() || undefined
    })
    uni.showToast({ title: '流转成功', icon: 'success' })
    statusPopupVisible.value = false
    // 流转后刷新概览状态
    fetchSummary()
  } catch (e) {
    uni.showToast({ title: e.message || '流转失败', icon: 'none' })
  } finally {
    submitting.value = false
  }
}

/** 打开转派弹层 */
function openAssignPopup() {
  assignUserId.value = ''
  assignUserName.value = ''
  assignReason.value = ''
  assignPopupVisible.value = true
}

/** 提交转派 */
async function submitAssign() {
  submitting.value = true
  try {
    // 后端 TicketAssignModel：toUserId / toUserName / reason（camelCase）
    const payload = {}
    if (assignUserId.value) payload.toUserId = assignUserId.value
    if (assignUserName.value.trim()) payload.toUserName = assignUserName.value.trim()
    if (assignReason.value.trim()) payload.reason = assignReason.value.trim()
    await assignTicket(ticketId.value, payload)
    uni.showToast({ title: '转派成功', icon: 'success' })
    assignPopupVisible.value = false
    fetchSummary()
  } catch (e) {
    uni.showToast({ title: e.message || '转派失败', icon: 'none' })
  } finally {
    submitting.value = false
  }
}

/**
 * 打开日志拉取弹层并回填参数（回填优先级对齐 web 端 applyTicketDetailLogPullPrefill）：
 * 1. 全量详情扩展上下文 externalSync.source / extraData.log_pull_hints
 * 2. 概览 latestLogPull（最近一次拉取记录）
 * 3. vendorId 兜底：项目商家映射（GET /ticket/log-pull/project-vendor-maps/options）
 * 回填完成后按 vendorId+环境 加载门店选项并计算命中状态（对齐 web 的命中提示体验）。
 * 修改日期无回填来源时默认今天；projectId 为 BIGINT，字符串传递不做 Number 转换。
 */
async function openLogPullPopup() {
  const now = new Date()
  const pad = (n) => String(n).padStart(2, '0')
  logPullForm.value.modifyTime = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`
  logPullStoreOptions.value = []
  logPullStoreMatchState.value = 'empty'
  selectedParamExample.value = ''
  logPullPopupVisible.value = true
  // 商家列表并行加载（弹窗打开即拉，命中选项后下拉展示「编号 - 名称」）
  loadLogPullVendorOptions()
  await applyLogPullPrefill()
  await loadLogPullStoreOptions()
}

/**
 * 加载当前商家在当前环境下的门店选项，并计算回填 storeId 的命中状态。
 * storeId 命中选项（org_no/storeCode 精确匹配）→ matched；
 * 选项已加载但未命中 → unmatched（提交时二次确认，对齐 web 提交规则）；
 * 未填 → empty。选项加载失败视为 unmatched（与 web 口径一致）。
 * @returns {Promise<void>}
 */
async function loadLogPullStoreOptions() {
  const form = logPullForm.value
  const venderNo = String(form.vendorId || '').trim()
  if (!venderNo) {
    logPullStoreOptions.value = []
    logPullStoreMatchState.value = 'empty'
    return
  }
  logPullStoreLoading.value = true
  try {
    const result = await getLogPullVendorStoreOptions(venderNo, String(form.environment || '').trim())
    const data = result.data || {}
    logPullStoreOptions.value = Array.isArray(data.stores) ? data.stores : []
  } catch (e) {
    console.warn('[detail] 门店选项加载失败', e)
    logPullStoreOptions.value = []
  } finally {
    logPullStoreLoading.value = false
    evaluateStoreMatchState()
  }
}

/** 商家搜索选择选项（label =「venderNo - 名称」，对齐 web buildVendorOptionLabel） */
const logPullVendorOptions = ref([])
const logPullVendorLoading = ref(false)

/**
 * 拉取商家列表（不带 vender_no 调接口拿全量 vendors，一次加载缓存复用）。
 * 失败静默：选项为空时用户仍可通过 allow-create 手输编号。
 */
async function loadLogPullVendorOptions() {
  if (logPullVendorOptions.value.length || logPullVendorLoading.value) return
  logPullVendorLoading.value = true
  try {
    const result = await getLogPullVendorStoreOptions('', '')
    const data = result.data || {}
    const vendors = Array.isArray(data.vendors) ? data.vendors : []
    logPullVendorOptions.value = vendors.map((item) => {
      const no = String(item.venderNo || '').trim()
      const name = String(item.vendorName || '').trim()
      return { venderNo: no, vendorName: name, label: [no, name].filter(Boolean).join(' - ') }
    })
    // 同一响应顺带返回平台配置的参数示例（modifyTime/path 示例），供按路径拉取时快捷填入
    logPullParameterExamples.value = Array.isArray(data.parameterExamples) ? data.parameterExamples : []
  } catch (e) {
    console.warn('[detail] 商家选项加载失败，可手输编号', e)
    logPullVendorOptions.value = []
    logPullParameterExamples.value = []
  } finally {
    logPullVendorLoading.value = false
  }
}

/** 根据当前表单 storeId 与门店选项计算命中状态（匹配只按 org_no 空间，对齐 web） */
function evaluateStoreMatchState() {
  const storeId = String(logPullForm.value.storeId || '').trim()
  if (!storeId) {
    logPullStoreMatchState.value = 'empty'
    return
  }
  const options = logPullStoreOptions.value
  if (!options.length) {
    logPullStoreMatchState.value = 'unmatched'
    return
  }
  const matched = options.some(
    (item) =>
      String(item.storeId || '').trim() === storeId ||
      String(item.storeCode || '').trim() === storeId
  )
  logPullStoreMatchState.value = matched ? 'matched' : 'unmatched'
}

/**
 * 商家值变化（搜索选择或手输）：
 * v-model 已先写回 vendorId，这里负责联动语义——清空门店选项与命中状态后按新商家重新加载。
 * 组件只在值真正变化时 emit change，展开/收起不会误触发。
 */
function onVendorChange() {
  logPullStoreOptions.value = []
  logPullStoreMatchState.value = 'empty'
  loadLogPullStoreOptions()
}

/** 门店值变化（搜索选择或手输）：v-model 已写回 storeId，统一重算命中状态 */
function onStoreChange() {
  evaluateStoreMatchState()
}

/** 环境切换：重置门店选项后按新环境重新加载（门店配置按环境隔离） */
function onEnvironmentChange(env) {
  logPullForm.value.environment = env
  logPullStoreOptions.value = []
  logPullStoreMatchState.value = 'empty'
  loadLogPullStoreOptions()
}

/** 门店命中提示文案（对齐 web storeHintMessage 的核心语义） */
const storeHint = computed(() => {
  const state = logPullStoreMatchState.value
  const storeId = String(logPullForm.value.storeId || '').trim()
  if (state === 'matched') {
    const hit = logPullStoreOptions.value.find(
      (item) =>
        String(item.storeId || '').trim() === storeId ||
        String(item.storeCode || '').trim() === storeId
    )
    const name = String((hit && hit.storeName) || '').trim()
    return { type: 'info', text: name ? `已匹配门店 ${name}（org_no=${hit.storeId}）` : `已匹配门店 org_no=${storeId}` }
  }
  if (state === 'unmatched') {
    return {
      type: 'warning',
      text: logPullStoreOptions.value.length
        ? `门店 "${storeId}" 未匹配到当前商家门店配置，请确认 org_no 是否正确（提交时会二次确认）`
        : '当前商家的门店配置未加载或为空，请确认 org_no 是否正确（提交时会二次确认）'
    }
  }
  return null
})

/**
 * 按来源优先级回填日志拉取表单。
 * storeId 只接受 org_no 空间的值；log_pull_hints.sourceStoreCode 是 store_code 空间
 * （仅展示映射关系），绝不回填进 storeId 提交字段（web 端同规则）。
 * @returns {Promise<void>}
 */
async function applyLogPullPrefill() {
  const detail = ticket.value || {}
  const extraData = detail.extraData || detail.extra_data || {}
  const externalSync = extraData.externalSync || extraData.external_sync || {}
  const source = externalSync.source || {}
  const logPullHints = extraData.logPullHints || extraData.log_pull_hints || {}
  const latestLogPull = detail.latestLogPull || detail.latest_log_pull || {}

  const form = logPullForm.value
  const vendorId = pickFirstFilled([
    source.vendorId, source.vendor_id,
    logPullHints.vendorId, logPullHints.vendor_id,
    latestLogPull.vendorId, latestLogPull.vendor_id
  ])
  const storeId = pickFirstFilled([
    source.storeId, source.store_id,
    logPullHints.storeId, logPullHints.store_id,
    latestLogPull.storeId, latestLogPull.store_id
  ])
  const posNo = pickFirstFilled([
    source.posNo, source.pos_no, source.posId, source.pos_id, source.scoNo, source.sco_no,
    logPullHints.posNo, logPullHints.pos_no,
    latestLogPull.posNo, latestLogPull.pos_no
  ])
  const modifyTime = pickFirstFilled([
    source.modifyTime, source.modify_time, source.logDate, source.log_date,
    logPullHints.modifyTime, logPullHints.modify_time,
    latestLogPull.modifyTime, latestLogPull.modify_time
  ])

  // 有值才覆盖，避免把用户已填内容清掉；modifyTime 截到日期（YYYY-MM-DD）
  if (vendorId !== undefined) form.vendorId = String(vendorId).trim()
  if (storeId !== undefined) form.storeId = String(storeId).trim()
  if (posNo !== undefined && Number(posNo) > 0) form.posNo = String(posNo).trim()
  if (modifyTime !== undefined) form.modifyTime = String(modifyTime).trim().slice(0, 10)

  // 各来源都未取到 vendorId 时，按工单项目查商家映射兜底（web 端 applyProjectVendorMapping 同款）
  if (vendorId === undefined && !String(form.vendorId).trim()) {
    try {
      const mapResult = await listProjectVendorMapOptions()
      const options = Array.isArray(mapResult.data) ? mapResult.data : []
      const projectId = Number(detail.projectId)
      if (projectId) {
        const mapping = options.find((item) => Number(item.projectId) === projectId)
        const venderNo = String((mapping && mapping.venderNo) || '').trim()
        if (venderNo) form.vendorId = venderNo
      }
    } catch (e) {
      console.warn('[detail] 项目商家映射加载失败，跳过 vendor 兜底', e)
    }
  }
}

/** 提交日志拉取申请 */
async function submitLogPull() {
  const form = logPullForm.value
  if (!String(form.vendorId).trim()) {
    uni.showToast({ title: 'vendorId 不能为空', icon: 'none' })
    return
  }
  if (!String(form.storeId).trim()) {
    uni.showToast({ title: '门店 org_no 不能为空', icon: 'none' })
    return
  }
  if (!String(form.posNo).trim()) {
    uni.showToast({ title: 'POS 编号不能为空', icon: 'none' })
    return
  }
  if (form.pullMethod !== 'path' && !String(form.modifyTime).trim()) {
    uni.showToast({ title: '修改日期不能为空', icon: 'none' })
    return
  }
  if (form.pullMethod === 'path' && !String(form.path).trim()) {
    uni.showToast({ title: 'path 不能为空', icon: 'none' })
    return
  }
  // 门店未命中商家配置时二次确认（对齐 web 提交规则：放行手输新店，拦住误填/串店编码）
  if (logPullStoreMatchState.value === 'unmatched') {
    uni.showModal({
      title: '门店未匹配',
      content: `门店 "${String(form.storeId).trim()}" 未匹配到当前商家门店配置，确认按 org_no 直接提交？`,
      success: (res) => {
        if (res.confirm) doSubmitLogPull()
      }
    })
    return
  }
  doSubmitLogPull()
}

/** 校验通过后实际提交（环境值随 payload 一并提交） */
async function doSubmitLogPull() {
  const form = logPullForm.value
  submitting.value = true
  try {
    // 后端 TicketLogPullCreateModel（camelCase）；environment 为 "KEY" 或 "KEY:item"
    const payload = {
      environment: String(form.environment || '').trim() || undefined,
      vendorId: Number(form.vendorId),
      storeId: String(form.storeId).trim(),
      posNo: Number(form.posNo),
      commandDataType: form.commandDataType,
      autoAiEnabled: form.autoAiEnabled
    }
    if (form.pullMethod === 'path') {
      payload.path = String(form.path).trim()
    } else {
      payload.modifyTime = String(form.modifyTime).trim()
    }
    await addTicketLogPull(ticketId.value, payload)
    uni.showToast({ title: '日志拉取任务已提交', icon: 'success' })
    logPullPopupVisible.value = false
    // 刷新记录列表与概览（processStatus 可能变化）
    tabLoaded.value.logpull = false
    fetchLogPulls()
    fetchSummary()
  } catch (e) {
    uni.showToast({ title: e.message || '提交失败', icon: 'none' })
  } finally {
    submitting.value = false
  }
}

/** 打开发起 AI 弹层（默认收起高级参数，展开时才拉 Provider/Agent 选项；日志选项弹层打开即拉） */
function openAiPopup() {
  aiForm.value = {
    extraInstruction: '',
    forceRefresh: false,
    logAnalysisMode: 'hybrid',
    agentCode: '',
    aiProviderCode: '',
    aiModelName: '',
    logPullRecordId: ''
  }
  aiModelOptions.value = []
  aiLogPullOptions.value = []
  aiAdvancedVisible.value = false
  aiPopupVisible.value = true
  loadAiLogPullOptions()
}

/**
 * 加载当前工单拉取成功的日志记录（供「分析日志」下拉选择）。
 * 默认选中最新一条成功记录（rows 已按 create_time 倒序）；失败静默，选项为空时提交不带 logPullRecordId，
 * 后端按默认口径使用最新成功日志（对齐 web loadAiAnalysisLogPullOptions）。
 */
async function loadAiLogPullOptions() {
  if (!ticketId.value) return
  aiLogPullLoading.value = true
  try {
    const result = await listTicketLogPulls(ticketId.value, { pageNum: 1, pageSize: 100, status: 'success' })
    const rows = result.rows || []
    aiLogPullOptions.value = rows
    const selected = String(aiForm.value.logPullRecordId || '')
    if (!rows.some((item) => String(item.id) === selected)) {
      aiForm.value.logPullRecordId = rows.length ? String(rows[0].id) : ''
    }
  } catch (e) {
    console.warn('[detail] 分析日志选项加载失败', e)
    aiLogPullOptions.value = []
  } finally {
    aiLogPullLoading.value = false
  }
}

/** 展开/收起 AI 高级参数区；首次展开时加载 Provider 与 Agent 选项 */
async function toggleAiAdvanced() {
  aiAdvancedVisible.value = !aiAdvancedVisible.value
  if (aiAdvancedVisible.value && !aiProviderOptions.value.length) {
    try {
      const [providerResult, agentResult] = await Promise.all([
        listAiProviderOptions().catch(() => null),
        listAgentAll().catch(() => null)
      ])
      aiProviderOptions.value = Array.isArray(providerResult && providerResult.data)
        ? providerResult.data
        : []
      // isPage=false 时 /qtr/agent/list 的列表在响应 data 字段（web 端同款），rows 仅分页模式使用
      aiAgentOptions.value =
        agentResult && Array.isArray(agentResult.data)
          ? agentResult.data
          : agentResult && Array.isArray(agentResult.rows)
            ? agentResult.rows
            : []
    } catch (e) {
      console.warn('[detail] AI 高级参数选项加载失败', e)
    }
  }
}

/**
 * Provider 变更（搜索选择或手填）：联动回填其绑定 Agent，并拉取该 Provider 启用模型列表。
 * 模型值清空后由后端按 Provider 默认模型解析（对齐 web handleAiAnalysisProviderChange）；手填编码不在
 * 选项中时查不到绑定项，保持 Agent 原值不清空。
 */
async function onAiProviderChange() {
  const providerCode = String(aiForm.value.aiProviderCode || '').trim()
  const provider = aiProviderOptions.value.find((item) => item.providerCode === providerCode)
  const boundAgent = String((provider && provider.preferredAgentCode) || '').trim()
  if (boundAgent) aiForm.value.agentCode = boundAgent
  aiForm.value.aiModelName = ''
  aiModelOptions.value = []
  if (!providerCode) return
  try {
    const result = await listAiProviderModelOptions(providerCode)
    aiModelOptions.value = Array.isArray(result.data) ? result.data : []
  } catch (e) {
    console.warn('[detail] Provider 模型列表加载失败', e)
    aiModelOptions.value = []
  }
}

/** 分析日志值变化（选择或清除）：v-model 已写回，空值表示不指定、后端用最新成功日志 */
function onAiLogPullChange() {}

/** 提交 AI 分析任务（基础参数 + 可选高级参数，字段对齐 web payload） */
async function submitAiAnalysis() {
  submitting.value = true
  try {
    const form = aiForm.value
    const payload = {
      forceRefresh: form.forceRefresh,
      logAnalysisMode: form.logAnalysisMode || 'hybrid'
    }
    if (form.extraInstruction.trim()) {
      payload.extraInstruction = form.extraInstruction.trim()
    }
    // 高级参数仅在填写时携带，空值不覆盖平台默认解析链
    if (String(form.agentCode).trim()) payload.agentCode = String(form.agentCode).trim()
    if (String(form.aiProviderCode).trim()) payload.aiProviderCode = String(form.aiProviderCode).trim()
    if (String(form.aiModelName).trim()) payload.aiModelName = String(form.aiModelName).trim()
    // 分析日志：默认不携带（后端用最新成功日志），用户明确选择后按指定记录分析
    if (String(form.logPullRecordId || '').trim()) {
      payload.logPullRecordId = Number(form.logPullRecordId)
    }
    await addTicketAiAnalysis(ticketId.value, payload)
    uni.showToast({ title: 'AI 分析任务已提交', icon: 'success' })
    aiPopupVisible.value = false
    tabLoaded.value.ai = false
    fetchAiTasks()
    fetchSummary()
  } catch (e) {
    uni.showToast({ title: e.message || '提交失败', icon: 'none' })
  } finally {
    submitting.value = false
  }
}

/** 打开 AI 任务详情弹层（行数据已含 promptText/rawOutput 等大列，直接展示） */
function openAiTaskDetail(task) {
  if (!task) return
  aiDetailTask.value = task
  // 每次打开重置折叠状态：分组默认全部收起
  aiOvOpenSections.value = []
  aiDetailVisible.value = true
}

/** 分析结果 JSON/对象格式化为可读文本 */
function formatAiJson(value) {
  if (value === null || value === undefined || value === '') return '（无）'
  if (typeof value === 'string') return value
  try {
    return JSON.stringify(value, null, 2)
  } catch (e) {
    return String(value)
  }
}

// === AI 分析结果概览化 ===
// 字段中文标题映射（snake_case → 人工阅读友好标题），与 web 端 AiAnalysisResultOverview 组件同一套口径
const AI_OV_FIELD_LABELS = {
  analysis_summary: '摘要',
  root_cause: '根因分析',
  fix_suggestion: '解决方案',
  symptom: '问题症状',
  investigation_steps: '排查过程',
  evidence: '证据',
  risk_items: '风险说明',
  next_steps: '后续步骤',
  prevention_actions: '预防措施',
  similar_cases: '相似案例',
  sop_suggestion: 'SOP建议',
  owner_suggestion: '负责人建议',
  monitoring_suggestion: '监控建议',
  related_files: '相关文件',
  related_functions: '相关函数',
}
// 核心结论字段：阅读优先级最高，默认平铺展开
const AI_OV_MAIN_KEYS = ['analysis_summary', 'root_cause', 'fix_suggestion']
// 长尾字段分组：折叠收纳，每组一个标题，组内可含多个字段
const AI_OV_EXTRA_SECTION_DEFS = [
  { title: '风险说明', keys: ['risk_items'] },
  { title: '预防与后续', keys: ['prevention_actions', 'next_steps'] },
  { title: '症状与排查过程', keys: ['symptom', 'investigation_steps'] },
  { title: '证据', keys: ['evidence'] },
  { title: '相似案例', keys: ['similar_cases'] },
  { title: '补充建议', keys: ['sop_suggestion', 'owner_suggestion', 'monitoring_suggestion'] },
  { title: '相关文件与函数', keys: ['related_files', 'related_functions'] },
]

/**
 * 把结果字段值归一化为纯文本；数组逐条换行展示（每条加 - 前缀）。
 * @param {unknown} value 字段原始值。
 * @returns {string} 可读文本；空值返回空串。
 */
function formatAiOvValue(value) {
  if (value === null || value === undefined) return ''
  if (Array.isArray(value)) {
    return value.map((item) => `- ${typeof item === 'string' ? item : JSON.stringify(item)}`).join('\n')
  }
  if (typeof value === 'string') return value
  if (typeof value === 'object') return JSON.stringify(value, null, 2)
  return String(value)
}

/**
 * 构造当前任务的结构化概览数据（主结论字段 + 折叠分组），空字段不进列表。
 * 兼容驼峰/下划线两种键拼写（服务端任务大列可能转驼峰）。
 * @returns {{hasContent: boolean, mainFields: Array, extraSections: Array}|null} 概览数据；结果非对象时返回 null。
 */
const aiResultOverview = computed(() => {
  const task = aiDetailTask.value
  if (!task) return null
  const raw = task.analysisResult
  let result = raw
  if (typeof raw === 'string' && raw.trim()) {
    // 字符串形态尝试解析为对象；解析失败按纯文本回退（不进概览）
    try {
      result = JSON.parse(raw)
    } catch (e) {
      return null
    }
  }
  if (!result || typeof result !== 'object' || Array.isArray(result)) return null
  const pick = (key) => {
    if (result[key] !== undefined && result[key] !== null) return result[key]
    // 下划线键缺失时回退驼峰键
    const camel = key.replace(/_([a-z])/g, (m, c) => c.toUpperCase())
    return result[camel]
  }
  const toField = (key) => {
    const value = formatAiOvValue(pick(key))
    return { key, label: AI_OV_FIELD_LABELS[key] || key, value: String(value).trim() }
  }
  const mainFields = AI_OV_MAIN_KEYS.map(toField).filter((field) => field.value)
  const extraSections = []
  for (const def of AI_OV_EXTRA_SECTION_DEFS) {
    const items = def.keys.map(toField).filter((item) => item.value)
    if (items.length) {
      extraSections.push({ title: def.title, items })
    }
  }
  return { hasContent: mainFields.length > 0 || extraSections.length > 0, mainFields, extraSections }
})

// 当前展开的折叠分组标题集合（空=全部收起；'__raw__' 代表原始JSON段）
const aiOvOpenSections = ref([])

/**
 * 切换折叠分组的展开/收起状态。
 * @param {string} title 分组标题（'__raw__' 为原始JSON段）。
 * @returns {void}
 */
function toggleAiOvSection(title) {
  const index = aiOvOpenSections.value.indexOf(title)
  if (index >= 0) {
    aiOvOpenSections.value.splice(index, 1)
  } else {
    aiOvOpenSections.value.push(title)
  }
}
</script>

<style scoped>
.detail-page {
  min-height: 100vh;
  background-color: #f5f6fa;
}
.loading-box {
  padding: 200rpx 0;
  display: flex;
  justify-content: center;
}
.loading-text {
  font-size: 28rpx;
  color: #909399;
}
.section-card {
  margin: 20rpx 24rpx 0;
  padding: 24rpx;
  background-color: #ffffff;
  border-radius: 16rpx;
}
.card-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.ticket-no {
  font-size: 24rpx;
  color: #909399;
}
.status-tag {
  padding: 4rpx 16rpx;
  border-radius: 8rpx;
  font-size: 22rpx;
}
.tag-info {
  background-color: #f0f2f5;
  color: #909399;
}
.tag-warning {
  background-color: #fdf6ec;
  color: #e6a23c;
}
.tag-success {
  background-color: #f0f9eb;
  color: #67c23a;
}
.tag-danger {
  background-color: #fef0f0;
  color: #f56c6c;
}
.tag-primary {
  background-color: #ecf5ff;
  color: #409eff;
}
.ticket-title {
  display: block;
  margin-top: 16rpx;
  font-size: 32rpx;
  color: #303133;
  font-weight: 600;
  line-height: 1.5;
}
.info-grid {
  display: flex;
  flex-wrap: wrap;
  margin-top: 20rpx;
}
.info-item {
  width: 50%;
  margin-bottom: 16rpx;
  display: flex;
  flex-direction: column;
}
.info-label {
  font-size: 22rpx;
  color: #909399;
}
.info-value {
  margin-top: 4rpx;
  font-size: 26rpx;
  color: #303133;
}
/* 「查看全部字段」入口：基本信息卡底部整行按钮 */
.info-more-btn {
  margin-top: 20rpx;
  padding: 14rpx 0;
  display: flex;
  align-items: center;
  justify-content: center;
  border-top: 1rpx solid #f0f2f5;
  font-size: 26rpx;
  color: #409eff;
}
.info-more-arrow {
  margin-left: 8rpx;
  font-size: 22rpx;
}
.section-title {
  font-size: 28rpx;
  font-weight: 600;
  color: #303133;
}
/* 描述区块：Tab 头 + 操作按钮 */
.desc-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.desc-tabs {
  display: flex;
}
.desc-tab {
  padding: 8rpx 24rpx;
  font-size: 26rpx;
  color: #606266;
  border-radius: 8rpx;
  margin-right: 12rpx;
  background-color: #f0f2f5;
}
.desc-tab.active {
  background-color: #ecf5ff;
  color: #409eff;
  font-weight: 600;
}
.desc-actions {
  display: flex;
  align-items: center;
}
.desc-action-btn {
  font-size: 24rpx;
  color: #409eff;
  padding: 8rpx 16rpx;
}
.desc-action-btn.translating {
  color: #909399;
}
.desc-collapsed-tip {
  display: block;
  margin-top: 8rpx;
  font-size: 24rpx;
  color: #c0c4cc;
}
.desc-text {
  display: block;
  margin-top: 12rpx;
  font-size: 26rpx;
  color: #606266;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-all;
}
.tab-bar {
  display: flex;
  margin: 20rpx 24rpx 0;
  background-color: #ffffff;
  border-radius: 16rpx 16rpx 0 0;
  border-bottom: 1rpx solid #ebeef5;
}
.tab-item {
  flex: 1;
  padding: 24rpx 0;
  text-align: center;
  font-size: 26rpx;
  color: #606266;
}
.tab-item.active {
  color: #409eff;
  font-weight: 600;
  border-bottom: 4rpx solid #409eff;
}
.tab-content {
  margin: 0 24rpx;
  padding: 8rpx 24rpx 24rpx;
  background-color: #ffffff;
  border-radius: 0 0 16rpx 16rpx;
}
.comment-item {
  padding: 20rpx 0;
  border-bottom: 1rpx solid #f0f2f5;
}
.comment-item:last-child {
  border-bottom: none;
}
.comment-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8rpx;
}
.comment-user {
  font-size: 26rpx;
  color: #303133;
  font-weight: 500;
}
.comment-time {
  font-size: 22rpx;
  color: #c0c4cc;
}
.comment-content {
  font-size: 26rpx;
  color: #606266;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-all;
}
/* 块级交替展示：文本块/图片块交替，@人着色（保留长按选择复制） */
.comment-content-blocks {
  margin-top: 4rpx;
}
.comment-mention-text {
  color: #409eff;
}
.comment-block-image {
  width: 100%;
  max-width: 480rpx;
  margin: 8rpx 0;
  border: 2rpx solid #e4e7ed;
  border-radius: 10rpx;
}
/* 内部评论标签：与 web 端语义一致，仅系统内可见的评论标识 */
.internal-tag {
  margin-left: 8rpx;
  padding: 2rpx 10rpx;
  background: #fdf6ec;
  border: 1rpx solid #faecd8;
  border-radius: 6rpx;
}
.internal-tag-text {
  font-size: 20rpx;
  color: #e6a23c;
}
/* 工单附件面板（多维表格附件字段，按来源字段分组，横向排列可换行） */
.ticket-attachments-panel {
  padding: 20rpx;
  margin-bottom: 16rpx;
  background: #fff;
  border: 1rpx solid #ebeef5;
  border-radius: 16rpx;
}
.panel-heading {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding-bottom: 12rpx;
  margin-bottom: 12rpx;
  border-bottom: 1rpx solid #f0f2f5;
}
.panel-heading-text {
  font-size: 26rpx;
  font-weight: 600;
  color: #303133;
}
.panel-heading-count {
  font-size: 22rpx;
  color: #909399;
}
.attachment-group {
  margin-bottom: 16rpx;
}
.attachment-group:last-child {
  margin-bottom: 0;
}
.attachment-group-label {
  display: block;
  margin-bottom: 10rpx;
  font-size: 22rpx;
  color: #909399;
}
.attachment-group-files {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  gap: 12rpx;
}
.attachment-file-image {
  width: 240rpx;
  height: 180rpx;
  border: 1rpx solid #e4e7ed;
  border-radius: 10rpx;
  background: #f8fafc;
}
.attachment-file-link {
  display: flex;
  align-items: center;
  max-width: 460rpx;
  padding: 12rpx 16rpx;
  background: #f0f7ff;
  border-radius: 8rpx;
}
.attachment-file-icon {
  margin-right: 8rpx;
  font-size: 26rpx;
}
.attachment-file-name {
  font-size: 24rpx;
  color: #409eff;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
/* 评论内媒体：与工单附件同款横向 flex 排列（web 端同款布局语义） */
.comment-media {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  gap: 12rpx;
  margin-top: 12rpx;
}
.comment-media-image {
  width: 320rpx;
  height: 240rpx;
  border: 1rpx solid #e4e7ed;
  border-radius: 10rpx;
  background: #f8fafc;
}
.comment-media-link {
  display: flex;
  align-items: center;
  padding: 12rpx 16rpx;
  background: #f0f7ff;
  border-radius: 8rpx;
}
.comment-media-link-text {
  font-size: 24rpx;
  color: #409eff;
}
.record-item {
  padding: 20rpx 0;
  border-bottom: 1rpx solid #f0f2f5;
}
.record-meta {
  display: block;
  margin-top: 6rpx;
  font-size: 22rpx;
  color: #909399;
}
.record-error {
  display: block;
  margin-top: 6rpx;
  font-size: 22rpx;
  color: #f56c6c;
  word-break: break-all;
}
/* 日志拉取记录行操作区：查看日志等高频操作入口 */
.record-actions {
  display: flex;
  margin-top: 8rpx;
}
.record-action-btn {
  font-size: 24rpx;
  color: #409eff;
  padding: 4rpx 16rpx 4rpx 0;
}
.tab-action-btn {
  margin-top: 24rpx;
  height: 76rpx;
  line-height: 76rpx;
  border-radius: 12rpx;
  background-color: #409eff;
  color: #ffffff;
  font-size: 28rpx;
}
.empty-box {
  padding: 60rpx 0;
  display: flex;
  justify-content: center;
}
.empty-text {
  font-size: 26rpx;
  color: #909399;
}
/* Tab 内容区加载中提示（消息/评论/日志拉取/AI 共用） */
.tab-loading-box {
  padding: 80rpx 0;
  display: flex;
  justify-content: center;
}
.tab-loading-text {
  font-size: 26rpx;
  color: #909399;
}
.bottom-placeholder {
  height: 140rpx;
}
/* 底部操作栏 */
.action-bar {
  position: fixed;
  left: 0;
  right: 0;
  bottom: 0;
  display: flex;
  padding: 16rpx 24rpx;
  padding-bottom: calc(16rpx + env(safe-area-inset-bottom));
  background-color: #ffffff;
  border-top: 1rpx solid #ebeef5;
}
.action-btn {
  flex: 1;
  margin: 0 12rpx;
  height: 76rpx;
  line-height: 76rpx;
  font-size: 28rpx;
  background-color: #f0f2f5;
  color: #303133;
  border-radius: 12rpx;
}
.action-btn.primary {
  background-color: #409eff;
  color: #ffffff;
}
/* 弹层 */
.popup-mask {
  position: fixed;
  inset: 0;
  background-color: rgba(0, 0, 0, 0.5);
  display: flex;
  align-items: flex-end;
  z-index: 999;
}
.popup-body {
  width: 100%;
  max-height: 80vh;
  overflow-y: auto;
  background-color: #ffffff;
  border-radius: 24rpx 24rpx 0 0;
  padding: 32rpx 32rpx calc(32rpx + env(safe-area-inset-bottom));
}
/* AI 任务详情等宽内容弹层 */
.popup-body.wide {
  max-height: 90vh;
}
/* 门店/商家搜索选择触发框命中状态描边（透传给 searchable-select 的 trigger-class） */
.ss-trigger-matched {
  border-color: #67c23a;
}
.ss-trigger-unmatched {
  border-color: #e6a23c;
}
/* 门店命中/未命中提示行 */
.store-hint {
  margin-top: 12rpx;
  padding: 12rpx 16rpx;
  border-radius: 8rpx;
  font-size: 24rpx;
}
.hint-info {
  background-color: #f0f9eb;
  color: #67c23a;
}
.hint-warning {
  background-color: #fdf6ec;
  color: #e6a23c;
}
/* AI 任务详情字段区 */
.detail-grid {
  margin-bottom: 20rpx;
}
.detail-row {
  display: flex;
  padding: 8rpx 0;
  font-size: 24rpx;
}
.detail-label {
  width: 220rpx;
  color: #909399;
  flex-shrink: 0;
}
.detail-value {
  flex: 1;
  color: #303133;
  word-break: break-all;
}
/* AI 详情三个大文本区块（提示词/原始输出/分析结果）：标题行与复制按钮 */
.ai-detail-section {
  margin-bottom: 20rpx;
}
.ai-detail-sec-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8rpx;
}
.ai-detail-sec-title {
  display: block;
  font-size: 26rpx;
  font-weight: 600;
  color: #303133;
}
.ai-detail-copy-btn {
  font-size: 24rpx;
  color: #409eff;
  padding: 4rpx 12rpx;
}
.ai-detail-scroll {
  max-height: 300rpx;
  border: 1rpx solid #ebeef5;
  border-radius: 8rpx;
  background-color: #fafafa;
}
.ai-detail-pre {
  display: block;
  padding: 12rpx 16rpx;
  font-size: 22rpx;
  color: #606266;
  white-space: pre-wrap;
  word-break: break-all;
}
/* AI 分析结果概览：主结论平铺块（标题左色条）+ 折叠分组（与 web 端分析概览同形态） */
.ai-ov-block {
  margin-bottom: 16rpx;
}
.ai-ov-block-title {
  margin-bottom: 6rpx;
  padding-left: 12rpx;
  border-left: 6rpx solid #409eff;
  font-size: 26rpx;
  font-weight: 600;
  color: #303133;
  line-height: 1.4;
}
.ai-ov-text {
  display: block;
  font-size: 24rpx;
  color: #606266;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-all;
}
.ai-ov-section {
  border-top: 1rpx solid #f0f2f5;
}
.ai-ov-section-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 14rpx 4rpx;
}
.ai-ov-section-title {
  font-size: 26rpx;
  font-weight: 500;
  color: #303133;
}
.ai-ov-section-arrow {
  font-size: 20rpx;
  color: #909399;
}
.ai-ov-section-body {
  padding: 0 4rpx 16rpx;
}
.ai-ov-item {
  margin-bottom: 12rpx;
}
.ai-ov-item:last-child {
  margin-bottom: 0;
}
.ai-ov-item-label {
  display: block;
  margin-bottom: 4rpx;
  font-size: 22rpx;
  color: #909399;
}
/* 可点击记录行（AI 任务列表） */
.record-item.clickable {
  opacity: 1;
}
.popup-title {
  display: block;
  font-size: 32rpx;
  font-weight: 600;
  color: #303133;
  margin-bottom: 24rpx;
}
.popup-tip-line {
  font-size: 24rpx;
  color: #909399;
  margin-bottom: 20rpx;
}
.status-grid {
  display: flex;
  flex-wrap: wrap;
}
.status-option {
  padding: 12rpx 24rpx;
  margin: 0 16rpx 16rpx 0;
  border-radius: 8rpx;
  background-color: #f0f2f5;
  font-size: 26rpx;
  color: #606266;
}
.status-option.selected {
  background-color: #409eff;
  color: #ffffff;
}
.option-row {
  display: flex;
  flex-wrap: wrap;
}
.popup-textarea {
  width: 100%;
  box-sizing: border-box;
  min-height: 140rpx;
  padding: 20rpx;
  background-color: #f5f6fa;
  border-radius: 12rpx;
  font-size: 28rpx;
}
.popup-textarea.tall {
  min-height: 240rpx;
}
/* 评论 @ 人选择弹窗：顶部搜索框 + 候选滚动列表，选中回填并关闭 */
.mention-scroll {
  margin-top: 16rpx;
  max-height: 480rpx;
  border: 1rpx solid #ebeef5;
  border-radius: 8rpx;
  background-color: #fafafa;
}
.mention-hint {
  padding: 12rpx 16rpx;
  font-size: 24rpx;
  color: #909399;
}
.mention-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16rpx;
  padding: 14rpx 16rpx;
  border-bottom: 1rpx solid #f0f2f5;
}
.mention-item:last-child {
  border-bottom: none;
}
.mention-name {
  font-size: 26rpx;
  color: #303133;
  flex-shrink: 0;
}
/* 姓名与"不在本群"标识同行展示 */
.mention-item-main {
  display: flex;
  align-items: center;
  gap: 12rpx;
  flex-shrink: 0;
}
/* 不在本群标识：该人不在工单锚点群，@ 了群内无红点提醒（仅提示不拦截） */
.mention-not-in-chat {
  font-size: 20rpx;
  color: #e6a23c;
  border: 1rpx solid #e6a23c;
  border-radius: 6rpx;
  padding: 2rpx 8rpx;
  flex-shrink: 0;
}
.mention-email {
  font-size: 22rpx;
  color: #909399;
  word-break: break-all;
  text-align: right;
}
.popup-check-row {
  display: flex;
  align-items: center;
  margin-top: 16rpx;
}
.check-box {
  width: 36rpx;
  height: 36rpx;
  border: 2rpx solid #c0c4cc;
  border-radius: 6rpx;
  display: flex;
  align-items: center;
  justify-content: center;
}
.check-box.checked {
  background-color: #409eff;
  border-color: #409eff;
}
.check-mark {
  color: #ffffff;
  font-size: 24rpx;
}
.check-label {
  margin-left: 12rpx;
  font-size: 26rpx;
  color: #606266;
}
/* 评论图片条：缩略图 + 继续添加按钮（选图后即时上传飞书） */
.comment-image-strip {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  margin-top: 16rpx;
}
.comment-image-thumb {
  position: relative;
  width: 120rpx;
  height: 120rpx;
  margin: 8rpx 16rpx 8rpx 0;
  border: 2rpx solid #e4e7ed;
  border-radius: 10rpx;
  overflow: hidden;
}
.comment-image-preview {
  width: 100%;
  height: 100%;
}
.comment-image-mask {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  background-color: rgba(0, 0, 0, 0.45);
}
.comment-image-mask-text {
  color: #ffffff;
  font-size: 20rpx;
}
.comment-image-remove {
  position: absolute;
  top: 4rpx;
  right: 4rpx;
  width: 36rpx;
  height: 36rpx;
  display: flex;
  align-items: center;
  justify-content: center;
  background-color: rgba(0, 0, 0, 0.5);
  border-radius: 50%;
}
.comment-image-remove-icon {
  color: #ffffff;
  font-size: 26rpx;
  line-height: 26rpx;
}
.comment-image-add {
  width: 120rpx;
  height: 120rpx;
  margin: 8rpx 0;
  display: flex;
  align-items: center;
  justify-content: center;
  border: 2rpx dashed #c0c4cc;
  border-radius: 10rpx;
}
.comment-image-add-icon {
  color: #909399;
  font-size: 48rpx;
  line-height: 48rpx;
}
/* 评论文件条：文件芯片（图标+文件名+状态+移除），横向换行排列（二期） */
.comment-file-add {
  width: 120rpx;
  height: 120rpx;
  margin: 8rpx 0 8rpx 12rpx;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  border: 2rpx dashed #c0c4cc;
  border-radius: 10rpx;
}
.comment-file-add-icon {
  font-size: 40rpx;
  line-height: 44rpx;
}
.comment-file-add-text {
  color: #909399;
  font-size: 20rpx;
  line-height: 28rpx;
}
.comment-file-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 10rpx;
  margin: 12rpx 0 0;
}
.comment-file-chip {
  display: flex;
  align-items: center;
  max-width: 440rpx;
  padding: 8rpx 16rpx;
  background-color: #f5f7fa;
  border: 2rpx solid #e4e7ed;
  border-radius: 8rpx;
}
.comment-file-chip.uploading {
  opacity: 0.6;
}
.comment-file-chip-icon {
  font-size: 26rpx;
  margin-right: 8rpx;
}
.comment-file-chip-name {
  color: #606266;
  font-size: 24rpx;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.comment-file-chip-status {
  color: #a8abb2;
  font-size: 20rpx;
  margin-left: 10rpx;
  flex-shrink: 0;
}
.comment-file-chip-status.mixed {
  color: #e6a23c;
}
.comment-file-chip-remove {
  width: 40rpx;
  height: 40rpx;
  display: flex;
  align-items: center;
  justify-content: center;
  margin-left: 6rpx;
  flex-shrink: 0;
}
.popup-actions {
  display: flex;
  margin-top: 28rpx;
}
.popup-btn {
  flex: 1;
  margin: 0 12rpx;
  height: 80rpx;
  line-height: 80rpx;
  border-radius: 12rpx;
  font-size: 28rpx;
  background-color: #f0f2f5;
  color: #303133;
}
.popup-btn.primary {
  background-color: #409eff;
  color: #ffffff;
}
.popup-btn[disabled] {
  opacity: 0.5;
}
.form-item {
  margin-bottom: 24rpx;
}
.form-label {
  display: block;
  font-size: 26rpx;
  color: #606266;
  margin-bottom: 10rpx;
}
/* 指定路径 form-item 内第二个小标题（参数示例选择器）与上方输入框的间距 */
.param-example-label {
  margin-top: 20rpx;
}
.popup-input {
  height: 80rpx;
  padding: 0 20rpx;
  background-color: #f5f6fa;
  border-radius: 12rpx;
  font-size: 28rpx;
}
.input-placeholder {
  color: #c0c4cc;
}
</style>
