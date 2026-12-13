<template>
  <div class="app-container agent-log-page">
    <!-- 顶部条件区：Agent、日志文件、模式与显示控制 -->
    <el-card shadow="never" class="filter-card">
      <el-form :inline="true" @submit.prevent>
        <el-form-item :label="$t('monitor.agentLog.client')">
          <el-select
            v-model="agentCode"
            filterable
            :placeholder="$t('monitor.agentLog.clientPlaceholder')"
            style="width: 220px"
            :loading="agentsLoading"
            @change="handleAgentChange"
          >
            <el-option v-for="code in agentOptions" :key="code" :label="code" :value="code" />
          </el-select>
          <el-button icon="Refresh" circle style="margin-left: 8px" @click="loadAgents" />
        </el-form-item>
        <el-form-item :label="$t('monitor.agentLog.logFile')">
          <el-select
            v-model="logFile"
            filterable
            :placeholder="$t('monitor.agentLog.filePlaceholder')"
            style="width: 220px"
            :loading="filesLoading"
            @change="handleFileChange"
          >
            <el-option
              v-for="file in fileOptions"
              :key="file.name"
              :label="`${file.name} (${formatSize(file.size)})`"
              :value="file.name"
            />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-checkbox v-model="liveMode" :disabled="!agentCode || !logFile" @change="handleLiveToggle">
            {{ $t('monitor.serverLog.liveRefresh') }}
          </el-checkbox>
        </el-form-item>
        <el-form-item>
          <el-checkbox v-model="wrapLines" border>{{ $t('monitor.agentLog.wrapLines') }}</el-checkbox>
        </el-form-item>
        <el-form-item>
          <el-button icon="Refresh" :disabled="!agentCode || !logFile" @click="reloadCurrent">{{ $t('monitor.serverLog.reload') }}</el-button>
        </el-form-item>
      </el-form>
      <el-form :inline="true" @submit.prevent>
        <el-form-item :label="$t('monitor.serverLog.keyword')">
          <el-input
            v-model="searchKeyword"
            :placeholder="$t('monitor.serverLog.keywordPlaceholder')"
            clearable
            style="width: 280px"
            :disabled="!agentCode || !logFile"
            @keyup.enter="handleSearch"
          />
        </el-form-item>
        <el-form-item>
          <el-checkbox v-model="ignoreCase">{{ $t('monitor.serverLog.ignoreCase') }}</el-checkbox>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" icon="Search" :loading="searchLoading" :disabled="!agentCode || !logFile" @click="handleSearch">
            {{ $t('monitor.common.search') }}
          </el-button>
          <el-button v-if="searchResult" @click="clearSearch">{{ $t('monitor.serverLog.backToBrowse') }}</el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <!-- 搜索结果面板 -->
    <el-card v-if="searchResult" shadow="never" class="result-card">
      <template #header>
        <span>
          {{ $t('monitor.agentLog.searchHitSummary', { n: searchResult.total, agent: agentCode, file: logFile, scanned: searchResult.scannedLines }) }}{{ searchResult.truncated ? $t('monitor.agentLog.scanTruncatedSuffix') : '' }}
        </span>
      </template>
      <div class="log-viewer" :class="{ 'no-wrap': !wrapLines }" v-loading="searchLoading">
        <div v-for="(hit, index) in searchResult.hits" :key="`${hit.lineNo}-${index}`" class="log-line">
          <span class="log-line-no">{{ hit.lineNo }}</span>
          <span class="log-line-content" v-html="renderContent(hit.content)"></span>
        </div>
        <el-empty v-if="!searchResult.hits.length && !searchLoading" :description="$t('monitor.serverLog.noHits')" :image-size="60" />
      </div>
    </el-card>

    <!-- 日志内容面板：浏览模式（分页）与实时模式（增量轮询）互斥切换 -->
    <el-card v-else shadow="never" class="result-card">
      <template #header>
        <div class="result-header">
          <span>
            {{ agentCode || $t('monitor.agentLog.noClientSelected') }} / {{ logFile || $t('monitor.agentLog.noFileSelected') }}
            <el-tag v-if="liveMode" type="success" size="small" class="live-tag">{{ $t('monitor.serverLog.live') }}</el-tag>
            <el-tag v-else type="info" size="small" class="live-tag">{{ $t('monitor.agentLog.browse') }}</el-tag>
            <span v-if="fileSize" class="file-size">（{{ formatSize(fileSize) }}）</span>
          </span>
          <!-- 浏览模式分页条 -->
          <span v-if="!liveMode" class="pager-bar">
            <el-button size="small" icon="DArrowLeft" :disabled="!agentCode || !logFile || page <= 1" @click="goPage(1)">{{ $t('monitor.agentLog.firstPage') }}</el-button>
            <el-button size="small" icon="ArrowLeft" :disabled="!agentCode || !logFile || page <= 1" @click="goPage(page - 1)">{{ $t('monitor.serverLog.prevPage') }}</el-button>
            <span class="pager-info">{{ $t('monitor.agentLog.pageInfo', { page: page, max: maxPage, n: totalLines }) }}</span>
            <el-button size="small" :disabled="!agentCode || !logFile || page >= maxPage" @click="goPage(page + 1)">
              {{ $t('monitor.serverLog.nextPage') }}<el-icon class="el-icon--right"><ArrowRight /></el-icon>
            </el-button>
            <el-button size="small" :disabled="!agentCode || !logFile || page >= maxPage" @click="goPage(maxPage)">
              {{ $t('monitor.agentLog.lastPage') }}<el-icon class="el-icon--right"><DArrowRight /></el-icon>
            </el-button>
            <el-button size="small" type="primary" plain :disabled="!agentCode || !logFile || page >= maxPage" @click="goPage(-1)">
              {{ $t('monitor.agentLog.jumpToLatest') }}
            </el-button>
          </span>
          <span v-else class="result-header-tip">{{ $t('monitor.agentLog.liveModeTip') }}</span>
        </div>
      </template>
      <div
        ref="logViewerRef"
        class="log-viewer"
        :class="{ 'no-wrap': !wrapLines }"
        v-loading="loading"
        @scroll="handleViewerScroll"
      >
        <div v-for="line in visibleLines" :key="line.lineNo" class="log-line" :class="lineClass(line.content)">
          <span class="log-line-no">{{ line.lineNo }}</span>
          <span class="log-line-content" v-html="renderContent(line.content)"></span>
          <el-tag v-if="line.truncated" type="warning" size="small" class="line-truncated-tag">{{ $t('monitor.agentLog.lineTruncated') }}</el-tag>
        </div>
        <el-empty
          v-if="!visibleLines.length && !loading && agentCode && logFile"
          :description="$t('monitor.agentLog.emptyLog')"
          :image-size="60"
        />
        <el-empty
          v-if="!agentCode"
          :description="$t('monitor.agentLog.selectClientEmpty')"
          :image-size="60"
        />
      </div>
    </el-card>
  </div>
</template>

<script setup name="AgentLog">
import { nextTick, onBeforeUnmount, ref } from 'vue';
import { ElMessage } from 'element-plus';
import { ArrowRight, DArrowRight } from '@element-plus/icons-vue';
import { useI18n } from 'vue-i18n';
import {
  getAgentLogIncrement,
  getAgentLogPage,
  listAgentLogFiles,
  listLogAgents,
  searchAgentLogs,
} from '@/api/monitor/agentLog';

const { t } = useI18n();

// 在线 Agent 清单与当前选择
const agentOptions = ref([]);
const agentsLoading = ref(false);
const agentCode = ref('');
// 日志文件清单与当前选择
const fileOptions = ref([]);
const filesLoading = ref(false);
const logFile = ref('');
const fileSize = ref(0);
// 展示行与实时轮询
const visibleLines = ref([]);
const liveMode = ref(false);
const liveOffset = ref(0);
let liveTimer = null;
let livePolling = false;
// 浏览模式分页状态（真实行号）
const page = ref(1);
const maxPage = ref(1);
const totalLines = ref(0);
const PAGE_SIZE = 500;
// 换行显示开关：开启折行（pre-wrap）/ 关闭横向滚动（pre）
const wrapLines = ref(true);
// 搜索状态
const searchKeyword = ref('');
const ignoreCase = ref(true);
const searchLoading = ref(false);
const searchResult = ref(null);
// 加载状态
const loading = ref(false);
const logViewerRef = ref(null);
// 实时模式下用户是否手动向上滚动（暂停自动滚底）
const userScrolledUp = ref(false);

// 级别着色：loguru 行格式 "时间 | 级别 | ..."
function lineClass(content) {
  if (content.includes('| ERROR')) return 'line-error';
  if (content.includes('| WARNING')) return 'line-warning';
  if (content.includes('| DEBUG')) return 'line-debug';
  return '';
}

// 关键字高亮渲染（转义 HTML 后再替换，避免注入）
function escapeHtml(text) {
  return String(text || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function escapeRegExp(text) {
  return String(text || '').replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function renderContent(content) {
  const safe = escapeHtml(content);
  const keyword = searchKeyword.value.trim();
  if (!keyword || !searchResult.value) return safe;
  const tokens = keyword.split(/\s+/).filter(Boolean).map(escapeRegExp);
  if (!tokens.length) return safe;
  return safe.replace(new RegExp(`(${tokens.join('|')})`, ignoreCase.value ? 'gi' : 'g'), '<mark>$1</mark>');
}

function formatSize(size) {
  const value = Number(size || 0);
  if (value >= 1024 * 1024) return `${(value / 1024 / 1024).toFixed(1)} MB`;
  if (value >= 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${value} B`;
}

// 拉取在线 Agent 清单，默认选第一个
async function loadAgents() {
  agentsLoading.value = true;
  try {
    const res = await listLogAgents();
    agentOptions.value = res.data?.agents || [];
    if (!agentCode.value && agentOptions.value.length) {
      agentCode.value = agentOptions.value[0];
      await loadFiles();
    }
  } catch (e) {
    ElMessage.error(e.message || t('monitor.agentLog.loadAgentsFailed'));
  } finally {
    agentsLoading.value = false;
  }
}

// 拉取指定 Agent 的日志文件清单，默认选最新按天日志
async function loadFiles() {
  if (!agentCode.value) return;
  filesLoading.value = true;
  try {
    const res = await listAgentLogFiles(agentCode.value);
    fileOptions.value = res.data?.files || [];
    // 默认选修改时间最新的非 control 文件（按天日志更常用），无则选第一个
    const preferred =
      [...fileOptions.value].sort((a, b) => b.mtimeMs - a.mtimeMs).find(f => /^\d{4}-\d{2}-\d{2}\.log$/.test(f.name)) ||
      fileOptions.value[0];
    if (preferred && !logFile.value) {
      logFile.value = preferred.name;
      await reloadCurrent();
    }
  } catch (e) {
    ElMessage.error(e.message || t('monitor.agentLog.loadFilesFailed'));
    fileOptions.value = [];
  } finally {
    filesLoading.value = false;
  }
}

function handleAgentChange() {
  stopLive();
  liveMode.value = false;
  logFile.value = '';
  fileOptions.value = [];
  visibleLines.value = [];
  searchResult.value = null;
  fileSize.value = 0;
  totalLines.value = 0;
  maxPage.value = 1;
  page.value = 1;
  loadFiles();
}

function handleFileChange() {
  clearSearch();
  reloadCurrent();
}

// 首次加载：浏览模式默认落在最后一页（最近的日志），实时模式落在文件末尾
async function reloadCurrent() {
  stopLive();
  if (!agentCode.value || !logFile.value) return;
  loading.value = true;
  try {
    if (liveMode.value) {
      await loadLiveTail();
    } else {
      await loadPage(-1);
    }
  } catch (e) {
    ElMessage.error(e.message || t('monitor.serverLog.loadFailed'));
  } finally {
    loading.value = false;
  }
}

// 浏览模式：按页加载（page=-1 表示最后一页）
async function loadPage(targetPage, keepScroll) {
  if (!agentCode.value || !logFile.value) return;
  loading.value = true;
  try {
    const res = await getAgentLogPage(agentCode.value, {
      name: logFile.value,
      page: targetPage,
      pageSize: PAGE_SIZE,
      order: 'asc',
    });
    const data = res.data || {};
    page.value = data.page || 1;
    maxPage.value = Math.max(1, Math.ceil((data.totalLines || 0) / PAGE_SIZE) || 1);
    totalLines.value = data.totalLines || 0;
    fileSize.value = data.fileSize || fileSize.value;
    const rawLines = data.lines || [];
    // 行号连续的页面直接用行号做 key（真实行号）
    visibleLines.value = rawLines.map(l => ({ lineNo: l.lineNo, content: l.content || '', truncated: !!l.truncated }));
    if (!keepScroll) {
      userScrolledUp.value = false;
      await nextTick();
      // 末页滚到底部看最新，其他页回到顶部
      if (page.value >= maxPage.value) {
        scrollBottom();
      } else {
        scrollTop();
      }
    }
  } catch (e) {
    ElMessage.error(e.message || t('monitor.agentLog.pageLoadFailed'));
  } finally {
    loading.value = false;
  }
}

function goPage(target) {
  if (!agentCode.value || !logFile.value) return;
  const dest = target < 0 ? -1 : Math.max(1, target);
  loadPage(dest);
}

// 实时模式：先探文件大小，再从末尾 512KB 窗口起读
async function loadLiveTail() {
  const probe = await getAgentLogIncrement(agentCode.value, { name: logFile.value, offset: 0 });
  const totalSize = probe.fileSize || 0;
  const previewBytes = 512 * 1024;
  let startOffset = Math.max(0, totalSize - previewBytes);
  let text = probe.text || '';
  if (startOffset > 0) {
    const tail = await getAgentLogIncrement(agentCode.value, { name: logFile.value, offset: startOffset });
    text = tail.text || '';
    liveOffset.value = tail.offset ?? totalSize;
  } else {
    liveOffset.value = probe.offset ?? totalSize;
  }
  fileSize.value = totalSize;
  const lines = text.split('\n').filter((t, i, arr) => !(i === arr.length - 1 && t === ''));
  let seq = 0;
  visibleLines.value = lines.map(content => ({ lineNo: ++seq, content }));
  if (visibleLines.value.length > 5000) {
    visibleLines.value = visibleLines.value.slice(visibleLines.value.length - 5000);
  }
  userScrolledUp.value = false;
  await nextTick();
  scrollBottom();
  startLive();
}

// 实时轮询：每 2 秒增量拉取
function startLive() {
  stopLive();
  liveTimer = setInterval(pollIncrement, 2000);
}

function stopLive() {
  if (liveTimer) {
    clearInterval(liveTimer);
    liveTimer = null;
  }
}

async function pollIncrement() {
  if (livePolling || !agentCode.value || !logFile.value) return;
  livePolling = true;
  try {
    const res = await getAgentLogIncrement(agentCode.value, { name: logFile.value, offset: liveOffset.value });
    const data = res.data || {};
    if (data.rotated) {
      // 文件轮转（跨天）：从 0 重读
      ElMessage.warning(t('monitor.agentLog.fileRotated'));
      liveOffset.value = 0;
      visibleLines.value = [];
    } else if (data.text) {
      const newLines = data.text.split('\n').filter((t, i, arr) => !(i === arr.length - 1 && t === ''));
      let seq = visibleLines.value.length ? visibleLines.value[visibleLines.value.length - 1].lineNo : 0;
      const mapped = newLines.map(content => ({ lineNo: ++seq, content }));
      visibleLines.value = visibleLines.value.concat(mapped);
      if (visibleLines.value.length > 5000) {
        visibleLines.value = visibleLines.value.slice(visibleLines.value.length - 5000);
      }
      if (!userScrolledUp.value) {
        await nextTick();
        scrollBottom();
      }
    }
    fileSize.value = data.fileSize || fileSize.value;
    if (!data.rotated) {
      liveOffset.value = data.offset ?? liveOffset.value;
    }
  } catch (e) {
    stopLive();
    liveMode.value = false;
    ElMessage.warning(t('monitor.serverLog.liveStopped', { msg: e.message || t('monitor.serverLog.incrementFailed') }));
  } finally {
    livePolling = false;
  }
}

function handleLiveToggle(enabled) {
  if (enabled) {
    // 切到实时：从文件末尾重新开始
    reloadCurrent();
  } else {
    stopLive();
    // 切回浏览：回到最后一页
    loadPage(-1);
  }
}

function handleViewerScroll() {
  if (!liveMode.value) return;
  const el = logViewerRef.value;
  if (!el) return;
  userScrolledUp.value = el.scrollTop + el.clientHeight < el.scrollHeight - 60;
}

function scrollBottom() {
  const el = logViewerRef.value;
  if (el) el.scrollTop = el.scrollHeight;
}

function scrollTop() {
  const el = logViewerRef.value;
  if (el) el.scrollTop = 0;
}

// 关键字搜索（在 Agent 本机扫描）
async function handleSearch() {
  const keyword = searchKeyword.value.trim();
  if (!keyword) {
    ElMessage.warning(t('monitor.serverLog.keywordRequired'));
    return;
  }
  if (!agentCode.value || !logFile.value) {
    ElMessage.warning(t('monitor.agentLog.selectAgentFileFirst'));
    return;
  }
  searchLoading.value = true;
  try {
    const res = await searchAgentLogs(agentCode.value, {
      agentCode: agentCode.value,
      name: logFile.value,
      keywords: keyword.split(/\s+/).filter(Boolean),
      ignoreCase: ignoreCase.value,
      limit: 200,
    });
    searchResult.value = res.data || { hits: [], total: 0, scannedLines: 0 };
  } catch (e) {
    ElMessage.error(e.message || t('monitor.serverLog.searchFailed'));
  } finally {
    searchLoading.value = false;
  }
}

function clearSearch() {
  searchResult.value = null;
}

onBeforeUnmount(() => {
  stopLive();
});

loadAgents();
</script>

<style scoped>
.agent-log-page .filter-card {
  margin-bottom: 12px;
}

.agent-log-page .result-card :deep(.el-card__body) {
  padding: 0;
}

.result-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.result-header-tip {
  font-size: 12px;
  color: #909399;
}

.pager-bar {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.pager-info {
  font-size: 12px;
  color: #606266;
  margin: 0 8px;
}

.file-size {
  color: #909399;
  font-size: 12px;
}

.live-tag {
  margin-left: 8px;
}

.log-viewer {
  height: calc(100vh - 360px);
  min-height: 320px;
  overflow: auto;
  background: #1e1e28;
  font-family: 'JetBrains Mono', Consolas, Menlo, monospace;
  font-size: 12px;
  line-height: 1.6;
  padding: 8px 0;
}

/* 关闭自动换行：不折行，横向滚动查看完整行 */
.log-viewer.no-wrap .log-line {
  white-space: pre;
  word-break: normal;
}

.log-viewer.no-wrap .log-line-content {
  flex: 0 0 auto;
  min-width: max-content;
}

.log-line {
  display: flex;
  padding: 0 12px;
  white-space: pre-wrap;
  word-break: break-all;
}

.log-line-no {
  flex: 0 0 64px;
  text-align: right;
  padding-right: 12px;
  color: #5a5a72;
  user-select: none;
}

.log-line-content {
  flex: 1;
  color: #c8c8d4;
}

.line-truncated-tag {
  margin-left: 8px;
  flex: 0 0 auto;
}

.line-debug .log-line-content {
  color: #7f8ea3;
}

.line-warning .log-line-content {
  color: #e6a23c;
}

.line-error .log-line-content {
  color: #f56c6c;
}

.log-line-content :deep(mark) {
  background: rgba(230, 162, 60, 0.55);
  color: inherit;
  padding: 0 1px;
  border-radius: 2px;
}
</style>
