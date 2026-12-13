<template>
  <div class="app-container server-log-page">
    <!-- 顶部条件区：日期、日志类型、视图模式 -->
    <el-card shadow="never" class="filter-card">
      <el-form :inline="true" @submit.prevent>
        <el-form-item :label="$t('monitor.serverLog.date')">
          <el-select v-model="queryDate" filterable style="width: 150px" @change="handleDateChange">
            <el-option v-for="item in dateOptions" :key="item.date" :label="item.date" :value="item.date">
              <span>{{ item.date }}</span>
              <span class="date-option-file-count">{{ $t('monitor.serverLog.fileCount', { n: item.fileCount }) }}</span>
            </el-option>
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('monitor.serverLog.logType')">
          <el-radio-group v-model="queryType" @change="handleTypeChange">
            <el-radio-button v-for="opt in typeOptions" :key="opt.value" :value="opt.value">{{ opt.label }}</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item :label="$t('monitor.serverLog.view')">
          <el-radio-group v-model="viewMode" @change="handleViewModeChange">
            <el-radio-button value="tail">{{ $t('monitor.serverLog.tail') }}</el-radio-button>
            <el-radio-button value="page">{{ $t('monitor.serverLog.page') }}</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item>
          <el-checkbox v-model="liveMode" @change="handleLiveToggle">{{ $t('monitor.serverLog.liveRefresh') }}</el-checkbox>
        </el-form-item>
        <el-form-item>
          <el-button icon="Refresh" @click="reloadCurrent">{{ $t('monitor.serverLog.reload') }}</el-button>
          <el-button icon="Setting" @click="alertConfigVisible = true">{{ $t('monitor.serverLog.alertSettings') }}</el-button>
        </el-form-item>
      </el-form>
      <el-form :inline="true" @submit.prevent>
        <el-form-item :label="$t('monitor.serverLog.keyword')">
          <el-input
            v-model="searchKeyword"
            :placeholder="$t('monitor.serverLog.keywordPlaceholder')"
            clearable
            style="width: 280px"
            @keyup.enter="handleSearch"
          />
        </el-form-item>
        <el-form-item>
          <el-checkbox v-model="ignoreCase">{{ $t('monitor.serverLog.ignoreCase') }}</el-checkbox>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" icon="Search" :loading="searchLoading" @click="handleSearch">{{ $t('monitor.common.search') }}</el-button>
          <el-button v-if="searchResult" @click="clearSearch">{{ $t('monitor.serverLog.backToBrowse') }}</el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <!-- 搜索结果面板 -->
    <el-card v-if="searchResult" shadow="never" class="result-card">
      <template #header>
        <span>
          {{ $t('monitor.serverLog.searchHitSummary', { n: searchResult.total, date: queryDate, type: searchTypeLabel, shown: searchResult.hits.length }) }}
        </span>
      </template>
      <div class="log-viewer" v-loading="searchLoading">
        <div
          v-for="(hit, index) in searchResult.hits"
          :key="`${hit.file}-${hit.lineNo}-${index}`"
          class="log-line clickable"
          @click="jumpToHit(hit)"
        >
          <span class="log-line-meta">{{ shortFile(hit.file) }}:{{ hit.lineNo }}</span>
          <span class="log-line-content" v-html="renderContent(hit.content)"></span>
        </div>
        <el-empty v-if="!searchResult.hits.length && !searchLoading" :description="$t('monitor.serverLog.noHits')" :image-size="60" />
      </div>
    </el-card>

    <!-- 日志内容面板 -->
    <el-card v-else shadow="never" class="result-card">
      <template #header>
        <div class="result-header">
          <span>
            {{ $t('monitor.serverLog.logSummary', { date: queryDate, type: typeLabel, n: totalLines }) }}
            <el-tag v-if="liveMode" type="success" size="small" class="live-tag">{{ $t('monitor.serverLog.live') }}</el-tag>
          </span>
          <span class="result-header-actions">
            <el-button
              size="small"
              :disabled="viewMode !== 'page' || currentPage <= 1"
              @click="goPage(currentPage - 1)"
            >{{ $t('monitor.serverLog.prevPage') }}</el-button>
            <span v-if="viewMode === 'page'" class="page-indicator">{{ currentPage }} / {{ totalPages }}</span>
            <el-button
              size="small"
              :disabled="viewMode !== 'page' || currentPage >= totalPages"
              @click="goPage(currentPage + 1)"
            >{{ $t('monitor.serverLog.nextPage') }}</el-button>
            <el-button size="small" icon="Bottom" :disabled="liveMode" @click="backToTail">{{ $t('monitor.serverLog.jumpToTail') }}</el-button>
          </span>
        </div>
      </template>
      <div ref="logViewerRef" class="log-viewer" v-loading="loading">
        <div v-for="line in visibleLines" :key="line.lineNo" class="log-line" :class="lineClass(line.content)">
          <span class="log-line-no">{{ line.lineNo }}</span>
          <span class="log-line-content" v-html="renderContent(line.content)"></span>
        </div>
        <el-empty
          v-if="!visibleLines.length && !loading"
          :description="$t('monitor.serverLog.emptyLog', { date: queryDate, type: typeLabel })"
          :image-size="60"
        />
      </div>
    </el-card>

    <!-- 异常告警设置弹窗（懒加载配置卡；保存需 monitor:exceptionAlert:config 权限） -->
    <el-dialog
      v-model="alertConfigVisible"
      :title="$t('monitor.serverLog.alertSettings')"
      width="920px"
      top="5vh"
      destroy-on-close
      append-to-body
    >
      <exception-alert-config-card v-if="alertConfigVisible" />
    </el-dialog>
  </div>
</template>

<script setup name="ServerLog">
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, ref } from 'vue';
import { ElMessage } from 'element-plus';
import {
  getServerLogIncrement,
  getServerLogPage,
  getServerLogTail,
  listServerLogDates,
  listServerLogFiles,
  searchServerLogs,
} from '@/api/monitor/serverLog';
import { useI18n } from 'vue-i18n';

const { t } = useI18n();

// 异常告警设置弹窗：配置卡懒加载（destroy-on-close），点设置按钮才拉取配置与推送渠道
const exceptionAlertConfigCard = defineAsyncComponent(() => import('./ExceptionAlertConfigCard.vue'));
const alertConfigVisible = ref(false);

// 日期下拉选项（新式按天目录 + 历史平铺归并）
const dateOptions = ref([]);
// 当前查询条件
const queryDate = ref('');
const queryType = ref('app');
// 视图模式：tail=末尾 N 行，page=分页浏览
const viewMode = ref('tail');
// 实时刷新开关
const liveMode = ref(false);
// 当前展示行
const visibleLines = ref([]);
const totalLines = ref(0);
const currentPage = ref(1);
const totalPages = ref(1);
const pageSize = 500;
// 实时轮询字节偏移与定时器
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

// 类型展示标签（展示文案走 i18n，value 为后端逻辑值保持原样）
const TYPE_LABELS = computed(() => ({ app: t('monitor.serverLog.typeApp'), error: t('monitor.serverLog.typeError'), mock: t('monitor.serverLog.typeMock') }));
const typeLabel = computed(() => TYPE_LABELS.value[typePrefix(queryType.value)] || queryType.value);
const searchTypeLabel = computed(() =>
  queryType.value ? ` / ${TYPE_LABELS.value[typePrefix(queryType.value)] || queryType.value}` : ` / ${t('monitor.serverLog.allTypes')}`
);
// 复合类型拆前缀（app-api → app），用于标签回显
function typePrefix(logType) {
  return String(logType || '').split('-')[0];
}

// 类型选择器选项：按当前日期目录里实际存在的文件动态生成（同类型多角色各占一项）。
// 目录文件清单接口返回 type（形如 app / app-api / app-celery_worker），按类型代码聚合排序；
// 无清单数据（首次加载/旧日期目录为空）时回退本机角色默认三项。
const typeOptions = ref([
  { value: 'app', label: t('monitor.serverLog.typeApp') },
  { value: 'error', label: t('monitor.serverLog.typeError') },
  { value: 'mock', label: t('monitor.serverLog.typeMock') },
]);

// 拉取当前日期的文件清单并重建类型选项
async function loadTypeOptions(date) {
  if (!date) return;
  let files = [];
  try {
    const res = await listServerLogFiles(date);
    files = res.data || [];
  } catch (e) {
    files = [];
  }
  const seen = new Map();
  for (const file of files) {
    const code = String(file.type || '');
    if (!code || !file.lineCount) continue;
    const prefix = typePrefix(code);
    if (!TYPE_LABELS.value[prefix]) continue;
    if (!seen.has(code)) {
      // 角色（app-celery_worker → celery_worker）转换为可读标签；无角色段用默认标签
      const role = code.includes('-') ? code.split('-').slice(1).join('-') : '';
      const roleText = role ? `（${role.replace('celery_', '').replace('_', ' ')}）` : '';
      seen.set(code, { value: code, label: `${TYPE_LABELS.value[prefix]}${roleText}` });
    }
  }
  if (seen.size) {
    // 保持 app/error/mock 稳定顺序
    typeOptions.value = [...seen.values()].sort((a, b) => {
      const pa = typePrefix(a.value);
      const pb = typePrefix(b.value);
      const order = { app: 0, error: 1, mock: 2 };
      return (order[pa] ?? 9) - (order[pb] ?? 9) || a.value.localeCompare(b.value);
    });
  }
}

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

function renderContent(content) {
  const safe = escapeHtml(content);
  const keyword = searchKeyword.value.trim();
  if (!keyword || !searchResult.value) return safe;
  // 搜索结果按空格拆多关键字依次高亮
  const tokens = keyword.split(/\s+/).filter(Boolean).map(escapeRegExp);
  if (!tokens.length) return safe;
  return safe.replace(new RegExp(`(${tokens.join('|')})`, ignoreCase.value ? 'gi' : 'g'), '<mark>$1</mark>');
}

function escapeRegExp(text) {
  return String(text || '').replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function shortFile(file) {
  // 命中文件路径仅展示日期+文件名
  const normalized = String(file || '').replace(/\\/g, '/');
  const parts = normalized.split('/');
  return parts.slice(-2).join('/');
}

// 拉取日期选项，默认选最新一天
async function loadDates() {
  const res = await listServerLogDates();
  dateOptions.value = res.data || [];
  if (!queryDate.value && dateOptions.value.length) {
    queryDate.value = dateOptions.value[0].date;
  }
}

// 切日期/类型后重载当前视图
async function handleDateChange() {
  clearSearch();
  await loadTypeOptions(queryDate.value);
  // 新日期目录里没有当前类型文件时，自动切到该目录存在的第一个类型
  if (!typeOptions.value.some(opt => opt.value === queryType.value)) {
    const first = typeOptions.value[0];
    if (first) queryType.value = first.value;
  }
  reloadCurrent();
}

function handleTypeChange() {
  clearSearch();
  reloadCurrent();
}

// 视图模式切换
function handleViewModeChange() {
  reloadCurrent();
}

// 重新加载当前视图（tail 或 page）
async function reloadCurrent() {
  stopLive();
  if (!queryDate.value) return;
  loading.value = true;
  try {
    if (viewMode.value === 'tail') {
      const res = await getServerLogTail({ date: queryDate.value, logType: queryType.value, tailSize: pageSize });
      const data = res.data || {};
      visibleLines.value = data.lines || [];
      totalLines.value = data.totalLines || 0;
      liveOffset.value = data.offset || 0;
      userScrolledUp.value = false;
      await nextTick();
      scrollBottom();
      if (liveMode.value) startLive();
    } else {
      await goPage(currentPage.value || 1);
    }
  } catch (e) {
    ElMessage.error(e.message || t('monitor.serverLog.loadFailed'));
  } finally {
    loading.value = false;
  }
}

// 分页跳转
async function goPage(page) {
  if (!queryDate.value) return;
  loading.value = true;
  try {
    const res = await getServerLogPage({
      date: queryDate.value,
      logType: queryType.value,
      page,
      pageSize,
    });
    const data = res.data || {};
    visibleLines.value = data.lines || [];
    totalLines.value = data.totalLines || 0;
    currentPage.value = data.page || page;
    totalPages.value = data.totalPages || 1;
    await nextTick();
    logViewerRef.value?.scrollTo?.({ top: 0 });
  } catch (e) {
    ElMessage.error(e.message || t('monitor.serverLog.loadFailed'));
  } finally {
    loading.value = false;
  }
}

// 跳到末尾视图
function backToTail() {
  viewMode.value = 'tail';
  reloadCurrent();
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
  if (livePolling || !queryDate.value) return;
  livePolling = true;
  try {
    const res = await getServerLogIncrement({ date: queryDate.value, logType: queryType.value, offset: liveOffset.value });
    const data = res.data || {};
    if (data.text) {
      // 增量文本按行拆为带编号的行（行号从当前总行数起算，仅展示用）
      const newLines = data.text.split('\n').filter((text, index, arr) => !(index === arr.length - 1 && text === ''));
      const base = totalLines.value;
      const mapped = newLines.map((content, index) => ({
        lineNo: base + index + 1,
        content,
        truncated: false,
        originalLength: 0,
      }));
      visibleLines.value = visibleLines.value.concat(mapped);
      // 展示缓冲上限 5000 行，超出裁掉头部，避免长时开启内存膨胀
      if (visibleLines.value.length > 5000) {
        visibleLines.value = visibleLines.value.slice(visibleLines.value.length - 5000);
      }
      totalLines.value = base + mapped.length;
      if (!userScrolledUp.value) {
        await nextTick();
        scrollBottom();
      }
    }
    liveOffset.value = data.offset ?? liveOffset.value;
  } catch (e) {
    // 偏移失效（文件轮转）等错误：停实时并提示重新加载
    stopLive();
    liveMode.value = false;
    ElMessage.warning(t('monitor.serverLog.liveStopped', { msg: e.message || t('monitor.serverLog.incrementFailed') }));
  } finally {
    livePolling = false;
  }
}

// 实时开关
function handleLiveToggle(enabled) {
  if (enabled) {
    if (viewMode.value !== 'tail') {
      viewMode.value = 'tail';
    }
    reloadCurrent();
  } else {
    stopLive();
  }
}

// 滚动监听：用户向上滚动即暂停自动滚底
function handleViewerScroll() {
  const el = logViewerRef.value;
  if (!el) return;
  userScrolledUp.value = el.scrollTop + el.clientHeight < el.scrollHeight - 60;
}

function scrollBottom() {
  const el = logViewerRef.value;
  if (el) el.scrollTop = el.scrollHeight;
}

// 关键字搜索
async function handleSearch() {
  const keyword = searchKeyword.value.trim();
  if (!keyword) {
    ElMessage.warning(t('monitor.serverLog.keywordRequired'));
    return;
  }
  searchLoading.value = true;
  try {
    const res = await searchServerLogs({
      date: queryDate.value,
      keywords: keyword.split(/\s+/).filter(Boolean),
      logType: queryType.value,
      ignoreCase: ignoreCase.value,
      limit: 200,
    });
    searchResult.value = res.data || { hits: [], total: 0 };
  } catch (e) {
    ElMessage.error(e.message || t('monitor.serverLog.searchFailed'));
  } finally {
    searchLoading.value = false;
  }
}

function clearSearch() {
  searchResult.value = null;
}

// 搜索命中跳转：切回浏览视图并按行号定位（简单实现：计算所在页）
async function jumpToHit(hit) {
  clearSearch();
  viewMode.value = 'page';
  const targetPage = Math.max(1, Math.ceil(hit.lineNo / pageSize));
  await goPage(targetPage);
  // 页面加载后滚动到目标行附近
  await nextTick();
  const el = logViewerRef.value;
  if (!el) return;
  const targetEl = el.querySelector('.log-line');
  const lines = el.querySelectorAll('.log-line');
  if (!lines.length) return;
  const firstLineNo = Number(lines[0]?.querySelector('.log-line-no')?.textContent || targetPage * pageSize - pageSize + 1);
  const offsetIndex = hit.lineNo - firstLineNo;
  if (offsetIndex >= 0 && lines[offsetIndex]) {
    lines[offsetIndex].scrollIntoView({ block: 'center' });
    lines[offsetIndex].classList.add('line-highlight');
    setTimeout(() => lines[offsetIndex].classList.remove('line-highlight'), 3000);
  } else {
    el.scrollTop = 0;
  }
  void targetEl;
}

onBeforeUnmount(() => {
  stopLive();
});

// 初始化
loadDates().then(async () => {
  await loadTypeOptions(queryDate.value);
  if (!typeOptions.value.some(opt => opt.value === queryType.value)) {
    const first = typeOptions.value[0];
    if (first) queryType.value = first.value;
  }
  reloadCurrent();
});
</script>

<style scoped>
.server-log-page .filter-card {
  margin-bottom: 12px;
}

.server-log-page .result-card :deep(.el-card__body) {
  padding: 0;
}

.date-option-file-count {
  float: right;
  color: #909399;
  font-size: 12px;
}

.result-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.result-header-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.page-indicator {
  font-size: 13px;
  color: #606266;
  padding: 0 4px;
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

.log-line.clickable {
  cursor: pointer;
}

.log-line.clickable:hover {
  background: rgba(255, 255, 255, 0.06);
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

.line-highlight {
  animation: log-highlight 3s ease;
}

@keyframes log-highlight {
  0% {
    background: rgba(230, 162, 60, 0.4);
  }
  100% {
    background: transparent;
  }
}

.log-line-content :deep(mark) {
  background: rgba(230, 162, 60, 0.55);
  color: inherit;
  padding: 0 1px;
  border-radius: 2px;
}
</style>
