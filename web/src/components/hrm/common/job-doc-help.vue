<template>
  <PromptButton
    :width="760"
    :placement="placement"
    trigger="click"
    @show="loadDoc"
  >
    <div class="job-doc-help">
      <div v-loading="loading" class="job-doc-help-body">
        <template v-if="hasDoc && renderedHtml">
          <div class="job-doc-help-content markdown-body" v-html="renderedHtml"></div>
        </template>
        <template v-else-if="!loading">
          <el-empty :image-size="60" :description="t('hrmWidgets.jobDocHelp.noDoc')" />
        </template>
      </div>
      <div v-if="hasDoc" class="job-doc-help-footer">
        <el-button size="small" type="primary" plain :disabled="!exampleJson" @click="copyExample">
          {{ t('hrmWidgets.jobDocHelp.copyExample') }}
        </el-button>
        <el-button size="small" plain @click="fillExample">{{ t('hrmWidgets.jobDocHelp.fillExample') }}</el-button>
        <span class="job-doc-help-footer-tip">
          {{ t('hrmWidgets.jobDocHelp.fullDocTip') }}
          <el-link type="primary" :underline="false" @click="openFullDoc">{{ t('hrmWidgets.jobDocHelp.fullDocLink') }}</el-link>
        </span>
      </div>
    </div>
  </PromptButton>
</template>

<script setup name="JobDocHelp">
import { ref } from "vue";
import { useRouter } from "vue-router";
import { useI18n } from "vue-i18n";
import { ElMessage } from "element-plus";
import MarkdownIt from "markdown-it";
import hljs from "highlight.js";
import "highlight.js/styles/default.css";
import { getTaskDoc as getMonitorTaskDoc } from "@/api/monitor/job";
import { getTaskDoc as getQtrTaskDoc } from "@/api/qtr/job";

const { t } = useI18n();

const props = defineProps({
  /** 任务注册键，切换后点击问号按当前键取说明 */
  taskKey: {
    type: String,
    default: ""
  },
  /** 弹层弹出方向 */
  placement: {
    type: String,
    default: "top-start"
  },
  /** 完整文档的锚点小节（job_tasks.md 内的标题文本），用于深链定位 */
  docAnchor: {
    type: String,
    default: ""
  },
  /** 接口归属：monitor=系统任务接口；qtr=QTR 任务接口（QTR 用户无 monitor:job:query 权限） */
  owner: {
    type: String,
    default: "monitor"
  }
});

/** 填入参数事件：把示例 JSON 写回任务参数编辑框 */
const emit = defineEmits(["fillExample"]);

const router = useRouter();

const loading = ref(false);
const hasDoc = ref(false);
const docText = ref("");
const exampleJson = ref("");
// 已成功加载过的任务键缓存，避免重复请求
const loadedKeys = new Set();

const md = new MarkdownIt({
  // 后端返回的是任务 docstring 的 Markdown 原文，不包含也不需要 raw HTML，
  // 关闭 html 渲染避免任何注入风险
  html: false,
  // 单个换行合并为同一段落（标准 Markdown 语义）：docstring 按代码风格硬换行书写，
  // 之前 breaks:true 把每个硬换行都渲染成 <br>，叠加段落间距导致整篇大面积空白
  breaks: false,
  linkify: false,
  highlight(str, lang) {
    if (lang && hljs.getLanguage(lang)) {
      try {
        return '<pre><code class="hljs">' + hljs.highlight(str, { language: lang, ignoreIllegals: true }).value + "</code></pre>";
      } catch (e) {
        // 忽略高亮异常，按纯文本渲染
      }
    }
    return '<pre><code class="hljs">' + md.utils.escapeHtml(str) + "</code></pre>";
  }
});

const renderedHtml = ref("");

/**
 * 弹层打开时加载当前任务的说明。
 * 已加载过的键直接复用缓存；切换任务键后重新拉取。
 */
async function loadDoc() {
  if (!props.taskKey) {
    hasDoc.value = false;
    docText.value = "";
    exampleJson.value = "";
    renderedHtml.value = "";
    return;
  }
  if (loadedKeys.has(props.taskKey)) {
    return;
  }
  loading.value = true;
  try {
    // 拦截器成功时返回完整响应体（{code,msg,taskKey,hasDoc,doc,...}），字段直接在顶层
    const fetcher = props.owner === "qtr" ? getQtrTaskDoc : getMonitorTaskDoc;
    const response = await fetcher(props.taskKey);
    const data = response || {};
    hasDoc.value = !!data.hasDoc;
    docText.value = data.doc || "";
    exampleJson.value = data.exampleJson || "";
    renderedHtml.value = hasDoc.value ? md.render(docText.value) : "";
    loadedKeys.add(props.taskKey);
  } catch (e) {
    hasDoc.value = false;
    renderedHtml.value = "";
  } finally {
    loading.value = false;
  }
}

/** 复制参数示例 JSON 到剪贴板 */
async function copyExample() {
  if (!exampleJson.value) {
    ElMessage.warning(t("hrmWidgets.jobDocHelp.noExample"));
    return;
  }
  try {
    await navigator.clipboard.writeText(exampleJson.value);
    ElMessage.success(t("hrmWidgets.jobDocHelp.exampleCopied"));
  } catch (e) {
    ElMessage.error(t("hrmWidgets.jobDocHelp.copyFailManual"));
  }
}

/** 把参数示例填入任务参数编辑框（仅新增/编辑表单可用） */
function fillExample() {
  if (!exampleJson.value) {
    ElMessage.warning(t("hrmWidgets.jobDocHelp.noExample"));
    return;
  }
  emit("fillExample", exampleJson.value);
  ElMessage.success(t("hrmWidgets.jobDocHelp.exampleFilled"));
}

/** 跳转帮助中心的完整文档（携带 file 与可选锚点参数） */
function openFullDoc() {
  const query = { file: "job_tasks.md" };
  if (props.docAnchor) {
    query.anchor = props.docAnchor;
  }
  router.push({ path: "/about", query });
}
</script>

<style scoped>
.job-doc-help-body {
  max-height: 60vh;
  overflow-y: auto;
}

.job-doc-help-footer {
  margin-top: 10px;
  padding-top: 8px;
  border-top: 1px solid #ebeef5;
  display: flex;
  align-items: center;
  gap: 0;
  flex-wrap: wrap;
}

.job-doc-help-footer-tip {
  margin-left: auto;
  font-size: 12px;
  color: #909399;
}

.job-doc-help-content {
  font-size: 12px;
  line-height: 1.7;
  word-break: break-word;
}

/* v-html 渲染的 Markdown 内容不带 scoped 属性，须用 :deep() 穿透；
   浏览器默认样式下表格无边框、段落 margin 1em 偏大，这里统一收紧 */
.job-doc-help-content :deep(p) {
  margin: 0 0 6px;
}

.job-doc-help-content :deep(h1),
.job-doc-help-content :deep(h2),
.job-doc-help-content :deep(h3),
.job-doc-help-content :deep(h4),
.job-doc-help-content :deep(h5),
.job-doc-help-content :deep(h6) {
  margin: 10px 0 6px;
  font-weight: 600;
}

.job-doc-help-content :deep(h1) {
  font-size: 16px;
}

.job-doc-help-content :deep(h2),
.job-doc-help-content :deep(h3) {
  font-size: 14px;
}

.job-doc-help-content :deep(h4),
.job-doc-help-content :deep(h5),
.job-doc-help-content :deep(h6) {
  font-size: 13px;
}

/* 参数表：补表格线 + 表头底色 + 紧凑内边距 */
.job-doc-help-content :deep(table) {
  border-collapse: collapse;
  width: 100%;
  margin: 4px 0 10px;
}

.job-doc-help-content :deep(th),
.job-doc-help-content :deep(td) {
  border: 1px solid #dcdfe6;
  padding: 4px 8px;
  text-align: left;
}

.job-doc-help-content :deep(th) {
  background-color: #f5f7fa;
  font-weight: 600;
}

.job-doc-help-content :deep(ul),
.job-doc-help-content :deep(ol) {
  margin: 0 0 8px;
  padding-left: 20px;
}

.job-doc-help-content :deep(li) {
  margin: 0 0 2px;
}

.job-doc-help-content :deep(pre) {
  margin: 4px 0 10px;
}

.job-doc-help-content :deep(blockquote) {
  margin: 4px 0 8px;
  padding: 2px 10px;
  border-left: 3px solid #dcdfe6;
  color: #909399;
}

.job-doc-help-content :deep(hr) {
  margin: 10px 0;
  border: none;
  border-top: 1px solid #ebeef5;
}
</style>
