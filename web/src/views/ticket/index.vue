<template>
  <div class="app-container list-page ticket-page">
    <template v-if="!standaloneDetailMode">
      <el-form :model="queryParams" ref="queryRef" :inline="true" v-show="showSearch">
        <!-- 常驻区条件：与更多筛选区同一套外显逻辑——pinnedFilters 勾选则显示，未勾选隐藏（值仍保留生效） -->
        <el-form-item v-show="isMoreFilterVisible('keyword')" label="关键字" prop="keyword">
          <el-input
            v-model="queryParams.keyword"
            placeholder="工单编号/标题/描述/根因/方案"
            clearable
            style="width: 260px"
            @keyup.enter="handleQuery"
          />
        </el-form-item>
        <el-form-item v-show="isMoreFilterVisible('naturalKeyword')" label="自然语言">
          <el-input
            v-model="naturalKeyword"
            placeholder="如：支付超时且根因是下游接口"
            clearable
            style="width: 260px"
            @keyup.enter="handleNaturalSearch"
          />
        </el-form-item>
        <el-form-item v-show="isMoreFilterVisible('statuses')" label="状态" prop="statuses">
          <el-select
            v-model="queryParams.statuses"
            placeholder="工单状态"
            multiple
            clearable
            collapse-tags
            collapse-tags-tooltip
            style="width: 180px"
          >
            <el-option
              v-for="item in ticketStatusOptions"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item v-show="isMoreFilterVisible('ticketNo')" label="外部工单号" prop="ticketNo">
          <el-input
            v-model="queryParams.ticketNo"
            placeholder="请输入外部工单号"
            clearable
            style="width: 180px"
            @keyup.enter="handleQuery"
          />
        </el-form-item>
        <el-form-item v-show="isMoreFilterVisible('processStatuses')" label="日志/AI进度" prop="processStatuses">
          <el-select
            v-model="queryParams.processStatuses"
            placeholder="日志/AI进度"
            multiple
            clearable
            collapse-tags
            collapse-tags-tooltip
            style="width: 200px"
          >
            <el-option
              v-for="item in ticketProcessStatusOptions"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item v-show="isMoreFilterVisible('processingConclusionStatus')" label="处理结论" prop="processingConclusionStatus">
          <el-select
            v-model="queryParams.processingConclusionStatus"
            placeholder="处理结论"
            clearable
            style="width: 140px"
          >
            <el-option label="已处理" value="processed" />
            <el-option label="未处理" value="unprocessed" />
          </el-select>
        </el-form-item>
        <el-form-item v-show="isMoreFilterVisible('submitTime')" label="提交时间">
          <el-date-picker
            v-model="submitTimeRange"
            type="datetimerange"
            value-format="YYYY-MM-DD HH:mm:ss"
            format="YYYY-MM-DD HH:mm:ss"
            range-separator="至"
            start-placeholder="开始时间"
            end-placeholder="结束时间"
            style="width: 360px"
          />
        </el-form-item>
        <!--
          更多筛选区：由整体 v-if 改为逐条件 v-show（组件保活，折叠不丢状态）。
          每个条件的可见性 = 更多筛选区展开中 || 该条件被配置为"默认外显"(pinnedFilters)；
          收起时外显条件仍可操作，其余条件通过展开按钮上的徽标数字感知是否有值。
        -->
        <el-form-item v-show="isMoreFilterVisible('processedTime')" label="处理时间">
          <el-date-picker
            v-model="processedTimeRange"
            type="datetimerange"
            value-format="YYYY-MM-DD HH:mm:ss"
            format="YYYY-MM-DD HH:mm:ss"
            range-separator="至"
            start-placeholder="开始时间"
            end-placeholder="结束时间"
            style="width: 360px"
          />
        </el-form-item>
        <el-form-item v-show="isMoreFilterVisible('projectIds')" label="项目" prop="projectIds">
          <el-select
            v-model="queryParams.projectIds"
            placeholder="所属项目"
            multiple
            clearable
            collapse-tags
            collapse-tags-tooltip
            filterable
            style="width: 220px"
          >
            <el-option
              v-for="item in projectOptions"
              :key="item.projectId"
              :label="item.projectName"
              :value="item.projectId"
            />
          </el-select>
        </el-form-item>
        <el-form-item v-show="isMoreFilterVisible('moduleIds')" label="模块" prop="moduleIds">
          <el-select
            v-model="queryParams.moduleIds"
            :placeholder="queryParams.projectIds.length ? '所属模块' : '请先选择项目'"
            multiple
            clearable
            collapse-tags
            collapse-tags-tooltip
            filterable
            style="width: 220px"
          >
            <el-option
              v-for="item in queryModuleOptions"
              :key="item.moduleId"
              :label="item.moduleName"
              :value="item.moduleId"
            />
          </el-select>
        </el-form-item>
        <el-form-item v-show="isMoreFilterVisible('moduleCodes')" label="模块Code" prop="moduleCodes">
          <el-select
            v-model="queryParams.moduleCodes"
            placeholder="模块Code"
            multiple
            clearable
            collapse-tags
            collapse-tags-tooltip
            filterable
            style="width: 200px"
          >
            <el-option
              v-for="item in queryModuleCodeOptions"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item v-show="isMoreFilterVisible('issueTypeIds')" label="工单类型" prop="issueTypeIds">
          <el-select
            v-model="queryParams.issueTypeIds"
            placeholder="工单类型"
            multiple
            clearable
            collapse-tags
            collapse-tags-tooltip
            filterable
            style="width: 180px"
          >
            <el-option
              v-for="item in issueTypeOptions"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item v-show="isMoreFilterVisible('rootCauseTypes')" label="根因分类" prop="rootCauseTypes">
          <el-select
            v-model="queryParams.rootCauseTypes"
            placeholder="根因分类"
            multiple
            clearable
            collapse-tags
            collapse-tags-tooltip
            filterable
            style="width: 180px"
          >
            <el-option
              v-for="item in rootCauseTypeOptions"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item v-show="isMoreFilterVisible('solutionTypes')" label="解决方式" prop="solutionTypes">
          <el-select
            v-model="queryParams.solutionTypes"
            placeholder="解决方式"
            multiple
            clearable
            collapse-tags
            collapse-tags-tooltip
            filterable
            style="width: 180px"
          >
            <el-option
              v-for="item in solutionTypeOptions"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item v-show="isMoreFilterVisible('resolutionCodes')" label="关闭结果" prop="resolutionCodes">
          <el-select
            v-model="queryParams.resolutionCodes"
            placeholder="关闭结果"
            multiple
            clearable
            collapse-tags
            collapse-tags-tooltip
            filterable
            style="width: 180px"
          >
            <el-option
              v-for="item in resolutionOptions"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item v-show="isMoreFilterVisible('problemPatternCodes')" label="细分问题" prop="problemPatternCodes">
          <el-select
            v-model="queryParams.problemPatternCodes"
            placeholder="细分问题"
            multiple
            clearable
            collapse-tags
            collapse-tags-tooltip
            filterable
            style="width: 220px"
          >
            <el-option
              v-for="item in problemPatternOptions"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item v-show="isMoreFilterVisible('isProblems')" label="是否问题" prop="isProblems">
          <el-select
            v-model="queryParams.isProblems"
            placeholder="是否问题"
            multiple
            clearable
            collapse-tags
            collapse-tags-tooltip
            style="width: 160px"
          >
            <el-option label="真实问题" :value="true" />
            <el-option label="非问题" :value="false" />
          </el-select>
        </el-form-item>
        <el-form-item v-show="isMoreFilterVisible('internalPriorities')" label="内部优先级" prop="internalPriorities">
          <el-select
            v-model="queryParams.internalPriorities"
            placeholder="内部优先级"
            multiple
            clearable
            collapse-tags
            collapse-tags-tooltip
            style="width: 160px"
          >
            <el-option
              v-for="item in priorityOptions"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item v-show="isMoreFilterVisible('currentAssigneeIds')" label="当前处理人" prop="currentAssigneeIds">
          <UserSelect
            v-model="queryParams.currentAssigneeIds"
            multiple
            empty-option
            :initial-option="queryCurrentAssigneeOption"
            @change="handleQueryCurrentAssigneeChange"
          />
        </el-form-item>
        <el-form-item v-show="isMoreFilterVisible('firstLineAssigneeIds')" label="1线人员" prop="firstLineAssigneeIds">
          <UserSelect
            v-model="queryParams.firstLineAssigneeIds"
            multiple
            empty-option
            :initial-option="queryFirstLineAssigneeOption"
            @change="handleQueryFirstLineAssigneeChange"
          />
        </el-form-item>
        <el-form-item v-show="isMoreFilterVisible('internalOwnerIds')" label="内部负责人" prop="internalOwnerIds">
          <UserSelect
            v-model="queryParams.internalOwnerIds"
            multiple
            empty-option
            :initial-option="queryInternalOwnerOption"
            @change="handleQueryInternalOwnerChange"
          />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" icon="Search" @click="handleSearch">搜索</el-button>
          <el-button icon="Refresh" @click="resetQuery">重置</el-button>
          <el-badge
            :value="moreFilterActiveCount"
            :hidden="moreFilterActiveCount === 0 || showMoreSearchFilters"
            type="warning"
          >
            <el-button
              type="primary"
              link
              :icon="showMoreSearchFilters ? 'ArrowUp' : 'ArrowDown'"
              @click="showMoreSearchFilters = !showMoreSearchFilters"
            >
              {{ showMoreSearchFilters ? '收起更多筛选' : '展开更多筛选' }}
            </el-button>
          </el-badge>
          <!-- 外显设置针对 PC 口径（手机端筛选栏固定精简显示），手机端隐藏齿轮入口 -->
          <el-tooltip v-if="!isMobile" content="设置默认外显的筛选条件与首次进入展开行为" placement="top">
            <el-button icon="Setting" link @click="openFilterSettings" />
          </el-tooltip>
        </el-form-item>
      </el-form>

      <el-row :gutter="10" class="mb8">
        <el-col :span="1.5">
          <el-button
            type="primary"
            plain
            icon="Plus"
            @click="handleAdd"
            v-hasPermi="['ticket:ticket:add']"
          >
            新增
          </el-button>
        </el-col>
        <!-- 手机模式工具栏精简：仅保留新增+更多（导入/导出/问题实例管理/列设置收进下拉），窄屏不放平铺按钮 -->
        <el-col v-if="isMobile" :span="1.5">
          <el-dropdown class="toolbar-more-dropdown" @command="handleToolbarMoreCommand">
            <el-button plain icon="MoreFilled">
              更多
              <el-icon class="el-icon--right"><arrow-down /></el-icon>
            </el-button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="openImport" v-hasPermi="['ticket:ticket:import']">导入</el-dropdown-item>
                <el-dropdown-item command="openExport" v-hasPermi="['ticket:ticket:export']">导出</el-dropdown-item>
                <el-dropdown-item command="openIssueManagement" v-hasPermi="['ticket:issue:list']">问题实例管理</el-dropdown-item>
                <el-dropdown-item command="openColumnConfig" divided>列设置</el-dropdown-item>
                <el-dropdown-item command="downloadTemplate" v-hasPermi="['ticket:ticket:import']">
                  下载模板
                </el-dropdown-item>
                <el-dropdown-item command="saveDefaultFilters" divided>存为默认筛选</el-dropdown-item>
                <el-dropdown-item
                  command="batchBindIssue"
                  divided
                  :disabled="selectedTicketRows.length === 0"
                  v-hasPermi="['ticket:issue:bind']"
                >
                  批量关联问题
                </el-dropdown-item>
                <el-dropdown-item
                  command="batchStatisticsExclude"
                  :disabled="selectedTicketRows.length === 0"
                  v-hasPermi="['ticket:statistics:exclude']"
                >
                  统计排除
                </el-dropdown-item>
                <el-dropdown-item
                  command="batchStatisticsInclude"
                  :disabled="selectedTicketRows.length === 0"
                  v-hasPermi="['ticket:statistics:exclude']"
                >
                  恢复统计
                </el-dropdown-item>
                <el-dropdown-item
                  command="batchRelease"
                  :disabled="selectedTicketRows.length === 0"
                  v-hasPermi="['ticket:ticket:edit']"
                >
                  版本批量维护
                </el-dropdown-item>
                <el-dropdown-item
                  command="batchStatusSummary"
                  divided
                  :disabled="statusSummaryBatchLoading"
                  v-hasPermi="['ticket:statussummary:generate']"
                >
                  批量生成总结
                </el-dropdown-item>
                <el-dropdown-item command="versionStatistics" v-hasPermi="['ticket:statistics:list']">
                  版本统计
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </el-col>
        <template v-else>
          <el-col :span="1.5">
            <el-button
              type="success"
              plain
              icon="Upload"
              @click="importOpen = true"
              v-hasPermi="['ticket:ticket:import']"
            >
              导入
            </el-button>
          </el-col>
          <el-col :span="1.5">
            <el-button
              type="warning"
              plain
              icon="Download"
              @click="openTicketExportDialog"
              v-hasPermi="['ticket:ticket:export']"
            >
              导出
            </el-button>
          </el-col>
          <el-col :span="1.5">
            <el-button
              plain
              icon="Tickets"
              @click="openIssueManagement"
              v-hasPermi="['ticket:issue:list']"
            >
              问题实例管理
            </el-button>
          </el-col>
          <el-col :span="1.5">
            <el-button plain icon="Setting" @click="columnConfigOpen = true">列设置</el-button>
          </el-col>
          <!-- 低频与批量操作收纳进「更多」下拉，避免工具栏超出宽度 -->
          <el-col :span="1.5">
            <el-dropdown class="toolbar-more-dropdown" @command="handleToolbarMoreCommand">
              <el-button plain icon="MoreFilled">
                更多
                <el-icon class="el-icon--right"><arrow-down /></el-icon>
              </el-button>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item command="downloadTemplate" v-hasPermi="['ticket:ticket:import']">
                    下载模板
                  </el-dropdown-item>
                  <el-dropdown-item command="saveDefaultFilters" divided>存为默认筛选</el-dropdown-item>
                  <el-dropdown-item
                    command="batchBindIssue"
                    divided
                    :disabled="selectedTicketRows.length === 0"
                    v-hasPermi="['ticket:issue:bind']"
                  >
                    批量关联问题
                  </el-dropdown-item>
                  <el-dropdown-item
                    command="batchStatisticsExclude"
                    :disabled="selectedTicketRows.length === 0"
                    v-hasPermi="['ticket:statistics:exclude']"
                  >
                    统计排除
                  </el-dropdown-item>
                  <el-dropdown-item
                    command="batchStatisticsInclude"
                    :disabled="selectedTicketRows.length === 0"
                    v-hasPermi="['ticket:statistics:exclude']"
                  >
                    恢复统计
                  </el-dropdown-item>
                  <el-dropdown-item
                    command="batchRelease"
                    :disabled="selectedTicketRows.length === 0"
                    v-hasPermi="['ticket:ticket:edit']"
                  >
                    版本批量维护
                  </el-dropdown-item>
                  <el-dropdown-item
                    command="batchStatusSummary"
                    divided
                    :disabled="statusSummaryBatchLoading"
                    v-hasPermi="['ticket:statussummary:generate']"
                  >
                    批量生成总结
                  </el-dropdown-item>
                  <el-dropdown-item command="versionStatistics" v-hasPermi="['ticket:statistics:list']">
                    版本统计
                  </el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
          </el-col>
        </template>
        <!-- badge=activeFilterCount：搜索区收起时徽标提示当前生效的过滤条件总数（0 个时隐藏） -->
        <right-toolbar v-model:showSearch="showSearch" :badge="activeFilterCount" @queryTable="getList" />
      </el-row>

      <div class="list-page__table">
      <el-table
        v-loading="loading"
        border
        :data="ticketList"
        row-key="ticketId"
        height="100%"
        :default-sort="{
          prop: queryParams.sortField,
          order: toElementSortOrder(queryParams.sortOrder),
        }"
        @sort-change="handleTicketSortChange"
        @selection-change="handleTicketSelectionChange"
      >
        <el-table-column type="selection" width="48" align="center" fixed="left" />
        <!-- 列按"列设置"中配置的顺序渲染：selection 固定最左、操作列固定最右，不参与排序 -->
        <template v-for="colKey in visibleColumnsInOrder" :key="colKey">
        <el-table-column
          v-if="colKey === 'index'"
          label="序号"
          type="index"
          width="60"
          align="center"
        />
        <el-table-column
          v-if="colKey === 'ticketNo'"
          label="工单编号"
          prop="ticketNo"
          width="190"
          sortable="custom"
          show-overflow-tooltip
        />
        <el-table-column
          v-if="colKey === 'title'"
          label="标题"
          prop="title"
          min-width="240"
          sortable="custom"
          show-overflow-tooltip
        />
        <el-table-column
          v-if="colKey === 'similarityScore'"
          label="相似度"
          prop="similarityScore"
          width="100"
          align="center"
        >
          <template #default="scope">
            <span v-if="scope.row.similarityScore != null">
              {{ (scope.row.similarityScore * 100).toFixed(1) }}%
            </span>
            <span v-else>-</span>
          </template>
        </el-table-column>
        <el-table-column
          v-if="colKey === 'issueNo'"
          label="问题编号"
          prop="issueNo"
          width="150"
          sortable="custom"
          show-overflow-tooltip
        >
          <template #default="scope">{{ scope.row.issueNo || '-' }}</template>
        </el-table-column>
        <el-table-column
          v-if="colKey === 'issueConfirmed'"
          label="归因确认"
          prop="issueConfirmed"
          width="110"
          align="center"
          sortable="custom"
        >
          <template #default="scope">
            <el-tag v-if="scope.row.issueId && scope.row.issueConfirmed" type="success"
              >已确认</el-tag
            >
            <el-tag v-else-if="scope.row.issueId" type="warning">待确认</el-tag>
            <span v-else>-</span>
          </template>
        </el-table-column>
        <el-table-column
          v-if="colKey === 'issueTitle'"
          label="问题标题"
          prop="issueTitle"
          min-width="180"
          show-overflow-tooltip
        >
          <template #default="scope">
            <!-- 已归因且有问题实例详情权限时展示链接，点击就地打开问题实例详情抽屉（含相关工单列表） -->
            <el-link
              v-if="scope.row.issueId && canOpenIssueDetail"
              type="primary"
              :underline="false"
              @click="openIssueDetailDrawer(scope.row.issueId)"
            >
              {{ scope.row.issueTitle || '-' }}
            </el-link>
            <span v-else>{{ scope.row.issueTitle || '-' }}</span>
          </template>
        </el-table-column>
        <el-table-column
          v-if="colKey === 'issueRelationType'"
          label="归因类型"
          prop="issueRelationType"
          width="110"
          sortable="custom"
          show-overflow-tooltip
        >
          <template #default="scope">{{
            formatIssueRelationType(scope.row.issueRelationType)
          }}</template>
        </el-table-column>
        <el-table-column
          v-if="colKey === 'status'"
          label="状态"
          prop="status"
          width="120"
          align="center"
          sortable="custom"
        >
          <template #default="scope">
            <el-tag :type="getStatusTagType(scope.row.status)">
              {{ getOptionLabel(ticketStatusOptions, scope.row.status) }}
            </el-tag>
            <el-tooltip
              v-if="scope.row.statisticsExcluded"
              content="该工单已被统计排除，不参与工单统计"
              placement="top"
            >
              <el-tag type="info" size="small" class="ml4">统计排除</el-tag>
            </el-tooltip>
          </template>
        </el-table-column>
        <el-table-column
          v-if="colKey === 'processStatus'"
          label="日志/AI进度"
          prop="processStatus"
          min-width="160"
          align="center"
          sortable="custom"
        >
          <template #default="scope">
            <el-tag
              v-if="resolveTicketProcessStatus(scope.row).label"
              :type="resolveTicketProcessStatus(scope.row).type"
            >
              {{ resolveTicketProcessStatus(scope.row).label }}
            </el-tag>
            <span v-else>-</span>
          </template>
        </el-table-column>
        <el-table-column
          v-if="colKey === 'processingConclusionStatus'"
          label="处理结论"
          prop="processingConclusionStatus"
          width="110"
          align="center"
          sortable="custom"
        >
          <template #default="scope">
            <el-tag v-if="scope.row.processedAt" type="success">已处理</el-tag>
            <el-tag v-else type="info">未处理</el-tag>
          </template>
        </el-table-column>
        <el-table-column
          v-if="colKey === 'project'"
          label="项目"
          prop="project"
          width="160"
          sortable="custom"
          show-overflow-tooltip
        >
          <template #default="scope">{{
            scope.row.projectName || scope.row.merchantName || '-'
          }}</template>
        </el-table-column>
        <el-table-column
          v-if="colKey === 'moduleName'"
          label="模块"
          prop="moduleName"
          width="140"
          sortable="custom"
          show-overflow-tooltip
        />
        <el-table-column
          v-if="colKey === 'categoryName'"
          label="问题分类"
          prop="categoryName"
          width="130"
          sortable="custom"
          show-overflow-tooltip
        >
          <template #default="scope">{{ scope.row.categoryName || '-' }}</template>
        </el-table-column>
        <el-table-column
          v-if="colKey === 'issueType'"
          label="工单类型"
          prop="issueType"
          width="130"
          sortable="custom"
          show-overflow-tooltip
        >
          <template #default="scope">{{ formatIssueType(scope.row) }}</template>
        </el-table-column>
        <el-table-column
          v-if="colKey === 'isProblem'"
          label="问题性质"
          prop="isProblem"
          width="100"
          align="center"
          sortable="custom"
        >
          <template #default="scope">
            <el-tag v-if="scope.row.isProblem === true" type="danger">真实问题</el-tag>
            <el-tag v-else-if="scope.row.isProblem === false" type="info">非问题</el-tag>
            <span v-else>-</span>
          </template>
        </el-table-column>
        <el-table-column
          v-if="colKey === 'rootCauseType'"
          label="根因分类"
          prop="rootCauseType"
          width="130"
          sortable="custom"
          show-overflow-tooltip
        >
          <template #default="scope">{{
            formatStatOption(rootCauseTypeOptions, scope.row.rootCauseType)
          }}</template>
        </el-table-column>
        <el-table-column
          v-if="colKey === 'solutionType'"
          label="解决方式"
          prop="solutionType"
          width="130"
          sortable="custom"
          show-overflow-tooltip
        >
          <template #default="scope">{{
            formatStatOption(solutionTypeOptions, scope.row.solutionType)
          }}</template>
        </el-table-column>
        <el-table-column
          v-if="colKey === 'resolution'"
          label="关闭结果"
          prop="resolution"
          width="130"
          sortable="custom"
          show-overflow-tooltip
        >
          <template #default="scope">{{ formatResolution(scope.row) }}</template>
        </el-table-column>
        <el-table-column
          v-if="colKey === 'problemPattern'"
          label="细分问题"
          prop="problemPattern"
          width="160"
          sortable="custom"
          show-overflow-tooltip
        >
          <template #default="scope">{{ formatProblemPattern(scope.row) }}</template>
        </el-table-column>
        <el-table-column
          v-if="colKey === 'statusSummary'"
          label="状态总结"
          prop="statusSummary"
          min-width="220"
          show-overflow-tooltip
        >
          <template #default="scope">
            <span v-if="String(scope.row.statusSummary || '').trim()">{{ scope.row.statusSummary }}</span>
            <span v-else>-</span>
          </template>
        </el-table-column>
        <el-table-column
          v-if="colKey === 'customerPriority'"
          label="对方优先级"
          prop="customerPriority"
          width="110"
          align="center"
          sortable="custom"
        />
        <el-table-column
          v-if="colKey === 'internalPriority'"
          label="内部优先级"
          prop="internalPriority"
          width="110"
          align="center"
          sortable="custom"
        />
        <el-table-column
          v-if="colKey === 'source'"
          label="来源"
          prop="source"
          width="110"
          sortable="custom"
        >
          <template #default="scope">{{
            getOptionLabel(sourceOptions, scope.row.source)
          }}</template>
        </el-table-column>
        <el-table-column
          v-if="colKey === 'reporterName'"
          label="报告人"
          prop="reporterName"
          width="130"
          sortable="custom"
          show-overflow-tooltip
        />
        <el-table-column
          v-if="colKey === 'firstLineAssigneeName'"
          label="1线人员"
          prop="firstLineAssigneeName"
          width="130"
          sortable="custom"
          show-overflow-tooltip
        />
        <el-table-column
          v-if="colKey === 'internalOwnerName'"
          label="内部负责人"
          prop="internalOwnerName"
          width="130"
          sortable="custom"
          show-overflow-tooltip
        />
        <el-table-column
          v-if="colKey === 'currentAssigneeName'"
          label="当前处理人"
          prop="currentAssigneeName"
          width="130"
          sortable="custom"
          show-overflow-tooltip
        />
        <el-table-column
          v-if="colKey === 'submitTime'"
          label="工单提交时间"
          prop="submitTime"
          width="170"
          sortable="custom"
        >
          <template #default="scope">{{ parseTime(scope.row.submitTime) }}</template>
        </el-table-column>
        <el-table-column
          v-if="colKey === 'firstResponseAt'"
          label="首次响应时间"
          prop="firstResponseAt"
          width="170"
          sortable="custom"
        >
          <template #default="scope">{{ parseTime(scope.row.firstResponseAt) }}</template>
        </el-table-column>
        <el-table-column
          v-if="colKey === 'processedAt'"
          label="处理完成时间"
          prop="processedAt"
          width="170"
          sortable="custom"
        >
          <template #default="scope">{{ parseTime(scope.row.processedAt) }}</template>
        </el-table-column>
        <el-table-column
          v-if="colKey === 'affectedVersion'"
          label="影响版本"
          prop="affectedVersion"
          width="140"
          sortable="custom"
          show-overflow-tooltip
        >
          <template #default="scope">{{ scope.row.affectedVersion || '-' }}</template>
        </el-table-column>
        <el-table-column
          v-if="colKey === 'plannedFixVersion'"
          label="计划修复版本"
          prop="plannedFixVersion"
          width="140"
          sortable="custom"
          show-overflow-tooltip
        />
        <el-table-column
          v-if="colKey === 'fixedVersion'"
          label="实际修复版本"
          prop="fixedVersion"
          width="140"
          sortable="custom"
          show-overflow-tooltip
        />
        <el-table-column
          v-if="colKey === 'releasedVersion'"
          label="实际发版版本"
          prop="releasedVersion"
          width="140"
          sortable="custom"
          show-overflow-tooltip
        />
        <el-table-column
          v-if="colKey === 'createTime'"
          label="创建时间"
          prop="createTime"
          width="170"
          sortable="custom"
        >
          <template #default="scope">{{ parseTime(scope.row.createTime) }}</template>
        </el-table-column>
        </template>
        <!-- 操作列：PC 平铺 4 个圆按钮 + 更多下拉（240px）；手机模式全部收进单个三点按钮（窄屏 240px 挤不下） -->
        <el-table-column label="操作" :align="isMobile ? 'center' : 'center'" :width="isMobile ? 60 : 240" fixed="right">
          <template #default="scope">
            <!-- 手机模式：详情+编辑+指派+流转+原有更多项全部收进一个三点下拉 -->
            <el-dropdown v-if="isMobile" trigger="click" placement="bottom-end">
              <el-button circle size="small" type="info" plain :icon="MoreFilled" title="操作" aria-label="操作" />
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item v-hasPermi="['ticket:ticket:query']" @click="openDetail(scope.row)">
                    <el-icon><View /></el-icon>
                    <span>详情</span>
                  </el-dropdown-item>
                  <el-dropdown-item v-hasPermi="['ticket:ticket:edit']" @click="handleUpdate(scope.row)">
                    <el-icon><Edit /></el-icon>
                    <span>编辑</span>
                  </el-dropdown-item>
                  <el-dropdown-item v-hasPermi="['ticket:ticket:assign']" @click="openAssign(scope.row)">
                    <el-icon><User /></el-icon>
                    <span>指派</span>
                  </el-dropdown-item>
                  <el-dropdown-item v-hasPermi="['ticket:ticket:status']" @click="openStatus(scope.row)">
                    <el-icon><SwitchButton /></el-icon>
                    <span>流转</span>
                  </el-dropdown-item>
                  <el-dropdown-item v-if="openTicketLogViewer" @click="openTicketLogViewer(scope.row)">
                    <el-icon><Search /></el-icon>
                    <span>日志</span>
                  </el-dropdown-item>
                  <el-dropdown-item v-if="resolveTicketDetailUrl(scope.row)" @click="openTicketLink(scope.row)">
                    <el-icon><Link /></el-icon>
                    <span>跳转</span>
                  </el-dropdown-item>
                  <el-dropdown-item v-if="canDeleteTicket" @click="handleDelete(scope.row)">
                    <el-icon><Delete /></el-icon>
                    <span>删除</span>
                  </el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
            <!-- PC 模式：详情/编辑/指派/流转平铺，低频项收进更多下拉 -->
            <div v-else class="ticket-row-actions">
              <el-button
                circle
                size="small"
                type="primary"
                :icon="View"
                title="详情"
                aria-label="详情"
                @click="openDetail(scope.row)"
                v-hasPermi="['ticket:ticket:query']"
              />
              <el-button
                circle
                size="small"
                type="primary"
                :icon="Edit"
                title="编辑"
                aria-label="编辑"
                @click="handleUpdate(scope.row)"
                v-hasPermi="['ticket:ticket:edit']"
              />
              <el-button
                circle
                size="small"
                type="warning"
                :icon="User"
                title="指派"
                aria-label="指派"
                @click="openAssign(scope.row)"
                v-hasPermi="['ticket:ticket:assign']"
              />
              <el-button
                circle
                size="small"
                type="success"
                :icon="SwitchButton"
                title="流转"
                aria-label="流转"
                @click="openStatus(scope.row)"
                v-hasPermi="['ticket:ticket:status']"
              />
              <el-dropdown trigger="click" placement="bottom-end">
                <el-button
                  circle
                  size="small"
                  type="info"
                  plain
                  :icon="MoreFilled"
                  title="更多"
                  aria-label="更多"
                />
                <template #dropdown>
                  <el-dropdown-menu>
                    <el-dropdown-item
                      v-if="openTicketLogViewer"
                      @click="openTicketLogViewer(scope.row)"
                    >
                      <el-icon><Search /></el-icon>
                      <span>日志</span>
                    </el-dropdown-item>
                    <el-dropdown-item
                      v-if="resolveTicketDetailUrl(scope.row)"
                      @click="openTicketLink(scope.row)"
                    >
                      <el-icon><Link /></el-icon>
                      <span>跳转</span>
                    </el-dropdown-item>
                    <el-dropdown-item v-if="canDeleteTicket" @click="handleDelete(scope.row)">
                      <el-icon><Delete /></el-icon>
                      <span>删除</span>
                    </el-dropdown-item>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>
            </div>
          </template>
        </el-table-column>
      </el-table>
      </div>

      <TicketColumnConfigDialog v-model="columnConfigOpen" />

      <!-- 筛选显示设置弹窗：统一勾选清单——勾选常驻显示、不勾选收纳进更多筛选折叠区 -->
      <el-dialog v-model="filterSettingsOpen" title="筛选显示设置" width="560px" append-to-body>
        <el-alert type="info" :closable="false" show-icon class="mb12 filter-settings-tip">
          <template #title>
            勾选的条件常驻显示在筛选栏，不勾选的收纳进「更多筛选」折叠区（展开时仍可见）。
            <br />
            至少保留一个筛选项，不能全部取消。
          </template>
        </el-alert>
        <el-checkbox-group v-model="filterSettingsForm.pinnedFilters" class="ticket-column-config">
          <el-checkbox v-for="item in moreFilterMeta" :key="item.key" :value="item.key">
            {{ item.label }}
          </el-checkbox>
        </el-checkbox-group>
        <el-divider />
        <el-checkbox v-model="filterSettingsForm.autoExpandMoreFilters" class="filter-settings-expand-option">
          首次进入页面时，默认筛选配置中有更多筛选条件则自动展开（当前默认收起，仅以数字提示）
        </el-checkbox>
        <template #footer>
          <el-button @click="filterSettingsOpen = false">取消</el-button>
          <el-button type="primary" @click="saveFilterSettings">确定</el-button>
        </template>
      </el-dialog>

      <el-dialog v-model="ticketExportDialogOpen" title="导出工单" width="580px" append-to-body>
        <el-alert
          :title="selectedTicketRows.length > 0 ? `已选择 ${selectedTicketRows.length} 个工单，将导出选中工单。` : '未选择工单，将按当前筛选条件导出全部匹配工单。'"
          type="info"
          :closable="false"
          show-icon
          class="mb12"
        />
        <el-checkbox-group v-model="ticketExportColumnKeys" class="ticket-column-config">
          <el-checkbox
            v-for="item in ticketExportColumnOptions"
            :key="item.key"
            :label="item.key"
          >
            {{ item.label }}
          </el-checkbox>
        </el-checkbox-group>
        <template #footer>
          <el-button @click="resetTicketExportColumns">恢复默认（全选）</el-button>
          <el-button @click="ticketExportDialogOpen = false">取消</el-button>
          <el-button type="primary" :loading="ticketExporting" @click="doExportTickets">导出</el-button>
        </template>
      </el-dialog>

      <el-dialog
        title="批量关联问题"
        v-model="issueBatchBindOpen"
        width="780px"
        append-to-body
        @closed="resetIssueBatchBindForm"
      >
        <el-alert
          type="info"
          :closable="false"
          show-icon
          :title="`当前页已选择 ${selectedTicketRows.length} 张工单，默认不会覆盖已有问题归属`"
          class="mb12"
        />
        <el-table :data="selectedTicketRows" max-height="220" border class="mb12">
          <el-table-column label="工单号" prop="ticketNo" width="190" show-overflow-tooltip />
          <el-table-column label="标题" prop="title" min-width="240" show-overflow-tooltip />
          <el-table-column label="当前问题" min-width="180" show-overflow-tooltip>
            <template #default="scope">{{ scope.row.issueNo || '未归因' }}</template>
          </el-table-column>
        </el-table>
        <el-form :model="issueBatchBindForm" label-width="120px">
          <el-form-item label="目标问题实例" required>
            <el-select
              v-model="issueBatchBindForm.issueId"
              filterable
              remote
              reserve-keyword
              clearable
              placeholder="输入问题编号或标题搜索"
              :remote-method="searchIssueBatchOptions"
              :loading="issueBatchBindOptionLoading"
              style="width: 100%"
              @focus="searchIssueBatchOptions('')"
            >
              <el-option
                v-for="item in issueBatchOptions"
                :key="item.issueId"
                :label="formatIssueBatchOption(item)"
                :value="item.issueId"
              />
            </el-select>
          </el-form-item>
          <el-form-item label="允许重新归因">
            <el-checkbox v-model="issueBatchBindForm.allowReassign">
              覆盖已归属其他问题实例的工单
            </el-checkbox>
          </el-form-item>
          <el-form-item label="归因说明">
            <el-input
              v-model="issueBatchBindForm.remark"
              type="textarea"
              :rows="3"
              maxlength="500"
              show-word-limit
              placeholder="可选，说明本次批量归因依据"
            />
          </el-form-item>
        </el-form>
        <template #footer>
          <el-button :disabled="issueBatchBindSubmitting" @click="issueBatchBindOpen = false">取消</el-button>
          <el-button
            type="primary"
            :loading="issueBatchBindSubmitting"
            :disabled="issueBatchBindSubmitting"
            @click="submitIssueBatchBind"
          >
            确认关联
          </el-button>
        </template>
      </el-dialog>

      <el-dialog title="版本批量维护" v-model="releaseBatchOpen" width="720px" append-to-body @closed="resetReleaseBatchForm">
        <el-alert
          type="info"
          :closable="false"
          show-icon
          :title="`已选择 ${selectedTicketRows.length} 张工单，空字段不会覆盖原值`"
          class="mb12"
        />
        <el-form ref="releaseBatchRef" :model="releaseBatchForm" label-width="120px">
          <el-row :gutter="16">
            <el-col :span="12">
              <el-form-item label="计划修复版本">
                <el-select v-model="releaseBatchForm.plannedFixVersionId" clearable filterable placeholder="请选择统一版本" style="width: 100%">
                  <el-option v-for="item in releaseVersionOptions" :key="item.value" :label="item.label" :value="item.value" />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item label="实际修复版本">
                <el-select v-model="releaseBatchForm.fixedVersionId" clearable filterable placeholder="请选择统一版本" style="width: 100%">
                  <el-option v-for="item in releaseVersionOptions" :key="item.value" :label="item.label" :value="item.value" />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item label="实际发版版本">
                <el-select v-model="releaseBatchForm.releasedVersionId" clearable filterable placeholder="请选择统一版本" style="width: 100%">
                  <el-option v-for="item in releaseVersionOptions" :key="item.value" :label="item.label" :value="item.value" />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item label="发版完成">
                <el-checkbox v-model="releaseBatchForm.markReleased">标记为已发版</el-checkbox>
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item label="发版时间">
                <el-date-picker
                  v-model="releaseBatchForm.releasedAt"
                  type="datetime"
                  value-format="YYYY-MM-DD HH:mm:ss"
                  format="YYYY-MM-DD HH:mm:ss"
                  placeholder="留空则使用当前时间"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item label="验证完成">
                <el-checkbox v-model="releaseBatchForm.markVerified">标记为已验证</el-checkbox>
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item label="验证时间">
                <el-date-picker
                  v-model="releaseBatchForm.verifiedAt"
                  type="datetime"
                  value-format="YYYY-MM-DD HH:mm:ss"
                  format="YYYY-MM-DD HH:mm:ss"
                  placeholder="留空则使用当前时间"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :span="24">
              <el-form-item label="维护说明">
                <el-input
                  v-model="releaseBatchForm.comment"
                  type="textarea"
                  :rows="3"
                  maxlength="500"
                  show-word-limit
                  placeholder="可选，写入发版/验证事件"
                />
              </el-form-item>
            </el-col>
          </el-row>
        </el-form>
        <template #footer>
          <el-button :disabled="releaseBatchSubmitting" @click="releaseBatchOpen = false"
            >取 消</el-button
          >
          <el-button
            type="primary"
            :loading="releaseBatchSubmitting"
            :disabled="releaseBatchSubmitting"
            @click="submitReleaseBatch"
          >
            确 定
          </el-button>
        </template>
      </el-dialog>

      <el-dialog title="版本统计" v-model="versionStatisticsOpen" width="1180px" append-to-body>
        <div class="version-statistics-toolbar">
          <el-input
            v-model="versionStatisticsQuery.versionKeyword"
            placeholder="版本关键字"
            clearable
            style="width: 220px"
            @keyup.enter="loadVersionStatistics"
          />
          <el-button
            type="primary"
            icon="Search"
            :loading="versionStatisticsLoading"
            @click="loadVersionStatistics"
          >
            查询
          </el-button>
        </div>
        <el-tabs v-model="versionStatisticsTab">
          <el-tab-pane label="发生版本" name="affected">
            <el-table
              v-loading="versionStatisticsLoading"
              :data="versionStatistics.affectedVersionRows || []"
              max-height="520"
            >
              <el-table-column label="版本" prop="version" min-width="140" show-overflow-tooltip />
              <el-table-column label="工单数" prop="ticketCount" width="90" align="right" />
              <el-table-column label="真实问题" prop="problemCount" width="90" align="right" />
              <el-table-column label="Issue数" prop="issueCount" width="90" align="right" />
              <el-table-column label="未处理" prop="unprocessedCount" width="90" align="right" />
              <el-table-column label="未关闭" prop="openBacklog" width="90" align="right" />
              <el-table-column label="Top模块" min-width="180" show-overflow-tooltip>
                <template #default="scope">{{ formatTopRows(scope.row.topModules) }}</template>
              </el-table-column>
              <el-table-column label="Top类型" min-width="180" show-overflow-tooltip>
                <template #default="scope">{{ formatTopRows(scope.row.topIssueTypes) }}</template>
              </el-table-column>
              <el-table-column label="Top根因" min-width="180" show-overflow-tooltip>
                <template #default="scope">{{ formatTopRows(scope.row.topRootCauses) }}</template>
              </el-table-column>
            </el-table>
          </el-tab-pane>
          <el-tab-pane label="修复/发版版本" name="fix">
            <el-table
              v-loading="versionStatisticsLoading"
              :data="versionStatistics.fixVersionRows || []"
              max-height="520"
            >
              <el-table-column label="版本" prop="version" min-width="140" show-overflow-tooltip />
              <el-table-column label="工单数" prop="ticketCount" width="90" align="right" />
              <el-table-column label="Issue数" prop="issueCount" width="90" align="right" />
              <el-table-column label="已发版" prop="releasedCount" width="90" align="right" />
              <el-table-column label="已验证" prop="verifiedCount" width="90" align="right" />
              <el-table-column label="未验证" prop="unverifiedCount" width="90" align="right" />
              <el-table-column label="关闭结果" min-width="190" show-overflow-tooltip>
                <template #default="scope">{{
                  formatTopRows(scope.row.resolutionCounts)
                }}</template>
              </el-table-column>
              <el-table-column label="解决方式" min-width="190" show-overflow-tooltip>
                <template #default="scope">{{
                  formatTopRows(scope.row.solutionTypeCounts)
                }}</template>
              </el-table-column>
              <el-table-column label="细分问题" min-width="190" show-overflow-tooltip>
                <template #default="scope">{{
                  formatTopRows(scope.row.topProblemPatterns)
                }}</template>
              </el-table-column>
            </el-table>
          </el-tab-pane>
        </el-tabs>
      </el-dialog>

      <div class="list-page__pager">
        <pagination
          v-show="total > 0"
          :total="total"
          v-model:page="queryParams.pageNum"
          v-model:limit="queryParams.pageSize"
          @pagination="getList"
        />
      </div>
    </template>

    <el-dialog :title="title" v-model="open" width="980px" append-to-body @closed="reset">
      <el-form ref="ticketRef" :model="form" :rules="rules" label-width="100px">
        <el-row :gutter="16">
          <el-col :span="24">
            <el-form-item label="标题" prop="title">
              <el-input v-model="form.title" placeholder="请输入工单标题" maxlength="500" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="工单号" prop="ticketNo">
              <el-input v-model="form.ticketNo" placeholder="请输入外部系统工单号" maxlength="64" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="所属项目" prop="projectId">
              <el-select v-model="form.projectId" placeholder="请选择项目" filterable clearable>
                <el-option
                  v-for="item in projectOptions"
                  :key="item.projectId"
                  :label="item.projectName"
                  :value="String(item.projectId)"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="所属模块" prop="moduleId">
              <el-select
                v-model="formModuleValue"
                placeholder="请选择或输入模块"
                filterable
                clearable
                :disabled="!form.projectId"
                @change="handleModuleChange"
              >
                <el-option
                  v-for="item in formModuleOptions"
                  :key="item.moduleId"
                  :label="item.moduleName"
                  :value="String(item.moduleId)"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="发生版本" prop="affectedVersionId">
              <el-select
                v-model="form.affectedVersionId"
                placeholder="请选择版本"
                filterable
                clearable
                :disabled="!form.projectId"
                style="width: 100%"
              >
                <el-option
                  v-for="item in formVersionOptions"
                  :key="item.value"
                  :label="item.label"
                  :value="item.value"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="计划修复版本" prop="plannedFixVersionId">
              <el-select v-model="form.plannedFixVersionId" clearable filterable placeholder="请选择版本" style="width: 100%" :disabled="!form.projectId">
                <el-option v-for="item in formVersionOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="实际修复版本" prop="fixedVersionId">
              <el-select v-model="form.fixedVersionId" clearable filterable placeholder="请选择版本" style="width: 100%" :disabled="!form.projectId">
                <el-option v-for="item in formVersionOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="实际发版版本" prop="releasedVersionId">
              <el-select v-model="form.releasedVersionId" clearable filterable placeholder="请选择版本" style="width: 100%" :disabled="!form.projectId">
                <el-option v-for="item in formVersionOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-divider content-position="left">角色分工</el-divider>
          </el-col>
          <el-col :span="12">
            <el-form-item label="1线人员" prop="firstLineAssigneeId">
              <UserSelect
                v-model="form.firstLineAssigneeId"
                :initial-option="firstLineAssigneeOption"
                :raw-label="form.firstLineAssigneeName"
                @change="handleFirstLineAssigneeChange"
              />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="内部负责人" prop="internalOwnerId">
              <UserSelect
                v-model="form.internalOwnerId"
                :initial-option="internalOwnerOption"
                :raw-label="form.internalOwnerName"
                @change="handleInternalOwnerChange"
              />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="对方优先级" prop="customerPriority">
              <el-select v-model="form.customerPriority" placeholder="请选择">
                <el-option
                  v-for="item in priorityOptions"
                  :key="item.value"
                  :label="item.label"
                  :value="item.value"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="内部优先级" prop="internalPriority">
              <el-select v-model="form.internalPriority" placeholder="请选择">
                <el-option
                  v-for="item in priorityOptions"
                  :key="item.value"
                  :label="item.label"
                  :value="item.value"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="来源" prop="source">
              <el-select v-model="form.source" placeholder="请选择" clearable>
                <el-option
                  v-for="item in sourceOptions"
                  :key="item.value"
                  :label="item.label"
                  :value="item.value"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="严重等级" prop="severity">
              <el-select v-model="form.severity" placeholder="请选择" clearable>
                <el-option
                  v-for="item in severityOptions"
                  :key="item.value"
                  :label="item.label"
                  :value="item.value"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="工单类型" prop="issueTypeId">
              <el-select
                v-model="form.issueTypeId"
                placeholder="请选择工单类型"
                clearable
                filterable
                @change="handleIssueTypeChange"
              >
                <el-option
                  v-for="item in issueTypeOptions"
                  :key="item.value"
                  :label="item.label"
                  :value="item.value"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="是否问题" prop="isProblem">
              <el-select v-model="form.isProblem" placeholder="请选择" clearable>
                <el-option label="真实问题" :value="true" />
                <el-option label="非问题" :value="false" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="标签" prop="tagText">
              <el-input v-model="tagText" placeholder="逗号分隔，如支付,超时" />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item label="描述" prop="description">
              <el-input
                v-model="form.description"
                type="textarea"
                :rows="5"
                placeholder="请输入问题现象和上下文"
              />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="根因分类">
              <el-select
                v-model="form.rootCauseType"
                placeholder="请选择根因分类"
                clearable
                filterable
              >
                <el-option
                  v-for="item in rootCauseTypeOptions"
                  :key="item.value"
                  :label="item.label"
                  :value="item.value"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="解决方式">
              <el-select
                v-model="form.solutionType"
                placeholder="请选择解决方式"
                clearable
                filterable
              >
                <el-option
                  v-for="item in solutionTypeOptions"
                  :key="item.value"
                  :label="item.label"
                  :value="item.value"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="细分问题">
              <el-select
                v-model="form.problemPatternCode"
                placeholder="请选择细分问题"
                clearable
                filterable
                @change="handleProblemPatternChange"
              >
                <el-option
                  v-for="item in problemPatternOptions"
                  :key="item.value"
                  :label="item.label"
                  :value="item.value"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="细分确认">
              <el-switch
                v-model="form.problemPatternVerified"
                inline-prompt
                active-text="已确认"
                inactive-text="待确认"
              />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="根因">
              <el-input
                v-model="form.rootCause"
                type="textarea"
                :rows="3"
                placeholder="最终根因，可后续RCA同步"
              />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="解决方案">
              <el-input
                v-model="form.solution"
                type="textarea"
                :rows="3"
                placeholder="最终解决方案，可后续RCA同步"
              />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-divider content-position="left">自动化</el-divider>
          </el-col>
          <el-col :span="12">
            <el-form-item label="创建后拉日志">
              <el-switch
                v-model="form.needLogPull"
                inline-prompt
                active-text="是"
                inactive-text="否"
              />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="手动自动翻译">
              <el-switch
                v-model="form.autoTranslate"
                inline-prompt
                active-text="是"
                inactive-text="否"
              />
            </el-form-item>
          </el-col>
          <template v-if="form.needLogPull">
            <LogPullConfigFields
              v-model="form.logPullConfig"
              :field-prefix="'logPullConfig'"
              :vendor-options="vendorOptions"
              :provider-options="providerOptions"
              :data-type-options="logPullDataTypeOptions"
              :storage-mode-options="logPullStorageModeOptions"
            />
            <LogPullNotifyConfigFields
              v-model="form.logPullConfig.notifyConfig"
              :field-prefix="'logPullConfig.notifyConfig'"
              :push-options="pushOptions"
            />
          </template>
        </el-row>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button
            type="primary"
            :loading="formSubmitting"
            :disabled="formSubmitting"
            @click="submitForm"
            >确 定</el-button
          >
          <el-button :disabled="formSubmitting" @click="cancel">取 消</el-button>
        </div>
      </template>
    </el-dialog>

    <el-dialog title="指派工单" v-model="assignOpen" width="520px" append-to-body>
      <el-form ref="assignRef" :model="assignForm" :rules="assignRules" label-width="100px">
        <el-form-item label="处理人ID" prop="toUserId">
          <UserSelect
            v-model="assignForm.toUserId"
            :initial-option="currentAssigneeOption"
            @change="handleAssigneeChange"
          />
        </el-form-item>
        <el-form-item label="处理人名称" prop="toUserName">
          <el-input
            v-model="assignForm.toUserName"
            placeholder="选择用户后自动填充，也可手动调整"
          />
        </el-form-item>
        <el-form-item label="指派原因">
          <el-input
            v-model="assignForm.reason"
            type="textarea"
            :rows="3"
            placeholder="请输入指派原因"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button type="primary" @click="submitAssign">确 定</el-button>
        <el-button @click="assignOpen = false">取 消</el-button>
      </template>
    </el-dialog>

    <el-dialog title="状态流转" v-model="statusOpen" width="640px" append-to-body>
      <el-form ref="statusRef" :model="statusForm" :rules="statusRules" label-width="100px">
        <el-form-item label="目标状态" prop="toStatus">
          <el-select v-model="statusForm.toStatus" placeholder="请选择目标状态">
            <el-option
              v-for="item in statusTransitionOptions"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="是否问题">
          <el-select v-model="statusForm.isProblem" placeholder="请选择" clearable>
            <el-option label="真实问题" :value="true" />
            <el-option label="非问题" :value="false" />
          </el-select>
        </el-form-item>
        <el-form-item label="根因分类">
          <el-select
            v-model="statusForm.rootCauseType"
            placeholder="请选择根因分类"
            clearable
            filterable
          >
            <el-option
              v-for="item in rootCauseTypeOptions"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="解决方式">
          <el-select
            v-model="statusForm.solutionType"
            placeholder="请选择解决方式"
            clearable
            filterable
          >
            <el-option
              v-for="item in solutionTypeOptions"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="关闭结果">
          <el-select
            v-model="statusForm.resolutionCode"
            placeholder="关闭时请选择结果"
            clearable
            filterable
            @change="handleResolutionChange"
          >
            <el-option
              v-for="item in resolutionOptions"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="细分问题">
          <el-select
            v-model="statusForm.problemPatternCode"
            placeholder="请选择细分问题"
            clearable
            filterable
            @change="handleStatusProblemPatternChange"
          >
            <el-option
              v-for="item in problemPatternOptions"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="细分确认">
          <el-switch
            v-model="statusForm.problemPatternVerified"
            inline-prompt
            active-text="已确认"
            inactive-text="待确认"
          />
        </el-form-item>
        <el-form-item label="说明">
          <el-input
            v-model="statusForm.comment"
            type="textarea"
            :rows="3"
            placeholder="请输入状态流转说明"
          />
        </el-form-item>
        <el-form-item label="根因">
          <el-input
            v-model="statusForm.rootCause"
            type="textarea"
            :rows="2"
            placeholder="关闭/解决时建议填写"
          />
        </el-form-item>
        <el-form-item label="解决方案">
          <el-input
            v-model="statusForm.solution"
            type="textarea"
            :rows="2"
            placeholder="关闭/解决时建议填写"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button type="primary" @click="submitStatus">确 定</el-button>
        <el-button @click="statusOpen = false">取 消</el-button>
      </template>
    </el-dialog>

    <el-dialog title="导入工单数据" v-model="importOpen" width="720px" append-to-body>
      <el-alert
        title="支持飞书多维表格导出的 xlsx。工单号重复时会跳过，并在导入结果中列出未导入的重复工单号。"
        type="info"
        show-icon
        class="mb16"
      />
      <el-upload
        ref="uploadRef"
        drag
        action="#"
        accept=".xlsx"
        :limit="1"
        :auto-upload="false"
        :http-request="handleImportRequest"
      >
        <el-icon class="el-icon--upload"><UploadFilled /></el-icon>
        <div class="el-upload__text">将 Excel 拖到此处，或 <em>点击选择</em></div>
      </el-upload>
      <div v-if="importResult" class="import-result">
        <el-descriptions :column="3" border class="ticket-summary-descriptions">
          <el-descriptions-item label="读取行数">{{ importResult.totalRows }}</el-descriptions-item>
          <el-descriptions-item label="导入成功">{{
            importResult.importedCount
          }}</el-descriptions-item>
          <el-descriptions-item label="已向量化">{{
            importResult.embeddingCount
          }}</el-descriptions-item>
          <el-descriptions-item label="重复跳过">{{
            importResult.duplicateCount
          }}</el-descriptions-item>
          <el-descriptions-item label="失败行">{{ importResult.failedCount }}</el-descriptions-item>
        </el-descriptions>
        <div v-if="importResult.duplicateTicketNos?.length" class="mt12">
          <div class="result-title">重复未导入工单号</div>
          <el-tag
            v-for="item in importResult.duplicateTicketNos"
            :key="item"
            class="mr8 mb8"
            type="warning"
          >
            {{ item }}
          </el-tag>
        </div>
        <el-table
          v-if="importResult.failedRows?.length"
          :data="importResult.failedRows"
          class="mt12"
        >
          <el-table-column label="行号" prop="row" width="90" />
          <el-table-column label="失败原因" prop="reason" />
        </el-table>
      </div>
      <template #footer>
        <el-button type="primary" :loading="importing" @click="submitImport">开始导入</el-button>
        <el-button @click="importOpen = false">关 闭</el-button>
      </template>
    </el-dialog>

    <TicketDetailWithList
      v-model:open="detailOpen"
      :ticket-id="currentTicketId"
      @changed="getList"
      @closed="handleDetailClosed"
    />

    <TicketIssueDetailDrawer
      ref="issueDrawerRef"
      v-model="issueDrawerOpen"
      v-model:issue-id="currentIssueId"
      @changed="getList"
    />
  </div>
</template>

<script setup name="TicketIndex">
  import TicketIssueDetailDrawer from '@/views/ticket/components/TicketIssueDetailDrawer.vue';
  import { saveAs } from 'file-saver';
  import LogPullConfigFields from '@/components/ticket/LogPullConfigFields.vue';
  import LogPullNotifyConfigFields from '@/components/ticket/LogPullNotifyConfigFields.vue';
  import {
    addTicket,
    assignTicket,
    batchBindTicketIssues,
    batchUpdateTicketRelease,
    changeTicketStatus,
    delTicket,
    downloadTicketImportTemplate,
    exportTickets,
    getTicketEditDetail,
    getTicketVersionStatistics,
    importTicketExcel,
    listTicketIssues,
    updateTicket,
  } from '@/api/ticket/ticket';
  import { excludeTicketsFromStatistics, includeTicketsInStatistics } from '@/api/ticket/ticket';
  import { generateTicketStatusSummary, generateTicketStatusSummaryByQuery } from '@/api/ticket/ticket';
  import {
    getLogPullStatusTagType,
    getOptionLabel,
    logPullDataTypeOptions,
    logPullStatusOptions,
    logPullStorageModeOptions,
    priorityOptions,
    ticketProcessStatusOptions,
    severityOptions,
    sourceOptions,
  } from './constants';
  import {
    buildCleanLogPullConfig,
    createDefaultLogPullForm,
    getOptionalLogPullTimeRangeError,
    hasLogPullTimeRange,
    normalizeLogPullNotifyConfig,
  } from './logPull.shared';
  import UserSelect from './components/UserSelect.vue';
  import TicketDetailWithList from './components/TicketDetailWithList.vue';
  import TicketColumnConfigDialog from './components/TicketColumnConfigDialog.vue';
  import { ArrowDown, Delete, Edit, Link, MoreFilled, Search, SwitchButton, User, View } from '@element-plus/icons-vue';
  import { ElMessageBox } from 'element-plus';
  import { useRoute, useRouter } from 'vue-router';
  import { useWorkflow } from './hooks/useWorkflow';
  import { useOptions } from './hooks/useOptions';
  import { useLogViewer } from './hooks/useLogViewer';
  import { useTicketList } from './hooks/useTicketList';
  import { useIsMobile } from './hooks/useIsMobile';

  const { proxy } = getCurrentInstance();
  const route = useRoute();
  const router = useRouter();

  // 手机模式判定（列表页在 Layout 内也可用，hooks 自判窗口宽度与全局 device 状态口径一致）
  const { isMobile } = useIsMobile();

  // standaloneDetailMode 必须在 useTicketList 之前定义
  const standaloneDetailMode = computed(() => route.name === 'TicketDetail');

  // 列表查询 + 列配置 + 外部链接 已提取到 hooks/useTicketList.js
  const {
    loading,
    showSearch,
    showMoreSearchFilters,
    ticketList,
    total,
    naturalKeyword,
    submitTimeRange,
    processedTimeRange,
    queryParams,
    queryCurrentAssigneeOption,
    queryFirstLineAssigneeOption,
    queryInternalOwnerOption,
    columnConfigOpen,
    ticketExportColumnOptions,
    loadTicketColumnConfig,
    isTicketColumnVisible,
    orderedVisibleColumnKeys,
    loadTicketFilterConfig,
    saveTicketFilterConfig,
    suppressProjectLinkage,
    pinnedFilters,
    autoExpandMoreFilters,
    getList,
    handleTicketSortChange,
    resolveTicketDetailUrl,
    openTicketLink,
    openSystemTicketDetail,
    handleQuery,
    handleSearch,
    resetQuery,
    handleNaturalSearch,
    buildTicketListQueryParams,
    handleQueryCurrentAssigneeChange,
    handleQueryFirstLineAssigneeChange,
    handleQueryInternalOwnerChange,
    toElementSortOrder,
  } = useTicketList(proxy, standaloneDetailMode, router);
  // 表格按"列设置"配置的顺序渲染的显示列 key 列表（顺序与显隐同时生效）
  const visibleColumnsInOrder = computed(() => orderedVisibleColumnKeys());
  // 选项数据 + 格式化函数 已提取到 hooks/useOptions.js
  const {
    projectOptions,
    formModuleOptions,
    formVersionOptions,
    queryModuleOptions,
    queryModuleCodeOptions,
    moduleProjectMap,
    issueTypeOptions,
    rootCauseTypeOptions,
    solutionTypeOptions,
    resolutionOptions,
    problemPatternOptions,
    providerOptions,
    vendorOptions,
    pushOptions,
    loadVendorOptions,
    loadProviderOptions,
    loadPushOptions,
    loadProjectOptions,
    normalizeQueryList,
    loadQueryModuleOptions,
    loadFormModuleOptions,
    loadFormVersionOptions,
    getStatOptionLabel,
    formatStatOption,
    formatProblemFlag,
    formatIssueType,
    formatResolution,
    formatProblemPattern,
    loadStatClassificationOptions,
  } = useOptions();
  // 列选项 / 显示列 / 列顺序 状态在 hooks/useTicketColumnsState.js 维护，页面经 useTicketList 透出；
  // providerOptions / vendorOptions / pushOptions 已通过 useOptions() 提供（Agent 选项由公共 AgentSelect 组件自取）
  // 已提取到 hooks/useWorkflow.js — workflowConfig / ticketStatusOptions / statusTransitionOptions / getStatusTagType / loadWorkflowConfig
  const currentTicketStatus = ref('');
  const canDeleteTicket = computed(() => proxy.$auth.hasPermi('ticket:ticket:remove'));
  // 问题实例详情打开权限：控制问题标题列是否渲染为可点击链接
  const canOpenIssueDetail = computed(() => proxy.$auth.hasPermi('ticket:issue:query'));
  // 问题实例详情抽屉：就地打开，不跳路由，关闭后保持列表筛选/分页状态
  const issueDrawerOpen = ref(false);
  const currentIssueId = ref('');
  const issueDrawerRef = ref(null);

  // === 更多筛选区外显设置（齿轮弹窗） ===
  // 弹窗可见性；pinnedFilters/autoExpandMoreFilters 状态本体在 useTicketList 中维护
  const filterSettingsOpen = ref(false);
  // 弹窗内的临时勾选副本（确认时才写回，取消不生效）
  const filterSettingsForm = ref({ pinnedFilters: [], autoExpandMoreFilters: false });

  /** 未配置外显设置时的默认常驻条件（关键字、状态、外部工单号） */
  const DEFAULT_PINNED_FILTERS = ['keyword', 'statuses', 'ticketNo'];

  /**
   * 筛选条件元数据（设置弹窗/徽标/可见性的单一来源）：
   * 所有条件统一一套外显逻辑——pinnedFilters 勾选则常驻显示，未勾选收纳进
   * "更多筛选"折叠区（展开时全部可见；收起时仅 pinned 条件可见）。
   * processedTime/submitTime 无独立查询参数（值在 *TimeRange ref），取值走专用函数。
   */
  const MORE_FILTER_META = [
    { key: 'keyword', label: '关键字', value: () => queryParams.value.keyword },
    { key: 'naturalKeyword', label: '自然语言', value: () => naturalKeyword.value },
    { key: 'statuses', label: '状态', value: () => queryParams.value.statuses },
    { key: 'ticketNo', label: '外部工单号', value: () => queryParams.value.ticketNo },
    { key: 'processStatuses', label: '日志/AI进度', value: () => queryParams.value.processStatuses },
    { key: 'processingConclusionStatus', label: '处理结论', value: () => queryParams.value.processingConclusionStatus },
    { key: 'submitTime', label: '提交时间', value: () => submitTimeRange.value },
    { key: 'processedTime', label: '处理时间', prop: 'processedTimeRange', value: () => processedTimeRange.value },
    { key: 'projectIds', label: '项目', prop: 'projectIds', value: () => queryParams.value.projectIds },
    { key: 'moduleIds', label: '模块', prop: 'moduleIds', value: () => queryParams.value.moduleIds },
    { key: 'moduleCodes', label: '模块Code', prop: 'moduleCodes', value: () => queryParams.value.moduleCodes },
    { key: 'issueTypeIds', label: '工单类型', prop: 'issueTypeIds', value: () => queryParams.value.issueTypeIds },
    { key: 'rootCauseTypes', label: '根因分类', prop: 'rootCauseTypes', value: () => queryParams.value.rootCauseTypes },
    { key: 'solutionTypes', label: '解决方式', prop: 'solutionTypes', value: () => queryParams.value.solutionTypes },
    { key: 'resolutionCodes', label: '关闭结果', prop: 'resolutionCodes', value: () => queryParams.value.resolutionCodes },
    { key: 'problemPatternCodes', label: '细分问题', prop: 'problemPatternCodes', value: () => queryParams.value.problemPatternCodes },
    { key: 'isProblems', label: '是否问题', prop: 'isProblems', value: () => queryParams.value.isProblems },
    { key: 'internalPriorities', label: '内部优先级', prop: 'internalPriorities', value: () => queryParams.value.internalPriorities },
    { key: 'currentAssigneeIds', label: '当前处理人', prop: 'currentAssigneeIds', value: () => queryParams.value.currentAssigneeIds },
    { key: 'firstLineAssigneeIds', label: '1线人员', prop: 'firstLineAssigneeIds', value: () => queryParams.value.firstLineAssigneeIds },
    { key: 'internalOwnerIds', label: '内部负责人', prop: 'internalOwnerIds', value: () => queryParams.value.internalOwnerIds },
  ];
  // 模板弹窗渲染用的条件清单（与 MORE_FILTER_META 同源，避免模板直接读大写常量）
  const moreFilterMeta = MORE_FILTER_META;

  /**
   * 打开外显设置弹窗：未配置过外显时按默认三项（关键字/状态/外部工单号）初始化；
   * 旧配置为空数组视为"用户未设置"（同样走默认三项），避免历史空配置导致全部隐藏。
   */
  function openFilterSettings() {
    filterSettingsForm.value = {
      pinnedFilters: pinnedFilters.value.length
        ? [...pinnedFilters.value]
        : [...DEFAULT_PINNED_FILTERS],
      autoExpandMoreFilters: autoExpandMoreFilters.value === true,
    };
    filterSettingsOpen.value = true;
  }

  /**
   * 确认外显设置：至少保留一个筛选项可见（常显勾选 + 折叠区外显勾选合计），
   * 校验通过后写回状态并随默认筛选配置一起持久化。
   */
  function saveFilterSettings() {
    const visibleCount = filterSettingsForm.value.pinnedFilters.length;
    if (visibleCount === 0) {
      proxy.$modal.msgWarning('至少保留一个筛选项，不能全部取消');
      return;
    }
    pinnedFilters.value = [...filterSettingsForm.value.pinnedFilters];
    autoExpandMoreFilters.value = filterSettingsForm.value.autoExpandMoreFilters === true;
    filterSettingsOpen.value = false;
    saveTicketFilterConfig().catch(() => {
      proxy.$modal.msgError('筛选外显设置保存失败');
    });
  }

  /**
   * 判断某个筛选条件当前是否可见：
   * 手机模式固定精简口径——仅"关键字"外显（其余条件全部归入更多筛选折叠区，
   * 展开更多后仍可操作，值不丢），且忽略 pinnedFilters（PC 外显配置在窄屏会爆宽度，
   * 配置值原样保留不清空，切回 PC 恢复生效）；
   * PC 模式：更多筛选区展开时全部可见；收起时仅"常驻外显"（pinnedFilters 勾选的）条件可见。
   * pinnedFilters 为空（用户未设置过外显）时回退默认三项（关键字/状态/外部工单号）。
   * @param {string} key 条件键（MORE_FILTER_META.key）
   * @returns {boolean} 是否可见
   */
  function isMoreFilterVisible(key) {
    if (isMobile.value) {
      return key === 'keyword';
    }
    const pinned = pinnedFilters.value.length ? pinnedFilters.value : DEFAULT_PINNED_FILTERS;
    return showMoreSearchFilters.value || pinned.includes(key);
  }

  /**
   * 判断单个条件值是否"有值"（参与徽标计数）：
   * 数组需含非空元素（时间范围清空后残留 ['',''] 不算有值），字符串需非空白；
   * 其余按真值判断。
   * @param {*} value 条件当前值
   * @returns {boolean} 是否有值
   */
  function isFilterValueActive(value) {
    if (Array.isArray(value)) {
      return value.some((item) => item !== undefined && item !== null && String(item).trim() !== '');
    }
    if (typeof value === 'string') {
      return value.trim() !== '';
    }
    return !!value;
  }

  // 收起状态下"被折叠隐藏且生效"的条件数（展开按钮徽标；展开时徽标隐藏）。
  // 只统计当前不可见的条件：已外显（pinned）的条件不计入，
  // 无隐藏生效条件时不显示数字。
  const moreFilterActiveCount = computed(() =>
    MORE_FILTER_META.filter((item) => {
      if (isMoreFilterVisible(item.key)) {
        return false;
      }
      return isFilterValueActive(item.value());
    }).length
  );

  // 全部生效过滤条件总数（搜索开关徽标）：含外显与折叠的所有条件，
  // 搜索区收起时用户靠这个数字感知当前列表带了几个过滤项。
  const activeFilterCount = computed(() =>
    MORE_FILTER_META.filter((item) => isFilterValueActive(item.value())).length
  );

  /**
   * 就地打开问题实例详情抽屉。
   * @param {string|number} issueId 问题实例ID（雪花ID以字符串透传，不做 Number() 转换）
   */
  function openIssueDetailDrawer(issueId) {
    const resolvedIssueId = String(issueId || '').trim();
    if (!/^\d+$/.test(resolvedIssueId) || resolvedIssueId === '0') {
      proxy.$modal.msgWarning('问题实例ID无效');
      return;
    }
    currentIssueId.value = resolvedIssueId;
    issueDrawerOpen.value = true;
    issueDrawerRef.value?.open(resolvedIssueId);
  }
  const { ticketStatusOptions, statusTransitionOptions, getStatusTagType, loadWorkflowConfig } =
    useWorkflow(currentTicketStatus);

  const open = ref(false);
  const formSubmitting = ref(false);
  const assignOpen = ref(false);
  const statusOpen = ref(false);
  const importOpen = ref(false);
  const importing = ref(false);
  const detailOpen = ref(false);
  const title = ref('');
  const currentTicketId = ref();
  const currentAssigneeOption = ref(null);
  const firstLineAssigneeOption = ref(null);
  const internalOwnerOption = ref(null);
  const formModuleValue = ref('');
  const tagText = ref('');
  const selectedTicketRows = ref([]);
  const ticketExportDialogOpen = ref(false);
  const ticketExporting = ref(false);
  const ticketExportColumnKeys = ref([]);
  const { openTicketLogViewer } = useLogViewer(proxy, currentTicketId);
  const releaseBatchOpen = ref(false);
  const releaseBatchSubmitting = ref(false);
  const issueBatchBindOpen = ref(false);
  const issueBatchBindSubmitting = ref(false);
  const issueBatchBindOptionLoading = ref(false);
  const issueBatchOptions = ref([]);
  const issueBatchBindForm = ref(createDefaultIssueBatchBindForm());
  const releaseBatchForm = ref(createDefaultReleaseBatchForm());
  const releaseVersionOptions = ref([]);
  const versionStatisticsOpen = ref(false);
  const versionStatisticsLoading = ref(false);
  const versionStatisticsTab = ref('affected');
  const versionStatistics = ref({
    total: 0,
    affectedVersionRows: [],
    fixVersionRows: [],
  });
  const versionStatisticsQuery = ref({
    versionKeyword: '',
    topLimit: 5,
    versionLimit: 50,
  });
  const importResult = ref(null);
  let suppressProjectWatcher = false;
  const standaloneRouteTicketId = computed(() => {
    const ticketId = Number(route.params.ticketId);
    return Number.isFinite(ticketId) && ticketId > 0 ? ticketId : undefined;
  });

  /**
   * 获取工单自动化日志拉取配置，兼容新旧 extraData 命名。
   * @param {object} ticketData 工单详情数据
   * @returns {object} 日志拉取配置对象
   */

  /**
   * 根据 Provider 编码获取 Provider 配置。
   * @param {string} providerCode Provider 编码
   * @returns {object | undefined} Provider 配置
   */

  /**
   * 按 Provider 绑定关系自动补齐 AI 分析表单 Agent。
   * @param {string} providerCode Provider 编码
   * @returns {void}
   */

  /**
   * 处理 AI 分析 Provider 变更，自动带入 Provider 绑定的 Agent。
   * @param {string} providerCode Provider 编码
   * @returns {void}
   */

  /**
   * 解析本次 AI 分析的默认追加提示词编码。
   * @returns {Array<string>} 追加提示词编码列表
   */

  // ticketExportColumnOptions（含表格显示列之外的 URL 导出项）已通过 useTicketList() 提供

  function resetTicketExportColumns() {
    ticketExportColumnKeys.value = ticketExportColumnOptions.map((item) => item.key);
  }

  function openTicketExportDialog() {
    resetTicketExportColumns();
    ticketExportDialogOpen.value = true;
  }

  async function doExportTickets() {
    ticketExporting.value = true;
    try {
      const selectedIds = selectedTicketRows.value
        .map((row) => row.ticketId || row.ticket_id)
        .filter((ticketId) => ticketId !== undefined && ticketId !== null && ticketId !== '')
        .map((ticketId) => String(ticketId));
      // 自然语言搜索场景：没有选中时，优先按当前页面可见的工单 ID 导出。
      let exportIds = selectedIds;
      if (!exportIds.length && naturalKeyword.value) {
        exportIds = ticketList.value
          .map((row) => row.ticketId || row.ticket_id)
          .filter((ticketId) => ticketId !== undefined && ticketId !== null && ticketId !== '')
          .map((ticketId) => String(ticketId));
      }
      const payload = {
        selectedTicketIds: exportIds,
        columns: ticketExportColumnKeys.value || [],
      };
      if (!exportIds.length) {
        payload.query = buildTicketListQueryParams();
      }
      const response = await exportTickets(payload);
      // request.js 对 Blob 响应会直接返回 Blob，不再是 Axios response。
      const blob = response instanceof Blob
        ? response
        : new Blob([response], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
      // 后端异常响应在 Blob 请求下也会被封装成 Blob，需要先解析 JSON 错误再下载。
      if (blob.type === 'application/json' || blob.type.startsWith('text/')) {
        const errorBody = JSON.parse(await blob.text());
        throw new Error(errorBody.msg || '导出失败');
      }
      const filename = '工单列表导出.xlsx';
      saveAs(blob, filename);
      proxy.$modal.msgSuccess('导出成功');
      ticketExportDialogOpen.value = false;
    } catch (error) {
      const msg = error?.response?.data?.msg || error?.message || '导出失败';
      proxy.$modal.msgError(msg);
    } finally {
      ticketExporting.value = false;
    }
  }

  function createDefaultTicketForm() {
    return {
      ticketId: undefined,
      ticketNo: undefined,
      ticketUrl: '',
      title: undefined,
      description: undefined,
      projectId: undefined,
      moduleId: undefined,
      moduleName: '',
      affectedVersionId: undefined,
      plannedFixVersionId: undefined,
      fixedVersionId: undefined,
      releasedVersionId: undefined,
      firstLineAssigneeId: undefined,
      firstLineAssigneeName: '',
      internalOwnerId: undefined,
      internalOwnerName: '',
      customerPriority: 'P3',
      internalPriority: 'P3',
      severity: undefined,
      source: undefined,
      categoryName: undefined,
      issueTypeId: '',
      issueTypeName: '',
      isProblem: undefined,
      rootCauseType: '',
      solutionType: '',
      resolutionCode: '',
      resolutionName: '',
      problemPatternCode: '',
      problemPatternName: '',
      problemPatternVerified: false,
      rootCause: undefined,
      solution: undefined,
      needLogPull: false,
      autoTranslate: false,
      logPullConfig: createDefaultLogPullForm(),
    };
  }

  function createDefaultIssueBatchBindForm() {
    return {
      issueId: undefined,
      allowReassign: false,
      remark: '',
    };
  }

  function formatIssueBatchOption(item) {
    return [item.issueNo || item.issueId, item.title, item.status ? `【${item.status}】` : '']
      .filter(Boolean)
      .join(' ');
  }

  function searchIssueBatchOptions(keyword) {
    const text = String(keyword || '').trim();
    if (!text) {
      return Promise.resolve(issueBatchOptions.value);
    }
    issueBatchBindOptionLoading.value = true;
    return listTicketIssues({ keyword: text, pageNum: 1, pageSize: 20 })
      .then((response) => {
        issueBatchOptions.value = response.rows || response.data || [];
        return issueBatchOptions.value;
      })
      .finally(() => {
        issueBatchBindOptionLoading.value = false;
      });
  }

  function openIssueBatchBindDialog() {
    if (!selectedTicketRows.value.length) {
      proxy.$modal.msgWarning('请先选择需要关联的工单');
      return;
    }
    issueBatchBindForm.value = createDefaultIssueBatchBindForm();
    issueBatchOptions.value = [];
    issueBatchBindOpen.value = true;
  }

  /**
   * 批量统计排除/恢复工单。
   * 排除后工单仍在列表正常流转，只是不再计入工单统计；
   * 工单ID以字符串传递，避免 BIGINT 超出 JS 安全整数范围丢失精度。
   * @param {boolean} excluded true=统计排除，false=恢复统计
   */
  function handleBatchStatisticsExclude(excluded) {
    const rows = selectedTicketRows.value || [];
    if (!rows.length) {
      proxy.$modal.msgWarning(excluded ? '请先选择需要统计排除的工单' : '请先选择需要恢复统计的工单');
      return;
    }
    const ticketIds = rows.map((item) => String(item.ticketId ?? item.ticket_id ?? '')).filter(Boolean);
    if (!ticketIds.length) {
      proxy.$modal.msgWarning('选中的工单缺少ID，无法操作');
      return;
    }
    const actionText = excluded ? '统计排除' : '恢复统计';
    proxy.$modal
      .confirm(`确认对已选 ${ticketIds.length} 张工单执行「${actionText}」？排除后工单仍正常流转，仅不再计入统计。`)
      .then(() => {
        const request = excluded
          ? excludeTicketsFromStatistics(ticketIds, '工单列表批量统计排除')
          : includeTicketsInStatistics(ticketIds, '工单列表批量恢复统计');
        return request.then((response) => {
          const result = response.data || {};
          proxy.$modal.msgSuccess(result.message || `${actionText}成功`);
          selectedTicketRows.value = [];
          getList();
        });
      })
      .catch(() => {});
  }

  // 批量生成一句话总结进行中标记
  const statusSummaryBatchLoading = ref(false);

  /**
   * 工具栏「更多」下拉命令分发。
   * 命令与原工具栏按钮的点击行为一一对应；批量类命令先校验勾选状态。
   * @param {string} command 下拉命令标识
   */
  function handleToolbarMoreCommand(command) {
    const needSelection = ['batchBindIssue', 'batchStatisticsExclude', 'batchStatisticsInclude', 'batchRelease'];
    if (needSelection.includes(command) && !(selectedTicketRows.value || []).length) {
      proxy.$modal.msgWarning('请先勾选需要操作的工单');
      return;
    }
    const handlers = {
      // 手机模式工具栏下拉：导入/导出/问题实例管理/列设置（与 PC 平铺按钮同目标）
      openImport: () => { importOpen.value = true; },
      openExport: () => openTicketExportDialog(),
      openIssueManagement: () => openIssueManagement(),
      openColumnConfig: () => { columnConfigOpen.value = true; },
      downloadTemplate: () => downloadTemplate(),
      saveDefaultFilters: () => handleSaveDefaultFilters(),
      batchBindIssue: () => openIssueBatchBindDialog(),
      batchStatisticsExclude: () => handleBatchStatisticsExclude(true),
      batchStatisticsInclude: () => handleBatchStatisticsExclude(false),
      batchRelease: () => openReleaseBatchDialog(),
      batchStatusSummary: () => handleBatchStatusSummary(),
      versionStatistics: () => openVersionStatisticsDialog(),
    };
    const handler = handlers[command];
    if (typeof handler === 'function') {
      handler();
    }
  }

  /**
   * 批量生成一句话总结（双模式）：
   * 有勾选 → 按选中工单即时逐单生成（单次上限100，接口直接反馈逐单结果）；
   * 无勾选 → 按当前列表筛选条件受理后台任务（上限2000，受理即返回，进度通过列表刷新查看）。
   */
  /**
   * 批量生成一句话总结（双模式）：
   * 有勾选 → 按选中工单即时逐单生成（单次上限100，接口直接反馈逐单结果）；
   * 无勾选 → 按当前列表筛选条件受理后台任务（上限2000，受理即返回，进度通过列表刷新查看）。
   * 两种模式均先弹确认：默认按内容指纹智能跳过内容未变化的工单，可选强制覆盖全部重新生成。
   * @param {boolean} force 强制覆盖
   */
  function confirmBatchStatusSummary(force) {
    return new Promise((resolve) => {
      ElMessageBox.confirm(
        force
          ? '已选择强制覆盖：所有工单将无条件重新生成总结（即使内容未变化），历史版本保留在快照中。确认执行？'
          : '默认智能模式：内容未变化的工单自动跳过（复用已有总结），只对未生成过、之前失败或内容已变化的工单生成。如需全部重新生成请取消后选择「强制覆盖」。',
        '批量生成一句话总结',
        {
          type: 'info',
          confirmButtonText: force ? '强制覆盖' : '智能跳过（推荐）',
          cancelButtonText: force ? '返回' : '强制覆盖',
          distinguishCancelAndClose: true,
        }
      )
        .then(() => resolve(true))
        .catch((action) => {
          // 智能模式下点「强制覆盖」切换到强制分支再次确认；关闭/返回视为放弃
          if (!force && action === 'cancel') {
            confirmBatchStatusSummary(true).then(resolve);
            return;
          }
          resolve(false);
        });
    });
  }

  function handleBatchStatusSummary() {
    const rows = selectedTicketRows.value || [];
    const ticketIds = rows.map((item) => String(item.ticketId ?? item.ticket_id ?? '')).filter(Boolean);
    if (!ticketIds.length && !naturalKeyword.value && !hasActiveListFilters()) {
      proxy.$modal.msgWarning('请先勾选工单，或设置筛选条件后按筛选批量生成');
      return;
    }
    if (ticketIds.length) {
      if (rows.length > 100) {
        proxy.$modal.msgWarning(`已选 ${rows.length} 张超出单次上限 100 张，请减少勾选数量`);
        return;
      }
      confirmBatchStatusSummary(false).then((force) => {
        if (!force) return;
        statusSummaryBatchLoading.value = true;
        generateTicketStatusSummary(ticketIds, { force })
          .then((response) => {
            const result = response.data || {};
            const successCount = Number(result.successCount || 0);
            const reusedCount = Number(result.reusedCount || 0);
            const failedCount = Number(result.failedCount || 0);
            if (failedCount > 0) {
              const firstFailed = (result.failedItems || [])[0];
              proxy.$modal.alert(
                `生成完成：新生成 ${successCount} 张` +
                  (reusedCount ? `，内容未变化复用 ${reusedCount} 张` : '') +
                  `，失败 ${failedCount} 张` +
                  (firstFailed?.message ? `\n首个失败原因：${firstFailed.message}` : '')
              );
            } else {
              proxy.$modal.msgSuccess(result.message || `生成完成，共处理 ${successCount + reusedCount} 张工单`);
            }
            selectedTicketRows.value = [];
            getList();
          })
          .catch(() => {})
          .finally(() => {
            statusSummaryBatchLoading.value = false;
          });
      });
      return;
    }
    // 无勾选：按当前筛选条件受理后台任务
    confirmBatchStatusSummary(false).then((force) => {
      if (!force) return;
      statusSummaryBatchLoading.value = true;
      generateTicketStatusSummaryByQuery(buildTicketListQueryParams(), { force })
        .then((response) => {
          const result = response.data || {};
          proxy.$modal.msgSuccess(result.message || '已受理，后台生成中');
        })
        .catch(() => {})
        .finally(() => {
          statusSummaryBatchLoading.value = false;
        });
    });
  }

  /**
   * 判断当前列表是否设置了业务筛选条件（分页与关键词以外的过滤维度）。
   * @returns {boolean} 任一筛选维度有值返回 true
   */
  function hasActiveListFilters() {
    const params = queryParams.value || {};
    const filterKeys = [
      'statuses', 'processStatuses', 'projectIds', 'moduleIds', 'moduleCodes',
      'issueTypeIds', 'issueTypeId', 'isProblems', 'isProblem', 'rootCauseTypes',
      'solutionTypes', 'resolutions', 'problemPatterns', 'internalPriorities',
      'firstLineAssigneeName', 'internalOwnerName', 'currentAssigneeName',
      'beginTime', 'endTime', 'submitBeginTime', 'submitEndTime',
      'processedBeginTime', 'processedEndTime', 'storeId', 'projectId', 'moduleId',
    ];
    return filterKeys.some((key) => {
      const value = params[key];
      if (Array.isArray(value)) return value.length > 0;
      return value !== undefined && value !== null && String(value).trim() !== '';
    });
  }

  function resetIssueBatchBindForm() {
    issueBatchBindForm.value = createDefaultIssueBatchBindForm();
    issueBatchOptions.value = [];
    issueBatchBindSubmitting.value = false;
  }

  function submitIssueBatchBind() {
    const issueId = issueBatchBindForm.value.issueId;
    const ticketNos = selectedTicketRows.value
      .map((item) => String(item.ticketNo || item.ticket_no || '').trim())
      .filter(Boolean);
    if (!issueId) {
      proxy.$modal.msgWarning('请选择目标问题实例');
      return;
    }
    if (!ticketNos.length) {
      proxy.$modal.msgWarning('选中的工单缺少业务工单号，无法批量关联');
      return;
    }
    const submit = () => {
      issueBatchBindSubmitting.value = true;
      return batchBindTicketIssues({
        ticketNos,
        issueId,
        relationType: 'manual',
        confirmed: true,
        allowReassign: issueBatchBindForm.value.allowReassign === true,
        remark: String(issueBatchBindForm.value.remark || '').trim() || undefined,
      })
        .then((response) => {
          const result = response.data || {};
          proxy.$modal.msgSuccess(result.successCount != null
            ? `批量关联成功，共 ${result.successCount} 张工单`
            : '批量关联成功');
          issueBatchBindOpen.value = false;
          selectedTicketRows.value = [];
          getList();
        })
        .finally(() => {
          issueBatchBindSubmitting.value = false;
        });
    };
    if (issueBatchBindForm.value.allowReassign) {
      proxy.$modal.confirm('已勾选覆盖已有问题归属，是否确认继续？').then(submit);
      return;
    }
    submit();
  }

  function createDefaultReleaseBatchForm() {
    return {
      plannedFixVersionId: undefined,
      fixedVersionId: undefined,
      releasedVersionId: undefined,
      releasedAt: '',
      verifiedAt: '',
      markReleased: false,
      markVerified: false,
      comment: '',
    };
  }

  function handleTicketSelectionChange(rows) {
    selectedTicketRows.value = Array.isArray(rows) ? rows : [];
  }

  function openReleaseBatchDialog() {
    if (!selectedTicketRows.value.length) {
      proxy.$modal.msgWarning('请先选择需要维护的工单');
      return;
    }
    const projectIds = Array.from(
      new Set(selectedTicketRows.value.map((item) => Number(item.projectId || item.project_id)).filter(Boolean))
    );
    if (projectIds.length !== 1) {
      proxy.$modal.msgWarning('版本批量维护仅支持同一项目的工单，请重新选择');
      return;
    }
    releaseBatchForm.value = createDefaultReleaseBatchForm();
    releaseVersionOptions.value = [];
    loadFormVersionOptions(projectIds[0]).then(() => {
      releaseVersionOptions.value = formVersionOptions.value || [];
      releaseBatchOpen.value = true;
    });
  }

  function resetReleaseBatchForm() {
    releaseBatchForm.value = createDefaultReleaseBatchForm();
    releaseBatchSubmitting.value = false;
    releaseVersionOptions.value = [];
  }

  function buildReleaseBatchPayload() {
    const formData = releaseBatchForm.value || {};
    const ticketIds = selectedTicketRows.value
      .map((item) => Number(item.ticketId || item.ticket_id))
      .filter((item) => Number.isFinite(item) && item > 0);
    const payload = {
      ticketIds,
      plannedFixVersionId: formData.plannedFixVersionId || undefined,
      fixedVersionId: formData.fixedVersionId || undefined,
      releasedVersionId: formData.releasedVersionId || undefined,
      releasedAt: formData.releasedAt || undefined,
      verifiedAt: formData.verifiedAt || undefined,
      markReleased: Boolean(formData.markReleased),
      markVerified: Boolean(formData.markVerified),
      comment: String(formData.comment || '').trim() || undefined,
    };
    return Object.fromEntries(
      Object.entries(payload).filter(
        ([, value]) => value !== undefined && value !== null && value !== ''
      )
    );
  }

  function submitReleaseBatch() {
    const payload = buildReleaseBatchPayload();
    if (!payload.ticketIds?.length) {
      proxy.$modal.msgWarning('请先选择需要维护的工单');
      return;
    }
    const hasUpdate = [
      payload.plannedFixVersionId,
      payload.fixedVersionId,
      payload.releasedVersionId,
      payload.releasedAt,
      payload.verifiedAt,
      payload.markReleased,
      payload.markVerified,
    ].some(Boolean);
    if (!hasUpdate) {
      proxy.$modal.msgWarning('请至少填写一个版本治理字段');
      return;
    }
    releaseBatchSubmitting.value = true;
    batchUpdateTicketRelease(payload)
      .then((response) => {
        const updatedCount = response.data?.updatedCount ?? payload.ticketIds.length;
        proxy.$modal.msgSuccess(`已维护 ${updatedCount} 张工单`);
        releaseBatchOpen.value = false;
        getList();
      })
      .finally(() => {
        releaseBatchSubmitting.value = false;
      });
  }

  function openVersionStatisticsDialog() {
    versionStatisticsOpen.value = true;
    loadVersionStatistics();
  }

  function buildVersionStatisticsQuery() {
    const params = buildTicketListQueryParams();
    return {
      beginTime: params.beginTime,
      endTime: params.endTime,
      submitBeginTime: params.submitBeginTime,
      submitEndTime: params.submitEndTime,
      processedBeginTime: params.processedBeginTime,
      processedEndTime: params.processedEndTime,
      projectIds: params.projectIds,
      moduleIds: params.moduleIds,
      issueTypeIds: params.issueTypeIds,
      rootCauseTypes: params.rootCauseTypes,
      solutionTypes: params.solutionTypes,
      resolutionCodes: params.resolutionCodes,
      problemPatternCodes: params.problemPatternCodes,
      versionKeyword: String(versionStatisticsQuery.value.versionKeyword || '').trim() || undefined,
      topLimit: versionStatisticsQuery.value.topLimit,
      versionLimit: versionStatisticsQuery.value.versionLimit,
    };
  }

  function loadVersionStatistics() {
    versionStatisticsLoading.value = true;
    getTicketVersionStatistics(buildVersionStatisticsQuery())
      .then((response) => {
        versionStatistics.value = response.data || {
          total: 0,
          affectedVersionRows: [],
          fixVersionRows: [],
        };
      })
      .finally(() => {
        versionStatisticsLoading.value = false;
      });
  }

  function formatTopRows(rows) {
    if (!Array.isArray(rows) || !rows.length) {
      return '-';
    }
    return rows.map((item) => `${item.name || '未填写'}(${item.count || 0})`).join('、');
  }

  const data = reactive({
    // queryParams 已通过 useTicketList() 提供
    form: createDefaultTicketForm(),
    assignForm: {},
    statusForm: {},
    rules: {
      title: [{ required: true, message: '工单标题不能为空', trigger: 'blur' }],
      ticketNo: [{ required: true, message: '工单号不能为空', trigger: 'blur' }],
      projectId: [{ required: true, message: '所属项目不能为空', trigger: 'change' }],
      customerPriority: [{ required: true, message: '对方优先级不能为空', trigger: 'change' }],
      internalPriority: [{ required: true, message: '内部优先级不能为空', trigger: 'change' }],
    },
    assignRules: {
      toUserId: [{ required: true, message: '请选择处理人', trigger: 'change' }],
      toUserName: [{ required: true, message: '处理人名称不能为空', trigger: 'blur' }],
    },
    statusRules: {
      toStatus: [{ required: true, message: '目标状态不能为空', trigger: 'change' }],
    },
  });

  const {
    // queryParams 已通过 useTicketList() 提供
    form,
    assignForm,
    statusForm,
    rules,
    assignRules,
    statusRules,
  } = toRefs(data);

  /**
   * 解析列表中的日志/AI处理状态，用于展示当前处理进度。
   * @param {object} row 工单列表行数据
   * @returns {{label: string, type: string}} 状态标签信息
   */
  function resolveTicketProcessStatus(row) {
    const latestLog = row?.latestLogPull || row?.latest_log_pull || null;
    const latestAi = row?.latestAiAnalysis || row?.latest_ai_analysis || null;
    const logStatus = String(latestLog?.status || '').toLowerCase();
    const aiStatus = String(latestAi?.status || '').toLowerCase();
    if (aiStatus) {
      if (aiStatus === 'running' || aiStatus === 'created') {
        return { label: getOptionLabel(ticketProcessStatusOptions, 'ai_running'), type: 'warning' };
      }
      if (aiStatus === 'pending_recovery') {
        return { label: getOptionLabel(ticketProcessStatusOptions, 'ai_pending_recovery'), type: 'warning' };
      }
      if (aiStatus === 'success') {
        return { label: getOptionLabel(ticketProcessStatusOptions, 'ai_success'), type: 'success' };
      }
      if (aiStatus === 'failed' || aiStatus === 'canceled') {
        return { label: getOptionLabel(ticketProcessStatusOptions, 'ai_failed'), type: 'danger' };
      }
    }
    if (!latestLog) {
      return { label: getOptionLabel(ticketProcessStatusOptions, 'no_log_pull'), type: 'info' };
    }
    if (logStatus === 'success' && !latestAi) {
      return {
        label: getOptionLabel(ticketProcessStatusOptions, 'ai_not_analyzed'),
        type: 'warning',
      };
    }
    if (logStatus === 'failed') {
      return {
        label: getOptionLabel(ticketProcessStatusOptions, 'log_pull_failed'),
        type: 'danger',
      };
    }
    return {
      label: latestLog?.statusDesc || getOptionLabel(logPullStatusOptions, logStatus),
      type: getLogPullStatusTagType(logStatus),
    };
  }

  /**
   * 格式化工单归因关系类型。
   * @param {string} value 归因关系类型
   * @returns {string} 中文展示文本
   */
  function formatIssueRelationType(value) {
    if (value === 'manual') return '人工确认';
    if (value === 'similar') return '相似归因';
    if (value === 'external') return '外部关联';
    return value || '-';
  }

  function reset() {
    formSubmitting.value = false;
    form.value = createDefaultTicketForm();
    formModuleValue.value = '';
    tagText.value = '';
    firstLineAssigneeOption.value = null;
    internalOwnerOption.value = null;
    proxy.resetForm('ticketRef');
  }

  function handleIssueTypeChange(value) {
    const option = issueTypeOptions.value.find((item) => item.value === value);
    form.value.issueTypeName = option?.label || '';
    if (typeof option?.isProblem === 'boolean') {
      form.value.isProblem = option.isProblem;
    }
  }

  function handleProblemPatternChange(value) {
    const option = problemPatternOptions.value.find((item) => item.value === value);
    form.value.problemPatternName = option?.label || '';
  }

  function handleStatusProblemPatternChange(value) {
    const option = problemPatternOptions.value.find((item) => item.value === value);
    statusForm.value.problemPatternName = option?.label || '';
  }

  function syncFormModuleValueFromForm() {
    if (form.value.moduleId) {
      formModuleValue.value = String(form.value.moduleId);
      return;
    }
    formModuleValue.value = form.value.moduleName || '';
  }

  function resolveFormModuleOption(value = formModuleValue.value) {
    const text = String(value || '').trim();
    if (!text) {
      return null;
    }
    return (
      formModuleOptions.value.find(
        (item) => String(item.moduleId) === text || item.moduleName === text
      ) || null
    );
  }

  function buildModuleCodeOptions(moduleOptions = []) {
    const codeMap = new Map();
    (Array.isArray(moduleOptions) ? moduleOptions : []).forEach((item) => {
      const code = String(item?.moduleCode || '').trim();
      if (!code || codeMap.has(code)) {
        return;
      }
      codeMap.set(code, {
        value: code,
        label: code,
      });
    });
    return Array.from(codeMap.values());
  }

  function handleModuleChange(value) {
    const option = resolveFormModuleOption(value);
    if (option) {
      form.value.moduleId = option.moduleId;
      form.value.moduleName = option.moduleName || '';
      formModuleValue.value = String(option.moduleId);
      return;
    }
    form.value.moduleId = undefined;
    form.value.moduleName = String(value || '').trim();
    formModuleValue.value = form.value.moduleName;
  }

  function handleResolutionChange(value) {
    const option = resolutionOptions.value.find((item) => item.value === value);
    statusForm.value.resolutionName = option?.label || '';
    if (typeof option?.isProblem === 'boolean') {
      statusForm.value.isProblem = option.isProblem;
    }
  }

  function applyTicketAutomationConfig(ticketData) {
    const automation =
      ticketData?.extraData?.ticketAutomation || ticketData?.extraData?.ticket_automation || {};
    const logPullConfig = automation?.logPullConfig || automation?.log_pull_config || null;
    if (!logPullConfig) {
      return;
    }
    form.value.needLogPull = Boolean(automation.needLogPull ?? automation.need_log_pull ?? true);
    form.value.logPullConfig = {
      ...createDefaultLogPullForm(),
      ...logPullConfig,
      cutLogEnabled: Boolean(
        logPullConfig.cutLogEnabled ??
        logPullConfig.cut_log_enabled ??
        hasLogPullTimeRange(logPullConfig)
      ),
      autoAiEnabled: Boolean(logPullConfig.autoAiEnabled ?? logPullConfig.auto_ai_enabled ?? false),
      aiMcpEnabled: Boolean(logPullConfig.aiMcpEnabled ?? logPullConfig.ai_mcp_enabled ?? false),
      aiAgentCode: logPullConfig.aiAgentCode || logPullConfig.ai_agent_code || '',
      aiProviderCode: logPullConfig.aiProviderCode || logPullConfig.ai_provider_code || '',
      notifyConfig: normalizeLogPullNotifyConfig(
        logPullConfig.notifyConfig || logPullConfig.notify_config
      ),
    };
  }

  function downloadTemplate() {
    downloadTicketImportTemplate().then((data) => {
      saveAs(new Blob([data]), '工单导入模板.xlsx');
    });
  }

  function submitImport() {
    importResult.value = null;
    proxy.$refs.uploadRef.submit();
  }

  function handleImportRequest(option) {
    const formData = new FormData();
    formData.append('file', option.file);
    importing.value = true;
    importTicketExcel(formData)
      .then((response) => {
        importResult.value = response.data;
        proxy.$modal.msgSuccess('导入完成');
        proxy.$refs.uploadRef.clearFiles();
        getList();
      })
      .finally(() => {
        importing.value = false;
      });
  }

  function handleAdd() {
    reset();
    formModuleOptions.value = [];
    formVersionOptions.value = [];
    open.value = true;
    title.value = '新增工单';
  }

  function openIssueManagement() {
    const resolved = router.resolve({
      name: 'TicketIssue',
    });
    window.open(resolved.href, '_blank', 'noopener');
  }

  /**
   * 保存当前筛选条件为用户默认筛选配置（按账号隔离，web/App 共用同一配置）。
   * 保存前二次确认：提示会覆盖已有配置、且两端（web/App）打开工单列表时都按此默认筛选加载。
   */
  async function handleSaveDefaultFilters() {
    try {
      await ElMessageBox.confirm(
        '将把当前筛选条件保存为您打开工单列表时的默认筛选（按账号生效，App 与网页端共用）。已有默认筛选会被覆盖，是否继续？',
        '保存默认筛选确认',
        { type: 'warning', confirmButtonText: '保存', cancelButtonText: '取消' }
      );
    } catch (e) {
      return; // 用户取消
    }
    try {
      await saveTicketFilterConfig();
      proxy.$modal.msgSuccess('默认筛选已保存，下次打开工单列表生效');
    } catch (e) {
      proxy.$modal.msgError('保存默认筛选失败');
    }
  }

  /**
   * 版本下拉兜底：将编辑详情返回、但不在选项列表中的已选版本追加为兜底选项。
   * 场景：工单引用的版本属于其他项目（如项目变更后遗留），选项接口按当前项目
   * 过滤后该版本缺失，el-select 匹配不上会直接显示一串版本ID数字。
   * 兜底项带"(当前项目外)"后缀提示用户该版本归属异常，重新选择后即被正常选项覆盖。
   * :param ticketData: 编辑详情接口返回的工单数据（含 affectedVersion 等版本名标签）
   */
  function appendMissingVersionOptions(ticketData) {
    if (!Array.isArray(formVersionOptions.value)) {
      formVersionOptions.value = [];
    }
    const versionFieldPairs = [
      ['affectedVersionId', 'affectedVersion', 'affected_version_id', 'affected_version'],
      ['plannedFixVersionId', 'plannedFixVersion', 'planned_fix_version_id', 'planned_fix_version'],
      ['fixedVersionId', 'fixedVersion', 'fixed_version_id', 'fixed_version'],
      ['releasedVersionId', 'releasedVersion', 'released_version_id', 'released_version'],
    ];
    versionFieldPairs.forEach(([idField, nameField, idFieldSnake, nameFieldSnake]) => {
      const versionId = String(ticketData[idField] || ticketData[idFieldSnake] || '').trim();
      if (!versionId) {
        return;
      }
      const exists = formVersionOptions.value.some((item) => String(item.value) === versionId);
      if (exists) {
        return;
      }
      const versionName = String(
        ticketData[nameField] || ticketData[nameFieldSnake] || versionId
      ).trim();
      formVersionOptions.value.push({
        value: versionId,
        label: `${versionName}(当前项目外)`,
        lifecycleStatus: '',
      });
    });
  }

  function handleUpdate(row) {
    reset();
    // 使用轻量编辑详情接口：仅回填表单所需字段，避免加载消息、快照和相似工单导致弹窗打开缓慢
    getTicketEditDetail(row.ticketId)
      .then((response) => {
        const ticketData = response.data || {};
        suppressProjectWatcher = true;
        form.value = {
          ...createDefaultTicketForm(),
          ...ticketData,
          logPullConfig: {
            ...createDefaultLogPullForm(),
            ...(ticketData.logPullConfig ||
              ticketData.log_pull_config ||
              ticketData.extraData?.ticketAutomation?.logPullConfig ||
              ticketData.extraData?.ticket_automation?.log_pull_config ||
              {}),
          },
        };
        form.value.logPullConfig.cutLogEnabled = Boolean(
          form.value.logPullConfig.cutLogEnabled ??
          form.value.logPullConfig.cut_log_enabled ??
          hasLogPullTimeRange(form.value.logPullConfig)
        );
        form.value.logPullConfig.notifyConfig = normalizeLogPullNotifyConfig(
          form.value.logPullConfig.notifyConfig || form.value.logPullConfig.notify_config
        );
        form.value.description =
          ticketData.originalDescription || ticketData.description || '';
        form.value.autoTranslate =
          ticketData.extraData?.manualAutomation?.autoTranslate ??
          ticketData.extraData?.manual_automation?.auto_translate ??
          ticketData.autoTranslate ??
          ticketData.auto_translate ??
          false;
        form.value.issueTypeId = ticketData.issueTypeId || ticketData.issue_type_id || '';
        form.value.issueTypeName = ticketData.issueTypeName || ticketData.issue_type_name || '';
        form.value.affectedVersionId = ticketData.affectedVersionId || ticketData.affected_version_id;
        form.value.plannedFixVersionId = ticketData.plannedFixVersionId || ticketData.planned_fix_version_id;
        form.value.fixedVersionId = ticketData.fixedVersionId || ticketData.fixed_version_id;
        form.value.releasedVersionId = ticketData.releasedVersionId || ticketData.released_version_id;
        form.value.isProblem = ticketData.isProblem ?? ticketData.is_problem ?? undefined;
        form.value.rootCauseType = ticketData.rootCauseType || ticketData.root_cause_type || '';
        form.value.solutionType = ticketData.solutionType || ticketData.solution_type || '';
        form.value.resolutionCode = ticketData.resolutionCode || ticketData.resolution_code || '';
        form.value.resolutionName = ticketData.resolutionName || ticketData.resolution_name || '';
        form.value.problemPatternCode =
          ticketData.problemPatternCode || ticketData.problem_pattern_code || '';
        form.value.problemPatternName =
          ticketData.problemPatternName || ticketData.problem_pattern_name || '';
        form.value.problemPatternVerified = Boolean(
          ticketData.problemPatternVerified ?? ticketData.problem_pattern_verified ?? false
        );
        syncFormModuleValueFromForm();
        tagText.value = Array.isArray(form.value.tags) ? form.value.tags.join(',') : '';
        applyTicketAutomationConfig(form.value);
        firstLineAssigneeOption.value = buildTicketUserOption(
          form.value.firstLineAssigneeId,
          form.value.firstLineAssigneeName
        );
        internalOwnerOption.value = buildTicketUserOption(
          form.value.internalOwnerId,
          form.value.internalOwnerName
        );
        loadFormModuleOptions(form.value.projectId).finally(() => {
          suppressProjectWatcher = false;
        });
        loadFormVersionOptions(form.value.projectId).then(() => {
          // 兜底：工单可能引用其他项目的版本（如项目变更后遗留），该版本不在当前项目
          // 选项列表中，el-select 匹配不上会直接显示原始ID；此处用编辑详情返回的版本名
          // 追加兜底选项，保证回显语义（版本名）而不是一串数字ID
          appendMissingVersionOptions(ticketData);
        });
        open.value = true;
        title.value = '编辑工单';
      })
      .catch(() => {
        suppressProjectWatcher = false;
      });
  }

  function cancel() {
    open.value = false;
  }

  function validateTicketAutomationConfig() {
    if (!form.value.needLogPull) {
      return true;
    }
    const config = form.value.logPullConfig || {};
    if (!config.vendorId || !config.storeId || !config.posNo) {
      proxy.$modal.msgWarning('启用日志拉取时，vendorId、storeId、posNo 不能为空');
      return false;
    }
    if (config.pullMethod === 'path' && !String(config.path || '').trim()) {
      proxy.$modal.msgWarning('启用日志拉取且拉取方式为路径时，path 不能为空');
      return false;
    }
    if (config.pullMethod !== 'path' && !config.modifyTime) {
      proxy.$modal.msgWarning('启用日志拉取且拉取方式为时间时，modifyTime 不能为空');
      return false;
    }
    const timeRangeError = getOptionalLogPullTimeRangeError(config);
    if (timeRangeError) {
      proxy.$modal.msgWarning(`启用日志拉取时，${timeRangeError}`);
      return false;
    }
    if (
      config.autoAiEnabled &&
      !String(config.aiAgentCode || '').trim() &&
      !String(config.aiProviderCode || '').trim()
    ) {
      proxy.$modal.msgWarning('启用自动AI分析时，请先选择Provider或Agent');
      return false;
    }
    return true;
  }

  function submitForm() {
    if (formSubmitting.value) {
      return;
    }
    proxy.$refs.ticketRef.validate((valid) => {
      if (!valid) return;
      if (!validateTicketAutomationConfig()) {
        return;
      }
      formSubmitting.value = true;
      const logPullConfig = form.value.needLogPull
        ? buildCleanLogPullConfig(form.value.logPullConfig)
        : undefined;
      const payload = {
        ...form.value,
        tags: tagText.value
          ? tagText.value
              .split(',')
              .map((item) => item.trim())
              .filter(Boolean)
          : undefined,
        needLogPull: Boolean(form.value.needLogPull),
        autoTranslate: Boolean(form.value.autoTranslate),
        logPullConfig,
      };
      handleModuleChange(formModuleValue.value);
      payload.moduleId = form.value.moduleId;
      payload.moduleName = form.value.moduleName || '';
      if (payload.issueTypeId) {
        payload.issueTypeName =
          payload.issueTypeName || getStatOptionLabel(issueTypeOptions.value, payload.issueTypeId);
      }
      if (payload.resolutionCode) {
        payload.resolutionName =
          payload.resolutionName ||
          getStatOptionLabel(resolutionOptions.value, payload.resolutionCode);
      }
      if (payload.problemPatternCode) {
        payload.problemPatternName =
          payload.problemPatternName ||
          getStatOptionLabel(problemPatternOptions.value, payload.problemPatternCode);
        payload.problemPatternSource = payload.problemPatternVerified
          ? 'manual'
          : payload.problemPatternSource;
      }
      const request = payload.ticketId ? updateTicket(payload) : addTicket(payload);
      request
        .then(() => {
          proxy.$modal.msgSuccess(payload.ticketId ? '修改成功' : '新增成功');
          open.value = false;
          getList();
        })
        .finally(() => {
          formSubmitting.value = false;
        });
    });
  }

  function handleDelete(row) {
    proxy.$modal
      .confirm(`是否确认删除工单 "${row.title}"？`)
      .then(() => delTicket(row.ticketId))
      .then(() => {
        proxy.$modal.msgSuccess('删除成功');
        getList();
      })
      .catch(() => {});
  }

  function openAssign(row) {
    currentTicketId.value = row.ticketId;
    currentAssigneeOption.value = row.currentAssigneeId
      ? {
          userId: row.currentAssigneeId,
          userName: row.currentAssigneeName,
          nickName: row.currentAssigneeName,
          label: row.currentAssigneeName,
        }
      : null;
    assignForm.value = {
      toUserId: row.currentAssigneeId,
      toUserName: row.currentAssigneeName,
      reason: '',
    };
    assignOpen.value = true;
  }

  function submitAssign() {
    proxy.$refs.assignRef.validate((valid) => {
      if (!valid) return;
      assignTicket(currentTicketId.value, assignForm.value).then(() => {
        proxy.$modal.msgSuccess('指派成功');
        assignOpen.value = false;
        getList();
      });
    });
  }

  function handleAssigneeChange(user) {
    assignForm.value.toUserName = user?.nickName || user?.userName || '';
    currentAssigneeOption.value = user;
  }

  function buildTicketUserOption(userId, userName) {
    if (!userId) {
      return null;
    }
    const resolvedName = String(userName || '').trim();
    return {
      userId,
      userName: resolvedName,
      nickName: resolvedName,
      label: resolvedName,
    };
  }

  function handleFirstLineAssigneeChange(user) {
    if (user?.isRawLabel) {
      form.value.firstLineAssigneeId = undefined;
      firstLineAssigneeOption.value = null;
      return;
    }
    form.value.firstLineAssigneeName = user?.nickName || user?.userName || '';
    firstLineAssigneeOption.value = user;
  }

  function handleInternalOwnerChange(user) {
    if (user?.isRawLabel) {
      form.value.internalOwnerId = undefined;
      internalOwnerOption.value = null;
      return;
    }
    form.value.internalOwnerName = user?.nickName || user?.userName || '';
    internalOwnerOption.value = user;
  }

  function openStatus(row) {
    currentTicketId.value = row.ticketId;
    currentTicketStatus.value = row.status || '';
    statusForm.value = {
      toStatus: undefined,
      comment: '',
      rootCause: row.rootCause,
      solution: row.solution,
      isProblem: row.isProblem,
      rootCauseType: row.rootCauseType || row.root_cause_type || '',
      solutionType: row.solutionType || row.solution_type || '',
      resolutionCode: row.resolutionCode || row.resolution_code || '',
      resolutionName: row.resolutionName || row.resolution_name || '',
      problemPatternCode: row.problemPatternCode || row.problem_pattern_code || '',
      problemPatternName: row.problemPatternName || row.problem_pattern_name || '',
      problemPatternVerified: Boolean(
        row.problemPatternVerified ?? row.problem_pattern_verified ?? false
      ),
    };
    if (!statusTransitionOptions.value.length) {
      proxy.$modal.msgWarning('当前状态未配置可用流转规则，请先在工单工作流中配置流转规则');
    }
    statusOpen.value = true;
  }

  function submitStatus() {
    proxy.$refs.statusRef.validate((valid) => {
      if (!valid) return;
      changeTicketStatus(currentTicketId.value, statusForm.value).then(() => {
        proxy.$modal.msgSuccess('状态流转成功');
        statusOpen.value = false;
        getList();
      });
    });
  }

  /**
   * 打开工单详情组件，父页只传递工单 ID，不再参与详情数据加载。
   * @param {object} row 工单列表行或包含 ticketId 的对象
   * @returns {void}
   */
  function openDetail(row) {
    const ticketId = Number(row?.ticketId || row?.ticket_id || row);
    if (!Number.isFinite(ticketId) || ticketId <= 0) {
      proxy.$modal.msgWarning('工单ID无效，无法打开详情');
      return;
    }
    currentTicketId.value = ticketId;
    detailOpen.value = true;
  }

  /**
   * 详情弹窗关闭后的父页收尾；独立详情路由关闭时回到列表路由。
   * @returns {void}
   */
  function handleDetailClosed() {
    if (standaloneDetailMode.value) {
      router.replace('/ticket/ticket');
    }
  }

  // 过滤掉项目变更后已经不在模块候选范围内的模块和模块 Code。
  function filterInvalidQueryValues(values, validValues) {
    const validSet = new Set((validValues || []).map((item) => String(item)));
    return normalizeQueryList(values).filter((item) => validSet.has(String(item)));
  }

  // 加载列表筛选用模块选项，多项目筛选时在前端按项目 ID 收敛候选。

  watch(standaloneRouteTicketId, (ticketId) => {
    if (!standaloneDetailMode.value || !ticketId || ticketId === currentTicketId.value) {
      return;
    }
    currentTicketId.value = ticketId;
    detailOpen.value = true;
  });

  watch(
    () => queryParams.value.projectIds,
    (value, oldValue) => {
      // 应用默认筛选配置期间跳过联动收敛（清空会吞掉配置回填的模块条件），
      // 模块选项仍按新项目范围重载；有效性收敛由 loadTicketFilterConfig 收尾统一处理
      if (!suppressProjectLinkage.value) {
        const oldList = normalizeQueryList(oldValue).map(String);
        const newList = normalizeQueryList(value).map(String);
        const oldSet = new Set(oldList);
        const newSet = new Set(newList);
        const removed = oldList.filter((id) => !newSet.has(id));
        const added = newList.filter((id) => !oldSet.has(id));
        if (newList.length === 0) {
          // 清空项目：系统模块全清；模块Code 为跨项目字符串条件，保留不删
          queryParams.value.moduleIds = [];
        } else if (removed.length > 0) {
          // 减少项目：仅剔除属于被移除项目的模块；增加项目时不自动补模块
          const removedSet = new Set(removed);
          const projectMap = moduleProjectMap.value || new Map();
          queryParams.value.moduleIds = normalizeQueryList(queryParams.value.moduleIds).filter(
            (moduleId) => !removedSet.has(String(projectMap.get(String(moduleId)) || ''))
          );
        }
        // added.length > 0 且无减少：新增项目不自动增删模块，仅刷新下方候选
      }
      loadQueryModuleOptions(value, {
        moduleIds: queryParams.value.moduleIds,
        moduleCodes: queryParams.value.moduleCodes,
      });
    },
    { deep: true }
  );

  watch(
    () => form.value.projectId,
    (value) => {
      if (suppressProjectWatcher) {
        return;
      }
      form.value.moduleId = undefined;
      form.value.moduleName = '';
      formModuleValue.value = '';
      if (!open.value) {
        return;
      }
      loadFormModuleOptions(value);
      loadFormVersionOptions(value);
    }
  );

  loadProjectOptions();
  loadStatClassificationOptions();
  loadProviderOptions();
  loadVendorOptions();
  loadPushOptions();
  loadTicketColumnConfig();
  // 注意：这里不能无参预热 loadQueryModuleOptions()——未选项目无值时会清空候选，
  // 若其晚于配置回填收尾完成，回填收尾会把已回填的模块/模块Code当"失效值"剔除，
  // 导致刷新页面后模块条件无法回显（配置里仍在，页面状态被清）。
  // 首次候选加载统一由 loadTicketFilterConfig 之后的回填收尾执行。
  loadWorkflowConfig().finally(() => {
    if (standaloneDetailMode.value && standaloneRouteTicketId.value) {
      currentTicketId.value = standaloneRouteTicketId.value;
      detailOpen.value = true;
      return;
    }
    // 先应用用户默认筛选配置（按账号隔离，web/App 共用），再拉取列表
    loadTicketFilterConfig().finally(() => {
      // 回填收尾：等模块候选按回填的 projectIds 重载完成后，剔除不在候选内的
      // 模块/模块Code（配置里可能存了项目范围外的失效值）；联动 watch 被
      // suppressProjectLinkage 抑制，此处的收敛是配置回填路径的唯一有效性校验。
      // 注意候选必须先提取原始值（moduleId/value）：候选是对象数组，
      // 直接 String(对象) 得到 "[object Object]"，任何已选值都匹配不上，
      // 会把回填的有效值全部误剔除（模块/模块Code 刷新不回显的根因）。
      // 候选重载失败时跳过收敛直接拉列表（不因选项接口偶发异常导致列表空白）
      loadQueryModuleOptions(queryParams.value.projectIds, {
        moduleIds: queryParams.value.moduleIds,
        moduleCodes: queryParams.value.moduleCodes,
      }).then(
        () => {
          queryParams.value.moduleIds = filterInvalidQueryValues(
            queryParams.value.moduleIds,
            queryModuleOptions.value.map((item) => item.moduleId)
          );
          queryParams.value.moduleCodes = filterInvalidQueryValues(
            queryParams.value.moduleCodes,
            queryModuleCodeOptions.value.map((item) => item.value)
          );
        },
        () => { /* 模块选项加载失败：跳过失效值收敛，按回填原值查询 */ }
      ).finally(() => {
        getList();
      });
    });
  });
</script>

<style scoped>
  .ticket-column-config {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 10px 16px;
  }

  /* 工具栏「更多」下拉触发按钮与内联按钮基线对齐 */
  .toolbar-more-dropdown {
    vertical-align: middle;
  }

  .ticket-summary-descriptions :deep(.el-descriptions__label) {
    white-space: nowrap;
  }

  .mt16 {
    margin-top: 16px;
  }

  .mb16 {
    margin-bottom: 16px;
  }

  .mb12 {
    margin-bottom: 12px;
  }

  .mb8 {
    margin-bottom: 8px;
  }

  .ml12 {
    margin-left: 12px;
  }

  .mt12 {
    margin-top: 12px;
  }

  .mr8 {
    margin-right: 8px;
  }

  .import-result {
    margin-top: 16px;
  }

  .version-statistics-toolbar {
    display: flex;
    gap: 8px;
    align-items: center;
    margin-bottom: 12px;
  }

  .ticket-row-actions {
    display: inline-flex;
    gap: 8px;
    align-items: center;
    justify-content: center;
    flex-wrap: wrap;
  }

  .result-title {
    margin-bottom: 8px;
    color: #606266;
    font-weight: 600;
  }

  .issue-summary-inline {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
  }

  .issue-summary-inline span:last-child {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .panel-header {
    display: flex;
    justify-content: start;
    gap: 12px;
  }

  .log-view-controls {
    flex-wrap: wrap;
    align-items: center;
  }

  /* 全屏日志查看弹窗的高度由 LogViewerDialog 内部的 flex 布局分配，
     不再覆盖 height: calc(100vh - 56px)：猜高会多出十几像素，弹窗右侧多出一条整列滚动条 */
  .ticket-page :deep(.ticket-log-viewer-dialog .el-dialog__body) {
    overflow: hidden;
  }

  .log-viewer-content {
    display: flex;
    flex-direction: column;
    height: 100%;
    min-height: 0;
  }

  .log-keyword-input {
    width: min(460px, 100%);
  }

  .log-highlight-input {
    width: min(360px, 100%);
  }

  .log-context-lines-input {
    width: 120px;
  }

  .log-highlight-summary-tag {
    max-width: min(280px, 32vw);
    min-width: 0;
  }

  .log-highlight-summary {
    display: inline-block;
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    vertical-align: bottom;
    white-space: nowrap;
  }

  .log-view-time-picker {
    width: 220px;
  }

  .log-file-scope-select {
    width: min(360px, 100%);
  }

  .panel-inline {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: nowrap;
  }

  .inline-inputs {
    display: flex;
    align-items: center;
    gap: 8px;
    width: 100%;
  }

  .inline-inputs :deep(.el-input-number) {
    flex: 1;
    min-width: 0;
  }

  .inline-separator {
    color: #606266;
    white-space: nowrap;
  }

  .log-view-panel {
    display: flex;
    flex: 0 0 auto;
    flex-direction: column;
    min-height: 0;
    padding: 10px;
    border: 1px solid #dcdfe6;
    border-radius: 6px;
    background: #ffffff;
  }

  .log-view-panel-header {
    align-items: center;
    flex-wrap: wrap;
    justify-content: space-between;
  }

  .log-view-panel-header > span {
    min-width: 180px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .log-view-panel-fullscreen {
    position: fixed;
    inset: 16px;
    z-index: 3000;
    display: flex;
    flex-direction: column;
    padding: 14px;
    overflow: hidden;
    box-shadow: 0 8px 24px rgb(0 0 0 / 18%);
  }

  .log-view-panel-fullscreen :deep(.el-table) {
    flex: 1;
  }

  .log-view-panel-fullscreen .log-content-block {
    flex: 1;
    max-height: none;
  }

  .log-view-panel-minimized {
    flex: 0 0 auto;
    padding-bottom: 6px;
  }

  .log-view-panel-fill {
    flex: 1 1 auto;
    min-height: 0;
  }

  .log-view-panel-fill :deep(.el-table) {
    flex: 1 1 auto;
    min-height: 0;
  }

  .log-view-panel-fill .log-content-block {
    flex: 1 1 auto;
    max-height: none;
  }

  .history-entry-tabs :deep(.el-tabs__header) {
    margin-bottom: 16px;
  }

  .task-detail-tabs :deep(.el-tabs__header) {
    margin-bottom: 12px;
  }

  .task-detail-block {
    max-height: 46vh;
  }

  .time-range-inline {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    align-items: center;
  }

  .log-filter-input {
    max-width: 360px;
  }

  .log-content-block {
    max-height: 52vh;
    padding: 12px;
    margin: 0;
    overflow: auto;
    white-space: pre;
    word-break: normal;
    background: #0f172a;
    color: #e2e8f0;
    border-radius: 6px;
    font-size: 12px;
    line-height: 1.55;
  }

  .log-content-wrap {
    white-space: pre-wrap;
    word-break: break-word;
  }

  .log-context-line {
    display: block;
  }

  .log-context-line-no {
    color: #94a3b8;
    user-select: none;
  }

  .log-context-line-content {
    white-space: inherit;
  }

  :global(::highlight(ticket-log-context-highlight)) {
    color: #111827;
    background: #fde047;
  }

  .log-context-highlight {
    padding: 0 1px;
    color: #111827;
    background: #fde047;
    border-radius: 2px;
  }

  .log-context-highlight-1 {
    background: #bfdbfe;
  }

  .log-context-highlight-2 {
    background: #bbf7d0;
  }

  .log-context-highlight-3 {
    background: #fecaca;
  }

  .log-context-highlight-4 {
    background: #ddd6fe;
  }

  .log-context-highlight-5 {
    background: #fed7aa;
  }

  .log-content-dialog {
    max-height: 60vh;
  }

  .log-pull-record-table :deep(.el-scrollbar__bar.is-horizontal) {
    height: 12px;
  }

  .log-pull-record-table :deep(.el-scrollbar__bar.is-horizontal .el-scrollbar__thumb) {
    min-width: 48px;
  }

  /* 筛选显示设置弹窗：提示语换行显示、复选项文本换行（el-checkbox 默认 nowrap 会溢出弹窗） */
  .filter-settings-tip :deep(.el-alert__title) {
    white-space: normal;
    line-height: 1.6;
  }

  .filter-settings-expand-option {
    height: auto;
    align-items: flex-start;
  }

  .filter-settings-expand-option :deep(.el-checkbox__label) {
    white-space: normal;
    line-height: 1.6;
  }

  .filter-settings-group-title {
    margin: 4px 0 8px;
    font-size: 13px;
    font-weight: 600;
    color: var(--el-text-color-secondary);
  }
</style>
