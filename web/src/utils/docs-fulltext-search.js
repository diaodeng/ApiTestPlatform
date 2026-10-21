/**
 * 帮助文档全文搜索工具
 *
 * 设计要点（方案B：前端按需拉取正文建索引）：
 * - 首次搜索时才根据 docs-index.json 的文件清单并发拉取全部 md 正文，浏览器内存中切段建索引，之后走缓存。
 * - 索引不进构建产物，文档 md 单独更新部署后无需重新构建前端，下一次搜索即最新内容。
 * - 拉取失败的单篇文档跳过并计数，不阻塞整体索引构建。
 * - 检索为纯内存子串匹配（大小写不敏感），结果按匹配片段返回，可定位到标题锚点。
 */

// 单篇文档最大拉取体积（字节），超过则截断，防止异常大文件拖慢预热
const MAX_DOC_BYTES = 600 * 1024;
// 并发拉取上限，避免一次性几十个请求造成瞬时压力
const FETCH_CONCURRENCY = 8;
// 每篇文档最多保留的搜索片段数
const MAX_FRAGMENTS_PER_DOC = 400;
// 单个片段的最大长度（字符）
const MAX_FRAGMENT_LENGTH = 160;

/**
 * 搜索片段结构
 * @typedef {Object} SearchFragment
 * @property {string} docFile 文档文件相对路径（与 docs-index.json 的 file 一致）
 * @property {string} anchor 标题锚点文本（无标题归属时为空串）
 * @property {string} text 片段纯文本
 */

/**
 * 全文搜索器
 */
export function createDocsFullTextSearch() {
    /** @type {Map<string, SearchFragment[]>} 文件路径 -> 片段列表 */
    const fragmentMap = new Map();
    /** @type {Set<string>} 拉取失败的文件 */
    const failedFiles = new Set();
    /** @type {Promise<void> | null} 进行中的预热任务 */
    let warmupPromise = null;
    /** @type {string[]} 参与索引的文件清单 */
    let indexedFiles = [];

    /**
     * 预热索引：拉取全部文档正文并切段。重复调用时若文件清单未变化则复用已有索引。
     * @param {Array<{file: string}>} docs 文档元数据清单（来自 docs-index.json）
     * @returns {Promise<{indexedCount: number, failedCount: number}>}
     */
    async function warmup(docs) {
        const targetFiles = docs.map((doc) => doc.file);
        const targetKey = targetFiles.join("\n");
        const currentKey = indexedFiles.join("\n");
        if (warmupPromise && targetKey === currentKey) {
            return warmupPromise;
        }

        indexedFiles = targetFiles;
        warmupPromise = buildIndex(targetFiles).then(() => ({
            indexedCount: fragmentMap.size,
            failedCount: failedFiles.size
        }));
        return warmupPromise;
    }

    /**
     * 是否已完成预热
     * @returns {boolean}
     */
    function isReady() {
        return warmupPromise !== null;
    }

    /**
     * 构建索引主体：并发拉取 + 解析切段
     * @param {string[]} files 文件相对路径列表
     */
    async function buildIndex(files) {
        fragmentMap.clear();
        failedFiles.clear();

        let cursor = 0;
        const workerCount = Math.min(FETCH_CONCURRENCY, files.length);
        const workers = Array.from({ length: workerCount }, async () => {
            while (cursor < files.length) {
                const file = files[cursor++];
                try {
                    const markdown = await fetchDocMarkdown(file);
                    if (markdown) {
                        fragmentMap.set(file, splitDocToFragments(file, markdown));
                    }
                } catch (error) {
                    // 单篇失败不阻塞整体，记录后由 failedCount 提示
                    console.warn("文档全文索引拉取失败", file, error);
                    failedFiles.add(file);
                }
            }
        });
        await Promise.all(workers);
    }

    /**
     * 拉取单篇文档原文
     * @param {string} file 文件相对路径
     * @returns {Promise<string>} markdown 原文，空文件返回空串
     */
    async function fetchDocMarkdown(file) {
        if (!file || file.includes("..")) {
            return "";
        }
        const response = await fetch(`docs/${file}`, { cache: "no-cache" });
        if (!response.ok) {
            throw new Error(`HTTP ${response.status}`);
        }
        const raw = await response.text();
        // 截断异常大文件，超长部分（多为超长代码块/表格）不参与搜索
        return raw.length > MAX_DOC_BYTES ? raw.slice(0, MAX_DOC_BYTES) : raw;
    }

    /**
     * 全文检索
     * @param {string} keyword 关键词，空串返回空结果
     * @param {number} limit 最大返回条数
     * @returns {Array<SearchFragment & {docTitle: string}>} 命中片段，文档顺序与索引清单一致
     */
    function search(keyword, limit = 60) {
        const normalized = (keyword || "").trim().toLowerCase();
        if (!normalized || !isReady()) {
            return [];
        }

        const results = [];
        for (const [docFile, fragments] of fragmentMap) {
            for (const fragment of fragments) {
                const hitIndex = fragment.text.toLowerCase().indexOf(normalized);
                if (hitIndex === -1) {
                    continue;
                }
                results.push({ ...fragment, docFile, score: hitIndex });
            }
        }

        // 命中位置越靠前权重越高（标题/段落开头命中通常更相关）
        results.sort((left, right) => left.score - right.score);
        return results.slice(0, limit);
    }

    return { warmup, search, isReady };
}

/**
 * 将单篇 markdown 切成搜索片段。
 * 切分策略：先按标题行分节（保证片段能归属标题锚点），再对节内正文去掉
 * 代码块/图片/HTML标签等噪声，节内按空行分块，超长块按句子边界再切。
 * @param {string} docFile 文件相对路径
 * @param {string} markdown 原文
 * @returns {SearchFragment[]}
 */
export function splitDocToFragments(docFile, markdown) {
    // 必须在去噪前分节：去噪会删除行首标题的 # 符号，先去噪会导致标题锚点全部丢失
    const sections = markdown.split(/^#{1,4}\s+/m);
    const fragments = [];

    for (let sectionIndex = 0; sectionIndex < sections.length; sectionIndex++) {
        const section = sections[sectionIndex];
        // 每节第一行是标题文本（第一段是首个标题之前的内容，无锚点归属）
        let anchor = "";
        let body = section;
        if (sectionIndex > 0) {
            const lineEnd = section.indexOf("\n");
            anchor = (lineEnd === -1 ? section : section.slice(0, lineEnd)).trim().slice(0, 80);
            body = lineEnd === -1 ? "" : section.slice(lineEnd + 1);
            // 标题文本本身也生成一个片段（用户按标题词搜索时正文节里可能没有原词）
            const titleBlock = anchor.replace(/[*_~]+/g, "").trim();
            if (titleBlock && fragments.length < MAX_FRAGMENTS_PER_DOC) {
                fragments.push({ docFile, anchor, text: titleBlock });
            }
        }
        const cleaned = stripMarkdownNoise(body);
        for (const block of splitToBlocks(cleaned)) {
            if (fragments.length >= MAX_FRAGMENTS_PER_DOC) {
                return fragments;
            }
            fragments.push({ docFile, anchor, text: block });
        }
    }
    return fragments;
}

/**
 * 去掉 markdown 中不适合检索的噪声：frontmatter、围栏代码块、行内代码、图片、HTML 标签、链接URL、表格分隔线、行首残留标题符
 * @param {string} body 节内正文（已切除标题行）
 * @returns {string}
 */
function stripMarkdownNoise(body) {
    return body
        .replace(/^---[\s\S]*?---/, "") // frontmatter
        .replace(/```[\s\S]*?```/g, " ") // 围栏代码块
        .replace(/`[^`\n]*`/g, " ") // 行内代码
        .replace(/!\[[^\]]*\]\([^)]*\)/g, " ") // 图片
        .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1") // 链接保留文字
        .replace(/<[^>]+>/g, " ") // HTML 标签
        .replace(/^\s*\|[\s:|-]+\|\s*$/gm, " ") // 表格分隔行
        .replace(/^>\s?/gm, "") // 引用前缀
        .replace(/^#+\s*/gm, "") // 未被分节消费的深层标题符（5级及以上）
        .replace(/[*_~]+/g, ""); // 强调符号（不动 #，避免破坏分节）
}

/**
 * 将一节正文按空行分块，超长块按中文句号/英文句点/分号边界再切
 * @param {string} body 节正文
 * @returns {string[]}
 */
function splitToBlocks(body) {
    const blocks = [];
    for (const rawBlock of body.split(/\n\s*\n/)) {
        const block = rawBlock.replace(/\s+/g, " ").trim();
        if (!block || block.length < 4) {
            continue;
        }
        if (block.length <= MAX_FRAGMENT_LENGTH) {
            blocks.push(block);
            continue;
        }
        // 超长块按句子边界切，避免片段过长影响结果可读性
        const sentences = block.split(/(?<=[。；;.!？?])\s*/);
        let current = "";
        for (const sentence of sentences) {
            if (current && current.length + sentence.length > MAX_FRAGMENT_LENGTH) {
                blocks.push(current);
                current = "";
            }
            current += sentence;
        }
        if (current.trim()) {
            blocks.push(current.trim());
        }
    }
    return blocks;
}
