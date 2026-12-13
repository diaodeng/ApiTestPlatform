<template>
  <div class="log-wrapper">
    <div class="toolbar">
      <!-- 搜索条：可选渲染（showSearch=false 时保持旧形态，用例调试 tab 等既有调用零改动） -->
      <div v-if="showSearch" class="search-bar">
        <el-input
            v-model="searchText"
            :placeholder="t('hrmWidgets.logView.searchPlaceholder')"
            size="small"
            clearable
            class="search-input"
            @keyup.enter="jumpNext"
            @clear="resetSearchCursor"
        />
        <el-button size="small" :disabled="!hasHits" @click="jumpPrev">{{ t('hrmWidgets.logView.prevHit') }}</el-button>
        <el-button size="small" :disabled="!hasHits" @click="jumpNext">{{ t('hrmWidgets.logView.nextHit') }}</el-button>
        <span class="hit-count">{{ hitSummary }}</span>
        <el-checkbox v-model="ignoreCase" size="small">{{ t('hrmWidgets.logView.ignoreCase') }}</el-checkbox>
      </div>
      <div class="toolbar-right">
        <span v-if="lineCountText" class="line-count">{{ lineCountText }}</span>
        <el-switch
            v-model="wrap"
            :active-text="t('hrmWidgets.logView.wrapOn')"
            :inactive-text="t('hrmWidgets.logView.wrapOff')"
        />
      </div>
    </div>
    <div class="log-container" :class="{'wrap-mode': wrap}" ref="containerRef" @scroll="handleScroll">
      <!-- 虚拟滚动（仅不换行模式启用）：spacer 撑总高，只渲染视口±缓冲行 -->
      <div v-if="virtualEnabled" class="virtual-spacer" :style="{ height: `${totalHeightPx}px` }">
        <div
            class="virtual-viewport"
            :style="{ transform: `translateY(${virtualOffsetPx}px)` }"
        >
          <div
              v-for="log in virtualLines"
              :key="log.id"
              class="log-line"
              :class="[`log-${log.level}`, { 'log-line-current': log.idx === currentLineIndex }]"
              :data-line-index="log.idx"
          >
            <template v-for="(token, i) in log.tokens" :key="i">
              <template v-for="(seg, j) in splitByHighlight(token)" :key="j">
                <mark v-if="seg.hit" class="log-highlight"
                      :class="{ 'log-highlight-current': isCurrentHit(log.idx, seg) }">{{ seg.text }}</mark>
                <span v-else :class="token.type ? `log-${token.type}` : ''">{{ seg.text }}</span>
              </template>
            </template>
          </div>
        </div>
      </div>
      <!-- 全量渲染（换行模式或行数少）：既有渲染路径零改动 -->
      <template v-else>
        <div
            v-for="(log, index) in logLines"
            :key="log.id"
            class="log-line"
            :class="[`log-${log.level}`, { 'log-line-current': currentLineIndex === index }]"
            :data-line-index="index"
        >
          <template v-for="(token, i) in log.tokens" :key="i">
            <!-- 渲染链：先按 loguru 格式解析 token，再对 token 文本做搜索词命中高亮切分 -->
            <template v-for="(seg, j) in splitByHighlight(token)" :key="j">
              <mark v-if="seg.hit" class="log-highlight"
                    :class="{ 'log-highlight-current': isCurrentHit(index, seg) }">{{ seg.text }}</mark>
              <span v-else :class="token.type ? `log-${token.type}` : ''">{{ seg.text }}</span>
            </template>
          </template>
        </div>
      </template>
    </div>
  </div>

</template>

<script setup lang="ts">
import {ref, computed, watch, nextTick, onMounted} from 'vue'
import {useI18n} from 'vue-i18n'

const {t} = useI18n()

interface LogToken {
  text: string
  type?: string
}

interface LogSegment {
  text: string
  hit: boolean
}

interface ParsedLog {
  level: string
  id: number
  tokens: LogToken[]
}

interface Props {
  logs: string | string[]
  highlightKeywords?: string[]
  autoScroll?: boolean
  maxLineLength?: number
  /** 是否显示搜索条（默认 true；旧调用传 false 保持原形态） */
  showSearch?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  highlightKeywords: () => [],
  autoScroll: true,
  maxLineLength: 1000,
  showSearch: true
});

const containerRef = ref<HTMLElement | null>(null);
const isScrollLocked = ref(false);
const wrap = ref(false);   // 日志是否换行
const logLines = ref<ParsedLog[]>([]);
let id = 1;

// 滚动接近底部事件（供父组件做"滚动到底自动加载下一页"）：距底 NEAR_BOTTOM_PX 内触发
// 未监听该事件的调用方（用例详情日志等）零影响；父组件用自身 loading 状态防重入
const emit = defineEmits<{(e: 'near-bottom'): void}>();
const NEAR_BOTTOM_PX = 200;

/* -----------------------
   搜索状态
------------------------ */
const searchText = ref('');
const ignoreCase = ref(true);
// 当前命中游标：命中位置列表（扁平化）中的下标
const currentHitIndex = ref(0);
// 跳转防抖：连续点击上一处/下一处时按行滚动，命中过密时同屏直接移动游标
let jumpSeq = 0;

/**
 * 把 token 文本按当前搜索词切分为普通/命中片段。
 * 无搜索词时返回单片段（等价原渲染，保持既有行为零回归）。
 */
function splitByHighlight(token: LogToken): LogSegment[] {
  const text = token.text;
  const kw = searchText.value.trim();
  if (!kw) return [{text, hit: false}];
  try {
    const flags = ignoreCase.value ? 'gi' : 'g';
    const escaped = kw.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); // 纯字面量匹配，转义正则元字符
    const regex = new RegExp(`(${escaped})`, flags);
    const segs: LogSegment[] = [];
    let last = 0;
    let m: RegExpExecArray | null;
    while ((m = regex.exec(text)) !== null) {
      if (m.index > last) segs.push({text: text.slice(last, m.index), hit: false});
      segs.push({text: m[0], hit: true});
      last = m.index + m[0].length;
      if (m[0].length === 0) regex.lastIndex++; // 防空匹配死循环
    }
    if (last < text.length) segs.push({text: text.slice(last), hit: false});
    return segs;
  } catch {
    // 正则异常兜底：按原文渲染
    return [{text, hit: false}];
  }
}

/**
 * 扁平化命中位置：[{lineIndex, segIndex}]，供计数与游标跳转。
 * splitByHighlight 在渲染链中调用，命中列表随之联动。
 */
const hitPositions = computed(() => {
  const kw = searchText.value.trim();
  if (!kw) return [];
  const positions: {lineIndex: number; segIndex: number}[] = [];
  logLines.value.forEach((log, lineIndex) => {
    log.tokens.forEach((token, segIndex) => {
      const text = token.text;
      if (!text) return;
      try {
        const escaped = kw.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
        const regex = new RegExp(escaped, ignoreCase.value ? 'gi' : 'g');
        let m: RegExpExecArray | null;
        while ((m = regex.exec(text)) !== null) {
          positions.push({lineIndex, segIndex});
          if (m[0].length === 0) regex.lastIndex++;
        }
      } catch {
        /* 忽略非法模式 */
      }
    });
  });
  return positions;
});

const hasHits = computed(() => hitPositions.value.length > 0);
const hitSummary = computed(() => {
  const total = hitPositions.value.length;
  if (!total) return searchText.value.trim() ? t('hrmWidgets.logView.hitZero') : '';
  return t('hrmWidgets.logView.hitSummary', {current: Math.min(currentHitIndex.value + 1, total), total});
});
const lineCountText = computed(() => {
  const n = logLines.value.length;
  return n ? t('hrmWidgets.logView.lineCount', {count: n}) : '';
});

// 当前命中所在行（用于行级高亮 + 滚动定位）
const currentLineIndex = computed(() => {
  const pos = hitPositions.value[currentHitIndex.value];
  return pos ? pos.lineIndex : -1;
});

function isCurrentHit(lineIndex: number, _seg: LogSegment): boolean {
  const pos = hitPositions.value[currentHitIndex.value];
  return !!pos && pos.lineIndex === lineIndex;
}

function resetSearchCursor() {
  currentHitIndex.value = 0;
}

/**
 * 滚动到当前命中行。
 * 命中过密（多行连着命中）时连续跳转会频繁滚动，用跳转序号做同屏去重：
 * 目标行已在可视区内则不重复 scrollIntoView。
 */
async function scrollToCurrentHit() {
  await nextTick();
  const el = containerRef.value;
  if (!el) return;
  const lineIdx = currentLineIndex.value;
  if (lineIdx < 0) return;
  let target = el.querySelector(`[data-line-index="${lineIdx}"]`);
  if (!target && virtualEnabled.value) {
    // 虚拟模式：目标行不在渲染范围内，先按固定行高滚动到目标位置
    // （触发 scroll 事件重算视口范围），再取行元素做居中定位
    el.scrollTop = Math.max(0, lineIdx * VIRT_LINE_HEIGHT);
    await nextTick();
    target = el.querySelector(`[data-line-index="${lineIdx}"]`);
  }
  if (!target) return;
  const rect = target.getBoundingClientRect();
  const box = el.getBoundingClientRect();
  const inView = rect.top >= box.top && rect.bottom <= box.bottom;
  if (!inView) {
    isScrollLocked.value = true; // 程序滚动时不被自动滚动锁定逻辑干扰
    target.scrollIntoView({block: 'center'});
  }
}

function jumpNext() {
  const total = hitPositions.value.length;
  if (!total) return;
  currentHitIndex.value = (currentHitIndex.value + 1) % total;
  void scrollToCurrentHit();
}

function jumpPrev() {
  const total = hitPositions.value.length;
  if (!total) return;
  currentHitIndex.value = (currentHitIndex.value - 1 + total) % total;
  void scrollToCurrentHit();
}

// 搜索词变化时游标复位（回车跳转后再开始前进）
watch(searchText, () => {
  resetSearchCursor();
});

/* -----------------------
   loguru 格式行解析（既有逻辑不变）
------------------------ */

function parseLogLine(line: string): ParsedLog | null {
  // 根据常见日志格式写一个正则
  const regex = /^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3})(\s\|\s)([A-Z]+)(\s+)(\|\s)([^:]+:[^:]+:\d+)(\s-\s)(.*)$/

  const match = line.match(regex)

  if (!match) {
    return {
      id: id++,
      level: 'info',
      tokens: [{text: line, type: 'content'}]
    }
  }

  return {
    level: match[3].toLowerCase(),
    id: id++,
    tokens: [
      {text: match[1], type: 'time'},
      {text: match[2]}, // 原样 |
      {text: match[3], type: 'level'},
      {text: match[4]}, // level对齐空格
      {text: match[5]}, // |
      {text: match[6], type: 'logger'},
      {text: match[7]}, // -
      {text: match[8], type: 'content'}
    ]
  }
}

function splitLogText(text: string | Array<string>): string[] {
  if (!text) return [];
  return typeof text === 'string' ? text.split(/\r?\n/) : text;
}

function appendLog(line: string) {
  logLines.value.push(parseLogLine(line))

  if (props.maxLineLength > 0 && logLines.value.length > props.maxLineLength) {
    logLines.value.splice(
        0,
        logLines.value.length - props.maxLineLength
    )
  }
}

/* -----------------------
   虚拟滚动（仅不换行模式启用）
   行高固定（line-height 1.6 × 13px ≈ 20.8px，取 21px 与 CSS 同步），
   spacer 撑总高 + translateY 平移，只渲染视口 ±VIRT_BUFFER 行。
   换行模式行高不定，退回全量渲染（用户选换行=内容量可控）。
------------------------ */
const VIRT_LINE_HEIGHT = 21;   // 与 .log-line 行高 CSS 保持同步
const VIRT_BUFFER = 20;        // 视口上下各多渲染的行数
const VIRT_THRESHOLD = 2000;   // 行数超过阈值才启用虚拟滚动（少量行直接全量渲染）

const virtualEnabled = computed(() => !wrap.value && logLines.value.length > VIRT_THRESHOLD);
const totalHeightPx = computed(() => logLines.value.length * VIRT_LINE_HEIGHT);
const virtualStart = ref(0);
const virtualEnd = ref(0);
const virtualOffsetPx = computed(() => virtualStart.value * VIRT_LINE_HEIGHT);
// 视口行：带原始下标 idx（命中跳转/当前行高亮用）
const virtualLines = computed(() =>
    logLines.value.slice(virtualStart.value, virtualEnd.value).map((log, i) => ({...log, idx: virtualStart.value + i}))
);

function updateVirtualRange() {
  const el = containerRef.value;
  if (!el) return;
  const first = Math.max(0, Math.floor(el.scrollTop / VIRT_LINE_HEIGHT) - VIRT_BUFFER);
  const visible = Math.ceil(el.clientHeight / VIRT_LINE_HEIGHT) + VIRT_BUFFER * 2;
  virtualStart.value = first;
  virtualEnd.value = Math.min(logLines.value.length, first + visible);
}

// 行数变化/启用切换时重算视口范围
watch([virtualEnabled, () => logLines.value.length], () => {
  if (virtualEnabled.value) updateVirtualRange();
}, {immediate: true});

// 挂载后补算一次：props.logs 的 immediate watch 先于挂载执行，
// 大日志首帧若不补算，virtualEnd 停留在 0 导致视口空白
onMounted(() => {
  if (virtualEnabled.value) updateVirtualRange();
});

// 切换换行模式时虚拟滚动启用态变化：关闭虚拟滚动时复位起点，
// 避免切回不换行大日志时沿用旧视口范围
watch(wrap, () => {
  if (!virtualEnabled.value) {
    virtualStart.value = 0;
    virtualEnd.value = 0;
  }
});

/* -----------------------
   自动滚动锁定逻辑
------------------------ */

function handleScroll() {
  const el = containerRef.value
  if (!el) return

  if (virtualEnabled.value) {
    updateVirtualRange();
  }

  const threshold = 10

  const isAtBottom =
      el.scrollHeight - el.scrollTop - el.clientHeight < threshold

  isScrollLocked.value = !isAtBottom

  // 距底不足 NEAR_BOTTOM_PX 时通知父组件（自动加载场景），防重由父组件 loading 状态兜底
  if (el.scrollHeight - el.scrollTop - el.clientHeight < NEAR_BOTTOM_PX) {
    emit('near-bottom')
  }
}

defineExpose({appendLog, jumpNext, jumpPrev});

watch(
    () => logLines.value.length,
    async () => {
      if (!props.autoScroll) return
      if (isScrollLocked.value) return

      await nextTick()
      const el = containerRef.value
      if (el) {
        el.scrollTop = el.scrollHeight
      }
    }
)
watch(
    () => props.logs,
    (newLogs) => {
      logLines.value = [];
      resetSearchCursor();
      if (!newLogs) return
      splitLogText(newLogs).forEach(line => {
        logLines.value.push(parseLogLine(line));
      });
    },
    {immediate: true}
)

</script>

<style scoped>

.log-wrapper {
  height: 100%;
  display: flex;
  flex-direction: column;
  min-height: 0;
}

.log-container {
  border-radius: 5px;
  flex: 1;
  min-height: 0;
  overflow: auto;
  background: #1e1e1e;
  font-family: monospace;
  font-size: 13px;
  padding: 8px;
  white-space: pre;
}

.log-container.wrap-mode {
  white-space: pre-wrap;
}

/* 虚拟滚动：spacer 撑出总滚动高度，viewport 按视口起点平移 */
.virtual-spacer {
  position: relative;
}

.virtual-viewport {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  will-change: transform;
}

.toolbar {
  flex-shrink: 0; /* 不压缩 */
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 4px;
}

.search-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 1;
  min-width: 0;
}

.search-input {
  width: 260px;
}

.hit-count {
  font-size: 12px;
  color: #909399;
  white-space: nowrap;
}

.toolbar-right {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-shrink: 0;
}

.line-count {
  font-size: 12px;
  color: #909399;
  white-space: nowrap;
}

.log-line {
  word-break: break-word;
  line-height: 1.6;
}

/* 当前命中行：左侧标记 + 微弱底色，多命中时一眼定位游标位置 */
.log-line-current {
  box-shadow: inset 3px 0 0 #409eff;
  background: rgba(64, 158, 255, 0.08);
}

.log-time {
  color: #888;
}

.log-level {
  font-weight: bold;
}

.log-info .log-level {
  color: #4fc1ff;
}

.log-warn .log-level {
  color: #f0ad4e;
}

.log-error .log-level {
  color: #ff6b6b;
}

.log-logger {
  color: #c586c0;
}

.log-content {
  color: #ddd;
}


.log-highlight {
  background: #264f78;
  color: #fff;
  padding: 0 2px;
  border-radius: 2px;
}

/* 当前命中段：高亮色更强，区分于其余命中 */
.log-highlight-current {
  background: #b3541e;
  color: #fff;
}
</style>
