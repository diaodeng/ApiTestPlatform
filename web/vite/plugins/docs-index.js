import fs from 'fs'
import path from 'path'

const DOCS_DIR = path.resolve(process.cwd(), 'public/docs')

const PINNED_DOCS = [
    'home.md',
    'use_guide.md',
    'case_config.md',
    'run.md',
    'configs.md',
    'hooks.md',
    'assert.md',
    'about_jobs.md',
    'about_forward.md',
    'web_case_use.md',
    'ticket-sync-automation.md',
    'job_tasks.md',
    'client/mitm-proxy.md',
    'client/agent.md'
]

// 分类规则：按「目录前缀精确归类 → 文件名/标题整词匹配」两级判定。
// 注意：
// - 目录前缀优先于关键词，避免 client/、ticket/ 等子目录文档被标题关键词误分。
// - 关键词匹配使用整词（前后为边界），修复 detail/mail 等词内含 "ai" 子串导致的误判。
const CATEGORY_RULES = [
    { category: '首页与入门', keywords: ['home', 'use_guide', 'use guide', '简介', '入门'] },
    { category: '接口测试基础', keywords: ['case_config', 'case config', 'run', 'configs', 'hooks', 'assert', 'web_case_use', 'web case', 'about_jobs', 'about job', 'about_forward', 'about forward', '用例配置', '定时任务', '转发'] },
    { category: '工单同步与多维表格', keywords: ['sync', 'bitable', 'pull', 'external', '多维', '同步', '拉取'] },
    { category: '工单日志与分析', keywords: ['log_center', 'log center', 'log_viewer', 'log viewer', 'log_pull', 'log pull', 'ai_analysis', 'ai analysis', 'diag_config', '诊断配置', '日志中心', '日志查看', '日志拉取', '深度 ai 分析', '内存监控', '内存增长'] },
    { category: 'AI 与智能配置', keywords: ['ai', 'provider', 'prompt', 'translate', 'translation', '翻译', '轻量ai'] },
    { category: '通知提醒与消息', keywords: ['notify', 'notification', 'reminder', 'mention', '通知', '提醒', '消息'] },
    { category: '桌面客户端', keywords: ['agent', 'mitm', 'pos', 'plugin', 'pywebview', '抓包', '客户端'] },
    { category: '业务说明', keywords: ['ticket', 'workflow', 'statistics', 'store', '工单', '统计', '门店', '移动端', 'mobile', 'intranet', '内网'] },
    { category: '配置说明', keywords: ['config', 'apikey', 'api key', 'setup', 'credential', '凭证', 'two_factor', '二次认证', '2fa', 'unidata', 'configuration_task', 'configuration task', '配置任务', 'host', 'job_tasks', 'job tasks', 'resource', '资源', 'menu-icon', '菜单图标'] }
]

// 特例：文件名精确（去掉 .md 后）命中则直接归类，优先级高于 CATEGORY_RULES，
// 处理通用词（resource 等）在文件名上产生歧义归类的情况
const FILE_NAME_OVERRIDES = {
    'configuration-task-resource': '配置说明',
    'configuration-task-step-fragment': '配置说明',
    'oauth_login': '配置说明',
    'ui-language': '配置说明'
}

const CATEGORY_ORDER = [
    '首页与入门',
    '接口测试基础',
    '工单同步与多维表格',
    '工单日志与分析',
    'AI 与智能配置',
    '通知提醒与消息',
    '桌面客户端',
    '业务说明',
    '配置说明',
    '更新记录',
    '其他文档'
]

function readMarkdownFiles(dir, baseDir = dir) {
    if (!fs.existsSync(dir)) {
        return []
    }

    return fs.readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
        const fullPath = path.join(dir, entry.name)
        if (entry.isDirectory()) {
            return readMarkdownFiles(fullPath, baseDir)
        }
        if (!entry.isFile() || !entry.name.endsWith('.md')) {
            return []
        }
        return path.relative(baseDir, fullPath).replace(/\\/g, '/')
    })
}

function readDocTitle(content, filePath) {
    const frontmatterTitle = content.match(/^---[\s\S]*?\ntitle:\s*["']?(.+?)["']?\s*\n[\s\S]*?---/)
    if (frontmatterTitle?.[1]) {
        return frontmatterTitle[1].trim()
    }

    const headingTitle = content.match(/^#\s+(.+)$/m)
    if (headingTitle?.[1]) {
        return headingTitle[1].trim()
    }

    return path.basename(filePath, '.md').replace(/[-_]/g, ' ')
}

// 目录前缀 → 分类 直接映射：子目录文档优先按所在目录归类，不参与关键词匹配
const DIR_CATEGORY_RULES = [
    { prefix: 'client/', category: '桌面客户端' },
    { prefix: 'ticket/', category: '业务说明' },
    { prefix: 'updates/', category: '更新记录' },
    { prefix: 'changelog/', category: '更新记录' }
]

function pickCategory(filePath, title) {
    for (const rule of DIR_CATEGORY_RULES) {
        if (filePath.startsWith(rule.prefix)) {
            return rule.category
        }
    }

    const fileName = filePath.replace(/\.md$/, '')
    if (FILE_NAME_OVERRIDES[fileName]) {
        return FILE_NAME_OVERRIDES[fileName]
    }

    const searchText = `${filePath} ${title}`.toLowerCase()
    // 整词匹配：关键词两侧必须是非字母数字字符或串边界，避免 "detail" 内含 "ai" 的子串误判
    const matchedRule = CATEGORY_RULES.find((rule) =>
        rule.keywords.some((keyword) => {
            if (/^[a-z0-9_\- ]+$/i.test(keyword)) {
                const pattern = new RegExp(`(^|[^a-z0-9])${keyword.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}([^a-z0-9]|$)`, 'i')
                return pattern.test(searchText)
            }
            return searchText.includes(keyword.toLowerCase())
        })
    )
    return matchedRule?.category || '其他文档'
}

function getDocDate(filePath, stat) {
    const fileDate = path.basename(filePath).match(/^(\d{4})-?(\d{2})-?(\d{2})/)
    if (fileDate) {
        return `${fileDate[1]}-${fileDate[2]}-${fileDate[3]}`
    }
    if (filePath.startsWith('updates/')) {
        return ''
    }
    return stat.mtime.toISOString().slice(0, 10)
}

function getCategoryOrder(category) {
    const order = CATEGORY_ORDER.indexOf(category)
    return order === -1 ? CATEGORY_ORDER.length : order
}

function getSortDateKey(filePath, stat) {
    const fileDate = path.basename(filePath).match(/^(\d{4})-?(\d{2})-?(\d{2})/)
    if (fileDate) {
        return `${fileDate[1]}-${fileDate[2]}-${fileDate[3]}`
    }
    if (filePath.startsWith('updates/')) {
        return ''
    }
    return stat.mtime.toISOString().slice(0, 10)
}

function buildDocsIndex() {
    const docs = readMarkdownFiles(DOCS_DIR)
        .map((filePath) => {
            const fullPath = path.join(DOCS_DIR, filePath)
            const content = fs.readFileSync(fullPath, 'utf-8')
            const stat = fs.statSync(fullPath)
            const title = readDocTitle(content, filePath)
            return {
                title,
                file: filePath,
                category: pickCategory(filePath, title),
                date: getDocDate(filePath, stat),
                updatedAt: stat.mtime.toISOString(),
                sortDateKey: getSortDateKey(filePath, stat),
                pinned: PINNED_DOCS.includes(filePath)
            }
        })
        .sort((left, right) => {
            if (left.pinned !== right.pinned) {
                return left.pinned ? -1 : 1
            }
            const categoryDiff = getCategoryOrder(left.category) - getCategoryOrder(right.category)
            if (categoryDiff !== 0) {
                return categoryDiff
            }
            if (left.sortDateKey !== right.sortDateKey) {
                return right.sortDateKey.localeCompare(left.sortDateKey)
            }
            return right.updatedAt.localeCompare(left.updatedAt)
        })

    return { generatedAt: new Date().toISOString(), docs }
}

export default function createDocsIndex() {
    return {
        name: 'vite-plugin-docs-index',
        generateBundle() {
            this.emitFile({
                type: 'asset',
                fileName: 'docs/docs-index.json',
                source: `${JSON.stringify(buildDocsIndex(), null, 2)}\n`
            })
        },
        configureServer(server) {
            server.watcher.add(DOCS_DIR)
            server.middlewares.use('/docs/docs-index.json', (_request, response) => {
                response.setHeader('Content-Type', 'application/json; charset=utf-8')
                response.end(`${JSON.stringify(buildDocsIndex(), null, 2)}\n`)
            })
        }
    }
}
