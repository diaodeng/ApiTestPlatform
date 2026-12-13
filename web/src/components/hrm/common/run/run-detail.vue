<template>
  <div class="app-container">
    <el-form :model="queryParams" ref="queryRef" :inline="true" v-show="showSearch">
      <el-form-item :label="t('hrmWidgets.runDetail.runIdLabel')" prop="runId" v-if="viewType === runDetailViewTypeEnum.report">
        <el-input
          v-model="queryParams.runId"
          :placeholder="t('hrmWidgets.runDetail.caseIdPlaceholder')"
          clearable
          style="width: 200px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item
        :label="t('hrmWidgets.runDetail.caseNameLabel')"
        prop="runName"
        v-if="viewType === runDetailViewTypeEnum.report"
      >
        <el-input
          v-model="queryParams.runName"
          :placeholder="t('hrmWidgets.runDetail.caseNamePlaceholder')"
          clearable
          style="width: 200px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item :label="t('hrmWidgets.runDetail.runTypeLabel')" prop="runType" v-if="viewType === runDetailViewTypeEnum.case">
        <el-select
          v-model="queryParams.runType"
          :placeholder="t('hrmWidgets.runDetail.runTypePlaceholder')"
          clearable
          style="width: 100px"
        >
          <el-option
            v-for="dict in hrm_run_way"
            :key="dict.value"
            :label="dict.label"
            :value="dict.value"
          />
        </el-select>
      </el-form-item>
      <el-form-item :label="t('hrmWidgets.common.status')" prop="status">
        <el-select
          v-model="queryParams.status"
          :placeholder="t('hrmWidgets.runDetail.statusPlaceholder')"
          clearable
          style="width: 100px"
        >
          <el-option
            v-for="dict in hrm_run_status"
            :key="dict.value"
            :label="dict.label"
            :value="dict.value"
          />
        </el-select>
      </el-form-item>
      <el-form-item v-if="false">
        <el-checkbox v-model="onlySelf">{{ t('hrmWidgets.common.onlySelf') }}</el-checkbox>
      </el-form-item>
      <el-form-item>
        <el-button type="primary" @click="openErrorSummaryDialog">{{ t('hrmWidgets.runDetail.errorStats') }}</el-button>
      </el-form-item>
      <el-form-item>
        <el-button type="primary" icon="Search" @click="handleQuery">{{ t('hrmWidgets.common.search') }}</el-button>
        <el-button type="default" icon="Refresh" @click="resetQuery">{{ t('hrmWidgets.common.reset') }}</el-button>
        <el-button
          type="danger"
          icon="Delete"
          @click="handleDelete"
          v-hasPermi="['hrm:history:delete']"
          >{{ t('hrmWidgets.common.delete') }}</el-button
        >
        <el-button
          type="info"
          icon="Download"
          @click="handleDownloadHtml"
          v-hasPermi="['hrm:report:downloadHtml']"
          >{{ t('hrmWidgets.runDetail.exportHtml') }}</el-button
        >
        <el-button
          v-if="false"
          type="info"
          icon="Download"
          @click="handleDownloadPdf"
          v-hasPermi="['hrm:report:downloadPdf']"
          >{{ t('hrmWidgets.runDetail.exportPdf') }}</el-button
        >
      </el-form-item>
    </el-form>

    <el-table
      v-loading="loading.page"
      :data="runDetailList"
      @selection-change="handleSelectionChange"
      border
      table-layout="fixed"
      max-height="calc(100vh - 290px)"
    >
      <el-table-column type="selection" width="55" align="center" />
      <el-table-column :label="t('hrmWidgets.runDetail.idLabel')" align="center" prop="detailId" width="150px" />
      <el-table-column :label="t('hrmWidgets.runDetail.runIdLabel')" align="center" prop="runId" width="150px" />
      <el-table-column :label="t('hrmWidgets.runDetail.nameLabel')" align="left" prop="runName" />
      <!--      <el-table-column label="所属项目" align="center" prop="projectName"/>-->
      <!--      <el-table-column label="所属模块" align="center" prop="moduleName"/>-->
      <el-table-column :label="t('hrmWidgets.common.status')" align="center" prop="status" width="70px">
        <template #default="scope">
          <dict-tag :options="hrm_run_status" :value="scope.row.status" />
        </template> </el-table-column
      ><el-table-column :label="t('hrmWidgets.runDetail.runTypeLabel')" align="center" prop="runType" width="110px">
        <template #default="scope">
          <dict-tag :options="hrm_run_way" :value="scope.row.runType" />
        </template>
      </el-table-column>
      <el-table-column
        :label="t('hrmWidgets.common.createTime')"
        align="center"
        prop="createTime"
        class-name="small-padding fixed-width"
        width="150px"
      >
        <template #default="scope">
          <span>{{ parseTime(scope.row.createTime) }}</span>
        </template>
      </el-table-column>
      <el-table-column
        :label="t('hrmWidgets.runDetail.startTimeLabel')"
        align="center"
        prop="createTime"
        class-name="small-padding fixed-width"
        width="150px"
      >
        <template #default="scope">
          <span>{{ parseTime(scope.row.runStartTime) }}</span>
        </template>
      </el-table-column>
      <el-table-column
        :label="t('hrmWidgets.runDetail.endTimeLabel')"
        align="center"
        prop="createTime"
        class-name="small-padding fixed-width"
        width="150px"
      >
        <template #default="scope">
          <span>{{ parseTime(scope.row.runEndTime) }}</span>
        </template>
      </el-table-column>
      <el-table-column
        :label="t('hrmWidgets.runDetail.durationLabel')"
        align="center"
        prop="createTime"
        class-name="small-padding fixed-width"
        width="80px"
      >
        <template #default="scope">
          <span>{{ scope.row.runDuration }}</span>
        </template>
      </el-table-column>
      <el-table-column
        :label="t('hrmWidgets.common.operate')"
        width="80"
        align="center"
        class-name="small-padding fixed-width"
        fixed="right"
      >
        <template #default="scope">
          <el-button
            link
            type="primary"
            icon="View"
            @click="handleView(scope.row)"
            v-hasPermi="['hrm:history:detail']"
            :title="t('hrmWidgets.runDetail.view')"
            :loading="loading.runDetail"
          >
          </el-button>
          <el-button
            link
            type="danger"
            icon="Delete"
            @click="handleDelete(scope.row)"
            v-hasPermi="['hrm:history:delete']"
            :title="t('hrmWidgets.common.delete')"
          >
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <pagination
      v-show="total > 0"
      :total="total"
      v-model:page="queryParams.pageNum"
      v-model:limit="queryParams.pageSize"
      @pagination="getList"
    />

    <CaseEditDialog
      v-model:open-case-edit-dialog="showCaseEdit"
      :form-datas="caseDetailData"
      :data-type="HrmDataTypeEnum.run_detail"
      :title="t('hrmWidgets.runDetail.detailTitle', {id: caseDetailData.caseId, name: caseDetailData.caseName})"
    ></CaseEditDialog>
    <ErrorSummaryDialog
      v-model:open-error-summary-dialog="showErrorSummaryDialog"
      :report-id="reportId"
      :run-id="runId"
    >
    </ErrorSummaryDialog>
  </div>
</template>

<script setup name="RunDetail">
  /*
   * 查看执行详情的组件
   * */
  import * as ApiRunDetail from '@/api/hrm/run_detail.js';
  import { downloadHtml, downloadPdf } from '@/api/hrm/report.js';
  import { useI18n } from 'vue-i18n';
  import { listProject } from '@/api/hrm/project';
  import CaseEditDialog from '@/components/hrm/case/case-edit-dialog.vue';
  import { HrmDataTypeEnum, runDetailViewTypeEnum } from '@/components/hrm/enum.js';
  import DictTag from '@/components/DictTag/index.vue';
  import { initCaseFormData } from '@/components/hrm/data-template.js';
  import ErrorSummaryDialog from '@/components/hrm/common/run/run-error-report.vue';
  // import JsonEditorVue from "json-editor-vue3";

  const { t } = useI18n();

  const { proxy } = getCurrentInstance();
  const { sys_normal_disable } = proxy.useDict('sys_normal_disable');
  const { hrm_run_status } = proxy.useDict('hrm_run_status');
  const { hrm_run_way } = proxy.useDict('hrm_run_way');
  const { sys_request_method } = proxy.useDict('sys_request_method');
  const { hrm_data_type } = proxy.useDict('hrm_data_type');
  const props = defineProps(['runId', 'viewType', 'reportId']);

  provide('hrm_data_type', hrm_data_type);

  const runDetailList = ref([]);
  const projectOptions = ref([]);
  const open = ref(false);
  const loading = ref({
    page: false,
    runDetail: false,
    errorRecords: false,
  });
  const showSearch = ref(true);
  const ids = ref([]);
  const single = ref(true);
  const multiple = ref(true);
  const total = ref(0);
  const onlySelf = ref(false);

  const showCaseEdit = ref(false);
  const showErrorSummaryDialog = ref(false);
  const caseDetailData = ref(JSON.parse(JSON.stringify(initCaseFormData)));

  const queryParams = ref({
    pageNum: 1,
    pageSize: 10,
    runId: props.runId,
    reportId: props.reportId,
    runName: undefined,
    projectId: undefined,
    moduleId: undefined,
    status: undefined,
    onlySelf: onlySelf,
    runType: null,
  });

  watch(
    () => props.runId,
    () => {
      queryParams.value.runId = props.runId;
      handleQuery();
    }
  );

  watch(
    () => props.reportId,
    () => {
      queryParams.value.reportId = props.reportId;
      handleQuery();
    }
  );

  /** 查询用例列表 */
  function getList() {
    loading.value.page = true;
    ApiRunDetail.list(queryParams.value).then((response) => {
      runDetailList.value = response.rows;
      total.value = response.total;
      loading.value.page = false;
    });
  }

  /** 查询项目列表 */
  function getProjectSelect() {
    listProject({ isPage: false }).then((response) => {
      projectOptions.value = response.data;
    });
  }

  function openErrorSummaryDialog() {
    showErrorSummaryDialog.value = true;
  }

  /** 搜索按钮操作 */
  function handleQuery() {
    queryParams.value.pageNum = 1;
    getList();
  }

  /** 重置按钮操作 */
  function resetQuery() {
    proxy.resetForm('queryRef');
    handleQuery();
  }

  /** 多选框选中数据 */
  function handleSelectionChange(selection) {
    ids.value = selection.map((item) => item.detailId);
    single.value = selection.length != 1;
    multiple.value = !selection.length;
  }

  /** 删除按钮操作 */
  function handleDelete(row) {
    let detailIds = [];
    if (row.detailId) {
      detailIds = [row.detailId];
    } else {
      detailIds = ids.value;
    }
    proxy.$modal
      .confirm(t('hrmWidgets.runDetail.deleteConfirm', {ids: detailIds}))
      .then(function () {
        return ApiRunDetail.del({ detailIds: detailIds });
      })
      .then(() => {
        getList();
        proxy.$modal.msgSuccess(t('hrmWidgets.common.deleteSuccess'));
      })
      .catch(() => {});
  }

  /** 导出HTML按钮操作 */
  function handleDownloadHtml(row) {
    loading.value.page = true;
    downloadHtml(queryParams.value)
      .then((response) => {
        // 创建下载链接
        const url = window.URL.createObjectURL(new Blob([response]));
        const link = document.createElement('a');
        link.href = url;
        link.setAttribute('download', 'data_report.html');
        document.body.appendChild(link);
        link.click();

        // 清理资源
        link.remove();
        window.URL.revokeObjectURL(url);
      })
      .finally(() => {
        loading.value.page = false;
      });
  }

  /** 导出PDF按钮操作 */
  function handleDownloadPdf(row) {
    loading.value.page = true;
    downloadPdf(queryParams.value)
      .then((response) => {
        loading.value.page = false;
      })
      .finally(() => {
        loading.value.page = false;
      });
  }

  function handleView(row) {
    loading.value.runDetail = true;
    let detailIds = row.detailId;
    ApiRunDetail.detail(detailIds)
      .then((response) => {
        console.log(response);
        caseDetailData.value.request = response.data.request;
        caseDetailData.value.projectId = response.data.projectId;
        caseDetailData.value.moduleId = response.data.moduleId;
        caseDetailData.value.caseId = response.data.caseId;
        caseDetailData.value.caseName = response.data.caseName;
        // caseDetailData.value.projectId = response.data;
        // caseDetailData.value.moduleId = response.data;
        // caseDetailData.value.request.teststeps = response.data;
        showCaseEdit.value = true;
        // alert(JSON.stringify(response, null, 4));
      })
      .finally(() => {
        loading.value.runDetail = false;
      });
  }

  // getProjectSelect();
  // getModuleShow();
  handleQuery();
  // getList();
</script>
