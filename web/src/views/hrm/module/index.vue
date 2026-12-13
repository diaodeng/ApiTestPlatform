<template>
  <div class="app-container">
    <ModuleTableQuery @select-change="handleSelectionChange" ref="moduleQueryViewRef">
      <template #table-tool>
        <el-col :span="1.5">
          <el-button
            type="primary"
            plain
            icon="Plus"
            @click="handleAdd"
            v-hasPermi="['hrm:module:add']"
          >{{ $t('hrmViews.common.add') }}
          </el-button>
        </el-col>
        <el-col :span="1.5">
          <el-button
            type="success"
            plain
            icon="Edit"
            :disabled="single"
            @click="handleUpdate"
            v-hasPermi="['hrm:module:edit']"
          >{{ $t('hrmViews.common.edit') }}
          </el-button>
        </el-col>
        <el-col :span="1.5">
          <el-button
            type="danger"
            plain
            icon="Delete"
            :disabled="multiple"
            @click="handleDelete"
            v-hasPermi="['hrm:module:remove']"
          >{{ $t('hrmViews.common.delete') }}
          </el-button>
        </el-col>
        <el-col :span="1.5">
          <el-button
            type="warning"
            plain
            icon="Download"
            @click="handleExport"
            v-hasPermi="['hrm:module:export']"
          >{{ $t('hrmViews.common.export') }}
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
        <el-button link type="primary"
                   icon="Edit"
                   @click="handleUpdate(scope.row)"
                   :loading="loading"
                   v-hasPermi="['hrm:module:edit']">
        </el-button>
        <el-button link type="primary" icon="Delete" @click="handleDelete(scope.row)"
                   v-hasPermi="['hrm:module:remove']">
        </el-button>
      </template>
    </ModuleTableQuery>

    <!-- 添加或修改模块对话框 -->
    <el-dialog :title="title" v-model="open" width="600px" append-to-body>
      <el-form ref="postRef" :model="form" :rules="rules" label-width="100px">
        <el-form-item :label="$t('hrmViews.module.name')" prop="moduleName">
          <el-input v-model="form.moduleName" :placeholder="$t('hrmViews.module.namePlaceholder')" />
        </el-form-item>
        <el-form-item :label="$t('hrmViews.module.code')" prop="moduleCode">
          <el-input v-model="form.moduleCode" :placeholder="$t('hrmViews.module.codePlaceholder')" maxlength="128" />
        </el-form-item>
        <el-form-item :label="$t('hrmViews.module.belongProject')" prop="projectId">
          <el-select v-model="form.projectId" :placeholder="$t('hrmViews.common.pleaseSelect')">
            <el-option
              v-for="option in projectOptions"
              :key="option.projectId"
              :label="option.projectName"
              :value="option.projectId">
            </el-option>
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('hrmViews.project.testOwner')" prop="testUser">
          <el-input v-model="form.testUser" :placeholder="$t('hrmViews.project.testOwnerPlaceholder')" />
        </el-form-item>
        <el-form-item :label="$t('hrmViews.module.sort')" prop="sort">
          <el-input-number v-model="form.sort" controls-position="right" :min="0" />
        </el-form-item>
        <el-form-item :label="$t('hrmViews.module.status')" prop="status">
          <el-radio-group v-model="form.status">
            <el-radio
              v-for="dict in qtr_data_status"
              :key="dict.value * 1"
              :value="dict.value * 1"
            >{{ dict.label }}
            </el-radio>
          </el-radio-group>
        </el-form-item>

        <el-form-item :label="$t('hrmViews.project.simpleDesc')" prop="simpleDesc">
          <el-input type="textarea" :rows="4" v-model="form.simpleDesc" :placeholder="$t('hrmViews.project.simpleDesc')" maxlength="100" />
        </el-form-item>

        <el-form-item :label="$t('hrmViews.project.otherDesc')" prop="otherDesc">
          <el-input type="textarea" :rows="4" v-model="form.otherDesc" :placeholder="$t('hrmViews.project.otherDesc')" maxlength="100" />
        </el-form-item>

        <el-form-item :label="$t('hrmViews.common.remark')" prop="remark">
          <el-input v-model="form.remark" type="textarea" :placeholder="$t('hrmViews.common.inputPlaceholder')" />
        </el-form-item>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button type="primary" @click="submitForm">{{ $t('hrmViews.common.confirm') }}</el-button>
          <el-button @click="cancel">{{ $t('hrmViews.common.cancel') }}</el-button>
        </div>
      </template>
    </el-dialog>

    <!-- 运行用例对话框 -->
    <RunDialog v-model:dialog-visible="runDialogShow" :run-type="RunTypeEnum.module" :run-ids="runIds"></RunDialog>
  </div>
</template>

<script setup>
import { addModule, delModule, getModule, listModule, updateModule } from "@/api/hrm/module";
import { listProject } from "@/api/hrm/project";
import { RunTypeEnum, StatusNewEnum } from "@/components/hrm/enum.js";
import RunDialog from "@/components/hrm/common/run/run_dialog.vue";
import ModuleTableQuery from "@/components/hrm/util-data-table/module-table-query.vue";
import { ElMessageBox } from "element-plus";
import { useI18n } from "vue-i18n";

const { t } = useI18n();

const { proxy } = getCurrentInstance();
const { qtr_data_status } = proxy.useDict("qtr_data_status");

const moduleList = ref([]);
const projectOptions = ref([]);
const open = ref(false);
const loading = ref(false);
const showSearch = ref(true);
const ids = ref([]);
const single = ref(true);
const multiple = ref(true);
const total = ref(0);
const title = ref("");

const runDialogShow = ref(false);
const runIds = ref([]);
const moduleQueryViewRef = ref(null);

const data = reactive({
  form: {
    testUser: undefined
  },
  queryParams: {
    pageNum: 1,
    pageSize: 10,
    projectId: undefined,
    moduleName: undefined,
    status: undefined
  },
  rules: {
    moduleName: [{ required: true, message: t("hrmViews.module.nameRequired"), trigger: "blur" }],
    projectId: [{ required: true, message: t("hrmViews.module.projectRequired"), trigger: "blur" }],
    testUser: [{ required: true, message: t("hrmViews.module.testUserRequired"), trigger: "blur" }],
    sort: [{ required: true, message: t("hrmViews.module.sortRequired"), trigger: "blur" }]
  }
});

const { queryParams, form, rules } = toRefs(data);

/** 查询项目列表 */
function getProjectSelect() {
  listProject({ isPage: false }).then(response => {
    projectOptions.value = response.data;
  });
}

/** 取消按钮 */
function cancel() {
  open.value = false;
  reset();
}

/** 表单重置 */
function reset() {
  form.value = {
    moduleId: undefined,
    projectId: undefined,
    moduleName: undefined,
    moduleCode: undefined,
    sort: 0,
    status: StatusNewEnum.normal.value,
    remark: undefined
  };
  proxy.resetForm("postRef");
}

/** 多选框选中数据 */
function handleSelectionChange(selection) {
  ids.value = selection.map(item => item.moduleId);
  runIds.value = ids.value;
  single.value = selection.length != 1;
  multiple.value = !selection.length;
}

/** 新增按钮操作 */
function handleAdd() {
  reset();
  open.value = true;
  title.value = t("hrmViews.module.addTitle");
}

/** 修改按钮操作 */
function handleUpdate(row) {
  loading.value = true;
  reset();
  const moduleId = row.moduleId || ids.value;
  getModule(moduleId).then(response => {
    form.value = response.data;
    open.value = true;
    title.value = t("hrmViews.module.editTitle");
  }).finally(() => {
    loading.value = false;
  });
}

/** 提交按钮 */
function submitForm() {
  proxy.$refs["postRef"].validate(valid => {
    if (valid) {
      if (form.value.moduleId != undefined) {
        updateModule(form.value).then(() => {
          proxy.$modal.msgSuccess(t("hrmViews.common.updateSuccess"));
          open.value = false;
          moduleQueryViewRef.value.handleQuery();
        });
      } else {
        addModule(form.value).then(() => {
          proxy.$modal.msgSuccess(t("hrmViews.common.addSuccess"));
          open.value = false;
          moduleQueryViewRef.value.handleQuery();
        });
      }
    }
  });
}

/** 删除按钮操作 */
function handleDelete(row) {
  const moduleIds = row.moduleId || ids.value;
  proxy.$modal.confirm(t("hrmViews.module.deleteConfirm", { ids: moduleIds })).then(function () {
    return delModule(moduleIds);
  }).then(() => {
    moduleQueryViewRef.value.handleQuery();
    proxy.$modal.msgSuccess(t("hrmViews.common.deleteSuccess"));
  }).catch(() => {
  });
}

/** 导出按钮操作 */
function handleExport() {
  proxy.download("hrm/module/export", {
    ...queryParams.value
  }, `Module_${new Date().getTime()}.xlsx`);
}

/** 运行用例 */
function runTest(row) {
  if (row && "moduleId" in row && row.moduleId) {
    runIds.value = [row.moduleId];
  }
  if (!runIds.value || runIds.value.length === 0) {
    ElMessageBox.alert(t('hrmViews.module.selectToRun'), t('hrmViews.common.notice'), { type: 'warning' });
    return;
  }
  runDialogShow.value = true;
}

onMounted(() => {
  getProjectSelect();
});

</script>
