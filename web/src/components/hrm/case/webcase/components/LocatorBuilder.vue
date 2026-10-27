<template>
  <el-drawer
    :model-value="modelValue"
    :title="drawerTitle"
    size="640px"
    append-to-body
    destroy-on-close
    @update:model-value="(value) => emit('update:modelValue', value)"
  >
    <div class="locator-builder">
      <!-- 目标元素上下文：确认正在编辑哪个元素 -->
      <el-alert type="info" :closable="false" class="builder-context">
        <template #title>
          目标元素：{{ props.targetText || '（录制快照无元素文本）' }}
        </template>
      </el-alert>

      <!-- ① 定位方式 -->
      <div class="builder-section">
        <div class="builder-section-title">定位方式</div>
        <el-radio-group v-model="mode">
          <el-radio-button value="css">CSS 选择器</el-radio-button>
          <el-radio-button value="role">角色 Role</el-radio-button>
          <el-radio-button value="text">文本 Text</el-radio-button>
          <el-radio-button value="attr">属性</el-radio-button>
        </el-radio-group>
        <div class="builder-mode-hint">{{ MODE_HINTS[mode] }}</div>
      </div>

      <!-- ② 分段拼接 / 各模式输入 -->
      <div class="builder-section">
        <div class="builder-section-title">{{ mode === 'css' ? '选择器构造' : '定位参数' }}</div>

        <template v-if="mode === 'css'">
          <el-radio-group v-model="cssStyle" size="small">
            <el-radio-button value="segments">分段拼接</el-radio-button>
            <el-radio-button value="custom">手写选择器</el-radio-button>
          </el-radio-group>
          <div v-if="cssStyle === 'custom'" class="builder-mode-hint">
            直接输入完整 CSS 选择器（Playwright 语法），支持运行时变量
            ${var}（执行前按任务/版本/运行级变量替换）、多级组合（ul.x &gt; li.y）、
            :has-text("文字")、[属性="值"] 等；建议填好后点「验证」确认命中数。
          </div>
        </template>

        <template v-if="mode === 'css' && cssStyle === 'segments'">
          <div class="segment-row">
            <div class="segment-label">
              锚点容器
              <el-tooltip content="在哪个容器范围内找，如 div.search-form-item。留空表示全页面。" placement="top">
                <el-icon class="segment-help"><QuestionFilled /></el-icon>
              </el-tooltip>
            </div>
            <div class="segment-inputs">
              <el-select v-model="segment.anchorTag" filterable allow-create default-first-option placeholder="标签" class="segment-tag" clearable>
                <el-option v-for="tag in TAG_OPTIONS" :key="tag" :label="tag" :value="tag" />
              </el-select>
              <el-input v-model="segment.anchorClass" placeholder="class，如 search-form-item" class="segment-class" clearable />
            </div>
          </div>
          <div class="segment-row">
            <div class="segment-label">
              容器文字
              <el-tooltip content="容器内包含的文字（子串匹配、区分大小写），推荐填字段名如 Store。" placement="top">
                <el-icon class="segment-help"><QuestionFilled /></el-icon>
              </el-tooltip>
            </div>
            <el-input v-model="segment.anchorText" placeholder="如：Store" clearable />
          </div>
          <div class="segment-row">
            <div class="segment-label">
              目标元素
              <el-tooltip content="目标元素长什么样，如 input.ant-select-search__field。" placement="top">
                <el-icon class="segment-help"><QuestionFilled /></el-icon>
              </el-tooltip>
            </div>
            <div class="segment-inputs">
              <el-select v-model="segment.targetTag" filterable allow-create default-first-option placeholder="标签" class="segment-tag" clearable>
                <el-option v-for="tag in TAG_OPTIONS" :key="tag" :label="tag" :value="tag" />
              </el-select>
              <el-input v-model="segment.targetClass" placeholder="class，如 ant-select-search__field" class="segment-class" clearable />
            </div>
          </div>
          <div class="segment-row">
            <div class="segment-label">
              附加条件
              <el-tooltip content="范围内仍有多个元素时进一步筛选；尽量不用序号，页面结构变化会点错。" placement="top">
                <el-icon class="segment-help"><QuestionFilled /></el-icon>
              </el-tooltip>
            </div>
            <div class="segment-inputs">
              <el-select v-model="segment.filterKind" class="segment-filter-kind" @change="handleFilterKindChange">
                <el-option label="无" value="none" />
                <el-option label="文本包含" value="textContains" />
                <el-option label="取第 N 个" value="nth" />
              </el-select>
              <el-input v-if="segment.filterKind === 'textContains'" v-model="segment.filterText" placeholder="目标自身包含的文字" clearable />
              <el-input-number v-if="segment.filterKind === 'nth'" v-model="segment.filterNth" :min="1" controls-position="right" class="segment-nth" />
            </div>
          </div>
        </template>

        <template v-if="mode === 'css' && cssStyle === 'custom'">
          <div class="segment-row">
            <div class="segment-label">完整选择器</div>
            <el-input
              v-model="customSelector"
              type="textarea"
              :rows="3"
              placeholder='如：ul.ant-select-dropdown-menu > li.ant-select-dropdown-menu-item:has-text("${storeId}")'
              class="builder-full builder-custom-input"
            />
          </div>
          <div v-if="snapshotCss" class="segment-row">
            <div class="segment-label">录制快照</div>
            <el-link type="primary" @click="copySnapshotCss">{{ snapshotCss }}</el-link>
          </div>
        </template>

        <template v-else-if="mode === 'role'">
          <div class="segment-row">
            <div class="segment-label">角色</div>
            <el-select v-model="roleValue.role" filterable allow-create default-first-option class="builder-full">
              <el-option v-for="item in ROLE_OPTIONS" :key="item.value" :label="`${item.label}（${item.value}）`" :value="item.value" />
            </el-select>
          </div>
          <div class="segment-row">
            <div class="segment-label">
              名称
              <el-tooltip content="元素的可访问名称（按钮文字/aria-label），推荐填写以收敛匹配。" placement="top">
                <el-icon class="segment-help"><QuestionFilled /></el-icon>
              </el-tooltip>
            </div>
            <el-input v-model="roleValue.name" placeholder="如：Query" clearable />
          </div>
          <div class="segment-row">
            <div class="segment-label">
              精确匹配
              <el-tooltip content="开启后名称须完全相等；默认子串匹配。" placement="top">
                <el-icon class="segment-help"><QuestionFilled /></el-icon>
              </el-tooltip>
            </div>
            <el-switch v-model="roleValue.exact" />
          </div>
        </template>

        <template v-else-if="mode === 'text'">
          <div class="segment-row">
            <div class="segment-label">定位文本</div>
            <el-input v-model="textValue.text" placeholder="元素可见文字，如：Query" clearable />
          </div>
          <div class="segment-row">
            <div class="segment-label">
              精确匹配
              <el-tooltip content="开启后文本须完全相等；默认子串匹配。" placement="top">
                <el-icon class="segment-help"><QuestionFilled /></el-icon>
              </el-tooltip>
            </div>
            <el-switch v-model="textValue.exact" />
          </div>
        </template>

        <template v-else>
          <div class="segment-row">
            <div class="segment-label">属性类型</div>
            <el-select v-model="attrValue.kind" class="builder-full">
              <el-option label="ID（元素 id）" value="id" />
              <el-option label="Name（name 属性）" value="name" />
              <el-option label="Test ID（data-testid）" value="test_id" />
              <el-option label="Placeholder（占位文本）" value="placeholder" />
            </el-select>
          </div>
          <div class="segment-row">
            <div class="segment-label">属性值</div>
            <el-input v-model="attrValue.text" :placeholder="ATTR_PLACEHOLDERS[attrValue.kind]" clearable />
          </div>
        </template>
      </div>

      <!-- ③ 生成结果与语义解释 -->
      <div class="builder-section">
        <div class="builder-section-title">生成结果</div>
        <div class="builder-selector" :class="{ invalid: !isSelectorPresent }">{{ selector || '（请先完成各段输入）' }}</div>
        <div class="builder-explain">{{ explainText }}</div>
      </div>

      <!-- ④ 验证 -->
      <div class="builder-section">
        <div class="builder-section-title">验证</div>
        <div class="builder-probe-row">
          <AgentSelect
            v-model="probeAgent"
            value-type="agentCode"
            only-online
            placeholder="选择在线 Agent"
            class="builder-agent"
          />
          <el-button type="primary" :loading="probing" :disabled="!isSelectorPresent || !probeAgent" @click="handleProbe">验证</el-button>
        </div>
        <div v-if="probeResult" class="builder-probe-result" :class="probeLevel">
          <template v-if="probeLevel === 'ok'">
            ✔ {{ probeResultText }}
          </template>
          <template v-else-if="probeLevel === 'warn'">
            ⚠ {{ probeResultText }}——建议加容器文字/附加条件收敛，回放将取第 1 个。
          </template>
          <template v-else>
            ✖ {{ probeResultText }}
          </template>
        </div>
        <div class="builder-probe-hint">Agent 将打开浏览器解析该选择器并返回命中数量与元素文本摘要；未选会话时为临时无头浏览器（无登录态）。</div>
      </div>

      <div class="builder-footer">
        <el-button @click="emit('update:modelValue', false)">取消</el-button>
        <el-button :disabled="!isSelectorPresent" @click="handleSave(false)">保存</el-button>
        <el-button type="primary" :disabled="!canSavePrimary" @click="handleSave(true)">保存并设为首选</el-button>
      </div>
    </div>
  </el-drawer>
</template>

<script setup>
// 定位器生成器：分四段拼接 CSS 选择器（或 role/text/attr 单段），
// 实时生成中文语义解释；调 locator-probe 接口在 Agent 上实测命中并按
// 命中数给出保存护栏（0 禁设首选 / >1 确认 / =1 直接过）。
// 设计文档：wiki/features/web-locator-health-and-builder.md §4。
import { computed, reactive, ref, watch } from 'vue';
import { ElMessage, ElMessageBox } from 'element-plus';
import { QuestionFilled } from '@element-plus/icons-vue';
import AgentSelect from '@/components/common/AgentSelect.vue';
import { ensureAgentOptions } from '@/components/common/useAgentOptions';
import { probeLocator } from '@/api/hrm/web_case';

const props = defineProps({
  // 抽屉显隐（v-model）
  modelValue: { type: Boolean, default: false },
  // 保存回调：父组件把生成定位器写回步骤候选列表；(locator, setPrimary) => void
  onSave: { type: Function, required: true },
  // 目标元素文本快照（上下文展示）
  targetText: { type: String, default: '' },
  // 打开时的预填定位器（编辑既有候选时传入，解析回各段）
  initialLocator: { type: Object, default: null },
  // 录制快照的 css 链（预填候选下拉参考，一期仅展示不参与拼接）
  snapshotContext: { type: Object, default: null },
});

const emit = defineEmits(['update:modelValue']);

const MODE_HINTS = {
  css: '功能最全：用「锚点容器+字段名文字」按业务语义收敛范围，推荐用于同结构筛选块/输入框。',
  role: '最稳定：按元素角色与可访问名称匹配，推荐用于按钮、下拉选项。',
  text: '按可见文字匹配，适合文字稳定的按钮/链接。',
  attr: '按元素唯一标识属性匹配（id/name/data-testid/placeholder），存在时优先用。',
};

const TAG_OPTIONS = ['div', 'input', 'span', 'label', 'button', 'a', 'select', 'textarea', 'ul', 'li', 'form', 'table'];

const ROLE_OPTIONS = [
  { label: '按钮', value: 'button' },
  { label: '链接', value: 'link' },
  { label: '输入框', value: 'textbox' },
  { label: '复选框', value: 'checkbox' },
  { label: '单选', value: 'radio' },
  { label: '下拉框', value: 'combobox' },
  { label: '选项', value: 'option' },
  { label: '列表项', value: 'listitem' },
  { label: '标题', value: 'heading' },
  { label: '表格', value: 'table' },
];

const ATTR_PLACEHOLDERS = {
  id: '元素 id',
  name: 'name 属性值',
  test_id: 'data-testid 值',
  placeholder: '占位文本',
};

// ---------- 状态 ----------
// Agent 选择复用公共 AgentSelect（在线排前/离线置灰/在线状态口径与全站一致）；
// value-type="agentCode" 与探针接口的 agentCode 契约对齐。
const mode = ref('css');
// CSS 子模式：segments=四段拼接；custom=手写完整选择器（支持 ${var} 变量、
// 任意层级组合、:has-text 等 Playwright 语法，覆盖分段模型拼不出的形态）。
const cssStyle = ref('segments');
const customSelector = ref('');
// CSS 四段
const segment = reactive({
  anchorTag: '',
  anchorClass: '',
  anchorText: '',
  targetTag: '',
  targetClass: '',
  filterKind: 'none',
  filterText: '',
  filterNth: 1,
});
// role / text / attr 单段
const roleValue = reactive({ role: 'button', name: '', exact: false });
const textValue = reactive({ text: '', exact: false });
const attrValue = reactive({ kind: 'id', text: '' });

const probeAgent = ref('');
const probing = ref(false);
const probeResult = ref(null); // { level, count, samples, error, pageUrl }

const drawerTitle = computed(() => (props.initialLocator ? '编辑定位器' : '新增定位器'));

// ---------- 选择器拼接 ----------
const isSelectorPresent = computed(() => Boolean(selector.value));

const cssSelector = computed(() => {
  const targetTag = (segment.targetTag || '').trim().toLowerCase();
  const targetClass = firstClassToken(segment.targetClass);
  if (!targetTag && !targetClass) return '';
  let target = targetTag || '*';
  if (targetClass) target += `.${targetClass}`;
  if (segment.filterKind === 'textContains' && (segment.filterText || '').trim()) {
    target += `:has-text("${escapeQuote(segment.filterText.trim())}")`;
  }
  if (segment.filterKind === 'nth' && segment.filterNth > 1) {
    // Playwright nth 从 0 起；面板语义"第 N 个（从 1 开始）"
    target = `${target} >> nth=${segment.filterNth - 1}`;
  }

  const anchorTag = (segment.anchorTag || '').trim().toLowerCase();
  const anchorClass = firstClassToken(segment.anchorClass);
  const anchorText = (segment.anchorText || '').trim();
  if (!anchorTag && !anchorClass) return target;

  let anchor = anchorTag || '*';
  if (anchorClass) anchor += `.${anchorClass}`;
  if (anchorText) anchor += `:has-text("${escapeQuote(anchorText)}")`;
  return `${anchor} ${target}`;
});

const roleSelector = computed(() => null); // role 走 locatorType=role，不拼 css
const selector = computed(() => {
  if (mode.value === 'css') {
    return cssStyle.value === 'custom' ? customSelector.value.trim() : cssSelector.value;
  }
  return null;
});

// 录制快照的首选 css 定位器（手写模式一键带入参考）
const snapshotCss = computed(() => {
  const locators = props.initialLocator ? [] : (props.snapshotContext?.locators || []);
  const cssItem = (locators || []).find((item) => item?.locatorType === 'css' && item?.locatorValue?.selector);
  return cssItem?.locatorValue?.selector || '';
});

function copySnapshotCss() {
  if (!snapshotCss.value) return;
  customSelector.value = snapshotCss.value;
  ElMessage.success('已带入录制快照选择器，可直接修改');
}

// ---------- 语义解释 ----------
const explainText = computed(() => {
  if (mode.value === 'css') return explainCss();
  if (mode.value === 'role') {
    const roleLabel = ROLE_OPTIONS.find((item) => item.value === roleValue.role)?.label || roleValue.role;
    return `找角色为「${roleLabel}」${roleValue.name ? `、名称${roleValue.exact ? '等于' : '包含'}「${roleValue.name}」` : ''}的元素。`;
  }
  if (mode.value === 'text') {
    return `找可见文字${textValue.exact ? '等于' : '包含'}「${textValue.text}」的元素。`;
  }
  const kindLabel = { id: 'id', name: 'name', test_id: 'data-testid', placeholder: 'placeholder' }[attrValue.kind] || attrValue.kind;
  return `找属性 ${kindLabel} 为「${attrValue.text}」的元素。`;
});

function explainCss() {
  if (cssStyle.value === 'custom') {
    if (!customSelector.value.trim()) return '输入完整选择器后即可验证与保存；支持 ${var} 运行时变量与 :has-text 文案匹配。';
    const hasVar = /\$\{[^}]+\}/.test(customSelector.value);
    const suffix = hasVar ? '选择器中的 ${var} 在执行前按运行时变量替换。' : '建议点「验证」确认命中数后再保存。';
    return `手写选择器：${suffix}`;
  }
  const selectorText = cssSelector.value;
  if (!selectorText) return '完成各段输入后自动生成选择器与解释。';
  const parts = [];
  const anchorTag = (segment.anchorTag || '元素').trim();
  const anchorClass = firstClassToken(segment.anchorClass);
  const anchorText = (segment.anchorText || '').trim();
  const targetTag = (segment.targetTag || '元素').trim();
  const targetClass = firstClassToken(segment.targetClass);
  if (anchorTag || anchorClass) {
    parts.push(`在 class 为「${anchorClass || anchorTag}」的容器内`);
  }
  if (anchorText) parts.push(`该容器包含文字「${anchorText}」`);
  if (targetTag || targetClass) {
    parts.push(`找 ${targetClass ? `class 为「${targetClass}」的` : ''}${targetTag === '*' ? '任意' : targetTag} 元素`);
  }
  if (segment.filterKind === 'textContains' && (segment.filterText || '').trim()) {
    parts.push(`且其文字包含「${segment.filterText.trim()}」`);
  }
  if (segment.filterKind === 'nth' && segment.filterNth > 1) {
    parts.push(`取第 ${segment.filterNth} 个（注意：页面结构变化时序号会漂移）`);
  }
  return parts.join('，') + '。';
}

// ---------- 构建定位器对象 ----------
function buildLocator() {
  if (mode.value === 'css') {
    if (cssStyle.value === 'custom') {
      // 手写模式：原样保存完整选择器（含 ${var} 变量由执行端插值，nth 由
      // 执行端 _resolve_locator_index 消费——手写串里写 >> nth=N 时 Playwright
      // 原生解析，两链路都成立）
      return { locatorType: 'css', locatorValue: { selector: customSelector.value.trim() }, enabled: true };
    }
    const locator = { locatorType: 'css', locatorValue: { selector: cssSelector.value }, enabled: true };
    // nth 附加条件映射为 locatorValue.nth（执行端 _resolve_locator_index 消费）
    if (segment.filterKind === 'nth' && segment.filterNth > 1) {
      locator.locatorValue.nth = segment.filterNth - 1;
    }
    return locator;
  }
  if (mode.value === 'role') {
    return { locatorType: 'role', locatorValue: { role: roleValue.role, name: roleValue.name, exact: roleValue.exact }, enabled: true };
  }
  if (mode.value === 'text') {
    return { locatorType: 'text', locatorValue: { text: textValue.text, exact: textValue.exact }, enabled: true };
  }
  if (attrValue.kind === 'id') return { locatorType: 'id', locatorValue: { id: attrValue.text }, enabled: true };
  if (attrValue.kind === 'name') return { locatorType: 'name', locatorValue: { name: attrValue.text }, enabled: true };
  if (attrValue.kind === 'test_id') return { locatorType: 'test_id', locatorValue: { testId: attrValue.text }, enabled: true };
  return { locatorType: 'placeholder', locatorValue: { text: attrValue.text, exact: true }, enabled: true };
}

// 探针请求体里的选择器（与 buildLocator 一致的形态）
function buildProbeItem() {
  const locator = buildLocator();
  return { locatorType: locator.locatorType, locatorValue: locator.locatorValue };
}

// ---------- 预填解析（编辑既有定位器时） ----------
watch(
  () => props.modelValue,
  (opened) => {
    if (!opened) return;
    probeResult.value = null;
    // AgentSelect 内部经 useAgentOptions 单例加载，展开下拉时按需刷新，
    // 打开抽屉时强制刷一次保证在线状态新鲜。
    ensureAgentOptions(true);
    if (props.initialLocator) {
      fillFromLocator(props.initialLocator);
    } else {
      resetForm();
    }
  },
);

function resetForm() {
  mode.value = 'css';
  cssStyle.value = 'segments';
  customSelector.value = '';
  Object.assign(segment, {
    anchorTag: '',
    anchorClass: '',
    anchorText: '',
    targetTag: '',
    targetClass: '',
    filterKind: 'none',
    filterText: '',
    filterNth: 1,
  });
  Object.assign(roleValue, { role: 'button', name: '', exact: false });
  Object.assign(textValue, { text: '', exact: false });
  Object.assign(attrValue, { kind: 'id', text: '' });
  probeAgent.value = '';
}

function fillFromLocator(locator) {
  resetForm();
  const type = locator?.locatorType || 'css';
  const value = locator?.locatorValue || {};
  if (type === 'css') {
    mode.value = 'css';
    const rawSelector = String(value.selector || '').trim();
    // 含变量/多级组合/child combinator 的选择器分段模型拆不回，落手写模式；
    // 锚点形态（"div.x:has-text("t") input.y"）走分段回填
    const isAnchorLike = /^[a-zA-Z][^ >]*(:has-text\()/.test(rawSelector) && rawSelector.includes(' ');
    if (!isAnchorLike || /\$\{/.test(rawSelector) || />/.test(rawSelector) || /\]\s*[\[>:\.\s]/.test(rawSelector)) {
      cssStyle.value = 'custom';
      customSelector.value = rawSelector;
      return;
    }
    const parsed = parseAnchorCss(rawSelector);
    if (parsed) {
      cssStyle.value = 'segments';
      segment.anchorTag = parsed.anchorTag;
      segment.anchorClass = parsed.anchorClass;
      segment.anchorText = parsed.anchorText;
      segment.targetTag = parsed.targetTag;
      segment.targetClass = parsed.targetClass;
      if (parsed.nth !== null) {
        segment.filterKind = 'nth';
        segment.filterNth = parsed.nth + 1;
      }
    } else {
      cssStyle.value = 'custom';
      customSelector.value = rawSelector;
    }
  } else if (type === 'role') {
    mode.value = 'role';
    Object.assign(roleValue, { role: value.role || 'button', name: value.name || '', exact: Boolean(value.exact) });
  } else if (type === 'text') {
    mode.value = 'text';
    Object.assign(textValue, { text: value.text || '', exact: Boolean(value.exact) });
  } else if (type === 'id' || type === 'name' || type === 'test_id' || type === 'placeholder') {
    mode.value = 'attr';
    attrValue.kind = type;
    attrValue.text = value.id || value.name || value.testId || value.text || '';
  }
}

// 把 "div.x:has-text("t") input.y" 拆回各段（与录制端 parseAnchorSelector 同语义）
function parseAnchorCss(selectorText) {
  const text = String(selectorText || '').trim();
  if (!text) return null;
  let anchorPart = '';
  let targetPart = text;
  // 顶层空格分两段（不支持多级中间层回填；复杂选择器落到"手改选择器"场景）
  const spaceIdx = text.indexOf(' ');
  if (spaceIdx > 0) {
    anchorPart = text.slice(0, spaceIdx);
    targetPart = text.slice(spaceIdx + 1);
  }
  const anchor = parseSegmentWithText(anchorPart);
  let target = parseSegmentWithText(targetPart);
  let nth = null;
  const nthMatch = targetPart.match(/>>\s*nth=(\d+)/);
  if (nthMatch) {
    nth = parseInt(nthMatch[1], 10);
    target = parseSegmentWithText(targetPart.replace(/>>\s*nth=\d+/, '').trim());
  }
  if (!target) return null;
  return {
    anchorTag: anchor?.tag || '',
    anchorClass: anchor?.cls || '',
    anchorText: anchor?.text || '',
    targetTag: target.tag || '',
    targetClass: target.cls || '',
    nth,
  };
}

function parseSegmentWithText(part) {
  const text = String(part || '').trim();
  if (!text) return null;
  const hasTextMatch = text.match(/^(.*?):has-text\("((?:[^"\\]|\\.)*)"\)$/);
  if (hasTextMatch) {
    const base = parseTagClass(hasTextMatch[1] || '');
    return { tag: base.tag, cls: base.cls, text: hasTextMatch[2].replace(/\\"/g, '"') };
  }
  const base = parseTagClass(text);
  return base.tag || base.cls ? { tag: base.tag, cls: base.cls, text: '' } : null;
}

function parseTagClass(part) {
  const text = String(part || '').trim();
  if (!text) return { tag: '', cls: '' };
  const match = text.match(/^([a-zA-Z][a-zA-Z0-9-]*)?((?:\.[a-zA-Z0-9_-]+)+)?$/);
  if (!match) return { tag: '', cls: '' };
  return {
    tag: (match[1] || '').toLowerCase(),
    cls: match[2] ? match[2].slice(1).split('.').join(' ') : '',
  };
}

// ---------- 探针验证 ----------
async function handleProbe() {
  if (!isSelectorPresent.value || !probeAgent.value) return;
  probing.value = true;
  probeResult.value = null;
  try {
    const response = await probeLocator({
      agentCode: probeAgent.value,
      selectors: [buildProbeItem()],
      timeoutMs: 3000,
    });
    // axios 拦截器返回整个响应体（code/msg/data 平铺），业务数据在 data 内
    const payload = response?.data || response || {};
    const result = payload.results?.[0];
    if (!result) {
      probeResult.value = { level: 'error', text: 'Agent 未返回验证结果' };
      return;
    }
    if (result.error) {
      probeResult.value = { level: 'error', text: `解析失败：${result.error}` };
      return;
    }
    const count = result.count ?? 0;
    const sampleText = result.samples?.[0]?.text ? `，首个元素文本「${result.samples[0].text}」` : '';
    const visibleText = result.samples?.[0] ? (result.samples[0].visible ? '（可见）' : '（不可见，注意元素可能被隐藏）') : '';
    if (count === 1) {
      probeResult.value = { level: 'ok', count, text: `命中 1 个元素${visibleText}${sampleText}` };
    } else if (count > 1) {
      probeResult.value = { level: 'warn', count, text: `命中 ${count} 个元素${sampleText}` };
    } else {
      probeResult.value = { level: 'error', count: 0, text: '命中 0 个元素：请检查各段拼写与大小写（:has-text 区分大小写）' };
    }
  } catch (e) {
    probeResult.value = { level: 'error', text: e?.message || '验证请求失败' };
  } finally {
    probing.value = false;
  }
}

const probeLevel = computed(() => probeResult.value?.level || '');
const probeResultText = computed(() => probeResult.value?.text || '');

// ---------- 保存 ----------
const canSavePrimary = computed(() => {
  if (!isSelectorPresent.value) return false;
  if (probeResult.value?.level === 'error') return false; // 命中 0：禁设首选
  return true;
});

async function handleSave(setPrimary) {
  if (probeResult.value?.count > 1 && setPrimary) {
    try {
      await ElMessageBox.confirm(
        `验证命中 ${probeResult.value.count} 个元素，回放将取第 1 个，页面结构变化时可能点错。仍要设为首选吗？`,
        '多元素命中确认',
        { type: 'warning', confirmButtonText: '仍要保存', cancelButtonText: '取消' },
      );
    } catch {
      return;
    }
  }
  props.onSave(buildLocator(), setPrimary);
  emit('update:modelValue', false);
}

// ---------- 工具 ----------
function firstClassToken(raw) {
  // 支持粘贴多个 class（"ant-input ant-input-lg"），选择器只取第一个稳定 token
  return String(raw || '')
    .trim()
    .split(/\s+/)
    .filter(Boolean)[0] || '';
}

function escapeQuote(text) {
  return String(text || '').replace(/"/g, '\\"');
}

function handleFilterKindChange() {
  if (segment.filterKind === 'textContains' && !segment.filterText) {
    segment.filterText = props.targetText || '';
  }
}
</script>

<style scoped lang="scss">
.locator-builder {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding-bottom: 72px;
}

.builder-context {
  --el-alert-padding: 8px 12px;
}

.builder-section {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.builder-section-title {
  font-weight: 600;
  font-size: 14px;
  color: var(--el-text-color-primary);
}

.builder-mode-hint {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  line-height: 1.5;
}

.segment-row {
  display: flex;
  align-items: center;
  gap: 12px;

  > .segment-label {
    flex: 0 0 88px;
    font-size: 13px;
    color: var(--el-text-color-regular);
    display: inline-flex;
    align-items: center;
    gap: 4px;
  }

  > .el-input,
  > .el-select {
    flex: 1;
  }
}

.segment-help {
  color: var(--el-text-color-secondary);
  cursor: help;
}

.segment-inputs {
  flex: 1;
  display: flex;
  gap: 8px;
  align-items: center;
}

.segment-tag {
  width: 110px;
  flex: 0 0 110px;
}

.segment-class {
  flex: 1;
}

.segment-filter-kind {
  width: 130px;
  flex: 0 0 130px;
}

.segment-nth {
  width: 120px;
}

.builder-full {
  width: 100%;
}

.builder-custom-input :deep(.el-textarea__inner) {
  font-family: Consolas, Monaco, monospace;
  font-size: 13px;
}

.builder-selector {
  font-family: Consolas, Monaco, monospace;
  font-size: 13px;
  background: var(--el-fill-color-light);
  border-radius: 4px;
  padding: 8px 12px;
  word-break: break-all;
  color: var(--el-text-color-primary);

  &.invalid {
    color: var(--el-text-color-placeholder);
  }
}

.builder-explain {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  line-height: 1.6;
}

.builder-probe-row {
  display: flex;
  gap: 8px;

  .builder-agent {
    flex: 1;
  }
}

.builder-probe-result {
  border-radius: 4px;
  padding: 8px 12px;
  font-size: 13px;
  line-height: 1.6;

  &.ok {
    background: var(--el-color-success-light-9);
    color: var(--el-color-success);
  }

  &.warn {
    background: var(--el-color-warning-light-9);
    color: var(--el-color-warning-dark-2);
  }

  &.error {
    background: var(--el-color-danger-light-9);
    color: var(--el-color-danger);
  }
}

.builder-probe-hint {
  font-size: 12px;
  color: var(--el-text-color-placeholder);
  line-height: 1.5;
}

.builder-footer {
  position: absolute;
  bottom: 0;
  left: 0;
  right: 0;
  padding: 12px 20px;
  background: var(--el-bg-color);
  border-top: 1px solid var(--el-border-color-lighter);
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>
