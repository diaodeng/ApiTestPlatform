<template>
  <div class="log-wrapper">
    <div class="toolbar">
      <!-- 搜索条：可选渲染（showSearch=false 时保持旧形态，用例调试 tab 等既有调用零改动） -->
      <div v-if="showSearch" class="search-bar">
        <el-input
            v-model="searchText"
            placeholder="搜索关键字（回车跳转下一处）"
            size="small"
            clearable
            class="search-input"
            @keyup.enter="jumpNext"
            @clear="resetSearchCursor"
        />
        <el-button size="small" :disabled="!hasHits" @click="jumpPrev">上一处</el-button>
        <el-button size="small" :disabled="!hasHits" @click="jumpNext">下一处</el-button>
        <span class="hit-count">{{ hitSummary }}</span>
        <el-checkbox v-model="ignoreCase" size="small">忽略大小写</el-checkbox>
      </div>
      <div class="toolbar-right">
        <span v-if="lineCountText" class="line-count">{{ lineCountText }}</span>
        <el-switch
            v-model="wrap"
            active-text="自动换行"
            inactive-text="不换行"
        />
      </div>
    </div>
    <div class="log-container" :class="{'wrap-mode': wrap}" ref="containerRef" @scroll="handleScroll">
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
    </div>
  </div>

</template>

<script setup lang="ts">
import {ref, computed, watch, nextTick} from 'vue'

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
  if (!total) return searchText.value.trim() ? '0 处' : '';
  return `${Math.min(currentHitIndex.value + 1, total)}/${total} 处`;
});
const lineCountText = computed(() => {
  const n = logLines.value.length;
  return n ? `${n} 行` : '';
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
  const target = el.querySelector(`[data-line-index="${lineIdx}"]`);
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
   自动滚动锁定逻辑
------------------------ */

function handleScroll() {
  const el = containerRef.value
  if (!el) return

  const threshold = 10

  const isAtBottom =
      el.scrollHeight - el.scrollTop - el.clientHeight < threshold

  isScrollLocked.value = !isAtBottom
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
