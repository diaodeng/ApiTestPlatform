<template>
  <!-- Markdown 渲染公共组件：md-it 渲染 + hljs 高亮 + 链接新页签打开 -->
  <div class="markdown-view" v-html="renderedHtml"></div>
</template>

<script setup name="MarkdownView">
  import { computed } from 'vue';
  import MarkdownIt from 'markdown-it';
  import hljs from 'highlight.js/lib/common';

  const props = defineProps({
    // 待渲染的 markdown 文本
    content: {
      type: String,
      default: '',
    },
  });

  // 渲染器单例：html:false 禁止内嵌 HTML（AI 输出不可信，markdown-it 默认转义防 XSS）
  const md = new MarkdownIt({
    html: false,
    linkify: true,
    breaks: true,
    highlight(code, lang) {
      // 语言未知或高亮失败时退回转义纯文本，保证日志原文完整展示
      if (lang && hljs.getLanguage(lang)) {
        try {
          return `<pre class="hljs markdown-view__code"><code>${hljs.highlight(code, { language: lang, ignoreIllegals: true }).value}</code></pre>`;
        } catch (error) {
          // 高亮异常时退回纯文本
        }
      }
      return `<pre class="hljs markdown-view__code"><code>${md.utils.escapeHtml(code)}</code></pre>`;
    },
  });

  // 链接统一新页签打开并加安全属性
  md.renderer.rules.link_open = (tokens, idx, options, env, self) => {
    tokens[idx].attrSet('target', '_blank');
    tokens[idx].attrSet('rel', 'noopener noreferrer');
    return self.renderToken(tokens, idx, options);
  };

  const renderedHtml = computed(() => {
    const text = String(props.content || '').trim();
    if (!text) return '';
    return md.render(text);
  });
</script>

<style scoped>
  .markdown-view {
    color: #303133;
    font-size: 13px;
    line-height: 1.7;
    word-break: break-word;
  }

  .markdown-view :deep(h1),
  .markdown-view :deep(h2),
  .markdown-view :deep(h3),
  .markdown-view :deep(h4) {
    margin: 10px 0 6px;
    font-weight: 600;
    line-height: 1.4;
  }

  .markdown-view :deep(h1) {
    font-size: 16px;
  }

  .markdown-view :deep(h2) {
    font-size: 15px;
    padding-bottom: 4px;
    border-bottom: 1px solid #ebeef5;
  }

  .markdown-view :deep(h3),
  .markdown-view :deep(h4) {
    font-size: 14px;
  }

  .markdown-view :deep(p) {
    margin: 6px 0;
  }

  .markdown-view :deep(ul),
  .markdown-view :deep(ol) {
    margin: 6px 0;
    padding-left: 22px;
  }

  .markdown-view :deep(li) {
    margin: 3px 0;
  }

  .markdown-view :deep(table) {
    margin: 8px 0;
    border-collapse: collapse;
    width: 100%;
    font-size: 12px;
    display: block;
    overflow-x: auto;
    /* 宽表格不再撑破外层容器：宽度收敛为 100%，超出部分表内横向滚动。
       display:block + max-width 保证在 el-descriptions 等窄容器内不把父级撑宽 */
    max-width: 100%;
  }

  .markdown-view :deep(th),
  .markdown-view :deep(td) {
    padding: 5px 9px;
    border: 1px solid #dcdfe6;
    text-align: left;
    vertical-align: top;
  }

  .markdown-view :deep(th) {
    background: #f5f7fa;
    font-weight: 600;
    white-space: nowrap;
  }

  .markdown-view :deep(code) {
    padding: 1px 5px;
    background: #f1f3f5;
    border-radius: 3px;
    font-size: 12px;
    font-family: 'JetBrains Mono', Consolas, Monaco, monospace;
    color: #24292f;
  }

  .markdown-view :deep(pre) {
    margin: 8px 0;
    padding: 10px 12px;
    background: #f6f8fa;
    border-radius: 6px;
    overflow-x: auto;
    display: block;
  }

  /*
   * 代码块配色由本组件完全接管：全局引入的 monokai 主题（main.js）给 .hljs
   * 设了深色底/浅灰字（color:#ddd），与本组件浅色底叠加后文字变成看不清的淡灰。
   * 这里用更高优先级（pre.hljs 双类 + !important）把底色和文字色强制回浅底深字，
   * 保证日志/代码在浅色页面上高对比可读；hljs 语法着色 span 不受影响正常显示。
   */
  .markdown-view :deep(pre.hljs),
  .markdown-view :deep(pre code.hljs) {
    background: #f6f8fa !important;
    color: #24292f !important;
  }

  /* 代码块整体重置内边距，避免外层 pre 与内层 code 双重留白 */
  .markdown-view :deep(pre code) {
    display: block;
    padding: 0;
    background: transparent;
    line-height: 1.6;
    /* 日志等未识别语言走 escapeHtml 纯文本路径，无 hljs span 包裹，
       文字色继承自 .hljs——同样强制深色，避免淡灰不可读 */
    color: #24292f;
  }

  .markdown-view :deep(blockquote) {
    margin: 8px 0;
    padding: 4px 12px;
    color: #606266;
    border-left: 3px solid #dcdfe6;
    background: #fafbfc;
  }

  .markdown-view :deep(a) {
    color: #409eff;
    text-decoration: none;
  }

  .markdown-view :deep(a:hover) {
    text-decoration: underline;
  }

  .markdown-view :deep(hr) {
    margin: 10px 0;
    border: 0;
    border-top: 1px solid #ebeef5;
  }

  .markdown-view :deep(img) {
    max-width: 100%;
  }
</style>
