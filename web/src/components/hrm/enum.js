export const runDetailViewTypeEnum = {
    "case": 1,
    "report": 2,
    "api": 3,
}


export const RunTypeEnum = {
    case: 1,
    module: 2,
    suite: 4,
    project: 8,
    api: 16,
    case_debug: 32,
}


export const HrmDataTypeEnum = {
    project: 1,
    module: 2,
    case: 3,
    config: 4,
    suite: 5,
    report: 6,
    env: 7,
    debugtalk: 8,
    task: 9,
    api: 10,
    folder: 11,
    suite_detail: 12,
    suite_case_list: 13,
    run_detail: 14,
    api_http: 15,
    api_websocket: 16,
}


/*
* 测试步骤的type与api的type一样（一个api只能有一个步骤）
* */
export const CaseStepTypeEnum = {
    http: 1,
    websocket: 2,
    webui: 3,
    folder: 4,
}

export const EditTableContextMenuEnum = {
    InsertRowBefore: 1,
    InsertRowAfter: 2,
    edit: 3,
    InsertColumnBefore: 4,
    InsertColumnAfter: 5,
    DeleteRow: 6,
    DeleteColumn: 7,
    HideColumn: 8,
    editHeader: 9,
    editCell: 10,
}


import i18n from "@/language/i18n";

// label 一律走 i18n 取当前语言的展示文案（展示侧翻译，value 为逻辑值保持不变）
export const ForwardRuleMatchTypeEnum = {
    urlEqual: {label: i18n.global.t('hrmWidgets.enum.forwardUrlEqual'), value:1},
    urlNotEqual: {label: i18n.global.t('hrmWidgets.enum.forwardUrlNotEqual'), value:2},
    urlContain: {label: i18n.global.t('hrmWidgets.enum.forwardUrlContain'), value:4},
    hostEqual: {label: i18n.global.t('hrmWidgets.enum.forwardHostEqual'), value:8},
    hostNotEqual: {label: i18n.global.t('hrmWidgets.enum.forwardHostNotEqual'), value:16},
    hostContain: {label: i18n.global.t('hrmWidgets.enum.forwardHostContain'), value:32},
    pathEqual: {label: i18n.global.t('hrmWidgets.enum.forwardPathEqual'), value:64},
    pathNotEqual: {label: i18n.global.t('hrmWidgets.enum.forwardPathNotEqual'), value:128},
    pathContain: {label: i18n.global.t('hrmWidgets.enum.forwardPathContain'), value:256}
}

export const ForwardReplaceContentEnum = {
    url: {label: "URL", value:1},
    host: {label: "HOST", value:2},
    PATH: {label: "PATH", value:4},
    ORIGIN: {label: "ORIGIN", value:8},
}


export const DelFlagNewEnum = {
    normal :{label: "normal", value:1},
    delete: {label: "delete", value:2},
}

export const StatusNewEnum = {
    disabled :{label: i18n.global.t('hrmWidgets.enum.statusDisabled'), value:1, elTagType: "danger"},
    normal: {label: i18n.global.t('hrmWidgets.enum.statusNormal'), value:2, elTagType: "primary"},
}

export const AgentStatusEnum = {
    disabled :{label: i18n.global.t('hrmWidgets.enum.agentOffline'), value:1, elTagType: "danger"},
    normal: {label: i18n.global.t('hrmWidgets.enum.agentOnline'), value:2, elTagType: "success"},
}


/*
* 作用范围
* */
export const ScopeEnum = {
    global: {label: i18n.global.t('hrmWidgets.enum.scopeGlobal'), value:1, elTagType: "success"},
    project :{label: i18n.global.t('hrmWidgets.enum.scopeProject'), value:2, elTagType: "danger"},
    module: {label: i18n.global.t('hrmWidgets.enum.scopeModule'), value:4, elTagType: "success"},
    case: {label: i18n.global.t('hrmWidgets.enum.scopeCase'), value:8, elTagType: "success"},

}


/*
* 自定义脚本类型
* */
export const CodeTypeEnum = {
    python: {label: "python", value:1, elTagType: "primary"},
    js :{label: "js", value:2, elTagType: "primary"},


}

/*
* 断言实际值取值方式
* */
export const AssertOriginalEnum = {
    expression: {label: i18n.global.t('hrmWidgets.enum.assertExpression'), value:1, elTagType: "primary"},
    original :{label: i18n.global.t('hrmWidgets.enum.assertOriginal'), value:2, elTagType: "primary"},
}

export const CaseRunStatusEnum = {
    passed: {label: i18n.global.t('hrmWidgets.enum.runPassed'), value:1, elTagType: "primary"},
    failed :{label: i18n.global.t('hrmWidgets.enum.runFailed'), value:2, elTagType: "primary"},
    skipped :{label: i18n.global.t('hrmWidgets.enum.runSkipped'), value:3, elTagType: "primary"},
    // deselected :{label: "原始值", value:4, elTagType: "primary"},
    xfailed :{label: i18n.global.t('hrmWidgets.enum.runXfailed'), value:5, elTagType: "primary"},
    xpassed :{label: i18n.global.t('hrmWidgets.enum.runXpassed'), value:6, elTagType: "primary"},
    warnings :{label: i18n.global.t('hrmWidgets.enum.runWarnings'), value:7, elTagType: "primary"},
    error :{label: i18n.global.t('hrmWidgets.enum.runError'), value:8, elTagType: "primary"},
}

export const MockTypeEnum = {
    only_response: {label: i18n.global.t('hrmWidgets.enum.mockOnlyResponse'), value:1, elTagType: "primary"},
    only_request: {label: i18n.global.t('hrmWidgets.enum.mockOnlyRequest'), value:2, elTagType: "primary"},
    request_and_response: {label: i18n.global.t('hrmWidgets.enum.mockRequestAndResponse'), value:3, elTagType: "primary"},
    not_mock: {label: i18n.global.t('hrmWidgets.enum.mockOriginalRequest'), value:4, elTagType: "primary"},
}

