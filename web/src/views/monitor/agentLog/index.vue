<template>
  <div class="app-container agent-log-page">
    <!-- 顶部条件区：Agent、日志文件、实时刷新 -->
    <el-card shadow="never" class="filter-card">
      <el-form :inline="true" @submit.prevent>
        <el-form-item label="客户端">
          <el-select
            v-model="agentCode"
            filterable
            placeholder="选择在线客户端"
            style="width: 220px"
            :loading="agentsLoading"
            @change="handleAgentChange"
          >
            <el-option v-for="code in agentOptions" :key="code" :label="code" :value="code" />
          </el-select>
          <el-button icon="Refresh" circle style="margin-left: 8px" @click="loadAgents" />
        </el-form-item>
        <el-form-item label="日志文件">
          <el-select
            v-model="logFile"
            filterable
            placeholder="选择日志文件"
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
            实时刷新
          </el-checkbox>
        </el-form-item>
        <el-form-item>
          <el-button icon="Refresh" :disabled="!agentCode || !logFile" @click="reloadCurrent">重新加载</el-button>
        </el-form-item>
      </el-form>
      <el-form :inline="true" @submit.prevent>
        <el-form-item label="关键字">
          <el-input
            v-model="searchKeyword"
            placeholder="多个关键字用空格分隔"
            clearable
            style="width: 280px"
            :disabled="!agentCode || !logFile"
            @keyup.enter="handleSearch"
          />
        </el-form-item>
        <el-form-item>
          <el-checkbox v-model="ignoreCase">忽略大小写</el-checkbox>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" icon="Search" :loading="searchLoading" :disabled="!agentCode || !logFile" @click="handleSearch">
            搜索
          </el-button>
          <el-button v-if="searchResult" @click="clearSearch">返回浏览</el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <!-- 搜索结果面板 -->
    <el-card v-if="searchResult" shadow="never" class="result-card">
      <template #header>
        <span>
          搜索命中 {{ searchResult.total }} 条（{{ agentCode }} / {{ logFile }}，
          已扫描 {{ searchResult.scannedLines }} 行{{ searchResult.truncated ? '，达到上限截断' : '' }}）
        </span>
      </template>
      <div class="log-viewer" v-loading="searchLoading">
        <div v-for="(hit, index) in searchResult.hits" :key="`${hit.lineNo}-${index}`" class="log-line">
          <span class="log-line-no">{{ hit.lineNo }}</span>
          <span class="log-line-content" v-html="renderContent(hit.content)"></span>
        </div>
        <el-empty v-if="!searchResult.hits.length && !searchLoading" description="无命中" :image-size="60" />
      </div>
    </el-card>

    <!-- 日志内容面板 -->
    <el-card v-else shadow="never" class="result-card">
      <template #header>
        <div class="result-header">
          <span>
            {{ agentCode || '未选择客户端' }} / {{ logFile || '未选择文件' }}
            <el-tag v-if="liveMode" type="success" size="small" class="live-tag">实时</el-tag>
            <span v-if="fileSize" class="file-size">（{{ formatSize(fileSize) }}）</span>
          </span>
          <span class="result-header-tip">增量轮询模式，仅支持查看文件末尾与新增内容</span>
        </div>
      </template>
      <div ref="logViewerRef" class="log-viewer" v-loading="loading" @scroll="handleViewerScroll">
        <div v-for="line in visibleLines" :key="line.lineNo" class="log-line" :class="lineClass(line.content)">
          <span class="log-line-no">{{ line.lineNo }}</span>
          <span class="log-line-content" v-html="renderContent(line.content)"></span>
        </div>
        <el-empty
          v-if="!visibleLines.length && !loading && agentCode && logFile"
          description="暂无日志内容"
          :image-size="60"
        />
        <el-empty
          v-if="!agentCode"
          description="请选择在线客户端后查看日志"
          :image-size="60"
        />
      </div>
    </el-card>
  </div>
</template>

<script setup name="AgentLog">
import { nextTick, onBeforeUnmount, ref } from 'vue';
import { ElMessage } from 'element-plus';
import {
  getAgentLogIncrement,
  listAgentLogFiles,
  listLogAgents,
  searchAgentLogs,
} from '@/api/monitor/agentLog';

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
// 搜索状态
const searchKeyword = ref('');
const ignoreCase = ref(true);
const searchLoading = ref(false);
const searchResult = ref(null);
// 加载状态
const loading = ref(false);
const logViewerRef = ref(null);
// 用户是否手动向上滚动（实时模式下暂停自动滚底）
const userScrolledUp = ref(false);
// 行号从尾部读取时无法精确对齐文件头，统一以负数序号展示，避免与真实行号混淆
const displayLineSeq = ref(0);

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
    ElMessage.error(e.message || '获取客户端清单失败');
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
    ElMessage.error(e.message || '获取日志文件清单失败');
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
  loadFiles();
}

function handleFileChange() {
  clearSearch();
  reloadCurrent();
}

// 首次加载：从文件末尾往前取一块展示（client 端只支持 offset 起读，用 rotated 语义回退实现 tail）
async function reloadCurrent() {
  stopLive();
  if (!agentCode.value || !logFile.value) return;
  loading.value = true;
  try {
    // 先探文件大小：以 file_size - 预览窗口 为起点读尾部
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
    displayLineSeq.value = 0;
    visibleLines.value = lines.map(content => ({ lineNo: ++displayLineSeq.value, content }));
    if (visibleLines.value.length > 5000) {
      visibleLines.value = visibleLines.value.slice(visibleLines.value.length - 5000);
    }
    userScrolledUp.value = false;
    await nextTick();
    scrollBottom();
    if (liveMode.value) startLive();
  } catch (e) {
    ElMessage.error(e.message || '日志加载失败');
  } finally {
    loading.value = false;
  }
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
      ElMessage.warning('日志文件已轮转，自动从头加载');
      liveOffset.value = 0;
      visibleLines.value = [];
      displayLineSeq.value = 0;
    } else if (data.text) {
      const newLines = data.text.split('\n').filter((t, i, arr) => !(i === arr.length - 1 && t === ''));
      const mapped = newLines.map(content => ({ lineNo: ++displayLineSeq.value, content }));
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
    ElMessage.warning(`实时刷新已停止：${e.message || '增量读取失败'}`);
  } finally {
    livePolling = false;
  }
}

function handleLiveToggle(enabled) {
  if (enabled) {
    reloadCurrent();
  } else {
    stopLive();
  }
}

function handleViewerScroll() {
  const el = logViewerRef.value;
  if (!el) return;
  userScrolledUp.value = el.scrollTop + el.clientHeight < el.scrollHeight - 60;
}

function scrollBottom() {
  const el = logViewerRef.value;
  if (el) el.scrollTop = el.scrollHeight;
}

// 关键字搜索（在 Agent 本机扫描）
async function handleSearch() {
  const keyword = searchKeyword.value.trim();
  if (!keyword) {
    ElMessage.warning('请输入搜索关键字');
    return;
  }
  if (!agentCode.value || !logFile.value) {
    ElMessage.warning('请先选择客户端与日志文件');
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
    ElMessage.error(e.message || '搜索失败');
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
}

.result-header-tip {
  font-size: 12px;
  color: #909399;
}

.file-size {
  color: #909399;
  font-size: 12px;
}

.live-tag {
  margin-left: 8px;
}

.log-viewer {
  height: calc(100vh - 320px);
  min-height: 320px;
  overflow: auto;
  background: #1e1e28;
  font-family: 'JetBrains Mono', Consolas, Menlo, monospace;
  font-size: 12px;
  line-height: 1.6;
  padding: 8px 0;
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
