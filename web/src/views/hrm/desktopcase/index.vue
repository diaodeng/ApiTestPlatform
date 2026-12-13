<template>
  <div class="app-container desktopcase-page">
    <el-tabs v-model="activeTab">
      <el-tab-pane :label="$t('hrmViews.webcasePage.caseTab')" name="case">
        <el-form :inline="true" :model="queryParams" class="mb8">
          <el-form-item :label="$t('hrmViews.caseTab.caseNameLabel')">
            <el-input v-model="queryParams.caseName" :placeholder="$t('hrmViews.desktopCase.caseNamePlaceholder')" clearable @keyup.enter="getList" />
          </el-form-item>
          <el-form-item :label="$t('hrmViews.webcase.project')">
            <el-select v-model="queryParams.projectId" clearable filterable :placeholder="$t('hrmViews.caseTab.allProjects')" style="width: 180px">
              <el-option v-for="item in projectOptions" :key="item.projectId" :label="item.projectName" :value="item.projectId" />
            </el-select>
          </el-form-item>
          <el-form-item :label="$t('hrmViews.webcase.module')">
            <el-select v-model="queryParams.moduleId" clearable filterable :placeholder="$t('hrmViews.caseTab.allModules')" style="width: 180px">
              <el-option v-for="item in filteredModules" :key="item.moduleId" :label="item.moduleName" :value="item.moduleId" />
            </el-select>
          </el-form-item>
          <el-form-item>
            <el-button type="primary" icon="Search" @click="getList">{{ $t('hrmViews.common.search') }}</el-button>
            <el-button icon="Refresh" @click="resetQuery">{{ $t('hrmViews.common.reset') }}</el-button>
          </el-form-item>
        </el-form>

        <el-row :gutter="10" class="mb8">
          <el-col :span="1.5">
            <el-button type="primary" plain icon="Plus" @click="handleAdd" v-hasPermi="['hrm:desktopCase:add']">{{ $t('hrmViews.common.add') }}</el-button>
          </el-col>
          <el-col :span="1.5">
            <el-button type="warning" plain icon="VideoPlay" @click="openRecordingDialog()" v-hasPermi="['hrm:desktopCase:record']">{{ $t('hrmViews.caseTab.standaloneRecording') }}</el-button>
          </el-col>
          <el-col :span="1.5">
            <el-button type="info" plain icon="Setting" @click="openDesktopSettingsDialog" v-hasPermi="['hrm:desktopCase:config']">{{ $t('hrmViews.desktopCase.desktopSettings') }}</el-button>
          </el-col>
          <el-col :span="1.5">
            <el-button type="default" plain icon="Refresh" @click="getList">{{ $t('hrmViews.common.refresh') }}</el-button>
          </el-col>
        </el-row>

        <el-table v-loading="loading.page" :data="pageDataList" border table-layout="fixed" max-height="calc(100vh - 340px)">
          <el-table-column :label="$t('hrmViews.desktopCase.caseId')" prop="desktopCaseId" width="180" />
          <el-table-column :label="$t('hrmViews.webcase.caseName')" prop="caseName" min-width="200" />
          <el-table-column :label="$t('hrmViews.webcase.project')" min-width="140">
            <template #default="scope">{{ getProjectName(scope.row.projectId) || scope.row.projectId || "-" }}</template>
          </el-table-column>
          <el-table-column :label="$t('hrmViews.webcase.module')" min-width="140">
            <template #default="scope">{{ getModuleName(scope.row.moduleId) || scope.row.moduleId || "-" }}</template>
          </el-table-column>
          <el-table-column :label="$t('hrmViews.desktopCase.appPath')" prop="appPath" min-width="220" show-overflow-tooltip />
          <el-table-column :label="$t('hrmViews.desktopCase.stepCount')" width="90">
            <template #default="scope">{{ (scope.row.steps || []).length || scope.row.stepCount || 0 }}</template>
          </el-table-column>
          <el-table-column :label="$t('hrmViews.common.updateTime')" min-width="170">
            <template #default="scope">{{ formatTime(scope.row.updateTime || scope.row.createTime) }}</template>
          </el-table-column>
          <el-table-column :label="$t('hrmViews.common.operate')" width="370" fixed="right">
            <template #default="scope">
              <el-button link type="primary" icon="Edit" @click="handleEdit(scope.row)" v-hasPermi="['hrm:desktopCase:edit']">{{ $t('hrmViews.common.edit') }}</el-button>
              <el-button link type="success" icon="CaretRight" @click="openRunDialog(scope.row)" v-hasPermi="['hrm:desktopCase:run']">{{ $t('hrmViews.common.run') }}</el-button>
              <el-button link type="warning" icon="VideoPlay" @click="openRecordingDialog(scope.row)" v-hasPermi="['hrm:desktopCase:record']">{{ $t('hrmViews.desktopCase.record') }}</el-button>
              <el-button link type="info" icon="Histogram" @click="openRunHistory(scope.row)" v-hasPermi="['hrm:desktopCase:history']">{{ $t('hrmViews.caseTab.records') }}</el-button>
              <el-button link type="danger" icon="Delete" @click="handleDelete(scope.row)" v-hasPermi="['hrm:desktopCase:remove']">{{ $t('hrmViews.common.delete') }}</el-button>
            </template>
          </el-table-column>
        </el-table>

        <div class="pager">
          <el-pagination
            v-model:current-page="queryParams.pageNum"
            v-model:page-size="queryParams.pageSize"
            :page-sizes="[10, 20, 50, 100]"
            layout="total, sizes, prev, pager, next, jumper"
            :total="total"
            @size-change="getList"
            @current-change="getList"
          />
        </div>
      </el-tab-pane>

      <el-tab-pane :label="$t('hrmViews.webcasePage.runTab')" name="run">
        <el-form :inline="true" :model="runQueryParams" class="mb8">
          <el-form-item :label="$t('hrmViews.desktopCase.belongCase')">
            <el-select v-model="runQueryParams.desktopCaseId" clearable filterable :placeholder="$t('hrmViews.desktopCase.allCases')" style="width: 260px">
              <el-option v-for="item in caseOptions" :key="item.desktopCaseId" :label="item.caseName" :value="item.desktopCaseId" />
            </el-select>
          </el-form-item>
          <el-form-item :label="$t('hrmViews.desktopCase.runStatus')">
            <el-select v-model="runQueryParams.status" clearable :placeholder="$t('hrmViews.desktopCase.allStatus')" style="width: 160px">
              <el-option v-for="item in runStatusOptions" :key="item.value" :label="item.label" :value="item.value" />
            </el-select>
          </el-form-item>
          <el-form-item :label="$t('hrmViews.desktopCase.agentCode')">
            <el-input v-model="runQueryParams.agentCode" :placeholder="$t('hrmViews.desktopCase.agentCodePlaceholder')" clearable />
          </el-form-item>
          <el-form-item>
            <el-button type="primary" icon="Search" @click="getRunList">{{ $t('hrmViews.common.search') }}</el-button>
            <el-button icon="Refresh" @click="resetRunQuery">{{ $t('hrmViews.common.reset') }}</el-button>
          </el-form-item>
        </el-form>

        <el-table v-loading="loading.runPage" :data="runRecordList" border table-layout="fixed" max-height="calc(100vh - 320px)">
          <el-table-column :label="$t('hrmViews.desktopCase.runId')" prop="desktopCaseRunId" width="180" />
          <el-table-column :label="$t('hrmViews.webcase.caseName')" min-width="220">
            <template #default="scope">{{ getCaseName(scope.row.desktopCaseId) || scope.row.desktopCaseId || "-" }}</template>
          </el-table-column>
          <el-table-column label="Agent" prop="agentCode" min-width="160" show-overflow-tooltip />
          <el-table-column :label="$t('hrmViews.desktopCase.triggerType')" prop="triggerType" width="110" />
          <el-table-column :label="$t('hrmViews.common.status')" width="100">
            <template #default="scope">
              <el-tag :type="getRunStatusMeta(scope.row.status).type">{{ getRunStatusMeta(scope.row.status).label }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column :label="$t('hrmViews.desktopCase.startTime')" min-width="170">
            <template #default="scope">{{ formatTime(scope.row.startedAt) }}</template>
          </el-table-column>
          <el-table-column :label="$t('hrmViews.desktopCase.duration')" width="120">
            <template #default="scope">{{ formatDuration(scope.row.durationMs) }}</template>
          </el-table-column>
          <el-table-column :label="$t('hrmViews.desktopCase.failureReason')" min-width="260" show-overflow-tooltip>
            <template #default="scope">{{ scope.row.errorMessage || "-" }}</template>
          </el-table-column>
          <el-table-column :label="$t('hrmViews.common.operate')" width="120" fixed="right">
            <template #default="scope">
              <el-button link type="primary" icon="View" @click="openRunDetail(scope.row)">{{ $t('hrmViews.desktopCase.viewDetail') }}</el-button>
            </template>
          </el-table-column>
        </el-table>

        <div class="pager">
          <el-pagination
            v-model:current-page="runQueryParams.pageNum"
            v-model:page-size="runQueryParams.pageSize"
            :page-sizes="[10, 20, 50, 100]"
            layout="total, sizes, prev, pager, next, jumper"
            :total="runTotal"
            @size-change="getRunList"
            @current-change="getRunList"
          />
        </div>
      </el-tab-pane>

      <el-tab-pane :label="$t('hrmViews.webcasePage.recordingTab')" name="recording">
        <el-form :inline="true" :model="recordingQueryParams" class="mb8">
          <el-form-item :label="$t('hrmViews.liveRecording.recordingName')">
            <el-input v-model="recordingQueryParams.sessionName" :placeholder="$t('hrmViews.desktopCase.recordingNamePlaceholder')" clearable @keyup.enter="getRecordingList" />
          </el-form-item>
          <el-form-item :label="$t('hrmViews.desktopCase.belongCase')">
            <el-select v-model="recordingQueryParams.desktopCaseId" clearable filterable :placeholder="$t('hrmViews.desktopCase.allCases')" style="width: 260px">
              <el-option v-for="item in caseOptions" :key="item.desktopCaseId" :label="item.caseName" :value="item.desktopCaseId" />
            </el-select>
          </el-form-item>
          <el-form-item :label="$t('hrmViews.desktopCase.recordingStatus')">
            <el-select v-model="recordingQueryParams.status" clearable :placeholder="$t('hrmViews.desktopCase.allStatus')" style="width: 160px">
              <el-option v-for="item in recordingStatusOptions" :key="item.value" :label="item.label" :value="item.value" />
            </el-select>
          </el-form-item>
          <el-form-item>
            <el-button type="primary" icon="Search" @click="getRecordingList">{{ $t('hrmViews.common.search') }}</el-button>
            <el-button icon="Refresh" @click="resetRecordingQuery">{{ $t('hrmViews.common.reset') }}</el-button>
          </el-form-item>
        </el-form>

        <el-row :gutter="10" class="mb8">
          <el-col :span="1.5">
            <el-button type="warning" plain icon="VideoPlay" @click="openRecordingDialog()" v-hasPermi="['hrm:desktopCase:record']">{{ $t('hrmViews.desktopCase.newRecording') }}</el-button>
          </el-col>
          <el-col :span="1.5">
            <el-button type="default" plain icon="Refresh" @click="getRecordingList">{{ $t('hrmViews.common.refresh') }}</el-button>
          </el-col>
        </el-row>

        <el-table v-loading="loading.recordingPage" :data="recordingList" border table-layout="fixed" max-height="calc(100vh - 360px)">
          <el-table-column :label="$t('hrmViews.liveRecording.recordingId')" prop="recordingId" width="180" />
          <el-table-column :label="$t('hrmViews.liveRecording.recordingName')" prop="sessionName" min-width="220" />
          <el-table-column :label="$t('hrmViews.desktopCase.belongCase')" min-width="220">
            <template #default="scope">{{ getCaseName(scope.row.desktopCaseId) || scope.row.desktopCaseId || $t('hrmViews.recordingManager.standalone') }}</template>
          </el-table-column>
          <el-table-column label="Agent" prop="agentCode" min-width="160" show-overflow-tooltip />
          <el-table-column :label="$t('hrmViews.common.status')" width="110">
            <template #default="scope">
              <el-tag :type="getRecordingStatusMeta(scope.row.status).type">{{ getRecordingStatusMeta(scope.row.status).label }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column :label="$t('hrmViews.desktopCase.startTime')" min-width="170">
            <template #default="scope">{{ formatTime(scope.row.startedAt) }}</template>
          </el-table-column>
          <el-table-column :label="$t('hrmViews.desktopCase.lastEventTime')" min-width="170">
            <template #default="scope">{{ formatTime(scope.row.lastEventAt) }}</template>
          </el-table-column>
          <el-table-column :label="$t('hrmViews.desktopCase.failureReason')" min-width="220" show-overflow-tooltip>
            <template #default="scope">{{ scope.row.errorMessage || "-" }}</template>
          </el-table-column>
          <el-table-column :label="$t('hrmViews.common.operate')" width="360" fixed="right">
            <template #default="scope">
              <el-button link type="primary" icon="View" @click="openRecordingDetail(scope.row)">{{ $t('hrmViews.common.view') }}</el-button>
              <el-button link type="success" icon="VideoPlay" :disabled="!canUseRecordingResult(scope.row.status)" @click="openReplayDialog(scope.row)" v-hasPermi="['hrm:desktopCase:run']">{{ $t('hrmViews.desktopCase.replay') }}</el-button>
              <el-button link type="warning" icon="Plus" :disabled="!canUseRecordingResult(scope.row.status)" @click="openRecordingActionDialog('create', scope.row)" v-hasPermi="['hrm:desktopCase:add']">{{ $t('hrmViews.desktopCase.saveAsNewCase') }}</el-button>
              <el-button link type="info" icon="DocumentAdd" :disabled="!canUseRecordingResult(scope.row.status)" @click="openRecordingActionDialog('append', scope.row)" v-hasPermi="['hrm:desktopCase:edit']">{{ $t('hrmViews.desktopCase.append') }}</el-button>
              <el-button link type="danger" icon="EditPen" :disabled="!canUseRecordingResult(scope.row.status)" @click="openRecordingActionDialog('replace', scope.row)" v-hasPermi="['hrm:desktopCase:edit']">{{ $t('hrmViews.desktopCase.replace') }}</el-button>
            </template>
          </el-table-column>
        </el-table>

        <div class="pager">
          <el-pagination
            v-model:current-page="recordingQueryParams.pageNum"
            v-model:page-size="recordingQueryParams.pageSize"
            :page-sizes="[10, 20, 50, 100]"
            layout="total, sizes, prev, pager, next, jumper"
            :total="recordingTotal"
            @size-change="getRecordingList"
            @current-change="getRecordingList"
          />
        </div>
      </el-tab-pane>
    </el-tabs>

    <el-dialog v-model="showCaseDialog" :title="form.desktopCaseId ? $t('hrmViews.desktopCase.editCaseTitle') : $t('hrmViews.desktopCase.addCaseTitle')" width="1320px" destroy-on-close>
      <el-form :model="form" label-width="100px" class="mb16">
        <el-row :gutter="16">
          <el-col :span="8">
            <el-form-item :label="$t('hrmViews.webcase.caseName')">
              <el-input v-model="form.caseName" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('hrmViews.webcase.project')">
              <el-select v-model="form.projectId" clearable filterable style="width: 100%">
                <el-option v-for="item in projectOptions" :key="item.projectId" :label="item.projectName" :value="item.projectId" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('hrmViews.webcase.module')">
              <el-select v-model="form.moduleId" clearable filterable style="width: 100%">
                <el-option v-for="item in formModules" :key="item.moduleId" :label="item.moduleName" :value="item.moduleId" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="16">
            <el-form-item :label="$t('hrmViews.desktopCase.appPath')">
              <el-input v-model="form.appPath" placeholder="C:\\Program Files\\Demo\\demo.exe" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('hrmViews.common.status')">
              <el-radio-group v-model="form.status">
                <el-radio :value="2">{{ $t('hrmViews.common.enabled') }}</el-radio>
                <el-radio :value="1">{{ $t('hrmViews.common.disabled') }}</el-radio>
              </el-radio-group>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.desktopCase.launchArgs')">
              <el-input v-model="form.appArgsText" type="textarea" :rows="3" :placeholder="$t('hrmViews.desktopCase.argsPerLine')" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.common.description')">
              <el-input v-model="form.notes" type="textarea" :rows="3" />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-divider content-position="left">{{ $t('hrmViews.desktopCase.logicalViewport') }}</el-divider>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.viewportMode')">
              <el-select v-model="form.viewportMode" style="width: 100%">
                <el-option v-for="item in viewportModeOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.logicalWidth')">
              <el-input-number v-model="form.logicalWidth" :min="1" controls-position="right" style="width: 100%" :placeholder="$t('hrmViews.desktopCase.logicalWidthPlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.logicalHeight')">
              <el-input-number v-model="form.logicalHeight" :min="1" controls-position="right" style="width: 100%" :placeholder="$t('hrmViews.desktopCase.logicalHeightPlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col v-if="form.viewportMode !== 'screen'" :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.regionWidth')">
              <el-input-number v-model="form.viewportWidth" :min="1" controls-position="right" style="width: 100%" :placeholder="$t('hrmViews.desktopCase.regionWidthPlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col v-if="form.viewportMode !== 'screen'" :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.regionHeight')">
              <el-input-number v-model="form.viewportHeight" :min="1" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col v-if="form.viewportMode === 'manual_region'" :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.regionStartX')">
              <el-input-number v-model="form.viewportX" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col v-if="form.viewportMode === 'manual_region'" :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.regionStartY')">
              <el-input-number v-model="form.viewportY" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col v-if="form.viewportMode === 'active_window'" :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.autoResizeWindow')">
              <el-switch v-model="form.resizeActiveWindow" />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <div class="form-tip">
              {{ $t('hrmViews.desktopCase.viewportTip') }}
            </div>
          </el-col>
        </el-row>
      </el-form>

      <div class="case-steps-toolbar">
        <div class="case-steps-title">{{ $t('hrmViews.desktopCase.stepsTitle') }}</div>
        <div class="case-steps-actions">
          <el-button size="small" type="primary" plain icon="Plus" @click="addStep()">{{ $t('hrmViews.desktopCase.addStep') }}</el-button>
          <el-button size="small" plain @click="toggleCaseEditorMode">{{ caseEditorMode === 'visual' ? $t('hrmViews.desktopCase.switchToJson') : $t('hrmViews.desktopCase.switchToVisual') }}</el-button>
          <el-button v-if="caseEditorMode === 'json'" size="small" type="success" plain @click="applyStepsJsonText">{{ $t('hrmViews.desktopCase.applyJson') }}</el-button>
        </div>
      </div>

      <div v-if="caseEditorMode === 'visual'">
        <el-table :data="form.steps" border table-layout="fixed" max-height="420px" @row-dblclick="openStepDialogByRow">
          <el-table-column label="#" width="60">
            <template #default="scope">{{ scope.$index + 1 }}</template>
          </el-table-column>
          <el-table-column :label="$t('hrmViews.liveRecording.stepName')" prop="stepName" min-width="180" />
          <el-table-column :label="$t('hrmViews.desktopCase.stepLevel')" prop="stepLevel" width="90" />
          <el-table-column :label="$t('hrmViews.liveRecording.action')" min-width="140">
            <template #default="scope">{{ getActionLabel(scope.row.actionType) }}</template>
          </el-table-column>
          <el-table-column :label="$t('hrmViews.desktopCase.summary')" min-width="280" show-overflow-tooltip>
            <template #default="scope">{{ summarizeStep(scope.row) }}</template>
          </el-table-column>
          <el-table-column :label="$t('hrmViews.desktopCase.timeoutMs')" prop="timeoutMs" width="110" />
          <el-table-column :label="$t('hrmViews.desktopCase.baselineCount')" width="90">
            <template #default="scope">{{ scope.row.baselineImages?.length || 0 }}</template>
          </el-table-column>
          <el-table-column :label="$t('hrmViews.common.operate')" width="240" fixed="right">
            <template #default="scope">
              <el-button link type="primary" @click="openStepDialog(scope.$index)">{{ $t('hrmViews.common.edit') }}</el-button>
              <el-button link type="primary" :disabled="scope.$index === 0" @click="moveStep(scope.$index, -1)">{{ $t('hrmViews.desktopCase.moveUp') }}</el-button>
              <el-button link type="primary" :disabled="scope.$index === form.steps.length - 1" @click="moveStep(scope.$index, 1)">{{ $t('hrmViews.desktopCase.moveDown') }}</el-button>
              <el-button link type="danger" @click="removeStep(scope.$index)">{{ $t('hrmViews.common.delete') }}</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
      <div v-else>
        <el-input v-model="stepsJsonText" type="textarea" :rows="18" :placeholder="$t('hrmViews.desktopCase.stepsJsonPlaceholder')" />
      </div>

      <template #footer>
        <el-button @click="showCaseDialog = false">{{ $t('hrmViews.common.cancel') }}</el-button>
        <el-button type="primary" :loading="loading.save" @click="saveCase">{{ $t('hrmViews.common.save') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="showStepDialog" :title="stepEditorContext.mode === 'recording' ? $t('hrmViews.desktopCase.editRecordingStep') : $t('hrmViews.desktopCase.editStep')" width="1180px" destroy-on-close>
      <el-form :model="stepDraft" label-width="110px">
        <el-row :gutter="16">
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.liveRecording.stepName')">
              <el-input v-model="stepDraft.stepName" />
            </el-form-item>
          </el-col>
          <el-col :span="6">
            <el-form-item :label="$t('hrmViews.desktopCase.stepLevel')">
              <el-select v-model="stepDraft.stepLevel" style="width: 100%">
                <el-option label="NAV" value="NAV" />
                <el-option label="MID" value="MID" />
                <el-option label="RES" value="RES" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="6">
            <el-form-item :label="$t('hrmViews.desktopCase.actionType')">
              <el-select v-model="stepDraft.actionType" style="width: 100%" @change="handleStepActionTypeChange">
                <el-option v-for="item in actionOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="6">
            <el-form-item :label="$t('hrmViews.desktopCase.timeoutMs')">
              <el-input-number v-model="stepDraft.timeoutMs" :min="0" :step="500" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="6">
            <el-form-item :label="$t('hrmViews.desktopCase.thinkMs')">
              <el-input-number v-model="stepDraft.params.thinkTimeMs" :min="0" :step="100" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="6">
            <el-form-item :label="$t('hrmViews.desktopCase.continueOnFailure')">
              <el-switch v-model="stepDraft.continueOnFailure" />
            </el-form-item>
          </el-col>
          <el-col :span="6">
            <el-form-item :label="$t('hrmViews.common.enabled')">
              <el-switch v-model="stepDraft.enabled" />
            </el-form-item>
          </el-col>

          <template v-if="['click', 'double_click', 'right_click', 'move', 'find_image', 'wait_image'].includes(stepDraft.actionType)">
            <el-col :span="6">
              <el-form-item :label="$t('hrmViews.desktopCase.coordX')">
                <el-input-number v-model="stepDraft.params.position.x" :min="0" controls-position="right" style="width: 100%" />
              </el-form-item>
            </el-col>
            <el-col :span="6">
              <el-form-item :label="$t('hrmViews.desktopCase.coordY')">
                <el-input-number v-model="stepDraft.params.position.y" :min="0" controls-position="right" style="width: 100%" />
              </el-form-item>
            </el-col>
            <el-col :span="6">
              <el-form-item :label="$t('hrmViews.desktopCase.mouseButton')">
                <el-select v-model="stepDraft.params.button" style="width: 100%" :disabled="stepDraft.actionType === 'right_click'">
                  <el-option label="left" value="left" />
                  <el-option label="right" value="right" />
                  <el-option label="middle" value="middle" />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col v-if="stepDraft.actionType === 'move'" :span="6">
              <el-form-item :label="$t('hrmViews.desktopCase.moveDurationSec')">
                <el-input-number v-model="stepDraft.params.duration" :min="0" :step="0.1" controls-position="right" style="width: 100%" />
              </el-form-item>
            </el-col>
          </template>

          <template v-if="stepDraft.actionType === 'drag'">
            <el-col :span="6">
              <el-form-item :label="$t('hrmViews.desktopCase.startX')">
                <el-input-number v-model="stepDraft.params.position.x" :min="0" controls-position="right" style="width: 100%" />
              </el-form-item>
            </el-col>
            <el-col :span="6">
              <el-form-item :label="$t('hrmViews.desktopCase.startY')">
                <el-input-number v-model="stepDraft.params.position.y" :min="0" controls-position="right" style="width: 100%" />
              </el-form-item>
            </el-col>
            <el-col :span="6">
              <el-form-item :label="$t('hrmViews.desktopCase.endX')">
                <el-input-number v-model="stepDraft.params.endPosition.x" :min="0" controls-position="right" style="width: 100%" />
              </el-form-item>
            </el-col>
            <el-col :span="6">
              <el-form-item :label="$t('hrmViews.desktopCase.endY')">
                <el-input-number v-model="stepDraft.params.endPosition.y" :min="0" controls-position="right" style="width: 100%" />
              </el-form-item>
            </el-col>
            <el-col :span="6">
              <el-form-item :label="$t('hrmViews.desktopCase.mouseButton')">
                <el-select v-model="stepDraft.params.button" style="width: 100%">
                  <el-option label="left" value="left" />
                  <el-option label="right" value="right" />
                  <el-option label="middle" value="middle" />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="6">
              <el-form-item :label="$t('hrmViews.desktopCase.dragDurationSec')">
                <el-input-number v-model="stepDraft.params.duration" :min="0" :step="0.1" controls-position="right" style="width: 100%" />
              </el-form-item>
            </el-col>
            <el-col :span="6">
              <el-form-item :label="$t('hrmViews.desktopCase.preMoveDurationSec')">
                <el-input-number v-model="stepDraft.params.moveDuration" :min="0" :step="0.1" controls-position="right" style="width: 100%" />
              </el-form-item>
            </el-col>
          </template>

          <template v-if="stepDraft.actionType === 'scroll'">
            <el-col :span="6">
              <el-form-item :label="$t('hrmViews.desktopCase.locateX')">
                <el-input-number v-model="stepDraft.params.position.x" :min="0" controls-position="right" style="width: 100%" />
              </el-form-item>
            </el-col>
            <el-col :span="6">
              <el-form-item :label="$t('hrmViews.desktopCase.locateY')">
                <el-input-number v-model="stepDraft.params.position.y" :min="0" controls-position="right" style="width: 100%" />
              </el-form-item>
            </el-col>
            <el-col :span="6">
              <el-form-item :label="$t('hrmViews.desktopCase.verticalScroll')">
                <el-input-number v-model="stepDraft.params.scrollAmount" :step="1" controls-position="right" style="width: 100%" />
              </el-form-item>
            </el-col>
            <el-col :span="6">
              <el-form-item :label="$t('hrmViews.desktopCase.horizontalScroll')">
                <el-input-number v-model="stepDraft.params.horizontalScroll" :step="1" controls-position="right" style="width: 100%" />
              </el-form-item>
            </el-col>
          </template>

          <template v-if="stepDraft.actionType === 'typewrite'">
            <el-col :span="18">
              <el-form-item :label="$t('hrmViews.desktopCase.inputText')">
                <el-input v-model="stepDraft.params.text" type="textarea" :rows="3" />
              </el-form-item>
            </el-col>
            <el-col :span="6">
              <el-form-item :label="$t('hrmViews.desktopCase.typeIntervalSec')">
                <el-input-number v-model="stepDraft.params.interval" :min="0" :step="0.01" controls-position="right" style="width: 100%" />
              </el-form-item>
            </el-col>
          </template>

          <template v-if="stepDraft.actionType === 'press'">
            <el-col :span="12">
              <el-form-item :label="$t('hrmViews.desktopCase.key')">
                <el-select v-model="stepDraft.params.key" filterable allow-create default-first-option style="width: 100%">
                  <el-option v-for="item in pressKeyOptions" :key="item.value" :label="item.label" :value="item.value" />
                </el-select>
              </el-form-item>
            </el-col>
          </template>

          <template v-if="stepDraft.actionType === 'hotkey'">
            <el-col :span="24">
              <el-form-item :label="$t('hrmViews.desktopCase.commonCombo')">
                <el-select v-model="stepUi.hotkeyPreset" clearable :placeholder="$t('hrmViews.desktopCase.commonComboPlaceholder')" style="width: 100%" @change="applyHotkeyPreset">
                  <el-option v-for="item in commonHotkeyOptions" :key="item.label" :label="item.label" :value="item.value" />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="24">
              <el-form-item :label="$t('hrmViews.desktopCase.comboKeys')">
                <el-select v-model="stepDraft.params.keys" multiple filterable allow-create default-first-option style="width: 100%">
                  <el-option v-for="item in pressKeyOptions" :key="item.value" :label="item.label" :value="item.value" />
                </el-select>
              </el-form-item>
            </el-col>
          </template>

          <template v-if="['wait', 'sleep'].includes(stepDraft.actionType)">
            <el-col :span="8">
              <el-form-item :label="$t('hrmViews.desktopCase.waitMs')">
                <el-input-number v-model="stepDraft.params.waitMs" :min="0" :step="500" controls-position="right" style="width: 100%" />
              </el-form-item>
            </el-col>
          </template>

          <template v-if="stepDraft.actionType === 'launch_app'">
            <el-col :span="24">
              <el-form-item :label="$t('hrmViews.desktopCase.appPath')">
                <el-input v-model="stepDraft.params.appPath" />
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item :label="$t('hrmViews.desktopCase.appArgs')">
                <el-input v-model="stepUi.appArgsText" type="textarea" :rows="2" :placeholder="$t('hrmViews.desktopCase.argsPerLine')" />
              </el-form-item>
            </el-col>
            <el-col :span="6">
              <el-form-item :label="$t('hrmViews.desktopCase.launchWaitMs')">
                <el-input-number v-model="stepDraft.params.waitMs" :min="0" :step="500" controls-position="right" style="width: 100%" />
              </el-form-item>
            </el-col>
          </template>
        </el-row>

        <el-divider content-position="left">{{ $t('hrmViews.desktopCase.imageAndAnnotation') }}</el-divider>
        <div class="step-asset-toolbar">
          <el-button size="small" plain @click="openTargetAnnotation">{{ $t('hrmViews.desktopCase.cropTargetImage') }}</el-button>
          <el-button size="small" plain @click="openMaskAnnotation(stepUi.baselineIndex)">{{ $t('hrmViews.desktopCase.annotateMaskRegions') }}</el-button>
          <el-button size="small" plain @click="stepUi.showAdvanced = !stepUi.showAdvanced">{{ stepUi.showAdvanced ? $t('hrmViews.desktopCase.collapseAdvanced') : $t('hrmViews.desktopCase.expandAdvanced') }}</el-button>
        </div>
        <el-row :gutter="16" class="mb12">
          <el-col :span="8">
            <div class="asset-card">
              <div class="asset-card-header">
                <span>{{ $t('hrmViews.desktopCase.targetImage') }}</span>
                <el-tag size="small" :type="stepDraft.targetImage ? 'success' : 'info'">{{ stepDraft.targetImage ? $t('hrmViews.desktopCase.configured') : $t('hrmViews.desktopCase.notConfigured') }}</el-tag>
              </div>
              <el-image v-if="getAssetPreviewSrc(stepDraft.targetImage)" :src="getAssetPreviewSrc(stepDraft.targetImage)" fit="contain" class="asset-preview" :preview-src-list="[getAssetPreviewSrc(stepDraft.targetImage)]" />
              <el-empty v-else :description="$t('hrmViews.desktopCase.noTargetImage')" :image-size="60" />
            </div>
          </el-col>
          <el-col :span="16">
            <div class="asset-card">
              <div class="asset-card-header">
                <span>{{ $t('hrmViews.desktopCase.baselineImage') }}</span>
                <el-tag size="small">{{ $t('hrmViews.desktopCase.imageCount', { count: stepDraft.baselineImages?.length || 0 }) }}</el-tag>
              </div>
              <div v-if="stepDraft.baselineImages?.length" class="baseline-grid">
                <div v-for="(item, index) in stepDraft.baselineImages" :key="item.assetId || item.filePath || index" class="baseline-item">
                  <div class="baseline-item-header">
                    <span>{{ item.resolutionKey || $t('hrmViews.desktopCase.baselineN', { index: index + 1 }) }}</span>
                    <div class="baseline-item-actions">
                      <el-button link type="primary" @click="openBaselineAnnotation(index)">{{ $t('hrmViews.desktopCase.crop') }}</el-button>
                      <el-button link type="danger" @click="removeBaselineImage(index)">{{ $t('hrmViews.common.delete') }}</el-button>
                    </div>
                  </div>
                  <el-image :src="getAssetPreviewSrc(item)" fit="cover" class="thumb-image" :preview-src-list="[getAssetPreviewSrc(item)]" />
                </div>
              </div>
              <el-empty v-else :description="$t('hrmViews.desktopCase.noBaselineImage')" :image-size="60" />
            </div>
          </el-col>
        </el-row>

        <div class="asset-card mb12">
          <div class="asset-card-header">
            <span>{{ $t('hrmViews.desktopCase.maskRegions') }}</span>
            <el-tag size="small">{{ $t('hrmViews.desktopCase.regionCount', { count: stepDraft.maskRegions?.length || 0 }) }}</el-tag>
          </div>
          <el-table v-if="stepDraft.maskRegions?.length" :data="stepDraft.maskRegions" size="small" border max-height="220px">
            <el-table-column label="#" width="54">
              <template #default="scope">{{ scope.$index + 1 }}</template>
            </el-table-column>
            <el-table-column :label="$t('hrmViews.desktopAnnotation.name')" prop="name" min-width="120" />
            <el-table-column label="X" prop="x" width="80" />
            <el-table-column label="Y" prop="y" width="80" />
            <el-table-column :label="$t('hrmViews.desktopAnnotation.width')" prop="width" width="90" />
            <el-table-column :label="$t('hrmViews.desktopAnnotation.height')" prop="height" width="90" />
            <el-table-column :label="$t('hrmViews.desktopAnnotation.type')" width="90">
              <template #default="scope">
                <el-tag :type="scope.row.exclude !== false ? 'danger' : 'success'">{{ scope.row.exclude !== false ? $t('hrmViews.desktopAnnotation.ignore') : $t('hrmViews.desktopAnnotation.keep') }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column :label="$t('hrmViews.common.operate')" width="90" fixed="right">
              <template #default="scope">
                <el-button link type="danger" @click="removeMaskRegion(scope.$index)">{{ $t('hrmViews.common.delete') }}</el-button>
              </template>
            </el-table-column>
          </el-table>
          <el-empty v-else :description="$t('hrmViews.desktopCase.noMaskRegions')" :image-size="60" />
        </div>

        <div v-if="stepUi.showAdvanced">
          <el-divider content-position="left">{{ $t('hrmViews.desktopCase.advancedJson') }}</el-divider>
          <el-row :gutter="16">
            <el-col :span="12">
              <el-form-item :label="$t('hrmViews.desktopCase.targetImageJson')">
                <el-input v-model="stepJson.targetImage" type="textarea" :rows="5" :placeholder="$t('hrmViews.desktopCase.canBeEmpty')" />
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item :label="$t('hrmViews.desktopCase.baselineJson')">
                <el-input v-model="stepJson.baselineImages" type="textarea" :rows="5" :placeholder="$t('hrmViews.desktopCase.imageArrayPlaceholder')" />
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item :label="$t('hrmViews.desktopCase.maskRegionsJson')">
                <el-input v-model="stepJson.maskRegions" type="textarea" :rows="5" placeholder="maskRegions" />
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item :label="$t('hrmViews.desktopCase.compareConfigJson')">
                <el-input v-model="stepJson.compareConfig" type="textarea" :rows="5" :placeholder="$t('hrmViews.desktopCase.compareConfigPlaceholder')" />
              </el-form-item>
            </el-col>
          </el-row>
        </div>
      </el-form>

      <template #footer>
        <el-button @click="showStepDialog = false">{{ $t('hrmViews.common.cancel') }}</el-button>
        <el-button type="primary" :loading="loading.stepSave" @click="saveStepDraft">{{ $t('hrmViews.desktopCase.saveStep') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="showRunDialog" :title="$t('hrmViews.desktopCase.runDialogTitle')" width="640px">
      <el-form :model="runForm" label-width="110px">
        <el-form-item :label="$t('hrmViews.liveRecording.agent')">
          <AgentSelect v-model="runForm.agentId" value-type="agentId" :placeholder="$t('hrmViews.liveRecording.agentPlaceholder')" />
        </el-form-item>
        <el-form-item :label="$t('hrmViews.desktopCase.closeAppOnFinish')">
          <el-switch v-model="runForm.closeAppOnFinish" />
        </el-form-item>
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.runTimeoutSec')">
              <el-input-number v-model="runForm.runTimeoutSec" :min="1" :step="10" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.stepTimeoutMs')">
              <el-input-number v-model="runForm.stepTimeoutMs" :min="500" :step="500" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.stepThinkMs')">
              <el-input-number v-model="runForm.stepThinkTimeMs" :min="0" :step="100" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-divider content-position="left">{{ $t('hrmViews.desktopCase.viewportOverride') }}</el-divider>
        <el-form-item :label="$t('hrmViews.desktopCase.viewportMode')">
          <el-select v-model="runForm.viewportMode" style="width: 100%">
            <el-option v-for="item in viewportModeOptions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
        </el-form-item>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.desktopCase.logicalWidth')">
              <el-input-number v-model="runForm.logicalWidth" :min="1" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.desktopCase.logicalHeight')">
              <el-input-number v-model="runForm.logicalHeight" :min="1" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col v-if="runForm.viewportMode !== 'screen'" :span="12">
            <el-form-item :label="$t('hrmViews.desktopCase.regionWidth')">
              <el-input-number v-model="runForm.viewportWidth" :min="1" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col v-if="runForm.viewportMode !== 'screen'" :span="12">
            <el-form-item :label="$t('hrmViews.desktopCase.regionHeight')">
              <el-input-number v-model="runForm.viewportHeight" :min="1" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col v-if="runForm.viewportMode === 'manual_region'" :span="12">
            <el-form-item :label="$t('hrmViews.desktopCase.regionStartX')">
              <el-input-number v-model="runForm.viewportX" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col v-if="runForm.viewportMode === 'manual_region'" :span="12">
            <el-form-item :label="$t('hrmViews.desktopCase.regionStartY')">
              <el-input-number v-model="runForm.viewportY" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col v-if="runForm.viewportMode === 'active_window'" :span="24">
            <el-form-item :label="$t('hrmViews.desktopCase.autoResizeWindow')">
              <el-switch v-model="runForm.resizeActiveWindow" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item :label="$t('hrmViews.desktopCase.compareConfigOverride')">
          <el-input
            v-model="runForm.compareConfigText"
            type="textarea"
            :rows="6"
            :placeholder="$t('hrmViews.desktopCase.runComparePlaceholder')"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showRunDialog = false">{{ $t('hrmViews.common.cancel') }}</el-button>
        <el-button type="primary" :loading="loading.run" @click="submitRun">{{ $t('hrmViews.desktopCase.startRun') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="showRunDetailDialog" :title="$t('hrmViews.runManager.detailTitle')" width="1200px" destroy-on-close>
      <div v-if="runDetail">
        <el-descriptions :column="3" border class="mb16">
          <el-descriptions-item :label="$t('hrmViews.desktopCase.runId')">{{ runDetail.desktopCaseRunId }}</el-descriptions-item>
          <el-descriptions-item :label="$t('hrmViews.desktopCase.belongCase')">{{ runDetail.caseName || getCaseName(runDetail.desktopCaseId) || runDetail.desktopCaseId }}</el-descriptions-item>
          <el-descriptions-item :label="$t('hrmViews.common.status')">
            <el-tag :type="getRunStatusMeta(runDetail.status).type">{{ getRunStatusMeta(runDetail.status).label }}</el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="Agent">{{ runDetail.agentCode || "-" }}</el-descriptions-item>
          <el-descriptions-item :label="$t('hrmViews.desktopCase.startTime')">{{ formatTime(runDetail.startedAt) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('hrmViews.liveRecording.endTime')">{{ formatTime(runDetail.endedAt) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('hrmViews.desktopCase.duration')">{{ formatDuration(runDetail.durationMs) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('hrmViews.desktopCase.failureReason')" :span="2">{{ runDetail.errorMessage || "-" }}</el-descriptions-item>
        </el-descriptions>

        <div v-if="getAssetPreviewSrc(runDetail.result?.finalScreenshot)" class="image-panel mb16">
          <div class="image-panel-title">{{ $t('hrmViews.desktopCase.finalScreenshot') }}</div>
          <el-image :src="getAssetPreviewSrc(runDetail.result.finalScreenshot)" fit="contain" class="preview-image" :preview-src-list="[getAssetPreviewSrc(runDetail.result.finalScreenshot)]" />
        </div>

        <el-table :data="runDetail.result?.steps || []" border table-layout="fixed" max-height="460px">
          <el-table-column label="#" width="60">
            <template #default="scope">{{ scope.$index + 1 }}</template>
          </el-table-column>
          <el-table-column :label="$t('hrmViews.liveRecording.stepName')" prop="stepName" min-width="180" />
          <el-table-column :label="$t('hrmViews.liveRecording.action')" prop="actionType" min-width="120" />
          <el-table-column :label="$t('hrmViews.common.status')" width="100">
            <template #default="scope">
              <el-tag :type="scope.row.status === 'passed' ? 'success' : 'danger'">{{ scope.row.status }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column :label="$t('hrmViews.desktopCase.duration')" width="100">
            <template #default="scope">{{ formatDuration(scope.row.durationMs) }}</template>
          </el-table-column>
          <el-table-column :label="$t('hrmViews.desktopCase.errorInfo')" min-width="220" show-overflow-tooltip>
            <template #default="scope">{{ scope.row.error || "-" }}</template>
          </el-table-column>
          <el-table-column :label="$t('hrmViews.desktopCase.images')" min-width="280">
            <template #default="scope">
              <div class="run-step-images">
                <el-image v-if="getAssetPreviewSrc(scope.row.currentImage)" :src="getAssetPreviewSrc(scope.row.currentImage)" fit="cover" class="thumb-image" :preview-src-list="[getAssetPreviewSrc(scope.row.currentImage)]" />
                <el-image v-if="getAssetPreviewSrc(scope.row.diffImage)" :src="getAssetPreviewSrc(scope.row.diffImage)" fit="cover" class="thumb-image" :preview-src-list="[getAssetPreviewSrc(scope.row.diffImage)]" />
                <el-image v-if="getAssetPreviewSrc(scope.row.matchedTargetImage)" :src="getAssetPreviewSrc(scope.row.matchedTargetImage)" fit="cover" class="thumb-image" :preview-src-list="[getAssetPreviewSrc(scope.row.matchedTargetImage)]" />
              </div>
            </template>
          </el-table-column>
          <el-table-column :label="$t('hrmViews.common.operate')" width="120" fixed="right">
            <template #default="scope">
              <el-button
                v-if="scope.row.currentImage?.assetId && scope.row.stepId"
                link
                type="warning"
                @click="replaceBaseline(scope.row)"
                v-hasPermi="['hrm:desktopCase:edit']"
              >
                {{ $t('hrmViews.desktopCase.replaceBaseline') }}
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </el-dialog>

    <el-dialog v-model="showRecordingDialog" :title="$t('hrmViews.desktopCase.recordingDialogTitle')" width="980px" destroy-on-close>
      <el-form :model="recordingForm" label-width="120px">
        <el-row :gutter="16">
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.liveRecording.linkedCase')">
              <el-select v-model="recordingForm.desktopCaseId" clearable filterable style="width: 100%">
                <el-option v-for="item in caseOptions" :key="item.desktopCaseId" :label="item.caseName" :value="item.desktopCaseId" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.liveRecording.recordingName')">
              <el-input v-model="recordingForm.sessionName" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.liveRecording.agent')">
              <AgentSelect v-model="recordingForm.agentId" value-type="agentId" only-online :placeholder="$t('hrmViews.liveRecording.agentPlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.desktopCase.closeAppOnStop')">
              <el-switch v-model="recordingForm.closeAppOnStop" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.captureBaseline')">
              <el-switch v-model="recordingForm.captureBaselineAfterAction" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.captureTarget')">
              <el-switch v-model="recordingForm.captureTargetImage" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.includeKeyboardText')">
              <el-switch v-model="recordingForm.includeKeyboardText" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.targetImageSize')">
              <el-input-number v-model="recordingForm.targetImageSize" :min="32" :step="16" controls-position="right" style="width: 100%" :disabled="!recordingForm.captureTargetImage" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.captureDelayMs')">
              <el-input-number v-model="recordingForm.captureDelayMs" :min="0" :step="100" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.doubleClickMs')">
              <el-input-number v-model="recordingForm.doubleClickIntervalMs" :min="120" :step="20" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.dragThresholdPx')">
              <el-input-number v-model="recordingForm.dragThresholdPx" :min="2" :step="1" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.annotationWaitMode')">
              <el-select v-model="recordingForm.annotationWaitMode" style="width: 100%">
                <el-option v-for="item in annotationWaitModeOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <div class="form-tip">
              {{ $t('hrmViews.desktopCase.annotationTip') }}
            </div>
          </el-col>
          <el-col :span="24">
            <el-divider content-position="left">{{ $t('hrmViews.desktopCase.logicalViewport') }}</el-divider>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.viewportMode')">
              <el-select v-model="recordingForm.viewportMode" style="width: 100%">
                <el-option v-for="item in viewportModeOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.logicalWidth')">
              <el-input-number v-model="recordingForm.logicalWidth" :min="1" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.logicalHeight')">
              <el-input-number v-model="recordingForm.logicalHeight" :min="1" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col v-if="recordingForm.viewportMode !== 'screen'" :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.regionWidth')">
              <el-input-number v-model="recordingForm.viewportWidth" :min="1" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col v-if="recordingForm.viewportMode !== 'screen'" :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.regionHeight')">
              <el-input-number v-model="recordingForm.viewportHeight" :min="1" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col v-if="recordingForm.viewportMode === 'manual_region'" :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.regionStartX')">
              <el-input-number v-model="recordingForm.viewportX" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col v-if="recordingForm.viewportMode === 'manual_region'" :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.regionStartY')">
              <el-input-number v-model="recordingForm.viewportY" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col v-if="recordingForm.viewportMode === 'active_window'" :span="8">
            <el-form-item :label="$t('hrmViews.desktopCase.autoResizeWindow')">
              <el-switch v-model="recordingForm.resizeActiveWindow" />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <div class="form-tip">
              {{ $t('hrmViews.desktopCase.viewportScreenTip') }}
            </div>
          </el-col>
          <el-col :span="24">
            <el-form-item :label="$t('hrmViews.desktopCase.launchAppPath')">
              <el-input v-model="recordingForm.appPath" :placeholder="$t('hrmViews.desktopCase.launchAppPathPlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <div class="form-tip">
              {{ $t('hrmViews.desktopCase.launchAppTip') }}
            </div>
          </el-col>
          <el-col :span="24">
            <el-form-item :label="$t('hrmViews.desktopCase.launchArgs')">
              <el-input v-model="recordingForm.appArgsText" type="textarea" :rows="2" :placeholder="$t('hrmViews.desktopCase.argsPerLine')" />
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>

      <div class="recording-toolbar mb12">
        <el-button type="primary" :loading="loading.recording" @click="startRecording">{{ $t('hrmViews.liveRecording.start') }}</el-button>
        <el-button type="warning" :loading="loading.recordingStop" :disabled="!recordingForm.recordingId || loading.recordingStop" @click="stopRecording">{{ $t('hrmViews.liveRecording.stop') }}</el-button>
        <el-button :disabled="!recordingForm.recordingId" @click="refreshRecording">{{ $t('hrmViews.common.refresh') }}</el-button>
      </div>

      <div class="recording-live-header mb12">
        <div class="recording-live-title">
          <span>{{ $t('hrmViews.desktopCase.liveSteps') }}</span>
          <el-tag size="small">{{ $t('hrmViews.desktopCase.stepsUnit', { count: recordingLiveSteps.length }) }}</el-tag>
          <el-tag size="small" :type="liveRecordingStatusMeta.type">{{ liveRecordingStatusMeta.label }}</el-tag>
        </div>
        <span class="recording-live-tip">{{ $t('hrmViews.desktopCase.liveTip') }}</span>
      </div>

      <el-table :data="recordingLiveSteps" border table-layout="fixed" max-height="320px">
        <el-table-column label="#" width="60">
          <template #default="scope">{{ scope.$index + 1 }}</template>
        </el-table-column>
        <el-table-column :label="$t('hrmViews.liveRecording.stepName')" prop="stepName" min-width="200" />
        <el-table-column :label="$t('hrmViews.liveRecording.action')" prop="actionType" min-width="140" />
        <el-table-column :label="$t('hrmViews.desktopCase.summary')" min-width="260" show-overflow-tooltip>
          <template #default="scope">{{ summarizeStep(scope.row) }}</template>
        </el-table-column>
        <el-table-column :label="$t('hrmViews.common.operate')" width="160" fixed="right">
          <template #default="scope">
            <el-button link type="primary" @click="openRecordingStepDialog(scope.row)">{{ $t('hrmViews.desktopCase.editAnnotate') }}</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-dialog>

    <el-dialog v-model="showRecordingDetailDialog" :title="$t('hrmViews.recordingManager.detailTitle')" width="1200px" destroy-on-close>
      <div v-if="recordingDetail">
        <el-descriptions :column="3" border class="mb16">
          <el-descriptions-item :label="$t('hrmViews.liveRecording.recordingId')">{{ recordingDetail.recordingId }}</el-descriptions-item>
          <el-descriptions-item :label="$t('hrmViews.liveRecording.recordingName')">{{ recordingDetail.sessionName }}</el-descriptions-item>
          <el-descriptions-item :label="$t('hrmViews.common.status')">
            <el-tag :type="getRecordingStatusMeta(recordingDetail.status).type">{{ getRecordingStatusMeta(recordingDetail.status).label }}</el-tag>
          </el-descriptions-item>
          <el-descriptions-item :label="$t('hrmViews.liveRecording.linkedCase')">{{ getCaseName(recordingDetail.desktopCaseId) || recordingDetail.desktopCaseId || $t('hrmViews.recordingManager.standalone') }}</el-descriptions-item>
          <el-descriptions-item label="Agent">{{ recordingDetail.agentCode || "-" }}</el-descriptions-item>
          <el-descriptions-item :label="$t('hrmViews.desktopCase.appPath')">{{ recordingDetail.appPath || "-" }}</el-descriptions-item>
        </el-descriptions>
        <div class="mb12">
          <el-button type="success" icon="VideoPlay" :disabled="!canUseRecordingResult(recordingDetail.status)" @click="openReplayDialog(recordingDetail)" v-hasPermi="['hrm:desktopCase:run']">{{ $t('hrmViews.liveRecording.replay') }}</el-button>
          <el-button type="success" plain icon="Plus" :disabled="!canUseRecordingResult(recordingDetail.status)" @click="openRecordingActionDialog('create', recordingDetail)" v-hasPermi="['hrm:desktopCase:add']">{{ $t('hrmViews.liveRecording.saveAsCase') }}</el-button>
          <el-button type="info" plain icon="DocumentAdd" :disabled="!canUseRecordingResult(recordingDetail.status)" @click="openRecordingActionDialog('append', recordingDetail)" v-hasPermi="['hrm:desktopCase:edit']">{{ $t('hrmViews.liveRecording.appendToCase') }}</el-button>
          <el-button type="danger" plain icon="EditPen" :disabled="!canUseRecordingResult(recordingDetail.status)" @click="openRecordingActionDialog('replace', recordingDetail)" v-hasPermi="['hrm:desktopCase:edit']">{{ $t('hrmViews.liveRecording.replaceCase') }}</el-button>
        </div>
        <el-table :data="recordingDetail.steps || []" border table-layout="fixed" max-height="460px">
          <el-table-column label="#" width="60">
            <template #default="scope">{{ scope.$index + 1 }}</template>
          </el-table-column>
          <el-table-column :label="$t('hrmViews.liveRecording.stepName')" prop="stepName" min-width="200" />
          <el-table-column :label="$t('hrmViews.liveRecording.action')" prop="actionType" min-width="120" />
          <el-table-column :label="$t('hrmViews.desktopCase.summary')" min-width="260" show-overflow-tooltip>
            <template #default="scope">{{ summarizeStep(scope.row) }}</template>
          </el-table-column>
          <el-table-column :label="$t('hrmViews.desktopCase.screenshots')" min-width="220">
            <template #default="scope">
              <div class="run-step-images">
                <el-image v-if="getAssetPreviewSrc(scope.row.targetImage)" :src="getAssetPreviewSrc(scope.row.targetImage)" fit="cover" class="thumb-image" :preview-src-list="[getAssetPreviewSrc(scope.row.targetImage)]" />
                <el-image v-for="item in scope.row.baselineImages || []" :key="item.assetId || item.filePath" :src="getAssetPreviewSrc(item)" fit="cover" class="thumb-image" :preview-src-list="[getAssetPreviewSrc(item)]" />
              </div>
            </template>
          </el-table-column>
          <el-table-column :label="$t('hrmViews.common.operate')" width="160" fixed="right">
            <template #default="scope">
              <el-button link type="primary" @click="openRecordingStepDialog(scope.row)">{{ $t('hrmViews.desktopCase.editAnnotate') }}</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </el-dialog>

    <el-dialog v-model="showRecordingActionDialog" :title="recordingActionMode === 'create' ? $t('hrmViews.desktopCase.actionCreateTitle') : $t('hrmViews.desktopCase.actionApplyTitle')" width="700px" destroy-on-close>
      <el-form :model="recordingActionForm" label-width="120px">
        <el-form-item v-if="recordingActionMode === 'create'" :label="$t('hrmViews.desktopCase.newCaseName')">
          <el-input v-model="recordingActionForm.caseName" />
        </el-form-item>
        <template v-else>
          <el-form-item :label="$t('hrmViews.desktopCase.targetCase')">
            <el-select v-model="recordingActionForm.desktopCaseId" filterable style="width: 100%">
              <el-option v-for="item in caseOptions" :key="item.desktopCaseId" :label="item.caseName" :value="item.desktopCaseId" />
            </el-select>
          </el-form-item>
        </template>
        <el-form-item v-if="recordingActionMode === 'create'" :label="$t('hrmViews.webcase.project')">
          <el-select v-model="recordingActionForm.projectId" clearable filterable style="width: 100%">
            <el-option v-for="item in projectOptions" :key="item.projectId" :label="item.projectName" :value="item.projectId" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="recordingActionMode === 'create'" :label="$t('hrmViews.webcase.module')">
          <el-select v-model="recordingActionForm.moduleId" clearable filterable style="width: 100%">
            <el-option v-for="item in actionFormModules" :key="item.moduleId" :label="item.moduleName" :value="item.moduleId" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showRecordingActionDialog = false">{{ $t('hrmViews.common.cancel') }}</el-button>
        <el-button type="primary" :loading="loading.recordingAction" @click="submitRecordingAction">{{ $t('hrmViews.common.confirm') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="showReplayDialog" :title="$t('hrmViews.desktopCase.replayDialogTitle')" width="640px" destroy-on-close>
      <el-form :model="replayForm" label-width="110px">
        <el-form-item :label="$t('hrmViews.liveRecording.agent')">
          <AgentSelect v-model="replayForm.agentId" value-type="agentId" :placeholder="$t('hrmViews.liveRecording.agentPlaceholder')" />
        </el-form-item>
        <el-form-item :label="$t('hrmViews.desktopCase.closeAppOnFinish')">
          <el-switch v-model="replayForm.closeAppOnFinish" />
        </el-form-item>
        <el-divider content-position="left">{{ $t('hrmViews.desktopCase.viewportOverride') }}</el-divider>
        <el-row :gutter="12">
          <el-col :span="24">
            <el-form-item :label="$t('hrmViews.desktopCase.viewportMode')">
              <el-select v-model="replayForm.viewportMode" style="width: 100%">
                <el-option v-for="item in viewportModeOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.desktopCase.logicalWidth')">
              <el-input-number v-model="replayForm.logicalWidth" :min="1" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.desktopCase.logicalHeight')">
              <el-input-number v-model="replayForm.logicalHeight" :min="1" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col v-if="replayForm.viewportMode !== 'screen'" :span="12">
            <el-form-item :label="$t('hrmViews.desktopCase.regionWidth')">
              <el-input-number v-model="replayForm.viewportWidth" :min="1" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col v-if="replayForm.viewportMode !== 'screen'" :span="12">
            <el-form-item :label="$t('hrmViews.desktopCase.regionHeight')">
              <el-input-number v-model="replayForm.viewportHeight" :min="1" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col v-if="replayForm.viewportMode === 'manual_region'" :span="12">
            <el-form-item :label="$t('hrmViews.desktopCase.regionStartX')">
              <el-input-number v-model="replayForm.viewportX" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col v-if="replayForm.viewportMode === 'manual_region'" :span="12">
            <el-form-item :label="$t('hrmViews.desktopCase.regionStartY')">
              <el-input-number v-model="replayForm.viewportY" controls-position="right" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col v-if="replayForm.viewportMode === 'active_window'" :span="24">
            <el-form-item :label="$t('hrmViews.desktopCase.autoResizeWindow')">
              <el-switch v-model="replayForm.resizeActiveWindow" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item :label="$t('hrmViews.desktopCase.compareConfigOverride')">
          <el-input
            v-model="replayForm.compareConfigText"
            type="textarea"
            :rows="6"
            :placeholder="$t('hrmViews.desktopCase.replayComparePlaceholder')"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showReplayDialog = false">{{ $t('hrmViews.common.cancel') }}</el-button>
        <el-button type="primary" :loading="loading.replay" @click="submitReplay">{{ $t('hrmViews.desktopCase.startReplay') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="showDesktopSettingsDialog" :title="$t('hrmViews.desktopCase.desktopSettings')" width="780px" destroy-on-close>
      <el-tabs v-model="settingsActiveTab">
        <!-- Tab1：截图存储（原截图存储弹窗内容） -->
        <el-tab-pane :label="$t('hrmViews.desktopCase.storageTab')" name="storage">
      <el-form :model="storageConfigForm" label-width="120px">
        <el-form-item :label="$t('hrmViews.desktopCase.storageMode')">
          <el-radio-group v-model="storageConfigForm.mode">
            <el-radio :value="'local'">{{ $t('hrmViews.desktopCase.storageLocal') }}</el-radio>
            <el-radio :value="'ftp'">FTP</el-radio>
            <el-radio :value="'sftp'">SFTP</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item :label="$t('hrmViews.desktopCase.localDirectory')">
          <el-input v-model="storageConfigForm.localDirectory" :placeholder="$t('hrmViews.desktopCase.localDirectoryPlaceholder')" />
          <div class="form-tip">{{ $t('hrmViews.desktopCase.currentDefaultDirectory') }}{{ storageConfigForm.effectiveLocalDirectory || '-' }}</div>
        </el-form-item>

        <template v-if="storageConfigForm.mode === 'ftp'">
          <el-divider content-position="left">FTP</el-divider>
          <el-row :gutter="12">
            <el-col :span="12">
              <el-form-item label="Host">
                <el-input v-model="storageConfigForm.ftp.host" />
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item label="Port">
                <el-input-number v-model="storageConfigForm.ftp.port" :min="1" controls-position="right" style="width: 100%" />
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item :label="$t('hrmViews.desktopCase.username')">
                <el-input v-model="storageConfigForm.ftp.username" />
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item :label="$t('hrmViews.desktopCase.password')">
                <el-input v-model="storageConfigForm.ftp.password" type="password" show-password />
              </el-form-item>
            </el-col>
            <el-col :span="24">
              <el-form-item :label="$t('hrmViews.desktopCase.remoteDirectory')">
                <el-input v-model="storageConfigForm.ftp.baseDir" placeholder="/data/api-test-platform/images" />
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item :label="$t('hrmViews.desktopCase.passiveMode')">
                <el-switch v-model="storageConfigForm.ftp.passive" />
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item :label="$t('hrmViews.desktopCase.timeoutSec')">
                <el-input-number v-model="storageConfigForm.ftp.timeoutSec" :min="1" controls-position="right" style="width: 100%" />
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item :label="$t('hrmViews.desktopCase.encoding')">
                <el-input v-model="storageConfigForm.ftp.encoding" />
              </el-form-item>
            </el-col>
          </el-row>
        </template>

        <template v-if="storageConfigForm.mode === 'sftp'">
          <el-divider content-position="left">SFTP</el-divider>
          <div v-if="!storageConfigForm.sftpAvailable" class="form-tip form-tip-warning">
            {{ $t('hrmViews.desktopCase.sftpUnavailableTip') }}
          </div>
          <el-row :gutter="12">
            <el-col :span="12">
              <el-form-item label="Host">
                <el-input v-model="storageConfigForm.sftp.host" />
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item label="Port">
                <el-input-number v-model="storageConfigForm.sftp.port" :min="1" controls-position="right" style="width: 100%" />
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item :label="$t('hrmViews.desktopCase.username')">
                <el-input v-model="storageConfigForm.sftp.username" />
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item :label="$t('hrmViews.desktopCase.password')">
                <el-input v-model="storageConfigForm.sftp.password" type="password" show-password />
              </el-form-item>
            </el-col>
            <el-col :span="24">
              <el-form-item :label="$t('hrmViews.desktopCase.remoteDirectory')">
                <el-input v-model="storageConfigForm.sftp.baseDir" placeholder="/data/api-test-platform/images" />
              </el-form-item>
            </el-col>
            <el-col :span="12">
              <el-form-item :label="$t('hrmViews.desktopCase.timeoutSec')">
                <el-input-number v-model="storageConfigForm.sftp.timeoutSec" :min="1" controls-position="right" style="width: 100%" />
              </el-form-item>
            </el-col>
          </el-row>
        </template>
      </el-form>
        </el-tab-pane>
        <!-- Tab2：图像比对默认管线（hrm.desktop.compare.default，执行/步骤级可覆盖） -->
        <el-tab-pane :label="$t('hrmViews.desktopCase.compareTab')" name="compare">
          <el-alert type="info" :closable="false" show-icon style="margin-bottom: 12px"
            :title="$t('hrmViews.desktopCase.compareDefaultTip')" />
          <el-form :model="compareConfigForm" label-width="150px">
            <el-divider content-position="left">{{ $t('hrmViews.desktopCase.compareSwitches') }}</el-divider>
            <el-row :gutter="12">
              <el-col :span="12">
                <el-form-item :label="$t('hrmViews.desktopCase.useHash')">
                  <el-switch v-model="compareConfigForm.useHash" />
                  <div class="form-tip">{{ $t('hrmViews.desktopCase.useHashTip') }}</div>
                </el-form-item>
              </el-col>
              <el-col :span="12">
                <el-form-item :label="$t('hrmViews.desktopCase.useSsim')">
                  <el-switch v-model="compareConfigForm.useSsim" />
                  <div class="form-tip">{{ $t('hrmViews.desktopCase.useSsimTip') }}</div>
                </el-form-item>
              </el-col>
              <el-col :span="12">
                <el-form-item :label="$t('hrmViews.desktopCase.useOcr')">
                  <el-switch v-model="compareConfigForm.useOcr" />
                  <div class="form-tip">{{ $t('hrmViews.desktopCase.useOcrTip') }}</div>
                </el-form-item>
              </el-col>
              <el-col :span="12">
                <el-form-item :label="$t('hrmViews.desktopCase.useLocalDiff')">
                  <el-switch v-model="compareConfigForm.useLocalDiff" />
                  <div class="form-tip">{{ $t('hrmViews.desktopCase.useLocalDiffTip') }}</div>
                </el-form-item>
              </el-col>
              <el-col :span="12">
                <el-form-item :label="$t('hrmViews.desktopCase.useFullDiff')">
                  <el-switch v-model="compareConfigForm.useFullDiff" />
                  <div class="form-tip">{{ $t('hrmViews.desktopCase.useFullDiffTip') }}</div>
                </el-form-item>
              </el-col>
            </el-row>
            <el-divider content-position="left">{{ $t('hrmViews.desktopCase.thresholds') }}</el-divider>
            <el-row :gutter="12">
              <el-col :span="12">
                <el-form-item :label="$t('hrmViews.desktopCase.hashThreshold')">
                  <el-input-number v-model="compareConfigForm.hashThreshold" :min="0" :max="64" controls-position="right" style="width: 100%" />
                  <div class="form-tip">{{ $t('hrmViews.desktopCase.hashThresholdTip') }}</div>
                </el-form-item>
              </el-col>
              <el-col :span="12">
                <el-form-item :label="$t('hrmViews.desktopCase.ssimThreshold')">
                  <el-input-number v-model="compareConfigForm.ssimThreshold" :min="0" :max="1" :step="0.001" :precision="3" controls-position="right" style="width: 100%" />
                  <div class="form-tip">{{ $t('hrmViews.desktopCase.ssimThresholdTip') }}</div>
                </el-form-item>
              </el-col>
              <el-col :span="12">
                <el-form-item :label="$t('hrmViews.desktopCase.pixelDiffThreshold')">
                  <el-input-number v-model="compareConfigForm.pixelDiffThreshold" :min="0" :max="1" :step="0.001" :precision="3" controls-position="right" style="width: 100%" />
                  <div class="form-tip">{{ $t('hrmViews.desktopCase.pixelDiffThresholdTip') }}</div>
                </el-form-item>
              </el-col>
              <el-col :span="12">
                <el-form-item :label="$t('hrmViews.desktopCase.templateThreshold')">
                  <el-input-number v-model="compareConfigForm.templateThreshold" :min="0" :max="1" :step="0.01" :precision="2" controls-position="right" style="width: 100%" />
                  <div class="form-tip">{{ $t('hrmViews.desktopCase.templateThresholdTip') }}</div>
                </el-form-item>
              </el-col>
            </el-row>
            <el-divider content-position="left">{{ $t('hrmViews.desktopCase.preprocess') }}</el-divider>
            <el-row :gutter="12">
              <el-col :span="12">
                <el-form-item :label="$t('hrmViews.desktopCase.grayscale')">
                  <el-switch v-model="compareConfigForm.preprocessGrayscale" />
                  <div class="form-tip">{{ $t('hrmViews.desktopCase.grayscaleTip') }}</div>
                </el-form-item>
              </el-col>
              <el-col :span="12">
                <el-form-item :label="$t('hrmViews.desktopCase.blur')">
                  <el-switch v-model="compareConfigForm.preprocessBlur" />
                  <div class="form-tip">{{ $t('hrmViews.desktopCase.blurTip') }}</div>
                </el-form-item>
              </el-col>
              <el-col :span="12">
                <el-form-item :label="$t('hrmViews.desktopCase.blurKernel')">
                  <el-input-number v-model="compareConfigForm.blurKernel" :min="1" :max="31" :step="2" controls-position="right" style="width: 100%" />
                  <div class="form-tip">{{ $t('hrmViews.desktopCase.blurKernelTip') }}</div>
                </el-form-item>
              </el-col>
            </el-row>
          </el-form>
        </el-tab-pane>
      </el-tabs>
      <template #footer>
        <el-button @click="showDesktopSettingsDialog = false">{{ $t('hrmViews.common.cancel') }}</el-button>
        <el-button type="primary" :loading="loading.storageConfig || loading.compareConfig" @click="saveDesktopSettings">{{ $t('hrmViews.common.save') }}</el-button>
      </template>
    </el-dialog>

    <DesktopAnnotationDialog
      v-model="showAnnotationDialog"
      :title="annotationDialog.title"
      :mode="annotationDialog.mode"
      :source-asset="annotationDialog.sourceAsset"
      :source-src="annotationDialog.sourceSrc"
      :initial-crop-rect="annotationDialog.initialCropRect"
      :initial-regions="annotationDialog.initialRegions"
      @confirm="handleAnnotationConfirm"
    />
  </div>
</template>

<script setup name="desktopcase">
import { computed, getCurrentInstance, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import DesktopAnnotationDialog from './components/DesktopAnnotationDialog.vue'

import {
  addDesktopCase,
  applyDesktopRecording,
  delDesktopCase,
  getDesktopCase,
  getDesktopCompareConfig,
  getDesktopStorageConfig,
  getDesktopRecording,
  getDesktopRun,
  listDesktopCase,
  listDesktopRecording,
  listDesktopRun,
  replaceDesktopBaseline,
  replayDesktopRecording,
  runDesktopCase,
  saveDesktopRecordingAsCase,
  saveDesktopCompareConfig,
  saveDesktopStorageConfig,
  startDesktopRecording,
  stopDesktopRecording,
  updateDesktopCase,
  updateDesktopRecordingEvent
} from '@/api/hrm/desktop_case'
import { showModulList } from '@/api/hrm/module'
import { listProject } from '@/api/hrm/project'
import AgentSelect from '@/components/common/AgentSelect.vue'

const { t } = useI18n()
const { proxy } = getCurrentInstance()

// 动作类型选项：label 走 i18n（computed 保证语言切换响应），value 为动作标识（逻辑值，保留原样）。
const actionOptions = computed(() => [
  { label: t('hrmViews.desktopActions.click'), value: 'click' },
  { label: t('hrmViews.desktopActions.doubleClick'), value: 'double_click' },
  { label: t('hrmViews.desktopActions.rightClick'), value: 'right_click' },
  { label: t('hrmViews.desktopActions.move'), value: 'move' },
  { label: t('hrmViews.desktopActions.drag'), value: 'drag' },
  { label: t('hrmViews.desktopActions.scroll'), value: 'scroll' },
  { label: t('hrmViews.desktopActions.typewrite'), value: 'typewrite' },
  { label: t('hrmViews.desktopActions.press'), value: 'press' },
  { label: t('hrmViews.desktopActions.hotkey'), value: 'hotkey' },
  { label: t('hrmViews.desktopActions.wait'), value: 'wait' },
  { label: t('hrmViews.desktopActions.findImage'), value: 'find_image' },
  { label: t('hrmViews.desktopActions.waitImage'), value: 'wait_image' },
  { label: t('hrmViews.desktopActions.assertVisual'), value: 'assert_visual' },
  { label: t('hrmViews.desktopActions.launchApp'), value: 'launch_app' },
  { label: t('hrmViews.desktopActions.closeApp'), value: 'close_app' }
])

const alphabetKeyOptions = 'abcdefghijklmnopqrstuvwxyz'.split('').map((value) => ({ label: value.toUpperCase(), value }))
const numberKeyOptions = Array.from({ length: 10 }, (_, index) => ({ label: `${index}`, value: `${index}` }))
const functionKeyOptions = Array.from({ length: 24 }, (_, index) => ({ label: `F${index + 1}`, value: `f${index + 1}` }))
const symbolKeyOptions = [
  { label: '`', value: '`' },
  { label: '-', value: '-' },
  { label: '=', value: '=' },
  { label: '[', value: '[' },
  { label: ']', value: ']' },
  { label: '\\', value: '\\' },
  { label: ';', value: ';' },
  { label: '\'', value: '\'' },
  { label: ',', value: ',' },
  { label: '.', value: '.' },
  { label: '/', value: '/' }
]
const numpadKeyOptions = [
  ...Array.from({ length: 10 }, (_, index) => ({ label: `Num ${index}`, value: `num${index}` })),
  { label: 'Num .', value: 'decimal' },
  { label: 'Num /', value: 'divide' },
  { label: 'Num *', value: 'multiply' },
  { label: 'Num -', value: 'subtract' },
  { label: 'Num +', value: 'add' },
  { label: 'Num Separator', value: 'separator' }
]
const advancedKeyOptions = [
  { label: 'Caps Lock', value: 'capslock' },
  { label: 'Num Lock', value: 'numlock' },
  { label: 'Scroll Lock', value: 'scrolllock' },
  { label: 'Pause', value: 'pause' },
  { label: 'Print Screen', value: 'printscreen' },
  { label: 'Apps/Menu', value: 'apps' },
  { label: 'Ctrl Left', value: 'ctrlleft' },
  { label: 'Ctrl Right', value: 'ctrlright' },
  { label: 'Shift Left', value: 'shiftleft' },
  { label: 'Shift Right', value: 'shiftright' },
  { label: 'Alt Left', value: 'altleft' },
  { label: 'Alt Right', value: 'altright' },
  { label: 'Win Left', value: 'winleft' },
  { label: 'Win Right', value: 'winright' },
  { label: 'Browser Back', value: 'browserback' },
  { label: 'Browser Forward', value: 'browserforward' },
  { label: 'Browser Refresh', value: 'browserrefresh' },
  { label: 'Browser Search', value: 'browsersearch' },
  { label: 'Browser Home', value: 'browserhome' },
  { label: 'Browser Stop', value: 'browserstop' },
  { label: 'Volume Mute', value: 'volumemute' },
  { label: 'Volume Down', value: 'volumedown' },
  { label: 'Volume Up', value: 'volumeup' },
  { label: 'Media Play/Pause', value: 'playpause' },
  { label: 'Media Next', value: 'nexttrack' },
  { label: 'Media Previous', value: 'prevtrack' },
  { label: 'Media Stop', value: 'stop' },
  { label: 'Launch Mail', value: 'launchmail' },
  { label: 'Launch App1', value: 'launchapp1' },
  { label: 'Launch App2', value: 'launchapp2' }
]

const pressKeyOptions = [
  { label: 'Enter', value: 'enter' },
  { label: 'Tab', value: 'tab' },
  { label: 'Esc', value: 'esc' },
  { label: 'Space', value: 'space' },
  { label: 'Backspace', value: 'backspace' },
  { label: 'Delete', value: 'delete' },
  { label: 'Insert', value: 'insert' },
  { label: 'Home', value: 'home' },
  { label: 'End', value: 'end' },
  { label: 'Page Up', value: 'pageup' },
  { label: 'Page Down', value: 'pagedown' },
  { label: 'Up', value: 'up' },
  { label: 'Down', value: 'down' },
  { label: 'Left', value: 'left' },
  { label: 'Right', value: 'right' },
  { label: 'Ctrl', value: 'ctrl' },
  { label: 'Shift', value: 'shift' },
  { label: 'Alt', value: 'alt' },
  { label: 'Win', value: 'win' },
  ...functionKeyOptions,
  ...numberKeyOptions,
  ...alphabetKeyOptions,
  ...symbolKeyOptions,
  ...numpadKeyOptions,
  ...advancedKeyOptions
]

// 常用快捷键组合：label 走 i18n，value 为按键数组（逻辑值，保留原样）。
const commonHotkeyOptions = computed(() => [
  { label: t('hrmViews.hotkeyPresets.copy'), value: ['ctrl', 'c'] },
  { label: t('hrmViews.hotkeyPresets.paste'), value: ['ctrl', 'v'] },
  { label: t('hrmViews.hotkeyPresets.cut'), value: ['ctrl', 'x'] },
  { label: t('hrmViews.hotkeyPresets.selectAll'), value: ['ctrl', 'a'] },
  { label: t('hrmViews.hotkeyPresets.find'), value: ['ctrl', 'f'] },
  { label: t('hrmViews.hotkeyPresets.print'), value: ['ctrl', 'p'] },
  { label: t('hrmViews.hotkeyPresets.save'), value: ['ctrl', 's'] },
  { label: t('hrmViews.hotkeyPresets.saveAs'), value: ['ctrl', 'shift', 's'] },
  { label: t('hrmViews.hotkeyPresets.undo'), value: ['ctrl', 'z'] },
  { label: t('hrmViews.hotkeyPresets.redo'), value: ['ctrl', 'y'] },
  { label: t('hrmViews.hotkeyPresets.copyInsert'), value: ['ctrl', 'insert'] },
  { label: t('hrmViews.hotkeyPresets.pasteInsert'), value: ['shift', 'insert'] },
  { label: t('hrmViews.hotkeyPresets.cutDelete'), value: ['shift', 'delete'] },
  { label: t('hrmViews.hotkeyPresets.closeWindow'), value: ['alt', 'f4'] },
  { label: t('hrmViews.hotkeyPresets.switchWindow'), value: ['alt', 'tab'] },
  { label: t('hrmViews.hotkeyPresets.taskManager'), value: ['ctrl', 'shift', 'esc'] },
  { label: t('hrmViews.hotkeyPresets.run'), value: ['win', 'r'] },
  { label: t('hrmViews.hotkeyPresets.explorer'), value: ['win', 'e'] },
  { label: t('hrmViews.hotkeyPresets.showDesktop'), value: ['win', 'd'] }
])

// 执行状态选项：label 走 i18n，value 为状态枚举值（逻辑值，保留原样）。
const runStatusOptions = computed(() => [
  { value: 1, label: t('hrmViews.runStatus.success'), type: 'success' },
  { value: 2, label: t('hrmViews.runStatus.failed'), type: 'danger' },
  { value: 9, label: t('hrmViews.runStatus.running'), type: 'warning' }
])

// 录制状态选项：label 走 i18n，value 为状态枚举值（逻辑值，保留原样）。
const recordingStatusOptions = computed(() => [
  { value: 1, label: t('hrmViews.recordingStatus.draft'), type: 'info' },
  { value: 2, label: t('hrmViews.recordingStatus.running'), type: 'warning' },
  { value: 3, label: t('hrmViews.recordingStatus.done'), type: 'success' },
  { value: 4, label: t('hrmViews.recordingStatus.failed'), type: 'danger' },
  { value: 5, label: t('hrmViews.recordingStatus.stopped'), type: 'info' }
])

// 视口模式选项：label 走 i18n，value 为模式标识（逻辑值，保留原样）。
const viewportModeOptions = computed(() => [
  { label: t('hrmViews.desktopViewport.fullScreen'), value: 'screen' },
  { label: t('hrmViews.desktopViewport.activeWindow'), value: 'active_window' },
  { label: t('hrmViews.desktopViewport.manualRegion'), value: 'manual_region' }
])

// 录制中标注等待模式选项：label 走 i18n，value 为模式标识（逻辑值，保留原样）。
const annotationWaitModeOptions = computed(() => [
  { label: t('hrmViews.annotationWait.disabled'), value: 'disabled' },
  { label: t('hrmViews.annotationWait.afterCapture'), value: 'after_capture' },
  { label: t('hrmViews.annotationWait.beforeCapture'), value: 'before_capture' }
])

const activeTab = ref('case')
const projectOptions = ref([])
const moduleOptions = ref([])
const caseSourceOptions = ref([])
const pageDataList = ref([])
const runRecordList = ref([])
const recordingList = ref([])
const total = ref(0)
const runTotal = ref(0)
const recordingTotal = ref(0)

const loading = reactive({
  page: false,
  save: false,
  storageConfig: false,
  compareConfig: false,
  stepSave: false,
  run: false,
  runPage: false,
  runDetail: false,
  recording: false,
  recordingStop: false,
  recordingPage: false,
  recordingDetail: false,
  recordingAction: false,
  replay: false
})

const queryParams = reactive({
  pageNum: 1,
  pageSize: 10,
  caseName: undefined,
  projectId: undefined,
  moduleId: undefined
})

const runQueryParams = reactive({
  pageNum: 1,
  pageSize: 10,
  desktopCaseId: undefined,
  status: undefined,
  agentCode: undefined
})

const recordingQueryParams = reactive({
  pageNum: 1,
  pageSize: 10,
  sessionName: undefined,
  desktopCaseId: undefined,
  status: undefined
})

const showCaseDialog = ref(false)
const showStepDialog = ref(false)
const showRunDialog = ref(false)
const showRunDetailDialog = ref(false)
const showRecordingDialog = ref(false)
const showRecordingDetailDialog = ref(false)
const showRecordingActionDialog = ref(false)
const showReplayDialog = ref(false)
const showDesktopSettingsDialog = ref(false)
const settingsActiveTab = ref('storage')
const showAnnotationDialog = ref(false)

function createViewportFields(source = {}) {
  return {
    viewportMode: source?.viewportMode || source?.viewport_mode || 'screen',
    viewportX: source?.viewportX ?? source?.viewport_x,
    viewportY: source?.viewportY ?? source?.viewport_y,
    viewportWidth: source?.viewportWidth ?? source?.viewport_width,
    viewportHeight: source?.viewportHeight ?? source?.viewport_height,
    logicalWidth: source?.logicalWidth ?? source?.logical_width,
    logicalHeight: source?.logicalHeight ?? source?.logical_height,
    resizeActiveWindow: Boolean(source?.resizeActiveWindow ?? source?.resize_active_window ?? false)
  }
}

function buildViewportPayload(source = {}) {
  const payload = createViewportFields(source)
  const isDefaultScreen = payload.viewportMode === 'screen'
    && payload.viewportX === undefined
    && payload.viewportY === undefined
    && payload.viewportWidth === undefined
    && payload.viewportHeight === undefined
    && payload.logicalWidth === undefined
    && payload.logicalHeight === undefined
    && !payload.resizeActiveWindow
  if (isDefaultScreen) {
    return {}
  }
  const result = { viewportMode: payload.viewportMode }
  ;['viewportX', 'viewportY', 'viewportWidth', 'viewportHeight', 'logicalWidth', 'logicalHeight'].forEach((key) => {
    if (payload[key] !== undefined && payload[key] !== null && payload[key] !== '') {
      result[key] = Number(payload[key])
    }
  })
  if (payload.resizeActiveWindow) {
    result.resizeActiveWindow = true
  }
  return result
}

function mergeRuntimeSettingsWithViewport(runtimeSettings = {}, source = {}) {
  const merged = { ...(runtimeSettings || {}) }
  ;['viewportMode', 'viewportX', 'viewportY', 'viewportWidth', 'viewportHeight', 'logicalWidth', 'logicalHeight', 'resizeActiveWindow'].forEach((key) => {
    delete merged[key]
  })
  return {
    ...merged,
    ...buildViewportPayload(source)
  }
}

function createStorageConfigForm() {
  return {
    mode: 'local',
    localDirectory: '',
    ftp: {
      host: '',
      port: 21,
      username: '',
      password: '',
      baseDir: '',
      passive: true,
      timeoutSec: 15,
      encoding: 'utf-8'
    },
    sftp: {
      host: '',
      port: 22,
      username: '',
      password: '',
      baseDir: '',
      timeoutSec: 15
    },
    effectiveLocalDirectory: '',
    sftpAvailable: false
  }
}

function createDefaultStep(actionType = 'click') {
  return {
    stepId: undefined,
    stepName: t('hrmViews.desktopCase.newStepName'),
    stepLevel: 'MID',
    actionType,
    enabled: true,
    timeoutMs: undefined,
    continueOnFailure: false,
    recordOrigin: 'manual',
    params: {
      position: { x: 0, y: 0 },
      endPosition: { x: 0, y: 0 },
      offset: { dx: 0, dy: 0 },
      button: 'left',
      clicks: 1,
      duration: 0.2,
      moveDuration: 0,
      scrollAmount: -1,
      horizontalScroll: 0,
      text: '',
      interval: 0.02,
      key: 'enter',
      keys: [],
      thinkTimeMs: 0,
      waitMs: 1000,
      appPath: '',
      appArgs: []
    },
    targetImage: null,
    baselineImages: [],
    maskRegions: [],
    compareConfig: {},
    rawEvent: {}
  }
}

function createEmptyCase() {
  return {
    desktopCaseId: undefined,
    caseName: '',
    projectId: undefined,
    moduleId: undefined,
    appPath: '',
    appArgsText: '',
    runtimeSettings: {},
    notes: '',
    status: 2,
    steps: [],
    ...createViewportFields()
  }
}

function createRunForm() {
  return {
    agentId: undefined,
    closeAppOnFinish: true,
    runTimeoutSec: 120,
    stepTimeoutMs: undefined,
    stepThinkTimeMs: undefined,
    compareConfigText: '',
    ...createViewportFields()
  }
}

function createRecordingForm() {
  return {
    recordingId: undefined,
    desktopCaseId: undefined,
    sessionName: '',
    agentId: undefined,
    appPath: '',
    appArgsText: '',
    closeAppOnStop: true,
    captureBaselineAfterAction: true,
    captureTargetImage: true,
    targetImageSize: 96,
    captureDelayMs: 400,
    includeKeyboardText: true,
    doubleClickIntervalMs: 320,
    dragThresholdPx: 12,
    annotationWaitMode: 'disabled',
    ...createViewportFields()
  }
}

function createRecordingActionForm() {
  return {
    recordingId: undefined,
    desktopCaseId: undefined,
    caseName: '',
    projectId: undefined,
    moduleId: undefined
  }
}

function createReplayForm() {
  return {
    recordingId: undefined,
    agentId: undefined,
    closeAppOnFinish: true,
    compareConfigText: '',
    ...createViewportFields()
  }
}

const form = ref(createEmptyCase())
const caseEditorMode = ref('visual')
const stepsJsonText = ref('[]')
const stepEditIndex = ref(-1)
const stepDraft = ref(createDefaultStep())
const stepUi = reactive({
  appArgsText: '',
  baselineIndex: 0,
  showAdvanced: false,
  hotkeyPreset: undefined
})
const stepJson = reactive({ targetImage: '', baselineImages: '[]', maskRegions: '[]', compareConfig: '{}' })
const stepEditorContext = reactive({
  mode: 'case',
  caseIndex: -1,
  recordingId: undefined,
  eventId: undefined,
  eventIndex: undefined
})
const annotationDialog = reactive({
  mode: 'mask',
  title: '',
  sourceAsset: null,
  sourceSrc: '',
  initialCropRect: null,
  initialRegions: []
})

const selectedCase = ref(null)
const runForm = ref(createRunForm())
const runDetail = ref(null)
const recordingForm = ref(createRecordingForm())
const recordingDetail = ref(null)
const recordingLiveSteps = ref([])
const recordingActionMode = ref('create')
const recordingActionForm = ref(createRecordingActionForm())
const replayForm = ref(createReplayForm())
const storageConfigForm = ref(createStorageConfigForm())

/** 图像比对默认管线表单（后端 DesktopComparePipelineModel 的 camelCase 字段） */
function createCompareConfigForm(source = {}) {
  return {
    useHash: source?.useHash ?? true,
    useSsim: source?.useSsim ?? true,
    useOcr: source?.useOcr ?? false,
    useLocalDiff: source?.useLocalDiff ?? true,
    useFullDiff: source?.useFullDiff ?? true,
    hashThreshold: source?.hashThreshold ?? 6,
    ssimThreshold: source?.ssimThreshold ?? 0.995,
    pixelDiffThreshold: source?.pixelDiffThreshold ?? 0.01,
    templateThreshold: source?.templateThreshold ?? 0.9,
    preprocessGrayscale: source?.preprocessGrayscale ?? true,
    preprocessBlur: source?.preprocessBlur ?? true,
    blurKernel: source?.blurKernel ?? 3
  }
}
const compareConfigForm = ref(createCompareConfigForm())

let recordingTimer = null
let annotationApplyHandler = null

function cloneData(value) {
  return JSON.parse(JSON.stringify(value))
}

function safeJsonStringify(value) {
  return JSON.stringify(value === undefined ? null : value, null, 2)
}

function parseJsonText(text, fallback, label) {
  if (!text || !`${text}`.trim()) {
    return cloneData(fallback)
  }
  try {
    return JSON.parse(text)
  } catch (error) {
    throw new Error(`${label} ${t('hrmViews.jsonParse.parseFailedColon')}${error.message}`)
  }
}

function parseOptionalJsonObject(text, label) {
  const raw = `${text || ''}`.trim()
  if (!raw) return undefined
  const parsed = parseJsonText(raw, {}, label)
  if (!parsed || Array.isArray(parsed) || typeof parsed !== 'object') {
    throw new Error(`${label} ${t('hrmViews.jsonParse.mustBeObject')}`)
  }
  return parsed
}

function parseArgsText(text) {
  return `${text || ''}`
    .split(/\r?\n/)
    .map((item) => item.trim())
    .filter(Boolean)
}

function buildDataImageSrc(imageBase64) {
  if (!imageBase64) return ''
  return `${imageBase64}`.startsWith('data:') ? `${imageBase64}` : `data:image/png;base64,${imageBase64}`
}

function buildApiUrl(url) {
  const raw = `${url || ''}`.trim()
  if (!raw) return ''
  if (/^(?:https?:)?\/\//i.test(raw) || raw.startsWith('data:')) {
    return raw
  }
  const baseApi = `${window.BASE_API || ''}`.replace(/\/$/, '')
  const normalizedPath = raw.startsWith('/') ? raw : `/${raw}`
  return baseApi ? `${baseApi}${normalizedPath}` : normalizedPath
}

function getAssetPreviewSrc(asset) {
  if (!asset) return ''
  if (asset.imageBase64 || asset.image_base64) {
    return buildDataImageSrc(asset.imageBase64 || asset.image_base64)
  }
  return buildApiUrl(asset.previewUrl || asset.preview_url || asset.filePath || asset.file_path || '')
}

function sanitizeAssetForPersist(asset) {
  if (!asset || typeof asset !== 'object') return asset
  const normalized = cloneData(asset)
  delete normalized.previewUrl
  delete normalized.preview_url
  if ((normalized.assetId || normalized.asset_id) && (normalized.imageBase64 || normalized.image_base64)) {
    delete normalized.imageBase64
    delete normalized.image_base64
  }
  return normalized
}

function sanitizeStepForPersist(step, index = 0) {
  const normalized = normalizeStep(step, index)
  normalized.targetImage = sanitizeAssetForPersist(normalized.targetImage)
  normalized.baselineImages = (normalized.baselineImages || []).map((item) => sanitizeAssetForPersist(item)).filter(Boolean)
  return normalized
}

function normalizeStep(step, index = 0) {
  const base = createDefaultStep(step?.actionType || 'click')
  const normalized = {
    ...base,
    ...cloneData(step || {}),
    stepName: step?.stepName || step?.step_name || t('hrmViews.desktopCase.stepN', { index: index + 1 }),
    stepLevel: step?.stepLevel || step?.step_level || 'MID',
    actionType: step?.actionType || step?.action_type || 'click',
    params: {
      ...base.params,
      ...(step?.params || {})
    },
    targetImage: step?.targetImage || step?.target_image || null,
    baselineImages: step?.baselineImages || step?.baseline_images || [],
    maskRegions: step?.maskRegions || step?.mask_regions || [],
    compareConfig: {
      ...base.compareConfig,
      ...(step?.compareConfig || step?.compare_config || {})
    },
    rawEvent: step?.rawEvent || step?.raw_event || {}
  }
  if (!normalized.params.position) {
    normalized.params.position = { x: 0, y: 0 }
  }
  if (!normalized.params.endPosition) {
    normalized.params.endPosition = {
      x: normalized.params.position.x ?? 0,
      y: normalized.params.position.y ?? 0
    }
  }
  if (!normalized.params.offset) {
    normalized.params.offset = {
      dx: (normalized.params.endPosition?.x ?? 0) - (normalized.params.position?.x ?? 0),
      dy: (normalized.params.endPosition?.y ?? 0) - (normalized.params.position?.y ?? 0)
    }
  }
  if (!Array.isArray(normalized.params.keys)) {
    normalized.params.keys = []
  }
  const thinkTimeMs = Number(normalized.params.thinkTimeMs ?? normalized.params.think_time_ms ?? 0)
  normalized.params.thinkTimeMs = Number.isFinite(thinkTimeMs) && thinkTimeMs >= 0 ? Math.round(thinkTimeMs) : 0
  delete normalized.params.think_time_ms
  normalized.params.appArgs = Array.isArray(normalized.params.appArgs) ? normalized.params.appArgs : []
  normalized.params.button = normalized.params.button || 'left'
  return normalized
}

function normalizeCase(data) {
  const base = createEmptyCase()
  const runtimeSettings = cloneData(data?.runtimeSettings || data?.runtime_settings || {})
  return {
    ...base,
    ...cloneData(data || {}),
    runtimeSettings,
    ...createViewportFields(runtimeSettings),
    appArgsText: (data?.appArgs || data?.app_args || []).join('\n'),
    steps: (data?.steps || []).map((item, index) => normalizeStep(item, index))
  }
}

function buildRecordingSteps(detail) {
  const events = detail?.events || []
  return events.map((item, index) => ({
    ...normalizeStep(item?.payload || {}, index),
    eventId: item?.eventId || item?.event_id,
    eventIndex: item?.eventIndex || item?.event_index || index + 1,
    recordingId: item?.recordingId || item?.recording_id || detail?.recordingId
  }))
}

function normalizeRecordingDetail(detail) {
  const normalized = cloneData(detail || {})
  normalized.steps = buildRecordingSteps(normalized)
  return normalized
}

function extractRows(response) {
  return response?.rows || response?.data?.rows || response?.data || []
}

function padTimeValue(value) {
  return `${value}`.padStart(2, '0')
}

function normalizeDateValue(value) {
  if (value instanceof Date) {
    return Number.isNaN(value.getTime()) ? null : value
  }
  if (Array.isArray(value) && value.length >= 3) {
    const [year, month, day, hour = 0, minute = 0, second = 0] = value.map((item) => Number(item))
    if ([year, month, day].every((item) => Number.isFinite(item) && item > 0)) {
      const date = new Date(
        year,
        Math.max(month - 1, 0),
        day,
        Number.isFinite(hour) ? hour : 0,
        Number.isFinite(minute) ? minute : 0,
        Number.isFinite(second) ? second : 0
      )
      return Number.isNaN(date.getTime()) ? null : date
    }
  }
  if (value && typeof value === 'object') {
    if (typeof value.toDate === 'function') {
      const date = value.toDate()
      if (date instanceof Date && !Number.isNaN(date.getTime())) {
        return date
      }
    }
    const year = Number(value.year ?? value.y)
    const month = Number(value.month ?? value.m)
    const day = Number(value.day ?? value.d)
    if ([year, month, day].every((item) => Number.isFinite(item) && item > 0)) {
      const hour = Number(value.hour ?? value.h ?? value.hours ?? 0)
      const minute = Number(value.minute ?? value.i ?? value.minutes ?? 0)
      const second = Number(value.second ?? value.s ?? value.seconds ?? 0)
      const date = new Date(year, month - 1, day, hour || 0, minute || 0, second || 0)
      return Number.isNaN(date.getTime()) ? null : date
    }
    return null
  }
  const raw = `${value ?? ''}`.trim()
  if (!raw) return null
  if (/^[0-9]+$/.test(raw)) {
    let numeric = Number(raw)
    if (raw.length === 10) {
      numeric *= 1000
    }
    const date = new Date(numeric)
    return Number.isNaN(date.getTime()) ? null : date
  }
  const normalized = raw.includes('T') || /(?:Z|[+-]\d{2}:?\d{2})$/.test(raw)
    ? raw
    : raw.replace(/-/g, '/').replace(/\.\d{3,6}/, '')
  const date = new Date(normalized)
  return Number.isNaN(date.getTime()) ? null : date
}

function formatTime(value) {
  if (value === undefined || value === null || value === '') return '-'
  const pattern = '{y}-{m}-{d} {h}:{i}:{s}'
  if (proxy?.parseTime) {
    const formatted = proxy.parseTime(value, pattern)
    if (formatted && !formatted.includes('NaN') && formatted !== '0-0-0 0:0:0') {
      return formatted
    }
  }
  const date = normalizeDateValue(value)
  if (!date) return `${value}`
  if (proxy?.parseTime) {
    const fallbackFormatted = proxy.parseTime(date, pattern)
    if (fallbackFormatted && !fallbackFormatted.includes('NaN')) {
      return fallbackFormatted
    }
  }
  return `${date.getFullYear()}-${padTimeValue(date.getMonth() + 1)}-${padTimeValue(date.getDate())} ${padTimeValue(date.getHours())}:${padTimeValue(date.getMinutes())}:${padTimeValue(date.getSeconds())}`
}

function formatDuration(value) {
  if (value === undefined || value === null || value === '') return '-'
  const ms = Number(value)
  if (!Number.isFinite(ms)) return `${value}`
  if (ms < 1000) return `${ms}ms`
  if (ms < 60000) return `${(ms / 1000).toFixed(ms < 10000 ? 2 : 1)}s`
  const minutes = Math.floor(ms / 60000)
  const seconds = ((ms % 60000) / 1000).toFixed(1)
  return `${minutes}m ${seconds}s`
}

function getActionLabel(actionType) {
  return actionOptions.find((item) => item.value === actionType)?.label || actionType || '-'
}

function summarizeStep(step) {
  const params = step?.params || {}
  const thinkTimeMs = Number(params.thinkTimeMs ?? params.think_time_ms ?? 0)
  const thinkSuffix = Number.isFinite(thinkTimeMs) && thinkTimeMs > 0 ? t('hrmViews.desktopCase.thinkSuffix', { ms: Math.round(thinkTimeMs) }) : ''
  const withThink = (text) => `${text || '-'}${thinkSuffix}`
  if (['click', 'double_click', 'right_click', 'move', 'find_image', 'wait_image'].includes(step?.actionType)) {
    const point = params.position || {}
    return withThink(t('hrmViews.desktopCase.summaryPoint', { x: point.x ?? '-', y: point.y ?? '-', target: step?.targetImage ? t('hrmViews.desktopCase.configured') : t('hrmViews.desktopCase.notConfigured') }))
  }
  if (step?.actionType === 'drag') {
    const point = params.position || {}
    const endPoint = params.endPosition || {}
    return withThink(t('hrmViews.desktopCase.summaryDrag', { sx: point.x ?? '-', sy: point.y ?? '-', ex: endPoint.x ?? '-', ey: endPoint.y ?? '-' }))
  }
  if (step?.actionType === 'scroll') {
    return withThink(t('hrmViews.desktopCase.summaryScroll', { v: params.scrollAmount ?? 0, h: params.horizontalScroll ?? 0 }))
  }
  if (step?.actionType === 'typewrite') return withThink(params.text || '-')
  if (step?.actionType === 'press') return withThink(params.key || '-')
  if (step?.actionType === 'hotkey') return withThink(params.semantic || (Array.isArray(params.keys) ? params.keys.join(' + ') : '-'))
  if (['wait', 'sleep'].includes(step?.actionType)) return withThink(`${params.waitMs || 0}ms`)
  if (step?.actionType === 'launch_app') return withThink(params.appPath || '-')
  if (step?.actionType === 'assert_visual') return withThink(t('hrmViews.desktopCase.summaryBaseline', { count: step?.baselineImages?.length || 0 }))
  return withThink('-')
}

function getRunStatusMeta(status) {
  return runStatusOptions.find((item) => `${item.value}` === `${status}`) || { label: `${status ?? '-'}`, type: 'info' }
}

function getRecordingStatusMeta(status) {
  return recordingStatusOptions.find((item) => `${item.value}` === `${status}`) || { label: `${status ?? '-'}`, type: 'info' }
}

const liveRecordingStatusMeta = computed(() => {
  const currentStatus = recordingDetail.value?.status ?? (recordingForm.value.recordingId ? 2 : 1)
  return getRecordingStatusMeta(currentStatus)
})

const filteredModules = computed(() => {
  if (!queryParams.projectId) return moduleOptions.value
  return moduleOptions.value.filter((item) => `${item.projectId}` === `${queryParams.projectId}`)
})

const formModules = computed(() => {
  if (!form.value.projectId) return moduleOptions.value
  return moduleOptions.value.filter((item) => `${item.projectId}` === `${form.value.projectId}`)
})

const actionFormModules = computed(() => {
  if (!recordingActionForm.value.projectId) return moduleOptions.value
  return moduleOptions.value.filter((item) => `${item.projectId}` === `${recordingActionForm.value.projectId}`)
})

const caseOptions = computed(() => {
  const merged = [...caseSourceOptions.value]
  pageDataList.value.forEach((item) => {
    if (!merged.some((caseItem) => `${caseItem.desktopCaseId}` === `${item.desktopCaseId}`)) {
      merged.push({ desktopCaseId: item.desktopCaseId, caseName: item.caseName, projectId: item.projectId, moduleId: item.moduleId, appPath: item.appPath, appArgs: item.appArgs })
    }
  })
  return merged
})

function getProjectName(projectId) {
  return projectOptions.value.find((item) => `${item.projectId}` === `${projectId}`)?.projectName || ''
}

function getModuleName(moduleId) {
  return moduleOptions.value.find((item) => `${item.moduleId}` === `${moduleId}`)?.moduleName || ''
}

function getCaseName(desktopCaseId) {
  return caseOptions.value.find((item) => `${item.desktopCaseId}` === `${desktopCaseId}`)?.caseName || ''
}

function syncStepsJsonText() {
  stepsJsonText.value = safeJsonStringify(form.value.steps)
}

function toggleCaseEditorMode() {
  if (caseEditorMode.value === 'visual') {
    syncStepsJsonText()
    caseEditorMode.value = 'json'
    return
  }
  caseEditorMode.value = 'visual'
}

function applyStepsJsonText() {
  try {
    const parsed = parseJsonText(stepsJsonText.value, [], t('hrmViews.desktopCase.stepsJsonLabel'))
    if (!Array.isArray(parsed)) {
      throw new Error(t('hrmViews.desktopCase.stepsJsonMustBeArray'))
    }
    form.value.steps = parsed.map((item, index) => normalizeStep(item, index))
    caseEditorMode.value = 'visual'
    ElMessage.success(t('hrmViews.desktopCase.stepsJsonApplied'))
  } catch (error) {
    ElMessage.error(error.message)
  }
}

function resetQuery() {
  Object.assign(queryParams, { pageNum: 1, pageSize: 10, caseName: undefined, projectId: undefined, moduleId: undefined })
  getList()
}

function resetRunQuery() {
  Object.assign(runQueryParams, { pageNum: 1, pageSize: 10, desktopCaseId: undefined, status: undefined, agentCode: undefined })
  getRunList()
}

function resetRecordingQuery() {
  Object.assign(recordingQueryParams, { pageNum: 1, pageSize: 10, sessionName: undefined, desktopCaseId: undefined, status: undefined })
  getRecordingList()
}

function normalizeStorageConfig(data) {
  return {
    ...createStorageConfigForm(),
    ...cloneData(data || {}),
    ftp: {
      ...createStorageConfigForm().ftp,
      ...(cloneData(data?.ftp || {}))
    },
    sftp: {
      ...createStorageConfigForm().sftp,
      ...(cloneData(data?.sftp || {}))
    }
  }
}

function openDesktopSettingsDialog() {
  // 并行拉取两个 Tab 的配置；单个失败不阻塞另一个（各自回退默认表单）
  loading.storageConfig = true
  loading.compareConfig = true
  showDesktopSettingsDialog.value = true
  getDesktopStorageConfig()
    .then((response) => {
      storageConfigForm.value = normalizeStorageConfig(response.data || {})
    })
    .finally(() => {
      loading.storageConfig = false
    })
  getDesktopCompareConfig()
    .then((response) => {
      compareConfigForm.value = createCompareConfigForm(response.data || {})
    })
    .finally(() => {
      loading.compareConfig = false
    })
}

function saveStorageConfig() {
  loading.storageConfig = true
  const payload = cloneData(storageConfigForm.value)
  delete payload.effectiveLocalDirectory
  delete payload.sftpAvailable
  saveDesktopStorageConfig(payload).then((response) => {
    ElMessage.success(response.msg || t('hrmViews.desktopCase.storageSaved'))
  }).finally(() => {
    loading.storageConfig = false
  })
}

function saveCompareConfig() {
  loading.compareConfig = true
  saveDesktopCompareConfig(cloneData(compareConfigForm.value)).then((response) => {
    ElMessage.success(response.msg || t('hrmViews.desktopCase.compareSaved'))
  }).finally(() => {
    loading.compareConfig = false
  })
}

/** 桌面设置弹窗保存：按当前激活 Tab 保存对应配置 */
function saveDesktopSettings() {
  if (settingsActiveTab.value === 'compare') {
    saveCompareConfig()
  } else {
    saveStorageConfig()
  }
}

async function loadBaseData() {
  // Agent 列表改由公共 AgentSelect 组件内部加载，这里只拉项目/模块/用例基础数据。
  const [projectRes, moduleRes, caseRes] = await Promise.all([
    listProject({ isPage: false }),
    showModulList({ isPage: false }),
    listDesktopCase({ isPage: true, pageNum: 1, pageSize: 300 })
  ])
  projectOptions.value = extractRows(projectRes)
  moduleOptions.value = extractRows(moduleRes)
  caseSourceOptions.value = extractRows(caseRes).map((item) => normalizeCase(item))
}

function getList() {
  loading.page = true
  listDesktopCase(queryParams).then((response) => {
    pageDataList.value = (response.rows || []).map((item) => normalizeCase(item))
    total.value = response.total || 0
  }).finally(() => {
    loading.page = false
  })
}

function getRunList() {
  loading.runPage = true
  listDesktopRun(runQueryParams).then((response) => {
    runRecordList.value = response.rows || []
    runTotal.value = response.total || 0
  }).finally(() => {
    loading.runPage = false
  })
}

function getRecordingList() {
  loading.recordingPage = true
  listDesktopRecording(recordingQueryParams).then((response) => {
    recordingList.value = response.rows || []
    recordingTotal.value = response.total || 0
  }).finally(() => {
    loading.recordingPage = false
  })
}

function handleAdd() {
  form.value = createEmptyCase()
  caseEditorMode.value = 'visual'
  syncStepsJsonText()
  showCaseDialog.value = true
}

function handleEdit(row) {
  getDesktopCase(row.desktopCaseId).then((response) => {
    form.value = normalizeCase(response.data || {})
    caseEditorMode.value = 'visual'
    syncStepsJsonText()
    showCaseDialog.value = true
  })
}

function handleDelete(row) {
  ElMessageBox.confirm(t('hrmViews.desktopCase.deleteConfirm', { name: row.caseName }), t('hrmViews.common.notice'), { type: 'warning' }).then(() => delDesktopCase(row.desktopCaseId)).then(() => {
    ElMessage.success(t('hrmViews.common.deleteSuccess'))
    loadBaseData()
    getList()
  }).catch(() => {})
}

function addStep(actionType = 'click') {
  form.value.steps.push(createDefaultStep(actionType))
}

function moveStep(index, delta) {
  const target = index + delta
  if (target < 0 || target >= form.value.steps.length) return
  const steps = [...form.value.steps]
  ;[steps[index], steps[target]] = [steps[target], steps[index]]
  form.value.steps = steps
}

function removeStep(index) {
  form.value.steps.splice(index, 1)
}

function ensureStepParamStructures() {
  if (!stepDraft.value.params.position) {
    stepDraft.value.params.position = { x: 0, y: 0 }
  }
  if (!stepDraft.value.params.endPosition) {
    stepDraft.value.params.endPosition = { x: 0, y: 0 }
  }
  if (!stepDraft.value.params.offset) {
    stepDraft.value.params.offset = { dx: 0, dy: 0 }
  }
  if (!Array.isArray(stepDraft.value.params.keys)) {
    stepDraft.value.params.keys = []
  }
}

function prepareStepDialog(current, context = {}) {
  stepDraft.value = cloneData(current)
  ensureStepParamStructures()
  stepUi.appArgsText = Array.isArray(current.params.appArgs) ? current.params.appArgs.join('\n') : ''
  stepUi.baselineIndex = 0
  stepUi.showAdvanced = false
  stepUi.hotkeyPreset = undefined
  stepJson.targetImage = safeJsonStringify(current.targetImage)
  stepJson.baselineImages = safeJsonStringify(current.baselineImages)
  stepJson.maskRegions = safeJsonStringify(current.maskRegions)
  stepJson.compareConfig = safeJsonStringify(current.compareConfig)
  Object.assign(stepEditorContext, {
    mode: context.mode || 'case',
    caseIndex: context.caseIndex ?? -1,
    recordingId: context.recordingId,
    eventId: context.eventId,
    eventIndex: context.eventIndex
  })
  showStepDialog.value = true
}

function openStepDialog(index) {
  const current = normalizeStep(form.value.steps[index], index)
  stepEditIndex.value = index
  prepareStepDialog(current, { mode: 'case', caseIndex: index })
}

function openStepDialogByRow(row) {
  const index = form.value.steps.indexOf(row)
  if (index >= 0) openStepDialog(index)
}

function openRecordingStepDialog(row) {
  const eventIndex = row?.eventIndex || row?.event_index || 1
  prepareStepDialog(
    normalizeStep(row, eventIndex - 1),
    {
      mode: 'recording',
      recordingId: row?.recordingId || row?.recording_id || recordingForm.value.recordingId || recordingDetail.value?.recordingId,
      eventId: row?.eventId || row?.event_id,
      eventIndex
    }
  )
}

function handleStepActionTypeChange() {
  ensureStepParamStructures()
  if (stepDraft.value.actionType === 'right_click') {
    stepDraft.value.params.button = 'right'
  }
}

function applyHotkeyPreset(presetKeys) {
  if (!Array.isArray(presetKeys)) return
  stepDraft.value.params.keys = [...presetKeys]
  stepUi.hotkeyPreset = undefined
}

function resolveAnnotationSource(preferredIndex = stepUi.baselineIndex) {
  const baselines = stepDraft.value.baselineImages || []
  return baselines[preferredIndex] || baselines[0] || stepDraft.value.targetImage || null
}

function openAnnotationDialog(config, applyHandler) {
  const sourceAsset = config.sourceAsset
  const sourceSrc = getAssetPreviewSrc(sourceAsset)
  if (!sourceAsset || !sourceSrc) {
    ElMessage.error(t('hrmViews.desktopCase.noAnnotationSource'))
    return
  }
  annotationApplyHandler = applyHandler
  Object.assign(annotationDialog, {
    mode: config.mode,
    title: config.title,
    sourceAsset,
    sourceSrc,
    initialCropRect: config.initialCropRect || null,
    initialRegions: cloneData(config.initialRegions || [])
  })
  showAnnotationDialog.value = true
}

function openTargetAnnotation() {
  const sourceAsset = resolveAnnotationSource()
  openAnnotationDialog(
    {
      mode: 'target',
      title: t('hrmViews.desktopCase.cropTargetImage'),
      sourceAsset,
      initialCropRect: stepDraft.value.targetImage?.region || null
    },
    ({ asset }) => {
      stepDraft.value.targetImage = asset
      stepJson.targetImage = safeJsonStringify(asset)
    }
  )
}

function openBaselineAnnotation(index = stepUi.baselineIndex) {
  stepUi.baselineIndex = index
  const sourceAsset = stepDraft.value.baselineImages?.[index] || resolveAnnotationSource(index)
  openAnnotationDialog(
    {
      mode: 'baseline',
      title: t('hrmViews.desktopCase.cropBaselineN', { name: stepDraft.value.baselineImages?.[index]?.resolutionKey || index + 1 }),
      sourceAsset,
      initialCropRect: stepDraft.value.baselineImages?.[index]?.region || sourceAsset?.region || null
    },
    ({ asset }) => {
      const baselineImages = [...(stepDraft.value.baselineImages || [])]
      baselineImages[index] = asset
      stepDraft.value.baselineImages = baselineImages
      stepJson.baselineImages = safeJsonStringify(baselineImages)
    }
  )
}

function openMaskAnnotation(index = stepUi.baselineIndex) {
  stepUi.baselineIndex = index
  const sourceAsset = resolveAnnotationSource(index)
  openAnnotationDialog(
    {
      mode: 'mask',
      title: t('hrmViews.desktopCase.annotateMaskRegions'),
      sourceAsset,
      initialRegions: stepDraft.value.maskRegions || []
    },
    ({ regions }) => {
      stepDraft.value.maskRegions = regions
      stepJson.maskRegions = safeJsonStringify(regions)
    }
  )
}

function removeBaselineImage(index) {
  stepDraft.value.baselineImages.splice(index, 1)
  if (stepUi.baselineIndex >= stepDraft.value.baselineImages.length) {
    stepUi.baselineIndex = Math.max(stepDraft.value.baselineImages.length - 1, 0)
  }
  stepJson.baselineImages = safeJsonStringify(stepDraft.value.baselineImages)
}

function removeMaskRegion(index) {
  stepDraft.value.maskRegions.splice(index, 1)
  stepJson.maskRegions = safeJsonStringify(stepDraft.value.maskRegions)
}

function handleAnnotationConfirm(payload) {
  if (typeof annotationApplyHandler === 'function') {
    annotationApplyHandler(payload)
  }
  annotationApplyHandler = null
}

async function saveStepDraft() {
  try {
    ensureStepParamStructures()
    if (stepDraft.value.actionType === 'drag') {
      stepDraft.value.params.offset = {
        dx: Number(stepDraft.value.params.endPosition?.x || 0) - Number(stepDraft.value.params.position?.x || 0),
        dy: Number(stepDraft.value.params.endPosition?.y || 0) - Number(stepDraft.value.params.position?.y || 0)
      }
    }
    if (stepDraft.value.actionType === 'right_click') {
      stepDraft.value.params.button = 'right'
    }
    if (stepDraft.value.actionType === 'launch_app') {
      stepDraft.value.params.appArgs = parseArgsText(stepUi.appArgsText)
    }
    stepDraft.value.targetImage = parseJsonText(stepJson.targetImage, null, t('hrmViews.desktopCase.targetImageJson'))
    stepDraft.value.baselineImages = parseJsonText(stepJson.baselineImages, [], t('hrmViews.desktopCase.baselineJson'))
    stepDraft.value.maskRegions = parseJsonText(stepJson.maskRegions, [], t('hrmViews.desktopCase.maskRegionsJson'))
    stepDraft.value.compareConfig = parseJsonText(stepJson.compareConfig, {}, t('hrmViews.desktopCase.compareConfigJson'))
    const normalizedStep = sanitizeStepForPersist(
      stepDraft.value,
      stepEditorContext.mode === 'case' ? stepEditIndex.value : (stepEditorContext.eventIndex || 1) - 1
    )
    if (stepEditorContext.mode === 'recording') {
      if (!stepEditorContext.recordingId) {
        throw new Error(t('hrmViews.desktopCase.missingRecordingId'))
      }
      loading.stepSave = true
      await updateDesktopRecordingEvent({
        recordingId: stepEditorContext.recordingId,
        eventId: stepEditorContext.eventId,
        eventIndex: stepEditorContext.eventIndex,
        payload: normalizedStep
      })
      ElMessage.success(t('hrmViews.desktopCase.recordingStepUpdated'))
      showStepDialog.value = false
      await loadRecordingDetailById(stepEditorContext.recordingId, {
        syncLive: `${recordingForm.value.recordingId}` === `${stepEditorContext.recordingId}`,
        syncDetail: !!recordingDetail.value && `${recordingDetail.value.recordingId}` === `${stepEditorContext.recordingId}`,
        openDialog: false
      })
      getRecordingList()
      return
    }
    form.value.steps.splice(stepEditIndex.value, 1, normalizedStep)
    showStepDialog.value = false
  } catch (error) {
    ElMessage.error(error.message)
  } finally {
    loading.stepSave = false
  }
}

function saveCase() {
  if (caseEditorMode.value === 'json') {
    try {
      const parsed = parseJsonText(stepsJsonText.value, [], t('hrmViews.desktopCase.stepsJsonLabel'))
      form.value.steps = parsed.map((item, index) => normalizeStep(item, index))
    } catch (error) {
      ElMessage.error(error.message)
      return
    }
  }
  if (!form.value.caseName?.trim()) {
    ElMessage.error(t('hrmViews.desktopCase.caseNameRequired'))
    return
  }
  if (!form.value.steps.length) {
    ElMessage.error(t('hrmViews.desktopCase.stepRequired'))
    return
  }
  loading.save = true
  const payload = {
    ...cloneData(form.value),
    appArgs: parseArgsText(form.value.appArgsText),
    runtimeSettings: mergeRuntimeSettingsWithViewport(form.value.runtimeSettings, form.value),
    steps: form.value.steps.map((item, index) => ({
      ...sanitizeStepForPersist(item, index),
      stepIndex: index + 1
    }))
  }
  const request = payload.desktopCaseId ? updateDesktopCase(payload) : addDesktopCase(payload)
  request.then(() => {
    ElMessage.success(t('hrmViews.common.saveSuccess'))
    showCaseDialog.value = false
    loadBaseData()
    getList()
  }).finally(() => {
    loading.save = false
  })
}

function openRunDialog(row) {
  selectedCase.value = row
  const runtimeSettings = cloneData(row?.runtimeSettings || row?.runtime_settings || {})
  const stepTimeoutMs = Number(
    runtimeSettings.stepTimeoutMs
    ?? runtimeSettings.step_timeout_ms
    ?? runtimeSettings.timeoutMs
    ?? runtimeSettings.timeout_ms
  )
  const stepThinkTimeMs = Number(
    runtimeSettings.stepThinkTimeMs
    ?? runtimeSettings.step_think_time_ms
    ?? runtimeSettings.thinkTimeMs
    ?? runtimeSettings.think_time_ms
  )
  runForm.value = {
    ...createRunForm(),
    stepTimeoutMs: Number.isFinite(stepTimeoutMs) && stepTimeoutMs >= 500 ? Math.round(stepTimeoutMs) : undefined,
    stepThinkTimeMs: Number.isFinite(stepThinkTimeMs) && stepThinkTimeMs >= 0 ? Math.round(stepThinkTimeMs) : undefined,
    ...createViewportFields(runtimeSettings)
  }
  showRunDialog.value = true
}

function openRunHistory(row) {
  activeTab.value = 'run'
  runQueryParams.desktopCaseId = row.desktopCaseId
  runQueryParams.pageNum = 1
  getRunList()
}

function submitRun() {
  if (!selectedCase.value?.desktopCaseId) {
    ElMessage.error(t('hrmViews.runManager.selectCaseRequired'))
    return
  }
  if (!runForm.value.agentId) {
    ElMessage.error(t('hrmViews.runManager.selectAgentRequired'))
    return
  }
  let compareConfig
  try {
    compareConfig = parseOptionalJsonObject(runForm.value.compareConfigText, t('hrmViews.desktopCase.runCompareLabel'))
  } catch (error) {
    ElMessage.error(error.message)
    return
  }
  const runTimeoutSec = Number(runForm.value.runTimeoutSec)
  if (!Number.isFinite(runTimeoutSec) || runTimeoutSec <= 0) {
    ElMessage.error(t('hrmViews.desktopCase.runTimeoutInvalid'))
    return
  }
  const stepTimeoutMs = runForm.value.stepTimeoutMs
  if (stepTimeoutMs !== undefined && stepTimeoutMs !== null && stepTimeoutMs !== '') {
    const normalizedStepTimeoutMs = Number(stepTimeoutMs)
    if (!Number.isFinite(normalizedStepTimeoutMs) || normalizedStepTimeoutMs < 500) {
      ElMessage.error(t('hrmViews.desktopCase.stepTimeoutInvalid'))
      return
    }
  }
  const stepThinkTimeRaw = runForm.value.stepThinkTimeMs
  if (stepThinkTimeRaw !== undefined && stepThinkTimeRaw !== null && stepThinkTimeRaw !== '') {
    const normalizedStepThinkTimeMs = Number(stepThinkTimeRaw)
    if (!Number.isFinite(normalizedStepThinkTimeMs) || normalizedStepThinkTimeMs < 0) {
      ElMessage.error(t('hrmViews.desktopCase.stepThinkTimeInvalid'))
      return
    }
  }
  loading.run = true
  const payload = {
    desktopCaseId: selectedCase.value.desktopCaseId,
    agentId: runForm.value.agentId,
    closeAppOnFinish: runForm.value.closeAppOnFinish,
    runTimeoutSec: Math.max(Math.round(runTimeoutSec), 1)
  }
  const runtimeOverrides = {
    ...buildViewportPayload(runForm.value)
  }
  if (stepTimeoutMs !== undefined && stepTimeoutMs !== null && stepTimeoutMs !== '') {
    runtimeOverrides.stepTimeoutMs = Math.round(Number(stepTimeoutMs))
  }
  if (stepThinkTimeRaw !== undefined && stepThinkTimeRaw !== null && stepThinkTimeRaw !== '') {
    runtimeOverrides.stepThinkTimeMs = Math.round(Math.max(Number(stepThinkTimeRaw), 0))
  }
  if (compareConfig) {
    runtimeOverrides.compareConfig = compareConfig
  }
  if (Object.keys(runtimeOverrides).length) {
    payload.runtimeOverrides = runtimeOverrides
  }
  runDesktopCase(payload).then((response) => {
    ElMessage.success(response.msg || t('hrmViews.runManager.runFinished'))
    showRunDialog.value = false
    activeTab.value = 'run'
    runQueryParams.desktopCaseId = selectedCase.value.desktopCaseId
    getRunList()
    if (response.data?.desktopCaseRunId) {
      openRunDetail(response.data)
    }
  }).finally(() => {
    loading.run = false
  })
}

function openRunDetail(row) {
  loading.runDetail = true
  getDesktopRun(row.desktopCaseRunId).then((response) => {
    runDetail.value = response.data || null
    showRunDetailDialog.value = true
  }).finally(() => {
    loading.runDetail = false
  })
}

function replaceBaseline(stepRow) {
  if (!runDetail.value?.desktopCaseRunId || !stepRow?.stepId || !stepRow?.currentImage?.assetId) return
  ElMessageBox.confirm(t('hrmViews.desktopCase.replaceBaselineConfirm'), t('hrmViews.common.notice'), { type: 'warning' }).then(() => replaceDesktopBaseline({
    desktopCaseRunId: runDetail.value.desktopCaseRunId,
    stepId: stepRow.stepId,
    assetId: stepRow.currentImage.assetId,
    resolutionKey: stepRow.currentImage.resolutionKey
  })).then(() => {
    ElMessage.success(t('hrmViews.desktopCase.baselineReplaced'))
    return openRunDetail(runDetail.value)
  }).catch(() => {})
}

function stopRecordingPoll() {
  if (recordingTimer) {
    window.clearInterval(recordingTimer)
    recordingTimer = null
  }
}

function applyRecordingDetail(detail, { syncLive = true, syncDetail = true } = {}) {
  const normalized = normalizeRecordingDetail(detail)
  if (syncDetail) {
    recordingDetail.value = normalized
  }
  if (syncLive) {
    recordingLiveSteps.value = normalized.steps || []
  }
  if ([3, 4, 5].includes(Number(normalized.status))) {
    loading.recordingStop = false
    stopRecordingPoll()
  }
  return normalized
}

function loadRecordingDetailById(recordingId, { syncLive = false, syncDetail = true, openDialog = false } = {}) {
  if (!recordingId) return Promise.resolve(null)
  return getDesktopRecording(recordingId).then((response) => {
    const detail = applyRecordingDetail(response.data || {}, { syncLive, syncDetail })
    if (openDialog) {
      showRecordingDetailDialog.value = true
    }
    return detail
  })
}

function refreshRecording(recordingId = recordingForm.value.recordingId, options = {}) {
  if (!recordingId) return Promise.resolve(null)
  return loadRecordingDetailById(recordingId, {
    syncLive: options.syncLive ?? true,
    syncDetail: options.syncDetail ?? true,
    openDialog: false
  })
}

function openRecordingDialog(row = null) {
  const baseCase = row ? normalizeCase(row) : null
  recordingForm.value = {
    ...createRecordingForm(),
    desktopCaseId: baseCase?.desktopCaseId,
    sessionName: baseCase ? t('hrmViews.recordingManager.sessionNameFromCase', { name: baseCase.caseName }) : '',
    appPath: baseCase?.appPath || '',
    appArgsText: baseCase?.appArgsText || '',
    ...createViewportFields(baseCase?.runtimeSettings || {})
  }
  recordingDetail.value = null
  recordingLiveSteps.value = []
  loading.recordingStop = false
  stopRecordingPoll()
  showRecordingDialog.value = true
}

function startRecording() {
  if (!recordingForm.value.agentId) {
    ElMessage.error(t('hrmViews.runManager.selectAgentRequired'))
    return
  }
  loading.recording = true
  startDesktopRecording({
    desktopCaseId: recordingForm.value.desktopCaseId,
    agentId: recordingForm.value.agentId,
    sessionName: recordingForm.value.sessionName || undefined,
    appPath: recordingForm.value.appPath || undefined,
    appArgs: parseArgsText(recordingForm.value.appArgsText),
    recordingOptions: {
      closeAppOnStop: recordingForm.value.closeAppOnStop,
      captureBaselineAfterAction: recordingForm.value.captureBaselineAfterAction,
      captureTargetImage: recordingForm.value.captureTargetImage,
      targetImageSize: recordingForm.value.targetImageSize,
      captureDelayMs: recordingForm.value.captureDelayMs,
      includeKeyboardText: recordingForm.value.includeKeyboardText,
      doubleClickIntervalMs: recordingForm.value.doubleClickIntervalMs,
      dragThresholdPx: recordingForm.value.dragThresholdPx,
      annotationWaitMode: recordingForm.value.annotationWaitMode,
      ...buildViewportPayload(recordingForm.value)
    }
  }).then((response) => {
    recordingForm.value.recordingId = response.data?.recordingId
    loading.recordingStop = false
    ElMessage.success(response.msg || t('hrmViews.recordingManager.started'))
    refreshRecording()
    stopRecordingPoll()
    recordingTimer = window.setInterval(() => refreshRecording(), 3000)
    getRecordingList()
  }).finally(() => {
    loading.recording = false
  })
}

function stopRecording() {
  if (!recordingForm.value.recordingId || loading.recordingStop) return
  loading.recordingStop = true
  stopDesktopRecording({
    recordingId: recordingForm.value.recordingId,
    agentId: recordingForm.value.agentId,
    closeAppOnStop: recordingForm.value.closeAppOnStop
  }).then((response) => {
    ElMessage.success(response.msg || t('hrmViews.recordingManager.stopSent'))
    refreshRecording()
    getRecordingList()
  }).catch(() => {
    loading.recordingStop = false
  })
}

function canUseRecordingResult(status) {
  return [3, 4, 5].includes(Number(status))
}

function openRecordingDetail(row) {
  loading.recordingDetail = true
  loadRecordingDetailById(row.recordingId, {
    syncLive: false,
    syncDetail: true,
    openDialog: true
  }).finally(() => {
    loading.recordingDetail = false
  })
}

function openRecordingActionDialog(mode, record) {
  const detailPromise = record?.recordingId && record?.events
    ? Promise.resolve(normalizeRecordingDetail(record))
    : loadRecordingDetailById(record.recordingId, { syncLive: false, syncDetail: false, openDialog: false })
  detailPromise.then((detail) => {
    if (!detail?.recordingId) return
    const sourceCase = caseOptions.value.find((item) => `${item.desktopCaseId}` === `${detail.desktopCaseId}`)
    recordingActionMode.value = mode
    recordingActionForm.value = {
      ...createRecordingActionForm(),
      recordingId: detail.recordingId,
      desktopCaseId: detail.desktopCaseId,
      caseName: t('hrmViews.desktopCase.recordingResultName', { name: detail.sessionName || t('hrmViews.desktopCase.recordingResultFallback'), id: detail.recordingId }),
      projectId: sourceCase?.projectId,
      moduleId: sourceCase?.moduleId
    }
    showRecordingActionDialog.value = true
  })
}

function submitRecordingAction() {
  if (!recordingActionForm.value.recordingId) return
  loading.recordingAction = true
  const request = recordingActionMode.value === 'create'
    ? saveDesktopRecordingAsCase({
      recordingId: recordingActionForm.value.recordingId,
      caseName: recordingActionForm.value.caseName,
      projectId: recordingActionForm.value.projectId,
      moduleId: recordingActionForm.value.moduleId
    })
    : applyDesktopRecording({
      recordingId: recordingActionForm.value.recordingId,
      desktopCaseId: recordingActionForm.value.desktopCaseId,
      replaceSteps: recordingActionMode.value === 'replace'
    })
  request.then(() => {
    ElMessage.success(t('hrmViews.common.operationSuccess'))
    showRecordingActionDialog.value = false
    loadBaseData()
    getList()
    getRecordingList()
  }).finally(() => {
    loading.recordingAction = false
  })
}

function openReplayDialog(record) {
  replayForm.value = {
    ...createReplayForm(),
    recordingId: record.recordingId,
    agentId: record.agentId || record.agent_id || recordingForm.value.agentId,
    ...createViewportFields(record.options || {})
  }
  showReplayDialog.value = true
}

function submitReplay() {
  if (!replayForm.value.recordingId || !replayForm.value.agentId) {
    ElMessage.error(t('hrmViews.desktopCase.replayAgentRequired'))
    return
  }
  let compareConfig
  try {
    compareConfig = parseOptionalJsonObject(replayForm.value.compareConfigText, t('hrmViews.desktopCase.replayCompareLabel'))
  } catch (error) {
    ElMessage.error(error.message)
    return
  }
  loading.replay = true
  const payload = {
    recordingId: replayForm.value.recordingId,
    agentId: replayForm.value.agentId,
    closeAppOnFinish: replayForm.value.closeAppOnFinish
  }
  const runtimeOverrides = {
    ...buildViewportPayload(replayForm.value)
  }
  if (compareConfig) {
    runtimeOverrides.compareConfig = compareConfig
  }
  if (Object.keys(runtimeOverrides).length) {
    payload.runtimeOverrides = runtimeOverrides
  }
  replayDesktopRecording(payload).then((response) => {
    ElMessage.success(response.msg || t('hrmViews.desktopCase.replayFinished'))
    showReplayDialog.value = false
    activeTab.value = 'run'
    getRunList()
  }).finally(() => {
    loading.replay = false
  })
}

watch(() => form.value.projectId, () => {
  if (!formModules.value.some((item) => `${item.moduleId}` === `${form.value.moduleId}`)) {
    form.value.moduleId = undefined
  }
})

watch(() => recordingActionForm.value.projectId, () => {
  if (!actionFormModules.value.some((item) => `${item.moduleId}` === `${recordingActionForm.value.moduleId}`)) {
    recordingActionForm.value.moduleId = undefined
  }
})

watch(showAnnotationDialog, (visible) => {
  if (!visible) {
    annotationApplyHandler = null
  }
})

onMounted(async () => {
  await loadBaseData()
  getList()
  getRunList()
  getRecordingList()
})

onBeforeUnmount(() => {
  stopRecordingPoll()
})
</script>

<style scoped>
.desktopcase-page {
  min-height: calc(100vh - 120px);
}

.pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
}

.case-steps-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}

.case-steps-title {
  font-size: 14px;
  font-weight: 600;
}

.case-steps-actions {
  display: flex;
  gap: 8px;
}

.step-asset-toolbar {
  display: flex;
  gap: 8px;
  margin-bottom: 12px;
  flex-wrap: wrap;
}

.recording-live-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.recording-live-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
  font-weight: 600;
}

.recording-live-tip {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.asset-card {
  border: 1px solid var(--el-border-color-light);
  border-radius: 8px;
  padding: 12px;
  background: var(--el-bg-color-page);
}

.asset-card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 8px;
  font-weight: 600;
}

.asset-preview {
  width: 100%;
  max-height: 220px;
  border-radius: 6px;
  border: 1px solid var(--el-border-color);
}

.baseline-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
  gap: 12px;
}

.baseline-item {
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  padding: 8px;
  background: var(--el-bg-color);
}

.baseline-item-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
  font-size: 12px;
}

.baseline-item-actions {
  display: flex;
  gap: 4px;
}

.run-step-images {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.thumb-image {
  width: 72px;
  height: 72px;
  border-radius: 6px;
  border: 1px solid var(--el-border-color);
}

.preview-image {
  width: 100%;
  max-height: 260px;
  border: 1px solid var(--el-border-color);
  border-radius: 8px;
}

.image-panel-title {
  margin-bottom: 8px;
  font-weight: 600;
}

.recording-toolbar {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.form-tip {
  margin-top: 6px;
  color: var(--el-text-color-secondary);
  font-size: 12px;
  line-height: 1.6;
}

.form-tip-warning {
  margin-bottom: 12px;
  color: var(--el-color-warning-dark-2);
}
</style>
