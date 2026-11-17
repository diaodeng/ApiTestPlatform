<template>
  <view class="case-page">
    <!-- 顶部 Tab：API用例 / 测试套件 / 报告 -->
    <view class="tab-bar">
      <view
        v-for="tab in TABS"
        :key="tab.key"
        class="tab-item"
        :class="{ active: activeTab === tab.key }"
        @click="switchTab(tab.key)"
      >
        <text>{{ tab.label }}</text>
      </view>
    </view>

    <!-- 搜索栏（当前 Tab）：搜索框 + 项目chip（仅用例 Tab）+ 筛选chip（更多筛选抽屉，低频项默认收起） -->
    <view class="search-bar">
      <view class="search-box">
        <text class="search-icon">🔍</text>
        <input
          v-model="currentSearch"
          class="search-input"
          confirm-type="search"
          :placeholder="searchPlaceholder"
          placeholder-class="input-placeholder"
          @confirm="onSearch"
        />
        <text v-if="currentSearch" class="search-clear" @click="onClearSearch">✕</text>
      </view>
      <view v-if="activeTab === 'case'" class="project-chip" :class="{ active: !!projectFilter }" @click="openProjectPicker">
        <text>{{ projectFilterName || '项目' }}</text>
        <text class="chip-arrow">▾</text>
      </view>
      <!-- 仅自己的数据 chip（仅用例/报告 Tab，默认选中，对齐 web 端 onlySelf 默认 true；点按切换即生效） -->
      <view
        v-if="activeTab === 'case' || activeTab === 'report'"
        class="project-chip"
        :class="{ active: onlySelf }"
        @click="toggleOnlySelf"
      >
        <text>仅自己</text>
      </view>
      <!-- 更多筛选入口：角标显示抽屉内已生效条件数（对齐工单列表交互） -->
      <view class="project-chip filter-entry" :class="{ active: drawerFilterCount > 0 }" @click="openFilterDrawer">
        <text>筛选{{ drawerFilterCount ? `·${drawerFilterCount}` : '' }}</text>
        <text class="chip-arrow">▸</text>
      </view>
    </view>

    <!-- 更多筛选抽屉（低频筛选统一收口，字段随 Tab 差异化，对齐 web 端列表筛选） -->
    <view v-if="filterDrawerVisible" class="popup-mask" @click="filterDrawerVisible = false">
      <view class="picker-body" @click.stop>
        <view class="picker-head">
          <text class="picker-title">更多筛选</text>
          <text class="picker-clear" @click="resetFilters">重置</text>
        </view>
        <scroll-view scroll-y class="picker-scroll">
          <!-- API用例 Tab：用例ID / 模块 / 状态 -->
          <template v-if="activeTab === 'case'">
            <view class="drawer-field">
              <text class="drawer-label">用例ID</text>
              <input
                v-model="currentDraft.caseId"
                class="drawer-input"
                type="number"
                placeholder="按用例ID精确搜索"
                placeholder-class="input-placeholder"
              />
            </view>
            <view class="drawer-field">
              <text class="drawer-label">所属模块</text>
              <view v-if="moduleLoading" class="picker-tip"><text>模块加载中...</text></view>
              <view v-else class="chip-select-row">
                <view
                  v-for="m in moduleOptions"
                  :key="m.moduleId"
                  class="option-chip"
                  :class="{ selected: currentDraft.moduleId === m.moduleId }"
                  @click="pickModule(m.moduleId)"
                >
                  <text>{{ m.moduleName || m.moduleId }}</text>
                </view>
                <text v-if="moduleOptions.length === 0" class="picker-tip">（该项目下无模块）</text>
              </view>
            </view>
            <view class="drawer-field">
              <text class="drawer-label">状态</text>
              <view class="chip-select-row">
                <view
                  v-for="s in CASE_STATUS_OPTIONS"
                  :key="`cs${s.value}`"
                  class="option-chip"
                  :class="{ selected: currentDraft.status === s.value }"
                  @click="pickDrawerStatus(currentDraft.status === s.value ? null : s.value)"
                >
                  <text>{{ s.label }}</text>
                </view>
              </view>
            </view>
          </template>
          <!-- 测试套件 Tab：状态 -->
          <template v-else-if="activeTab === 'suite'">
            <view class="drawer-field">
              <text class="drawer-label">状态</text>
              <view class="chip-select-row">
                <view
                  v-for="s in SUITE_STATUS_OPTIONS"
                  :key="`ss${s.value}`"
                  class="option-chip"
                  :class="{ selected: currentDraft.status === s.value }"
                  @click="pickDrawerStatus(currentDraft.status === s.value ? null : s.value)"
                >
                  <text>{{ s.label }}</text>
                </view>
              </view>
            </view>
          </template>
          <!-- 报告 Tab：报告ID / 状态 -->
          <template v-else>
            <view class="drawer-field">
              <text class="drawer-label">报告ID</text>
              <input
                v-model="currentDraft.reportId"
                class="drawer-input"
                type="number"
                placeholder="按报告ID精确搜索"
                placeholder-class="input-placeholder"
              />
            </view>
            <view class="drawer-field">
              <text class="drawer-label">状态</text>
              <view class="chip-select-row">
                <view
                  v-for="s in CASE_RUN_STATUS_OPTIONS"
                  :key="`rs${s.value}`"
                  class="option-chip"
                  :class="{ selected: currentDraft.status === s.value }"
                  @click="pickDrawerStatus(currentDraft.status === s.value ? null : s.value)"
                >
                  <text>{{ s.label }}</text>
                </view>
              </view>
            </view>
          </template>
        </scroll-view>
        <view class="drawer-actions">
          <text class="drawer-btn drawer-btn-reset" @click="filterDrawerVisible = false">取消</text>
          <text class="drawer-btn drawer-btn-apply" @click="applyFilters">查询</text>
        </view>
      </view>
    </view>

    <!-- 项目筛选弹层（仅用例 Tab） -->
    <view v-if="projectPickerVisible" class="popup-mask" @click="projectPickerVisible = false">
      <view class="picker-body" @click.stop>
        <view class="picker-head">
          <text class="picker-title">所属项目</text>
          <text class="picker-clear" @click="applyProjectFilter(null)">全部</text>
        </view>
        <view v-if="projectLoading" class="picker-tip"><text>加载中...</text></view>
        <scroll-view v-else scroll-y class="picker-scroll">
          <view
            v-for="project in projectOptions"
            :key="project.projectId"
            class="picker-option-line"
            :class="{ selected: projectFilter === project.projectId }"
            @click="applyProjectFilter(project)"
          >
            <text>{{ project.projectName || project.projectId }}</text>
          </view>
        </scroll-view>
      </view>
    </view>

    <!-- 列表区 -->
    <view>
      <!-- API 用例卡片（点卡片进入用例详情） -->
      <template v-if="activeTab === 'case'">
        <view v-for="item in caseState.rows" :key="item.caseId" class="item-card" @click="goCaseDetail(item)">
          <view class="card-top">
            <text class="item-name">{{ item.caseName || `用例${item.caseId}` }}</text>
            <view class="status-tag" :class="`tag-${statusColor(item.status, CASE_STATUS_OPTIONS)}`">
              <text>{{ statusLabel(item.status, CASE_STATUS_OPTIONS) }}</text>
            </view>
          </view>
          <view class="card-meta">
            <text class="meta-text">{{ item.projectName || '未分项目' }} · {{ item.moduleName || '未分模块' }}</text>
          </view>
          <view class="card-meta">
            <text class="meta-text">更新：{{ formatTime(item.updateTime || item.createTime) }}</text>
            <text class="meta-text">{{ item.createBy || '' }}</text>
          </view>
          <view class="card-actions">
            <text class="action-btn" @click.stop="openRun(item, 1)">执行</text>
            <text class="action-btn" @click.stop="goHistory(item)">执行历史</text>
            <text class="action-btn" @click.stop="goCaseDetail(item)">查看详情</text>
          </view>
        </view>
      </template>

      <!-- 测试套件卡片（点卡片打开套件内容清单） -->
      <template v-else-if="activeTab === 'suite'">
        <view v-for="item in suiteState.rows" :key="item.suiteId" class="item-card" @click="openSuiteDetail(item)">
          <view class="card-top">
            <text class="item-name">{{ item.suiteName || `套件${item.suiteId}` }}</text>
            <view class="status-tag" :class="`tag-${statusColor(item.status, SUITE_STATUS_OPTIONS)}`">
              <text>{{ statusLabel(item.status, SUITE_STATUS_OPTIONS) }}</text>
            </view>
          </view>
          <view v-if="item.simpleDesc" class="card-meta">
            <text class="meta-text">{{ item.simpleDesc }}</text>
          </view>
          <view class="card-meta">
            <text class="meta-text">排序：{{ item.orderNum ?? '-' }}</text>
            <text class="meta-text">更新：{{ formatTime(item.updateTime || item.createTime) }}</text>
          </view>
          <view class="card-actions">
            <text class="action-btn" @click.stop="openRun(item, 4)">执行</text>
            <text class="action-btn" @click.stop="openSuiteDetail(item)">套件内容</text>
          </view>
        </view>
      </template>

      <!-- 报告卡片（执行中的报告同样可点进明细，查看已产生的部分结果） -->
      <template v-else>
        <view v-for="item in reportState.rows" :key="item.reportId" class="item-card" @click="goReport(item)">
          <view class="card-top">
            <text class="item-name">{{ item.reportName || `报告${item.reportId}` }}</text>
            <view class="status-tag" :class="`tag-${statusColor(item.status, CASE_RUN_STATUS_OPTIONS)}`">
              <text>{{ statusLabel(item.status, CASE_RUN_STATUS_OPTIONS) }}</text>
            </view>
          </view>
          <view class="card-meta">
            <text class="meta-text">用例 {{ item.total ?? 0 }} · 成功 {{ item.success ?? 0 }}</text>
            <text class="meta-text">{{ formatDuration(item.testDuration) }}</text>
          </view>
          <view class="card-meta">
            <text class="meta-text">{{ formatTime(item.startAt || item.createTime) }}</text>
            <text class="meta-text">{{ item.createBy || '' }}</text>
          </view>
          <view class="card-actions">
            <!-- 失败原因统计入口（对齐 web 报告列表「异常统计」按钮；点卡片本体仍是进入执行明细） -->
            <text class="action-btn" @click.stop="openErrorSummary(item)">失败原因统计</text>
          </view>
          <!-- 自动刷新提示只挂在执行中的那条卡片上，不逐条显示 -->
          <view v-if="Number(item.status) === 9" class="card-meta">
            <text class="meta-text running-hint">执行中，列表每 3 秒自动刷新</text>
          </view>
        </view>
      </template>

      <!-- 空态 / 加载态 / 没有更多 -->
      <view v-if="!currentLoading && currentRows.length === 0" class="empty-box">
        <text class="empty-text">{{ currentEmptyText }}</text>
      </view>
      <view v-else class="load-more-box">
        <text class="load-more-text">{{ loadMoreText }}</text>
      </view>
    </view>

    <!-- 失败原因统计弹层（对齐 web run-error-report：指标卡 + 断言失败原因表 + 明细下钻） -->
    <view v-if="errorSummaryVisible" class="popup-mask" @click="errorSummaryVisible = false">
      <view class="picker-body error-summary-body" @click.stop>
        <view class="picker-head">
          <text class="picker-title">失败原因统计{{ errorSummaryReportName ? ` · ${errorSummaryReportName}` : '' }}</text>
          <text class="picker-clear" @click="errorSummaryVisible = false">关闭</text>
        </view>
        <scroll-view scroll-y class="picker-scroll">
          <view v-if="errorSummaryLoading" class="picker-tip"><text>加载中...</text></view>
          <template v-else>
            <!-- 指标卡：两行三列（用例总数/成功/失败 + 错误总数/断言失败/执行异常） -->
            <view class="es-metric-row">
              <view class="es-metric es-metric-total">
                <text class="es-metric-label">用例总数</text>
                <text class="es-metric-value">{{ errorSummary.caseTotalCount || 0 }}</text>
              </view>
              <view class="es-metric es-metric-success">
                <text class="es-metric-label">成功用例</text>
                <text class="es-metric-value">{{ errorSummary.successCaseCount || 0 }}</text>
              </view>
              <view class="es-metric es-metric-fail">
                <text class="es-metric-label">失败用例</text>
                <text class="es-metric-value">{{ errorSummary.failCaseCount || 0 }}</text>
              </view>
            </view>
            <view class="es-metric-row">
              <view class="es-metric es-metric-all" @click="openErrorDrawer({})">
                <text class="es-metric-label">错误总数</text>
                <text class="es-metric-value">{{ errorSummary.totalCount || 0 }}</text>
                <text class="es-metric-link">查看明细</text>
              </view>
              <view class="es-metric es-metric-assert" @click="openErrorDrawer({ errorType: 'assert_fail' })">
                <text class="es-metric-label">断言失败</text>
                <text class="es-metric-value">{{ errorSummary.assertFailCount || 0 }}</text>
                <text class="es-metric-link">查看明细</text>
              </view>
              <view class="es-metric es-metric-exception" @click="openErrorDrawer({ errorType: 'exception' })">
                <text class="es-metric-label">执行异常</text>
                <text class="es-metric-value">{{ errorSummary.exceptionCount || 0 }}</text>
                <text class="es-metric-link">查看明细</text>
              </view>
            </view>
            <!-- 断言失败原因分布（按失败次数倒序，后端已聚合） -->
            <view v-if="errorSummary.assertReasonStats && errorSummary.assertReasonStats.length" class="es-reason-block">
              <text class="es-section-title">断言失败原因分布</text>
              <view v-for="(row, idx) in errorSummary.assertReasonStats" :key="`reason${idx}`" class="es-reason-row" @click="openErrorDrawer(row)">
                <view class="es-reason-main">
                  <text class="es-reason-template">{{ row.errorTemplate || row.fingerprint || '未知原因' }}</text>
                  <text class="es-reason-meta">{{ row.assertName || '-' }} · {{ row.checkKey || '-' }}</text>
                </view>
                <view class="es-reason-counts">
                  <text class="es-reason-count">{{ row.count }} 次</text>
                  <text class="es-reason-cases">{{ row.caseCount }} 例</text>
                </view>
              </view>
            </view>
            <view v-else class="picker-tip"><text>当前报告没有结构化失败数据</text></view>
          </template>
        </scroll-view>
      </view>
    </view>

    <!-- 失败明细弹层（错误记录分页列表；errorType/fingerprint 由入口带入） -->
    <view v-if="errorDrawerVisible" class="popup-mask" @click="errorDrawerVisible = false">
      <view class="picker-body error-drawer-body" @click.stop>
        <view class="picker-head">
          <text class="picker-title">失败明细{{ errorDrawerFilterLabel ? ` · ${errorDrawerFilterLabel}` : '' }}</text>
          <text class="picker-clear" @click="errorDrawerVisible = false">关闭</text>
        </view>
        <view class="es-drawer-toolbar">
          <view class="es-drawer-chips">
            <view class="option-chip" :class="{ selected: !errorRecordQuery.errorType }" @click="pickErrorType(null)">
              <text>全部</text>
            </view>
            <view class="option-chip" :class="{ selected: errorRecordQuery.errorType === 'assert_fail' }" @click="pickErrorType('assert_fail')">
              <text>断言失败</text>
            </view>
            <view class="option-chip" :class="{ selected: errorRecordQuery.errorType === 'exception' }" @click="pickErrorType('exception')">
              <text>执行异常</text>
            </view>
          </view>
          <text v-if="errorRecordQuery.fingerprint" class="picker-clear" @click="clearFingerprint">清除原因过滤</text>
        </view>
        <scroll-view scroll-y class="picker-scroll" @scrolltolower="loadMoreErrorRecords">
          <view v-if="errorRecordLoading && errorRecordList.length === 0" class="picker-tip"><text>加载中...</text></view>
          <view v-for="record in errorRecordList" :key="record.errorId" class="es-record-card">
            <view class="es-record-top">
              <text class="es-record-name">{{ record.runName || `明细${record.detailId}` }}</text>
              <view class="es-record-type" :class="record.errorType === 'assert_fail' ? 'type-assert' : 'type-exception'">
                <text>{{ formatErrorTypeLabel(record.errorType) }}</text>
              </view>
            </view>
            <view v-if="record.stepName" class="es-record-line"><text class="es-record-label">步骤：</text><text class="es-record-value">{{ record.stepName }}</text></view>
            <view v-if="record.assertName" class="es-record-line"><text class="es-record-label">断言：</text><text class="es-record-value">{{ record.assertName }} · {{ record.checkKey || '-' }}</text></view>
            <view v-if="record.expectedValue || record.actualValue" class="es-record-line">
              <text class="es-record-label">期望/实际：</text><text class="es-record-value">{{ record.expectedValue || '-' }} / {{ record.actualValue || '-' }}</text>
            </view>
            <view class="es-record-line"><text class="es-record-label">信息：</text><text class="es-record-value">{{ record.errorMessage || record.errorTemplate || '-' }}</text></view>
            <view class="es-record-line"><text class="es-record-label">时间：</text><text class="es-record-value">{{ formatTime(record.createTime) }}</text></view>
            <!-- 进入执行结果页：看该条错误所属执行记录的完整步骤详情（请求/响应/日志），并可在结果页调试 -->
            <view class="es-record-actions">
              <text class="es-record-link" @click="goErrorRecordDetail(record)">查看执行结果 ›</text>
            </view>
          </view>
          <view v-if="!errorRecordLoading && errorRecordList.length === 0" class="picker-tip"><text>没有符合条件的错误记录</text></view>
          <view v-else-if="errorRecordList.length" class="load-more-box">
            <text class="load-more-text">{{ errorRecordLoadMoreText }}</text>
          </view>
        </scroll-view>
      </view>
    </view>

    <!-- 套件内容弹层（点套件卡片打开：按 orderNum 列出套件下用例/项目/模块条目，用例条目可继续点进用例详情） -->
    <view v-if="suiteDetailVisible" class="popup-mask" @click="suiteDetailVisible = false">
      <view class="picker-body suite-detail-body" @click.stop>
        <view class="picker-head">
          <text class="picker-title">套件内容{{ suiteDetailName ? ` · ${suiteDetailName}` : '' }}</text>
          <text class="picker-clear" @click="suiteDetailVisible = false">关闭</text>
        </view>
        <scroll-view scroll-y class="picker-scroll" @scrolltolower="loadMoreSuiteDetails">
          <view v-if="suiteDetailLoading && suiteDetailList.length === 0" class="picker-tip"><text>加载中...</text></view>
          <view v-for="(row, idx) in suiteDetailList" :key="row.suiteDetailId || idx" class="suite-detail-card" @click="onSuiteDetailRowClick(row)">
            <view class="es-record-top">
              <text class="es-record-name">{{ row.dataName || `ID ${row.dataId ?? '-'}` }}</text>
              <view class="es-record-type" :class="suiteDataTypeClass(row.dataType)">
                <text>{{ suiteDataTypeLabel(row.dataType) }}</text>
              </view>
            </view>
            <view class="es-record-line">
              <text class="es-record-label">排序：</text><text class="es-record-value">{{ row.orderNum ?? '-' }}</text>
            </view>
            <view v-if="row.simpleDesc" class="es-record-line">
              <text class="es-record-label">描述：</text><text class="es-record-value">{{ row.simpleDesc }}</text>
            </view>
            <!-- 仅用例条目展示"查看详情"入口（项目/模块条目 App 端不跳转） -->
            <view v-if="Number(row.dataType) === 3" class="es-record-actions">
              <text class="es-record-link">查看用例详情 ›</text>
            </view>
          </view>
          <view v-if="!suiteDetailLoading && suiteDetailList.length === 0" class="picker-tip"><text>该套件暂无内容条目</text></view>
          <view v-else-if="suiteDetailList.length" class="load-more-box">
            <text class="load-more-text">{{ suiteDetailLoadMoreText }}</text>
          </view>
        </scroll-view>
      </view>
    </view>

    <!-- 执行弹窗（用例/套件共用，runType 区分） -->
    <case-run-dialog
      v-model:visible="runVisible"
      :target="runTarget"
      @submitted="onRunSubmitted"
    />
  </view>
</template>

<script setup>
/**
 * 用例执行面板（宿主页 pages/index/index 的模块面板之一；一期：API 用例 + 测试套件执行、报告查看入口）。
 * 结构：
 * - 三 Tab：API用例（type=3 列表）/ 测试套件 / 报告列表，各 Tab 独立分页与搜索状态，
 *   首次切换时加载，收起不丢数据；下拉刷新/触底翻页作用于当前 Tab；
 * - 用例：点卡片/「查看详情」进入用例详情页（pages/case/detail，只读查看步骤与请求定义）；
 * - 套件：点卡片/「套件内容」打开套件内容弹层（/qtr/suite/detailList，条目可下钻用例详情）；
 * - 执行：行内「执行」打开共用执行弹窗（case-run-dialog，固定异步提交），
 *   提交成功自动切到「报告」Tab（本次报告需在报告中识别，后端不返回 reportId）；
 * - 报告 Tab：status=9（执行中）的记录存在时每 3 秒静默刷新，终态停止，
 *   自动刷新提示只挂在执行中的那条卡片上；执行中报告同样可点进明细看已产生的部分结果；
 *   点卡片进入报告执行明细页（pages/case/report，独立页面栈）；
 * - 用例行内「执行历史」：按 runId=caseId 查该用例的历史明细（单用例执行 runId=caseId）。
 * 权限：hrm:case:list / qtr:suite:list / hrm:report:list / hrm:case:run / hrm:env:list。
 * 生命周期约定：作为面板组件由宿主懒加载——宿主首次切换到本面板时调用一次 init()
 * 加载当前 Tab；面板隐藏时停止报告轮询（对应旧独立页面的 onHide 语义）。
 * 不做（移动端裁剪）：用例编辑、套件内容配置、报告导出、同步执行等待。
 */
import { ref, computed, reactive, watch, onUnmounted } from 'vue'
import { listCase, listSuite, listSuiteDetail, listReport, listProjectOptions, listModuleOptions, getReportErrorSummary, listReportErrorRecords } from '../../api/case'
import { formatDurationHms } from '../../utils/format'
import {
  CASE_STATUS_OPTIONS,
  SUITE_STATUS_OPTIONS,
  CASE_RUN_STATUS_OPTIONS,
  getCaseRunStatusColor,
  getCaseRunStatusLabel,
  ROUTE_CASE_REPORT,
  ROUTE_CASE_RUN_DETAIL,
  ROUTE_CASE_DETAIL
} from '../../constants'

const PAGE_SIZE = 15

/** Tab 定义 */
const TABS = [
  { key: 'case', label: 'API用例' },
  { key: 'suite', label: '测试套件' },
  { key: 'report', label: '报告' }
]

/**
 * 创建单个 Tab 的分页状态。
 * 必须用 reactive 包裹：列表数据在异步回调里整体赋值，
 * 普通对象的变化不会触发模板重渲染（表现为"一直加载中"、切 Tab 才刷新）。
 * @returns {object} 响应式分页状态对象
 */
function createState() {
  return reactive({ rows: [], pageNum: 1, total: 0, loading: false, loaded: false, search: '' })
}

const activeTab = ref('case')
const caseState = createState()
const suiteState = createState()
const reportState = createState()

/** 项目筛选（仅用例 Tab） */
const projectPickerVisible = ref(false)
const projectLoading = ref(false)
const projectOptions = ref([])
const projectFilter = ref(null)

/** 仅自己的数据（用例/报告 Tab；web 端默认勾选 onlySelf=true，App 同口径默认选中） */
const onlySelf = ref(true)

/** 更多筛选抽屉：可见性 + 各 Tab 独立草稿（抽屉内点「查询」才应用）+ 各 Tab 独立已生效条件。
 *  筛选状态必须按 Tab 隔离：三个 Tab 的筛选字段与状态枚举互不相通
 *  （用例状态/套件状态/执行状态取值不同），共用一份会导致 A Tab 设置的条件
 *  串到 B Tab 生效（查询结果异常）且角标/抽屉回显错乱。 */
const filterDrawerVisible = ref(false)
/** 各 Tab 草稿字段：case=用例ID/模块/状态，suite=状态，report=报告ID/状态 */
const createCaseFilter = () => ({ caseId: '', moduleId: null, status: null })
const createSuiteFilter = () => ({ status: null })
const createReportFilter = () => ({ reportId: '', status: null })
const filterDrafts = reactive({ case: createCaseFilter(), suite: createSuiteFilter(), report: createReportFilter() })
const appliedFilters = reactive({ case: createCaseFilter(), suite: createSuiteFilter(), report: createReportFilter() })
/** 当前 Tab 的草稿（抽屉输入绑定）与已生效条件（查询参数绑定） */
const currentDraft = computed(() => filterDrafts[activeTab.value])
const currentApplied = computed(() => appliedFilters[activeTab.value])

/** 模块下拉选项（用例 Tab，随项目联动加载；模块接口需先选项目） */
const moduleOptions = ref([])
const moduleLoading = ref(false)

/** 执行弹窗状态 */
const runVisible = ref(false)
const runTarget = ref({ runType: 1, ids: [], name: '' })

/** 报告轮询定时器 */
const reportPollTimer = ref(null)

/** ===== 失败原因统计弹层状态（对齐 web run-error-report.vue） ===== */
const errorSummaryVisible = ref(false)
const errorSummaryLoading = ref(false)
const errorSummaryReportId = ref(null)
const errorSummaryReportName = ref('')
const errorSummary = ref({})

/** ===== 失败明细弹层状态（错误记录分页） ===== */
const errorDrawerVisible = ref(false)
const errorRecordLoading = ref(false)
const errorRecordList = ref([])
const errorRecordPageNum = ref(1)
const errorRecordTotal = ref(0)
const ERROR_RECORD_PAGE_SIZE = 15
/** 明细筛选：错误类型 + 断言失败原因指纹（入口带入） */
const errorRecordQuery = ref({ errorType: null, fingerprint: null })

/** ===== 套件内容弹层状态（/qtr/suite/detailList，按 orderNum 排序） ===== */
const suiteDetailVisible = ref(false)
const suiteDetailLoading = ref(false)
const suiteDetailList = ref([])
const suiteDetailPageNum = ref(1)
const suiteDetailTotal = ref(0)
const suiteDetailSuiteId = ref(null)
const suiteDetailName = ref('')
const SUITE_DETAIL_PAGE_SIZE = 15

/** 套件内容加载更多文案 */
const suiteDetailLoadMoreText = computed(() => {
  if (suiteDetailLoading.value) return '加载中...'
  if (suiteDetailList.value.length >= suiteDetailTotal.value && suiteDetailTotal.value > 0) return '没有更多了'
  return '上拉加载更多'
})

/** 当前 Tab 状态对象 */
const currentState = computed(() => {
  if (activeTab.value === 'case') return caseState
  if (activeTab.value === 'suite') return suiteState
  return reportState
})

/** 当前 Tab 搜索词（代理到当前状态，切换 Tab 自然切换输入框内容） */
const currentSearch = computed({
  get: () => currentState.value.search,
  set: (value) => {
    currentState.value.search = value
  }
})

/** 当前 Tab 行数据 */
const currentRows = computed(() => currentState.value.rows)

/** 当前 Tab 加载中 */
const currentLoading = computed(() => currentState.value.loading)

/** 搜索框占位文案 */
const searchPlaceholder = computed(() => {
  if (activeTab.value === 'case') return '搜索用例名称'
  if (activeTab.value === 'suite') return '搜索套件名称'
  return '搜索报告名称'
})

/** 当前 Tab 空态文案 */
const currentEmptyText = computed(() => {
  const filtered = currentState.value.search
    || (activeTab.value === 'case' && projectFilter.value)
    || drawerFilterCount.value > 0
  if (filtered) {
    return '没有符合条件的数据'
  }
  if (activeTab.value === 'case') return '暂无用例'
  if (activeTab.value === 'suite') return '暂无套件'
  return '暂无执行报告'
})

/** 加载更多文案 */
const loadMoreText = computed(() => {
  const state = currentState.value
  if (state.loading) return '加载中...'
  if (state.rows.length >= state.total && state.total > 0) return '没有更多了'
  return '上拉加载更多'
})

/** 报告列表是否存在执行中记录（驱动轮询提示） */
const hasRunning = computed(() => reportState.rows.some((item) => Number(item.status) === 9))

/** 失败明细加载更多文案 */
const errorRecordLoadMoreText = computed(() => {
  if (errorRecordLoading.value) return '加载中...'
  if (errorRecordList.value.length >= errorRecordTotal.value && errorRecordTotal.value > 0) return '没有更多了'
  return '上拉加载更多'
})

/** 失败明细弹层标题附加的过滤描述 */
const errorDrawerFilterLabel = computed(() => {
  const labels = []
  if (errorRecordQuery.value.errorType === 'assert_fail') labels.push('断言失败')
  else if (errorRecordQuery.value.errorType === 'exception') labels.push('执行异常')
  return labels.join(' · ')
})

/** 项目筛选 chip 展示名 */
const projectFilterName = computed(() => {
  if (!projectFilter.value) return ''
  const found = projectOptions.value.find((item) => item.projectId === projectFilter.value)
  return found ? found.projectName || found.projectId : ''
})

/** 更多筛选抽屉已生效条件数（仅统计当前 Tab 的条件，用于入口角标） */
const drawerFilterCount = computed(() => {
  const applied = currentApplied.value
  let count = 0
  if (applied.caseId) count += 1
  if (applied.moduleId) count += 1
  if (applied.reportId) count += 1
  if (applied.status != null) count += 1
  return count
})

/**
 * 格式化时间显示（datetime 字符串截取到分钟）。
 * @param {string} value 时间字符串
 * @returns {string} 可读文本，空值返回 '-'
 */
function formatTime(value) {
  if (!value) return '-'
  return String(value).replace('T', ' ').slice(0, 16)
}

/**
 * 格式化执行耗时（秒，报告 testDuration）为时分秒文本（如 1h2m3s / 2m3s / 45s）。
 * 实现收敛在 utils/format.js（与执行明细页、Web 端同口径）。
 * @param {number} seconds 耗时秒
 * @returns {string} 可读文本
 */
function formatDuration(seconds) {
  return formatDurationHms(seconds, { allowEmpty: true })
}

/** 状态标签文案（透传 constants，供模板使用） */
function statusLabel(value, options) {
  return getCaseRunStatusLabel(value, options)
}

/** 状态标签配色（透传 constants，供模板使用） */
function statusColor(value, options) {
  return getCaseRunStatusColor(value, options)
}

/**
 * 切换 Tab（首次进入时加载数据，切走时停止报告轮询）。
 * @param {string} key Tab 标识
 */
function switchTab(key) {
  if (activeTab.value === key) return
  activeTab.value = key
  stopReportPoll()
  if (key === 'case' && !caseState.loaded) fetchCases({ reset: true })
  if (key === 'suite' && !suiteState.loaded) fetchSuites({ reset: true })
  if (key === 'report' && !reportState.loaded) fetchReports({ reset: true })
}

/** 搜索确认：当前 Tab 回到第一页重查 */
function onSearch() {
  fetchCurrent({ reset: true })
}

/** 清空搜索词并重查 */
function onClearSearch() {
  currentState.value.search = ''
  fetchCurrent({ reset: true })
}

/** 按当前 Tab 分发查询 */
function fetchCurrent({ reset = false } = {}) {
  if (activeTab.value === 'case') fetchCases({ reset })
  else if (activeTab.value === 'suite') fetchSuites({ reset })
  else fetchReports({ reset })
}

/**
 * 分页查询用例列表。
 * @param {object} [options] { reset: 回到第一页 }
 */
async function fetchCases({ reset = false } = {}) {
  const state = caseState
  if (state.loading) return
  if (reset) state.pageNum = 1
  state.loading = true
  try {
    const query = { pageNum: state.pageNum, pageSize: PAGE_SIZE, onlySelf: onlySelf.value }
    if (state.search.trim()) query.caseName = state.search.trim()
    if (projectFilter.value) query.projectId = projectFilter.value
    // 更多筛选（对齐 web 端用例列表：ID 精确 / 模块 / 状态；只读取例 Tab 自己的条件）
    const caseFilters = appliedFilters.case
    if (caseFilters.caseId) query.caseId = caseFilters.caseId
    if (caseFilters.moduleId) query.moduleId = caseFilters.moduleId
    if (caseFilters.status != null) query.status = caseFilters.status
    const res = await listCase(query)
    const rows = res.rows || []
    state.total = Number(res.total || 0)
    state.rows = reset ? rows : state.rows.concat(rows)
    state.pageNum += 1
    state.loaded = true
  } catch (error) {
    if (reset) state.rows = []
  } finally {
    state.loading = false
  }
}

/**
 * 分页查询套件列表。
 * @param {object} [options] { reset: 回到第一页 }
 */
async function fetchSuites({ reset = false } = {}) {
  const state = suiteState
  if (state.loading) return
  if (reset) state.pageNum = 1
  state.loading = true
  try {
    const query = { pageNum: state.pageNum, pageSize: PAGE_SIZE, onlySelf: false }
    if (state.search.trim()) query.suiteName = state.search.trim()
    // 更多筛选（对齐 web 端套件列表：状态；只读套件 Tab 自己的条件）
    if (appliedFilters.suite.status != null) query.status = appliedFilters.suite.status
    const res = await listSuite(query)
    const rows = res.rows || []
    state.total = Number(res.total || 0)
    state.rows = reset ? rows : state.rows.concat(rows)
    state.pageNum += 1
    state.loaded = true
  } catch (error) {
    if (reset) state.rows = []
  } finally {
    state.loading = false
  }
}

/**
 * 分页查询报告列表（存在执行中记录时安排下一轮静默刷新）。
 * @param {object} [options] { reset: 回到第一页, silent: 静默刷新（不置 loading） }
 */
async function fetchReports({ reset = false, silent = false } = {}) {
  const state = reportState
  if (state.loading) return
  if (reset) state.pageNum = 1
  if (!silent) state.loading = true
  try {
    const query = { pageNum: state.pageNum, pageSize: PAGE_SIZE, onlySelf: onlySelf.value }
    if (state.search.trim()) query.reportName = state.search.trim()
    // 更多筛选（对齐 web 端报告列表：报告ID 精确 / 状态；只读报告 Tab 自己的条件）
    if (appliedFilters.report.reportId) query.reportId = appliedFilters.report.reportId
    if (appliedFilters.report.status != null) query.status = appliedFilters.report.status
    const res = await listReport(query)
    const rows = res.rows || []
    state.total = Number(res.total || 0)
    state.rows = reset ? rows : state.rows.concat(rows)
    state.pageNum += 1
    state.loaded = true
  } catch (error) {
    if (reset) state.rows = []
  } finally {
    state.loading = false
    scheduleReportPoll()
  }
}

/**
 * 安排报告轮询：当前在报告 Tab 且存在执行中记录时，3 秒后静默刷新第一页。
 * 终态（1/2/8 等）不存在时自然不再安排。
 */
function scheduleReportPoll() {
  stopReportPoll()
  if (activeTab.value !== 'report' || !hasRunning.value) return
  reportPollTimer.value = setTimeout(() => {
    fetchReports({ reset: true, silent: true })
  }, 3000)
}

/** 停止报告轮询定时器 */
function stopReportPoll() {
  if (reportPollTimer.value) {
    clearTimeout(reportPollTimer.value)
    reportPollTimer.value = null
  }
}

/**
 * 打开项目筛选弹层（首次打开拉取项目选项）。
 */
async function openProjectPicker() {
  projectPickerVisible.value = true
  if (projectOptions.value.length === 0 && !projectLoading.value) {
    projectLoading.value = true
    try {
      const res = await listProjectOptions()
      projectOptions.value = Array.isArray(res.data) ? res.data : []
    } catch (error) {
      projectOptions.value = []
    } finally {
      projectLoading.value = false
    }
  }
}

/**
 * 应用项目筛选（传 null 表示全部）。切换项目后清空已选模块并重拉模块选项。
 * @param {object|null} project 项目选项
 */
function applyProjectFilter(project) {
  projectFilter.value = project ? project.projectId : null
  projectPickerVisible.value = false
  // 项目变化后模块列表随之变化，清空模块筛选避免残留失效条件
  filterDrafts.case.moduleId = null
  appliedFilters.case.moduleId = null
  moduleOptions.value = []
  fetchCases({ reset: true })
}

/**
 * 切换"仅自己的数据"（即点即生效，重查当前 Tab）。
 */
function toggleOnlySelf() {
  onlySelf.value = !onlySelf.value
  fetchCurrent({ reset: true })
}

/**
 * 打开更多筛选抽屉：草稿回填为已生效条件；用例 Tab 时按当前项目拉取模块选项。
 */
async function openFilterDrawer() {
  // 抽屉展示当前 Tab 自己的草稿：打开时回填为该 Tab 已生效条件（各 Tab 互不覆盖）
  const applied = currentApplied.value
  Object.assign(filterDrafts[activeTab.value], JSON.parse(JSON.stringify(applied)))
  filterDrawerVisible.value = true
  if (activeTab.value === 'case' && projectFilter.value) {
    await loadModuleOptions(projectFilter.value)
  }
}

/**
 * 拉取指定项目下的模块选项（/hrm/module/selectModuleList，随项目联动）。
 * @param {number} projectId 项目 ID
 */
async function loadModuleOptions(projectId) {
  moduleLoading.value = true
  try {
    const res = await listModuleOptions({ projectId })
    moduleOptions.value = Array.isArray(res.data) ? res.data : []
  } catch (error) {
    moduleOptions.value = []
  } finally {
    moduleLoading.value = false
  }
}

/**
 * 抽屉内选择模块（再次点击取消选择）。
 * @param {number} moduleId 模块 ID
 */
function pickModule(moduleId) {
  filterDrafts.case.moduleId = filterDrafts.case.moduleId === moduleId ? null : moduleId
}

/**
 * 抽屉内选择状态（再次点击取消选择）。
 * @param {number|null} value 状态值，null 表示全部
 */
function pickDrawerStatus(value) {
  filterDrafts[activeTab.value].status = value
}

/**
 * 应用筛选：当前 Tab 草稿同步到该 Tab 的已生效条件并回到第一页重查当前 Tab。
 * 只写当前 Tab 的条件对象，其他 Tab 的筛选不受影响。
 */
function applyFilters() {
  const tab = activeTab.value
  const draft = filterDrafts[tab]
  if (tab === 'case') {
    appliedFilters.case = { caseId: String(draft.caseId || '').trim(), moduleId: draft.moduleId, status: draft.status }
  } else if (tab === 'suite') {
    appliedFilters.suite = { status: draft.status }
  } else {
    appliedFilters.report = { reportId: String(draft.reportId || '').trim(), status: draft.status }
  }
  filterDrawerVisible.value = false
  fetchCurrent({ reset: true })
}

/**
 * 重置筛选：清空当前 Tab 的草稿与已生效条件并重查（保持抽屉打开便于继续筛选）。
 */
function resetFilters() {
  const tab = activeTab.value
  const empty = tab === 'case' ? createCaseFilter() : tab === 'suite' ? createSuiteFilter() : createReportFilter()
  filterDrafts[tab] = { ...empty }
  appliedFilters[tab] = { ...empty }
  fetchCurrent({ reset: true })
}

/**
 * 打开执行弹窗。
 * @param {object} item 用例或套件行
 * @param {number} runType 1=用例 4=套件
 */
function openRun(item, runType) {
  runTarget.value = {
    runType,
    ids: runType === 4 ? [item.suiteId] : [item.caseId],
    name: (runType === 4 ? item.suiteName : item.caseName) || ''
  }
  runVisible.value = true
}

/** 执行提交成功：切到报告 Tab 刷新（本次报告按时间倒序出现在最前） */
function onRunSubmitted() {
  activeTab.value = 'report'
  stopReportPoll()
  fetchReports({ reset: true })
}

/**
 * 进入用例执行历史（按 runId=caseId 查询明细，单用例执行时 runId=caseId）。
 * @param {object} item 用例行
 */
function goHistory(item) {
  uni.navigateTo({
    url: `${ROUTE_CASE_REPORT}?runId=${item.caseId}&name=${encodeURIComponent(item.caseName || '')}`
  })
}

/**
 * 进入用例详情页（只读查看用例定义：步骤/参数/请求体，交互对齐执行结果页）。
 * @param {object} item 用例行
 */
function goCaseDetail(item) {
  uni.navigateTo({
    url: `${ROUTE_CASE_DETAIL}?caseId=${item.caseId}&caseName=${encodeURIComponent(item.caseName || '')}`
  })
}

/**
 * 打开套件内容弹层（点套件卡片或「套件内容」按钮：分页加载套件下条目清单）。
 * @param {object} item 套件行
 */
function openSuiteDetail(item) {
  suiteDetailSuiteId.value = item.suiteId
  suiteDetailName.value = item.suiteName || ''
  suiteDetailList.value = []
  suiteDetailTotal.value = 0
  suiteDetailPageNum.value = 1
  suiteDetailVisible.value = true
  fetchSuiteDetails({ reset: true })
}

/**
 * 分页查询套件内容清单（按 orderNum 排序，后端已联表补齐 dataName/dataStatus）。
 * @param {object} [options] { reset: 回到第一页 }
 */
async function fetchSuiteDetails({ reset = false } = {}) {
  if (suiteDetailLoading.value) return
  if (!suiteDetailSuiteId.value) return
  if (reset) suiteDetailPageNum.value = 1
  suiteDetailLoading.value = true
  try {
    const res = await listSuiteDetail({
      pageNum: suiteDetailPageNum.value,
      pageSize: SUITE_DETAIL_PAGE_SIZE,
      suiteId: suiteDetailSuiteId.value
    })
    const rows = res.rows || []
    suiteDetailTotal.value = Number(res.total || 0)
    suiteDetailList.value = reset ? rows : suiteDetailList.value.concat(rows)
    suiteDetailPageNum.value += 1
  } catch (error) {
    if (reset) suiteDetailList.value = []
  } finally {
    suiteDetailLoading.value = false
  }
}

/** 套件内容弹层触底：加载下一页 */
function loadMoreSuiteDetails() {
  if (suiteDetailList.value.length >= suiteDetailTotal.value && suiteDetailTotal.value > 0) return
  fetchSuiteDetails()
}

/**
 * 套件条目类型编码 → 中文标签（DataType 枚举：1项目 2模块 3用例 4config 5套件）。
 * @param {number|string} type 条目类型
 * @returns {string} 中文标签
 */
function suiteDataTypeLabel(type) {
  const labels = { 1: '项目', 2: '模块', 3: '用例', 4: '配置', 5: '套件' }
  return labels[Number(type)] || `类型${type ?? '-'}`
}

/**
 * 套件条目类型标签配色 class（用例蓝 / 项目绿 / 模块橙 / 其余灰）。
 * @param {number|string} type 条目类型
 * @returns {string} 样式类名
 */
function suiteDataTypeClass(type) {
  const classes = { 1: 'type-project', 2: 'type-module', 3: 'type-case', 4: 'type-other', 5: 'type-other' }
  return classes[Number(type)] || 'type-other'
}

/**
 * 套件内容条目点击：用例条目进入用例详情页；其余类型条目不跳转（App 端无项目/模块详情页）。
 * @param {object} row 套件内容条目行
 */
function onSuiteDetailRowClick(row) {
  if (Number(row.dataType) !== 3) return
  if (row.dataId == null) {
    uni.showToast({ title: '该条目缺少用例ID，无法查看', icon: 'none' })
    return
  }
  uni.navigateTo({
    url: `${ROUTE_CASE_DETAIL}?caseId=${row.dataId}&caseName=${encodeURIComponent(row.dataName || '')}`
  })
}

/**
 * 进入报告执行明细（执行中的报告同样可进入：明细列表能实时看到已产生的部分结果）。
 * @param {object} item 报告行
 */
function goReport(item) {
  const query = `reportId=${item.reportId}&name=${encodeURIComponent(item.reportName || '')}`
    + `&status=${item.status ?? ''}&total=${item.total ?? ''}&success=${item.success ?? ''}`
    + `&startAt=${encodeURIComponent(formatTime(item.startAt || item.createTime))}&duration=${encodeURIComponent(formatDuration(item.testDuration))}`
  uni.navigateTo({ url: `${ROUTE_CASE_REPORT}?${query}` })
}

/**
 * 打开失败原因统计弹层并拉取摘要（对齐 web openErrorSummaryDialog → loadReportErrorSummary）。
 * 注意：该接口后端用 model_content 展开，统计字段在响应顶层（无 data 包裹），
 * 与常规 data 包裹接口不同（实测 2026-10-09）。
 * @param {object} item 报告行
 */
async function openErrorSummary(item) {
  errorSummaryReportId.value = item.reportId
  errorSummaryReportName.value = item.reportName || ''
  errorSummary.value = {}
  errorSummaryVisible.value = true
  errorSummaryLoading.value = true
  try {
    const res = await getReportErrorSummary(item.reportId)
    const payload = res && res.data ? res.data : res
    errorSummary.value = payload || {}
  } catch (error) {
    errorSummary.value = {}
  } finally {
    errorSummaryLoading.value = false
  }
}

/**
 * 错误类型编码 → 中文（对齐 web formatErrorTypeLabel）。
 * @param {string} type 错误类型编码
 * @returns {string} 中文标签
 */
function formatErrorTypeLabel(type) {
  if (type === 'assert_fail') return '断言失败'
  if (type === 'exception') return '执行异常'
  return type || '-'
}

/**
 * 打开失败明细弹层（入口带入错误类型与原因指纹过滤条件，回到第一页加载）。
 * @param {object} [filter] { errorType?, fingerprint?, errorTemplate? }
 */
function openErrorDrawer(filter = {}) {
  errorDrawerVisible.value = true
  errorRecordQuery.value = {
    errorType: filter.errorType || null,
    fingerprint: filter.fingerprint || null
  }
  errorRecordList.value = []
  errorRecordTotal.value = 0
  errorRecordPageNum.value = 1
  fetchErrorRecords({ reset: true })
}

/**
 * 明细弹层内切换错误类型筛选（原因指纹保留，切换即重查）。
 * @param {string|null} type 错误类型编码，null=全部
 */
function pickErrorType(type) {
  errorRecordQuery.value.errorType = type
  errorRecordPageNum.value = 1
  fetchErrorRecords({ reset: true })
}

/**
 * 清除断言失败原因指纹过滤（保留类型筛选，重查）。
 */
function clearFingerprint() {
  errorRecordQuery.value.fingerprint = null
  errorRecordPageNum.value = 1
  fetchErrorRecords({ reset: true })
}

/**
 * 从失败明细卡片进入该条错误所属的执行结果页。
 * 实现过程：错误记录自带 detailId（后端 RunErrorRecordModel），直接跳转
 * pages/case/run-detail 查看完整步骤详情（断言/请求/响应/日志），结果页支持调试。
 * 缺 detailId 的存量数据提示不可跳转。
 * @param {object} record 错误记录行
 */
function goErrorRecordDetail(record) {
  if (!record || !record.detailId) {
    uni.showToast({ title: '该记录缺少执行明细ID，无法查看', icon: 'none' })
    return
  }
  uni.navigateTo({
    url: `${ROUTE_CASE_RUN_DETAIL}?detailId=${record.detailId}&runName=${encodeURIComponent(record.runName || '')}`
  })
}

/**
 * 分页查询报告错误明细（fingerprint 精确过滤断言失败原因分组）。
 * @param {object} [options] { reset: 回到第一页 }
 */
async function fetchErrorRecords({ reset = false } = {}) {
  if (errorRecordLoading.value) return
  if (!errorSummaryReportId.value) return
  if (reset) errorRecordPageNum.value = 1
  errorRecordLoading.value = true
  try {
    const query = { pageNum: errorRecordPageNum.value, pageSize: ERROR_RECORD_PAGE_SIZE }
    if (errorRecordQuery.value.errorType) query.errorType = errorRecordQuery.value.errorType
    if (errorRecordQuery.value.fingerprint) query.fingerprint = errorRecordQuery.value.fingerprint
    const res = await listReportErrorRecords(errorSummaryReportId.value, query)
    const rows = res.rows || []
    errorRecordTotal.value = Number(res.total || 0)
    errorRecordList.value = reset ? rows : errorRecordList.value.concat(rows)
    errorRecordPageNum.value += 1
  } catch (error) {
    if (reset) errorRecordList.value = []
  } finally {
    errorRecordLoading.value = false
  }
}

/** 明细弹层触底：加载下一页 */
function loadMoreErrorRecords() {
  if (errorRecordList.value.length >= errorRecordTotal.value && errorRecordTotal.value > 0) return
  fetchErrorRecords()
}

// 面板初始化（宿主首次激活本面板时调用一次）：加载当前 Tab 首屏
function init() {
  if (activeTab.value === 'case' && !caseState.loaded) {
    fetchCases({ reset: true })
  } else if (activeTab.value === 'suite' && !suiteState.loaded) {
    fetchSuites({ reset: true })
  } else if (activeTab.value === 'report' && !reportState.loaded) {
    fetchReports({ reset: true })
  } else if (activeTab.value === 'report' && reportState.loaded) {
    fetchReports({ reset: true, silent: true })
  }
}

/** 面板下拉刷新（宿主下拉事件转发）：刷新当前 Tab */
function refresh() {
  return Promise.resolve(fetchCurrent({ reset: true }))
}

/** 面板触底加载下一页（宿主触底事件转发）：加载当前 Tab 下一页 */
function loadMore() {
  const state = currentState.value
  if (state.rows.length >= state.total && state.total > 0) return
  fetchCurrent()
}

// 面板激活状态由宿主传入：切走时停止报告轮询（对应旧页面 onHide 语义）
const props = defineProps({
  /** 当前面板是否激活（宿主控制；未传入时视为始终激活） */
  active: { type: Boolean, default: true }
})
watch(
  () => props.active,
  (val) => {
    if (!val) stopReportPoll()
  }
)

// 组件卸载兜底清理
onUnmounted(() => {
  stopReportPoll()
})

/**
 * 重置筛选与三个 Tab 的列表状态（服务切换后调用）。
 * 面板常驻挂载（v-show 切换），切服务后内存里还留着旧服务的筛选条件、
 * 项目/模块选项与列表数据、loaded 标记，不重置会串到新服务页面上。
 */
function resetForServerSwitch() {
  stopReportPoll()
  activeTab.value = 'case'
  onlySelf.value = true
  projectFilter.value = null
  projectOptions.value = []
  moduleOptions.value = []
  filterDrafts.case = createCaseFilter()
  filterDrafts.suite = createSuiteFilter()
  filterDrafts.report = createReportFilter()
  appliedFilters.case = createCaseFilter()
  appliedFilters.suite = createSuiteFilter()
  appliedFilters.report = createReportFilter()
  // 失败原因统计/明细弹层与套件内容弹层一并复位，防止旧服务数据残留
  errorSummaryVisible.value = false
  errorDrawerVisible.value = false
  errorSummary.value = {}
  errorSummaryReportId.value = null
  errorRecordList.value = []
  suiteDetailVisible.value = false
  suiteDetailSuiteId.value = null
  suiteDetailList.value = []
  caseState.rows = []
  caseState.pageNum = 1
  caseState.total = 0
  caseState.loaded = false
  caseState.search = ''
  suiteState.rows = []
  suiteState.pageNum = 1
  suiteState.total = 0
  suiteState.loaded = false
  suiteState.search = ''
  reportState.rows = []
  reportState.pageNum = 1
  reportState.total = 0
  reportState.loaded = false
  reportState.search = ''
  // 重新加载当前 Tab（resetForServerSwitch 后 loaded=false，init 会按新服务拉首屏）
  init()
}

/** 供宿主调用的面板能力 */
defineExpose({ init, refresh, loadMore, resetForServerSwitch })
</script>

<style scoped>
.case-page {
  /* 面板高度由宿主内容区约束；内容超出走页面级滚动（宿主页滚动容器） */
  min-height: 100%;
  background-color: #f5f6fa;
  padding-bottom: 40rpx;
}
/* Tab 栏 */
.tab-bar {
  display: flex;
  background-color: #ffffff;
  border-bottom: 1rpx solid #ebeef5;
}
.tab-item {
  flex: 1;
  text-align: center;
  padding: 24rpx 0;
  font-size: 28rpx;
  color: #606266;
  border-bottom: 4rpx solid transparent;
}
.tab-item.active {
  color: #409eff;
  font-weight: 600;
  border-bottom-color: #409eff;
}
/* 搜索与筛选 */
.search-bar {
  display: flex;
  align-items: center;
  padding: 16rpx 24rpx;
  background-color: #ffffff;
}
.search-box {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  height: 72rpx;
  padding: 0 24rpx;
  background-color: #f0f2f5;
  border-radius: 36rpx;
}
.search-icon {
  font-size: 26rpx;
  margin-right: 12rpx;
}
.search-input {
  flex: 1;
  font-size: 28rpx;
}
.search-clear {
  padding: 0 8rpx;
  font-size: 28rpx;
  color: #909399;
}
.project-chip {
  margin-left: 16rpx;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  padding: 10rpx 22rpx;
  border-radius: 30rpx;
  background-color: #f0f2f5;
  font-size: 26rpx;
  color: #606266;
}
.project-chip.active {
  background-color: #ecf5ff;
  color: #409eff;
}
.chip-arrow {
  margin-left: 8rpx;
  font-size: 20rpx;
}
.input-placeholder {
  color: #c0c4cc;
}
/* 项目筛选弹层 */
.popup-mask {
  position: fixed;
  inset: 0;
  background-color: rgba(0, 0, 0, 0.5);
  display: flex;
  align-items: flex-end;
  z-index: 999;
}
.picker-body {
  width: 100%;
  max-height: 70vh;
  background-color: #ffffff;
  border-radius: 24rpx 24rpx 0 0;
  padding: 32rpx 32rpx calc(32rpx + env(safe-area-inset-bottom));
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
}
.picker-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 20rpx;
}
.picker-title {
  font-size: 32rpx;
  font-weight: 600;
  color: #303133;
}
.picker-clear {
  font-size: 26rpx;
  color: #909399;
}
.picker-tip {
  padding: 30rpx 0;
  text-align: center;
  font-size: 26rpx;
  color: #909399;
}
.picker-scroll {
  max-height: 50vh;
}
.picker-option-line {
  padding: 22rpx 8rpx;
  border-bottom: 1rpx solid #f0f2f5;
  font-size: 28rpx;
  color: #303133;
}
.picker-option-line.selected {
  color: #409eff;
  font-weight: 600;
}
/* 更多筛选抽屉：字段与 chip 选择 */
.filter-entry {
  margin-left: 12rpx;
}
.drawer-field {
  margin-bottom: 24rpx;
}
.drawer-label {
  display: block;
  margin-bottom: 12rpx;
  font-size: 26rpx;
  font-weight: 600;
  color: #606266;
}
.drawer-input {
  height: 68rpx;
  padding: 0 20rpx;
  background-color: #f5f6fa;
  border-radius: 10rpx;
  font-size: 26rpx;
  color: #303133;
}
.chip-select-row {
  display: flex;
  flex-wrap: wrap;
}
.option-chip {
  padding: 10rpx 24rpx;
  margin: 0 16rpx 16rpx 0;
  border-radius: 28rpx;
  background-color: #f0f2f5;
  font-size: 24rpx;
  color: #606266;
}
.option-chip.selected {
  background-color: #ecf5ff;
  color: #409eff;
  font-weight: 600;
}
.drawer-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  margin-top: 12rpx;
}
.drawer-btn {
  padding: 12rpx 40rpx;
  margin-left: 20rpx;
  border-radius: 10rpx;
  font-size: 26rpx;
}
.drawer-btn-reset {
  background-color: #f0f2f5;
  color: #606266;
}
.drawer-btn-apply {
  background-color: #409eff;
  color: #ffffff;
}
/* 卡片 */
.item-card {
  margin: 20rpx 24rpx 0;
  padding: 24rpx;
  background-color: #ffffff;
  border-radius: 16rpx;
}
.card-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.item-name {
  flex: 1;
  min-width: 0;
  font-size: 30rpx;
  font-weight: 600;
  color: #303133;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.card-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 12rpx;
}
.meta-text {
  font-size: 26rpx;
  color: #909399;
}
.running-hint {
  color: #409eff;
  font-size: 24rpx;
}
.status-tag {
  padding: 4rpx 16rpx;
  border-radius: 8rpx;
  font-size: 22rpx;
  flex-shrink: 0;
  margin-left: 12rpx;
}
.tag-success {
  background-color: #f0f9eb;
  color: #67c23a;
}
.tag-danger {
  background-color: #fef0f0;
  color: #f56c6c;
}
.tag-warning {
  background-color: #fdf6ec;
  color: #e6a23c;
}
.tag-info {
  background-color: #f0f2f5;
  color: #909399;
}
.tag-primary {
  background-color: #ecf5ff;
  color: #409eff;
}
.tag-running {
  background-color: #ecf5ff;
  color: #409eff;
}
.card-actions {
  display: flex;
  justify-content: flex-end;
  margin-top: 18rpx;
  padding-top: 18rpx;
  border-top: 1rpx solid #f0f2f5;
}
.action-btn {
  padding: 8rpx 28rpx;
  margin-left: 16rpx;
  border-radius: 30rpx;
  background-color: #ecf5ff;
  font-size: 26rpx;
  color: #409eff;
}
.action-btn:first-child {
  margin-left: 0;
}
.empty-box {
  padding: 120rpx 0;
  display: flex;
  justify-content: center;
}
.empty-text {
  font-size: 28rpx;
  color: #909399;
}
.load-more-box {
  padding: 24rpx 0;
  display: flex;
  justify-content: center;
}
.load-more-text {
  font-size: 24rpx;
  color: #c0c4cc;
}
/* ===== 失败原因统计弹层（对齐 web run-error-report 配色） ===== */
.error-summary-body {
  height: 80vh;
}
.error-drawer-body {
  height: 85vh;
}
.es-metric-row {
  display: flex;
  gap: 16rpx;
  margin-bottom: 16rpx;
}
.es-metric {
  flex: 1;
  min-width: 0;
  padding: 20rpx 16rpx;
  border-radius: 12rpx;
  display: flex;
  flex-direction: column;
  align-items: center;
}
.es-metric-total {
  background: linear-gradient(135deg, #e9f5ff, #cfe7ff);
}
.es-metric-success {
  background: linear-gradient(135deg, #e8f8ef, #c8efd9);
}
.es-metric-fail {
  background: linear-gradient(135deg, #fce9e4, #f9c7bd);
}
.es-metric-all {
  background: linear-gradient(135deg, #f7f4ea, #f1e2bd);
}
.es-metric-assert {
  background: linear-gradient(135deg, #fce9e4, #f8cbbf);
}
.es-metric-exception {
  background: linear-gradient(135deg, #fff3dd, #ffd699);
}
.es-metric-label {
  font-size: 22rpx;
  color: #6b7280;
}
.es-metric-value {
  margin-top: 8rpx;
  font-size: 36rpx;
  font-weight: 700;
  color: #1f2937;
}
.es-metric-link {
  margin-top: 8rpx;
  font-size: 20rpx;
  color: #409eff;
}
.es-section-title {
  display: block;
  margin: 8rpx 0 12rpx;
  font-size: 26rpx;
  font-weight: 600;
  color: #303133;
}
.es-reason-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 18rpx 0;
  border-bottom: 1rpx solid #f0f2f5;
}
.es-reason-main {
  flex: 1;
  min-width: 0;
  margin-right: 16rpx;
}
.es-reason-template {
  display: block;
  font-size: 26rpx;
  color: #303133;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.es-reason-meta {
  display: block;
  margin-top: 6rpx;
  font-size: 22rpx;
  color: #909399;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.es-reason-counts {
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  align-items: flex-end;
}
.es-reason-count {
  font-size: 26rpx;
  font-weight: 600;
  color: #f56c6c;
}
.es-reason-cases {
  margin-top: 6rpx;
  font-size: 22rpx;
  color: #909399;
}
/* 失败明细弹层 */
.es-drawer-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16rpx;
}
.es-drawer-chips {
  display: flex;
  flex-wrap: wrap;
}
.es-drawer-chips .option-chip {
  margin: 0 12rpx 8rpx 0;
}
.es-record-card {
  padding: 20rpx;
  margin-bottom: 16rpx;
  background-color: #f8f9fb;
  border-radius: 12rpx;
}
.es-record-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10rpx;
}
.es-record-name {
  flex: 1;
  min-width: 0;
  font-size: 26rpx;
  font-weight: 600;
  color: #303133;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  margin-right: 12rpx;
}
.es-record-type {
  flex-shrink: 0;
  padding: 4rpx 14rpx;
  border-radius: 8rpx;
  font-size: 20rpx;
}
.type-assert {
  background-color: #fef0f0;
  color: #f56c6c;
}
.type-exception {
  background-color: #fdf6ec;
  color: #e6a23c;
}
.es-record-line {
  display: flex;
  margin-top: 6rpx;
  font-size: 24rpx;
  line-height: 1.5;
}
.es-record-label {
  flex-shrink: 0;
  color: #909399;
}
.es-record-value {
  flex: 1;
  min-width: 0;
  color: #606266;
  word-break: break-all;
}
.es-record-actions {
  display: flex;
  justify-content: flex-end;
  margin-top: 12rpx;
  padding-top: 12rpx;
  border-top: 1rpx solid #ebeef5;
}
.es-record-link {
  font-size: 24rpx;
  color: #409eff;
}
/* ===== 套件内容弹层（复用失败明细卡片风格） ===== */
.suite-detail-body {
  height: 80vh;
}
.suite-detail-card {
  padding: 20rpx;
  margin-bottom: 16rpx;
  background-color: #f8f9fb;
  border-radius: 12rpx;
}
.type-project {
  background-color: #f0f9eb;
  color: #67c23a;
}
.type-module {
  background-color: #fdf6ec;
  color: #e6a23c;
}
.type-case {
  background-color: #ecf5ff;
  color: #409eff;
}
.type-other {
  background-color: #f0f2f5;
  color: #909399;
}
</style>
