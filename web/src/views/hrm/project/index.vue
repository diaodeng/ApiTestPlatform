<template>
  <div class="app-container">
    <ProjectTableQuery @select-change="handleSelectionChange" ref="projectQueryViewRef">
      <template #table-tool>
        <el-col :span="1.5">
          <el-button
            type="primary"
            plain
            icon="Plus"
            @click="handleAdd"
            v-hasPermi="['hrm:project:add']"
          >{{ $t('hrmViews.common.add') }}
          </el-button>
        </el-col>
        <el-col :span="1.5">
          <el-button type="warning" icon="CaretRight" @click="runTest"
                     v-hasPermi="['hrm:case:run']" :title="$t('hrmViews.common.run')">
            {{ $t('hrmViews.common.run') }}
          </el-button>
        </el-col>
      </template>
      <template #tableOperate="{ scope }">
        <el-button link type="primary" icon="Edit" :loading="loading" @click="handleUpdate(scope.row)" v-hasPermi="['hrm:project:edit']"
                   :title="$t('hrmViews.common.edit')">
        </el-button>
        <el-button link type="warning" icon="CaretRight" @click="runTest(scope.row)"
                   v-hasPermi="['hrm:case:run']" :title="$t('hrmViews.common.run')">
        </el-button>
        <!-- <el-button link type="primary" icon="Plus" @click="handleAdd(scope.row)" v-hasPermi="['hrm:project:add']">新增</el-button> -->
        <el-button link type="primary" icon="Delete" @click="handleDelete(scope.row)"
                   v-hasPermi="['hrm:project:remove']" :title="$t('hrmViews.common.delete')">
        </el-button>
      </template>
    </ProjectTableQuery>

    <!-- 添加或修改项目对话框 -->
    <el-dialog :title="title" v-model="open" width="800px" append-to-body>
      <el-form ref="projectRef" :model="form" :rules="rules" label-width="90px">
        <el-row>
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.project.name')" prop="projectName">
              <el-input v-model="form.projectName" :placeholder="$t('hrmViews.project.namePlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.project.code')" prop="projectCode">
              <el-input v-model="form.projectCode" :placeholder="$t('hrmViews.project.codePlaceholder')" maxlength="128" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.project.orderNum')" prop="orderNum">
              <el-input-number v-model="form.orderNum" controls-position="right" :min="0" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.project.responsible')" prop="responsibleName">
              <el-input v-model="form.responsibleName" :placeholder="$t('hrmViews.project.responsiblePlaceholder')" maxlength="20" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.project.testOwner')" prop="testUser">
              <el-input v-model="form.testUser" :placeholder="$t('hrmViews.project.testOwnerPlaceholder')" maxlength="25" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.project.devOwner')" prop="devUser">
              <el-input v-model="form.devUser" :placeholder="$t('hrmViews.project.devOwnerPlaceholder')" maxlength="20" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.project.publishApp')" prop="publishApp">
              <el-input v-model="form.publishApp" :placeholder="$t('hrmViews.project.publishAppPlaceholder')" maxlength="20" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.project.simpleDesc')" prop="simpleDesc">
              <el-input type="textarea" :rows="4" v-model="form.simpleDesc" :placeholder="$t('hrmViews.project.simpleDesc')" maxlength="100" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.project.otherDesc')" prop="otherDesc">
              <el-input type="textarea" :rows="4" v-model="form.otherDesc" :placeholder="$t('hrmViews.project.otherDesc')" maxlength="100" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.project.status')">
              <el-radio-group v-model="form.status">
                <el-radio
                  v-for="dict in qtr_data_status"
                  :key="dict.value * 1"
                  :value="dict.value * 1"
                >{{ dict.label }}
                </el-radio>
              </el-radio-group>
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button type="primary" @click="submitForm">{{ $t('hrmViews.common.confirm') }}</el-button>
          <el-button @click="cancel">{{ $t('hrmViews.common.cancel') }}</el-button>
        </div>
      </template>
    </el-dialog>

    <!-- 运行用例对话框 -->
    <RunDialog v-model:dialog-visible="runDialogShow" :run-type="RunTypeEnum.project" :run-ids="runIds"></RunDialog>
  </div>
</template>

<script setup name="project">
import { ElMessageBox } from "element-plus";
import { useI18n } from "vue-i18n";
import { addProject, delProject, getProject, updateProject } from "@/api/hrm/project.js";
import { RunTypeEnum, StatusNewEnum } from "@/components/hrm/enum.js";
import RunDialog from "@/components/hrm/common/run/run_dialog.vue";
import ProjectTableQuery from "@/components/hrm/util-data-table/project-table-query.vue";

const { t } = useI18n();

const { proxy } = getCurrentInstance();
const { qtr_data_status } = proxy.useDict("qtr_data_status");

const projectQueryViewRef = ref(null);
const total = ref(0);
const open = ref(false);
const loading = ref(false);
const showSearch = ref(true);
const title = ref("");
const isExpandAll = ref(true);
const refreshTable = ref(true);

const runDialogShow = ref(false);
const runIds = ref([]);

const data = reactive({
  form: {},
  queryParams: {
    projectName: undefined,
    status: undefined,
    pageNum: 1,
    pageSize: 10
  },
  rules: {
    projectName: [{ required: true, message: t("hrmViews.project.nameRequired"), trigger: "blur" }],
    orderNum: [{ required: true, message: t("hrmViews.project.orderNumRequired"), trigger: "blur" }]
  },
});

const { queryParams, form, rules } = toRefs(data);

function handleSelectionChange(selection) {
  runIds.value = selection.map(item => item.projectId);
}

/** 取消按钮 */
function cancel() {
  open.value = false;
  reset();
}

/** 表单重置 */
function reset() {
  form.value = {
    projectId: undefined,
    projectName: undefined,
    projectCode: undefined,
    orderNum: 0,
    simpleDesc: undefined,
    status: StatusNewEnum.normal.value
  };
  proxy.resetForm("projectRef");
}

/** 新增按钮操作 */
function handleAdd(row) {
  reset();
  open.value = true;
  title.value = t("hrmViews.project.addTitle");
}

/** 展开/折叠操作 */
function toggleExpandAll() {
  refreshTable.value = false;
  isExpandAll.value = !isExpandAll.value;
  nextTick(() => {
    refreshTable.value = true;
  });
}

/** 修改按钮操作 */
function handleUpdate(row) {
  loading.value = true;
  reset();
  getProject(row.projectId).then(response => {
    form.value = response.data;
    open.value = true;
    title.value = t("hrmViews.project.editTitle");
  }).finally(() => {
    loading.value = false;
  });
}

/** 提交按钮 */
function submitForm() {
  proxy.$refs["projectRef"].validate(valid => {
    if (valid) {
      if (form.value.projectId != undefined) {
        updateProject(form.value).then(() => {
          proxy.$modal.msgSuccess(t("hrmViews.common.updateSuccess"));
          open.value = false;
          projectQueryViewRef.value.handleQuery();
        });
      } else {
        addProject(form.value).then(() => {
          proxy.$modal.msgSuccess(t("hrmViews.common.addSuccess"));
          open.value = false;
          projectQueryViewRef.value.handleQuery();
        });
      }
    }
  });
}

/** 删除按钮操作 */
function handleDelete(row) {
  proxy.$modal.confirm(t("hrmViews.project.deleteConfirm", { name: row.projectName })).then(function () {
    return delProject(row.projectId);
  }).then(() => {
    projectQueryViewRef.value.handleQuery();
    proxy.$modal.msgSuccess(t("hrmViews.common.deleteSuccess"));
  }).catch(() => {
  });
}

function runTest(row) {
  if (row && "projectId" in row && row.projectId) {
    runIds.value = [row.projectId];
  }
  if (!runIds.value || runIds.value.length === 0) {
    ElMessageBox.alert(t('hrmViews.project.selectToRun'), t('hrmViews.common.notice'), { type: 'warning' });
    return;
  }

  runDialogShow.value = true;
}
</script>
