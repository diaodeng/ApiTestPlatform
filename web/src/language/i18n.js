// i18n 入口：注册语言包、初始化 locale、提供菜单标题翻译工具
// 语言包目录：locales/zh 按业务域拆分，locales/en 与之同构；旧 hrm 键保留兼容
import { createI18n } from 'vue-i18n'
import routeTitles from './routeTitles'

// ---- 旧语言包（上游 hrm 模块遗留，保持原 key 不动以兼容已使用文件）----
//en
const en = {
  message: {
    caseDetail: {
      tabNames: {
        configLabel: 'config',
        stepsLabel: 'config',
        message: 'messages',
        headers: 'headers',
        vph: 'variables/parameters/hooks',
        vphc: 'variables',
        other: 'other',
        request_base: 'RunCondition',
        request: 'request',
        ev: 'extract/validate',
        vh: 'variables/hooks'
      }
    },
    configTable: {
      header: {
        variables: 'variables',
        parameters: 'parameters',
        setup_hooks: 'setup_hooks',
        teardown_hooks: 'teardown_hooks',
        extract: 'extract',
        validate: 'validate',
        key: 'key',
        value: 'value',
        desc: 'desc',
        sourceWay: 'SourceWay',
        check: 'check',
        comparator: 'Comparator',
        type: 'type',
        expected: 'expected',
        msg: 'msg',
        enable: 'enable',
        originUrl: 'OriginUrl',
        targetUrl: 'TargetUrl',
        scope: 'Scope'
      }
    },
    other: {
      thinktime: 'thinktime(s)',
      timeout: 'timeout(s)',
      retry: 'retry'
    },
    button: {
      search: 'Search',
      save: 'Save',
      saveAndReturn: 'Save & Return',
      debug: 'Debug',
      reset: 'Reset',
      refresh: 'Refresh',
      add: 'Add',
      modify: 'Modify',
      delete: 'Delete',
      export: 'Export',
      import: 'Import',
      run: 'Run'
    },
    tableHeader: {
      caseId: 'CaseId',
      caseName: 'CaseName',
      belongProject: 'BelongProject',
      belongModule: 'BelongModule',
      status: 'Status',
      creator: 'Creator',
      creatTime: 'CreatTime',
      updateTime: 'UpdateTime',
      operate: 'Operate'
    }
  }
}

//zh
const zh = {
  message: {
    caseDetail: {
      tabNames: {
        configLabel: '配置',
        stepsLabel: '测试步骤',
        message: '基本信息',
        headers: '请求头',
        vph: '变量/参数化/回调',
        vphc: '变量',
        other: '其他',
        request_base: '执行条件',
        request: '请求',
        ev: '抽取/断言',
        vh: '变量/回调'
      }
    },
    configTable: {
      header: {
        variables: '变量',
        parameters: '参数化',
        setup_hooks: '启动回调',
        teardown_hooks: '结束回调',
        extract: '抽取',
        validate: '断言',
        key: '键',
        value: '值',
        desc: '描述',
        sourceWay: '实际值来源',
        check: '实际值',
        comparator: '对比方法',
        type: '类型',
        expected: '期望值',
        msg: '备注',
        enable: '启用',
        originUrl: '源地址',
        targetUrl: '目标地址',
        scope: '范围'
      }
    },
    other: {
      thinktime: '思考时间(s)',
      timeout: '超时时间(s)',
      retry: '重试次数'
    }
  }
}

// ---- 新语言包：按业务域拆分，zh 与 en 目录文件一一对应 ----
import zhCommon from './locales/zh/common'
import zhMenu from './locales/zh/menu'
import zhLogin from './locales/zh/login'
import zhSettings from './locales/zh/settings'
import zhRequest from './locales/zh/request'
import zhWidgets from './locales/zh/widgets'
import zhMisc from './locales/zh/misc'
import zhHrmCase from './locales/zh/hrmCase'
import zhHrmWidgets from './locales/zh/hrmWidgets'
import zhTicketMain from './locales/zh/ticketMain'
import zhTicketPages from './locales/zh/ticketPages'
import zhTicketSyncInbound from './locales/zh/ticketSyncInbound'
import zhTicketSyncPanels from './locales/zh/ticketSyncPanels'
import zhHrmViews from './locales/zh/hrmViews'
import zhSysAdmin from './locales/zh/sysAdmin'
import enCommon from './locales/en/common'
import enMenu from './locales/en/menu'
import enLogin from './locales/en/login'
import enSettings from './locales/en/settings'
import enRequest from './locales/en/request'
import enWidgets from './locales/en/widgets'
import enMisc from './locales/en/misc'
import enHrmCase from './locales/en/hrmCase'
import enHrmWidgets from './locales/en/hrmWidgets'
import enTicketMain from './locales/en/ticketMain'
import enTicketPages from './locales/en/ticketPages'
import enTicketSyncInbound from './locales/en/ticketSyncInbound'
import enTicketSyncPanels from './locales/en/ticketSyncPanels'
import enHrmViews from './locales/en/hrmViews'
import enSysAdmin from './locales/en/sysAdmin'

const messages = {
  zh: {
    ...zh,
    ...zhCommon,
    ...zhMenu,
    ...zhLogin,
    ...zhSettings,
    ...zhRequest,
    ...zhWidgets,
    ...zhMisc,
    ...zhHrmCase,
    ...zhHrmWidgets,
    ...zhHrmViews,
    ...zhSysAdmin,
    ...zhTicketMain,
    ...zhTicketPages,
    ...zhTicketSyncInbound,
    ...zhTicketSyncPanels
  },
  en: {
    ...en,
    ...enCommon,
    ...enMenu,
    ...enLogin,
    ...enSettings,
    ...enRequest,
    ...enWidgets,
    ...enMisc,
    ...enHrmCase,
    ...enHrmWidgets,
    ...enHrmViews,
    ...enSysAdmin,
    ...enTicketMain,
    ...enTicketPages,
    ...enTicketSyncInbound,
    ...enTicketSyncPanels
  }
}

// 读取持久化语言：兼容旧键 language / lang，默认中文
function getInitLocale() {
  return localStorage.getItem('language') || localStorage.getItem('lang') || 'zh'
}

const i18n = createI18n({
  locale: getInitLocale(),
  fallbackLocale: 'zh', // 缺键时回退中文，避免英文界面出现裸 key
  globalInjection: true, // 模板中可直接使用 $t
  legacy: false, // Vue3 组合式 API 写法
  messages
})

/**
 * 翻译菜单/路由标题
 * 实现过程：中文标题先查 routeTitles 映射表得到 key，再取当前语言的 menu 包翻译；
 *          未登记的标题原样返回（优雅降级，不影响功能，只是不翻译）。
 * @param {string} title 数据库/路由中的原始标题（中文）
 * @returns {string} 当前语言下的标题
 */
export function translateMenuTitle(title) {
  if (!title) return title
  const key = routeTitles[title]
  if (!key) return title
  const translated = i18n.global.t(`menu.${key}`)
  // t() 未命中会返回 key 本身，此时回退原文
  return translated === `menu.${key}` ? title : translated
}

export default i18n
