<script lang="ts" setup>
import { computed, nextTick, onMounted, ref } from "vue";
import { useI18n } from "vue-i18n";
import { useRoute } from "vue-router";
import { Loading, Search } from "@element-plus/icons-vue";
import QtrDocsBack from "@/components/hrm/common/qtr-docs-back.vue";
import { createDocsFullTextSearch } from "@/utils/docs-fulltext-search";

const { t } = useI18n();
const route = useRoute();

interface HelpDocItem {
    title: string;
    file: string;
    category: string;
    date: string;
    updatedAt: string;
    pinned: boolean;
}

interface HelpDocIndex {
    generatedAt: string;
    docs: HelpDocItem[];
}

const DEFAULT_DOC_FILE = "home.md";
// 旧版回退文档：标题/分类走 i18n key，展示时通过 t() 翻译
const LEGACY_DOCS: HelpDocItem[] = [
    {
        title: "misc.about.legacyHomeTitle",
        file: "home.md",
        category: "misc.about.legacyHomeCategory",
        date: "",
        updatedAt: "",
        pinned: true,
    },
    {
        title: "misc.about.legacyIntroTitle",
        file: "use_guide.md",
        category: "misc.about.legacyHomeCategory",
        date: "",
        updatedAt: "",
        pinned: true,
    },
];

const markdownSource = ref("");
const docs = ref<HelpDocItem[]>([]);
const activeFile = ref(DEFAULT_DOC_FILE);
const searchKeyword = ref("");
const loading = ref(false);
const loadError = ref("");
const indexGeneratedAt = ref("");

// 全文搜索状态：首次搜索时懒加载建索引，之后复用内存索引
const fullTextSearch = createDocsFullTextSearch();
const fullTextReady = ref(false);
const fullTextSearching = ref(false);
const fullTextResults = ref<Array<{ docFile: string; docTitle: string; anchor: string; text: string }>>([]);

function isMatchedKeyword(doc: HelpDocItem, keyword: string) {
    if (!keyword) {
        return true;
    }
    // 标题/分类可能存 i18n key（旧版回退文档），翻译后再参与匹配
    const title = doc.title.startsWith("misc.") ? t(doc.title) : doc.title;
    const category = doc.category.startsWith("misc.") ? t(doc.category) : doc.category;
    return `${title} ${doc.file} ${category}`.toLowerCase().includes(keyword);
}

/**
 * 触发全文检索。
 * 首次调用时先拉取全部文档正文建索引（预热有几秒延迟，界面显示加载状态），
 * 之后直接走内存索引检索。标题匹配的文档仍由侧边栏过滤展示，此处只负责正文命中。
 */
async function runFullTextSearch() {
    const keyword = searchKeyword.value.trim();
    if (!keyword) {
        fullTextResults.value = [];
        return;
    }
    fullTextSearching.value = true;
    try {
        if (!fullTextSearch.isReady()) {
            await fullTextSearch.warmup(docs.value);
            fullTextReady.value = true;
        }
        const results = fullTextSearch.search(keyword);
        fullTextResults.value = results.map((item) => ({
            docFile: item.docFile,
            docTitle: docs.value.find((doc) => doc.file === item.docFile)?.title || item.docFile,
            anchor: item.anchor,
            text: item.text
        }));    } catch (error) {
        console.error("全文检索失败", error);
        fullTextResults.value = [];
    } finally {
        fullTextSearching.value = false;
    }
}

// 展示标题：旧版回退文档存的是 i18n key，翻译后展示
function docDisplayTitle(file: string, fallback: string) {
    const doc = docs.value.find((item) => item.file === file);
    const title = doc?.title || fallback;
    return title.startsWith("misc.") ? t(title) : title;
}

/**
 * 点击全文命中项：打开对应文档并滚动到命中片段所属的标题锚点；
 * 无锚点信息时仅打开文档。
 */
async function openFullTextResult(result: { docFile: string; anchor: string }) {
    if (activeFile.value !== result.docFile) {
        await loadSource(result.docFile);
    }
    if (result.anchor) {
        scrollToAnchor(result.anchor);
    }
}

const pinnedDocs = computed(() => {
    const keyword = searchKeyword.value.trim().toLowerCase();
    return docs.value.filter((doc) => doc.pinned && isMatchedKeyword(doc, keyword));
});
const filteredDocs = computed(() => {
    const keyword = searchKeyword.value.trim().toLowerCase();
    return docs.value.filter((doc) => !doc.pinned && isMatchedKeyword(doc, keyword));
});
const docsByCategory = computed(() => {
    return filteredDocs.value.reduce<Record<string, HelpDocItem[]>>((grouped, doc) => {
        // 分组 key 需翻译展示（旧版回退文档存 i18n key），这里保留原始 key 供归组
        const categoryKey = doc.category;
        if (!grouped[categoryKey]) {
            grouped[categoryKey] = [];
        }
        grouped[categoryKey].push(doc);
        return grouped;
    }, {});
});
const categoryNames = computed(() => Object.keys(docsByCategory.value));
// 分类展示名：i18n key 翻译，普通文本原样返回
function categoryDisplayName(category: string) {
    return category.startsWith("misc.") ? t(category) : category;
}
const currentDoc = computed(() => docs.value.find((doc) => doc.file === activeFile.value));

/**
 * 从构建期生成的索引中读取文档列表。
 * 浏览器不能直接枚举 public/docs 目录，所以由 Vite 插件在启动和构建时生成 docs-index.json。
 */
async function loadDocsIndex() {
    try {
        const response = await fetch("docs/docs-index.json", { cache: "no-cache" });
        if (!response.ok) {
            throw new Error(`索引请求失败：${response.status}`);
        }
        const data = (await response.json()) as HelpDocIndex;
        docs.value = data.docs?.length ? data.docs : LEGACY_DOCS;
        indexGeneratedAt.value = data.generatedAt || "";
    } catch (error) {
        console.error("加载帮助文档索引失败", error);
        docs.value = LEGACY_DOCS;
        loadError.value = t("misc.about.indexLoadFailed");
    }
}

/**
 * 加载选中的 Markdown 文档内容。
 * 这里只读取 public/docs 下的相对路径，避免外部地址或上级目录被拼进 fetch。
 */
async function loadSource(fileName: string) {
    if (!fileName || fileName.includes("..")) {
        markdownSource.value = t("misc.about.pathInvalid");
        return;
    }

    activeFile.value = fileName;
    loading.value = true;
    loadError.value = "";
    try {
        const response = await fetch(`docs/${fileName}`, { cache: "no-cache" });
        if (response.ok) {
            markdownSource.value = await response.text();
        } else {
            loadError.value = t("misc.about.loadFailed", { file: fileName });
            markdownSource.value = `# ${t("misc.about.loadFailedTitle")}\n\n${t("misc.about.loadFailedBody", { file: fileName })}`;
        }
    } catch (error) {
        console.error("加载帮助文档失败", error);
        loadError.value = t("misc.about.loadError", { file: fileName });
        markdownSource.value = `# ${t("misc.about.loadErrorTitle")}\n\n${t("misc.about.loadErrorBody")}`;
    } finally {
        loading.value = false;
    }
}

/**
 * 初始化帮助中心。
 * 优先按 URL 查询参数 file 打开指定文档（如 /about?file=job_tasks.md&anchor=xxx），
 * 供任务问号帮助等入口深链；无参数时打开首页，
 * 如果索引里没有首页，则打开第一篇可用文档。
 */
async function initDocs() {
    await loadDocsIndex();
    const requestedFile = route?.query?.file;
    const requestedAnchor = route?.query?.anchor;
    const target = typeof requestedFile === "string" && requestedFile
        ? docs.value.find((doc) => doc.file === requestedFile) || { file: requestedFile }
        : docs.value.find((doc) => doc.file === DEFAULT_DOC_FILE) || docs.value[0];
    if (target) {
        await loadSource(target.file);
    }
    if (typeof requestedAnchor === "string" && requestedAnchor) {
        scrollToAnchor(requestedAnchor);
    }
}

/**
 * 滚动到指定标题锚点（按标题文本匹配生成 id，与 markdown-it 默认规则一致）。
 */
function scrollToAnchor(anchorText: string) {
    nextTick(() => {
        const container = document.querySelector(".help-content, .markdown-body");
        if (!container) return;
        const candidates = Array.from(container.querySelectorAll("h1, h2, h3, h4"));
        const target = candidates.find((el) => el.textContent?.trim() === anchorText.trim());
        if (target) {
            target.scrollIntoView({ behavior: "smooth", block: "start" });
        }
    });
}

onMounted(() => {
    initDocs();
});
</script>

<template>
    <div class="help-page">
        <aside class="help-sidebar">
            <div class="help-sidebar__header">
                <div class="help-sidebar__title">{{ $t("misc.about.sidebarTitle") }}</div>
                <div class="help-sidebar__meta">{{ $t("misc.about.sidebarMeta") }}</div>
            </div>
            <el-input
                v-model="searchKeyword"
                :prefix-icon="Search"
                clearable
                :placeholder="$t('misc.about.searchPlaceholder')"
                class="help-search"
                @keyup.enter="runFullTextSearch"
                @clear="runFullTextSearch"
            />
            <el-alert
                v-if="loadError"
                :title="loadError"
                type="warning"
                show-icon
                :closable="false"
                class="help-alert"
            />
            <el-scrollbar class="help-menu-scroll">
                <div v-if="fullTextSearching" class="help-fulltext-status">
                    <el-icon class="is-loading"><Loading /></el-icon>
                    <span>{{ fullTextReady ? $t("misc.about.searching") : $t("misc.about.buildingIndex") }}</span>
                </div>
                <el-alert
                    v-if="!fullTextSearching && fullTextResults.length"
                    :title="$t('misc.about.fullTextHit', { n: fullTextResults.length })"
                    type="info"
                    :closable="false"
                    class="help-alert"
                />
                <div v-if="!fullTextSearching && fullTextResults.length" class="help-fulltext-results">
                    <div
                        v-for="(result, resultIndex) in fullTextResults"
                        :key="`${result.docFile}-${resultIndex}`"
                        class="help-fulltext-item"
                        @click="openFullTextResult(result)"
                    >
                        <div class="help-fulltext-item__title">{{ docDisplayTitle(result.docFile, result.docTitle) }}</div>
                        <div v-if="result.anchor" class="help-fulltext-item__anchor">{{ result.anchor }}</div>
                        <div class="help-fulltext-item__text">{{ result.text }}</div>
                    </div>
                </div>
                <el-menu
                    class="help-menu"
                    :default-active="activeFile"
                    v-show="!fullTextResults.length"
                >
                    <el-sub-menu v-if="pinnedDocs.length" index="pinned">
                        <template #title>
                            <span>{{ $t("misc.about.pinnedTitle") }}</span>
                        </template>
                        <el-menu-item
                            v-for="doc in pinnedDocs"
                            :key="`pinned-${doc.file}`"
                            :index="doc.file"
                            @click="loadSource(doc.file)"
                        >
                            <span class="help-menu__text">{{ doc.title.startsWith('misc.') ? $t(doc.title) : doc.title }}</span>
                        </el-menu-item>
                    </el-sub-menu>
                    <el-sub-menu
                        v-for="category in categoryNames"
                        :key="category"
                        :index="category"
                    >
                        <template #title>
                            <span>{{ categoryDisplayName(category) }}</span>
                        </template>
                        <el-menu-item
                            v-for="doc in docsByCategory[category]"
                            :key="doc.file"
                            :index="doc.file"
                            @click="loadSource(doc.file)"
                        >
                            <span class="help-menu__text">{{ doc.title.startsWith('misc.') ? $t(doc.title) : doc.title }}</span>
                            <span v-if="doc.date" class="help-menu__date">{{ doc.date }}</span>
                        </el-menu-item>
                    </el-sub-menu>
                </el-menu>
                <el-empty
                    v-if="!filteredDocs.length && !fullTextResults.length"
                    :description="$t('misc.about.noMatchDocs')"
                    :image-size="80"
                />
            </el-scrollbar>
        </aside>
        <main class="help-content">
            <div class="help-toolbar">
                <div>
                    <div class="help-toolbar__title">
                        {{ currentDoc ? (currentDoc.title.startsWith('misc.') ? $t(currentDoc.title) : currentDoc.title) : $t("misc.about.defaultTitle") }}
                    </div>
                    <div class="help-toolbar__desc">
                        <span v-if="currentDoc">{{ currentDoc.file }}</span>
                        <span v-if="indexGeneratedAt">{{ $t("misc.about.indexGeneratedAt", { time: indexGeneratedAt }) }}</span>
                    </div>
                </div>
            </div>
            <el-scrollbar class="help-content__scroll" v-loading="loading">
                <section class="help-markdown">
                    <QtrDocsBack v-model:markdown-source="markdownSource" />
                </section>
            </el-scrollbar>
        </main>
    </div>
</template>

<style scoped lang="scss">
.help-page {
    display: flex;
    height: 100vh;
    min-width: 0;
    background: #f5f7fa;
}

.help-sidebar {
    display: flex;
    flex-direction: column;
    width: 300px;
    min-width: 260px;
    border-right: 1px solid #dcdfe6;
    background: #ffffff;
}

.help-sidebar__header {
    padding: 16px 16px 8px;
}

.help-sidebar__title {
    font-size: 18px;
    font-weight: 700;
    color: #1f2d3d;
}

.help-sidebar__meta {
    margin-top: 4px;
    font-size: 12px;
    color: #909399;
}

.help-search {
    padding: 8px 12px 12px;
}

.help-alert {
    margin: 0 12px 12px;
    width: auto;
}

.help-menu-scroll {
    flex: 1;
}

.help-fulltext-status {
    display: flex;
    gap: 8px;
    align-items: center;
    padding: 8px 16px;
    font-size: 12px;
    color: #909399;
}

.help-fulltext-results {
    padding: 4px 8px 8px;
}

.help-fulltext-item {
    padding: 8px 10px;
    margin-bottom: 6px;
    cursor: pointer;
    border: 1px solid #e4e7ed;
    border-radius: 4px;

    &:hover {
        border-color: #409eff;
        background: #f0f7ff;
    }
}

.help-fulltext-item__title {
    font-size: 13px;
    font-weight: 600;
    color: #1f2d3d;
}

.help-fulltext-item__anchor {
    margin-top: 2px;
    font-size: 12px;
    color: #409eff;
}

.help-fulltext-item__text {
    display: -webkit-box;
    overflow: hidden;
    margin-top: 4px;
    font-size: 12px;
    line-height: 1.5;
    color: #606266;
    text-overflow: ellipsis;
    -webkit-line-clamp: 3;
    -webkit-box-orient: vertical;
}

.help-menu {
    border-right: 0;
}

.help-menu__text {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}

.help-menu__date {
    margin-left: auto;
    padding-left: 8px;
    font-size: 12px;
    color: #909399;
}

.help-content {
    display: flex;
    flex: 1;
    min-width: 0;
    flex-direction: column;
}

.help-toolbar {
    display: flex;
    min-height: 64px;
    padding: 12px 24px;
    align-items: center;
    border-bottom: 1px solid #dcdfe6;
    background: #ffffff;
}

.help-toolbar__title {
    font-size: 18px;
    font-weight: 700;
    color: #1f2d3d;
}

.help-toolbar__desc {
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
    margin-top: 4px;
    font-size: 12px;
    color: #909399;
}

.help-content__scroll {
    flex: 1;
}

.help-markdown {
    max-width: 1180px;
    margin: 0 auto;
    padding: 24px 32px 48px;
    background: #ffffff;
    min-height: calc(100vh - 64px);
}
</style>
