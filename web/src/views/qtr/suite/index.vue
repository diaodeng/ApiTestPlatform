<template>
  <div class="app-container">
    <SuiteTableQuery @select-change="handleSelectionChange" ref="suiteQueryViewRef">
      <template #table-tool>
        <el-col :span="1.5">
          <el-button
              type="primary"
              plain
              icon="Plus"
              @click="handleAdd"
              v-hasPermi="['qtr:suite:add']"
          >{{ $t('qtr.suite.add') }}
          </el-button>
          <el-button type="warning" icon="CaretRight" @click="runTest"
                     v-hasPermi="['hrm:case:run']" :title="$t('qtr.suite.runTitle')">{{ $t('qtr.suite.run') }}
          </el-button>
        </el-col>
      </template>
      <template #tableOperate="{scope}">
        <el-button link type="primary" icon="Edit" @click="handleUpdate(scope.row)" v-hasPermi="['qtr:suite:edit']">
          {{ $t('qtr.suite.edit') }}
        </el-button>
        <el-button link type="primary" icon="Tools" @click="handleConfigSuite(scope.row)"
                   v-hasPermi="['qtr:suite:edit']">
          {{ $t('qtr.suite.config') }}
        </el-button>
        <el-button link type="primary" icon="Delete" @click="handleDelete(scope.row)"
                   v-hasPermi="['qtr:suite:remove']">
          {{ $t('qtr.suite.delete') }}
        </el-button>
      </template>
    </SuiteTableQuery>

    <!-- 添加或修改套件对话框 -->
    <el-dialog :title="title" v-model="open" append-to-body>
      <el-form ref="suiteRef" :model="form" :rules="rules" label-width="80px">
        <el-row>
          <el-col :span="12">
            <el-form-item :label="$t('qtr.suite.suiteName')" prop="suiteName">
              <el-input v-model="form.suiteName" :placeholder="$t('qtr.suite.suiteNamePlaceholder')"/>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('qtr.suite.orderNum')" prop="orderNum">
              <el-input-number v-model="form.orderNum" controls-position="right" :min="0"/>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('qtr.suite.simpleDesc')" prop="simpleDesc">
              <el-input v-model="form.simpleDesc" :placeholder="$t('qtr.suite.descPlaceholder')" maxlength="400"/>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('qtr.suite.suiteStatus')">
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
          <el-button type="primary" @click="submitForm">{{ $t('qtr.suite.confirm') }}</el-button>
          <el-button @click="cancel">{{ $t('qtr.suite.cancel') }}</el-button>
        </div>
      </template>
    </el-dialog>

    <!-- 运行用例对话框 -->
    <RunDialog v-model:dialog-visible="runDialogShow" :run-type="RunTypeEnum.suite" :run-ids="runIds"></RunDialog>

    <!-- 配置套件详情对话框 -->
    <SuiteDetailDialog :form-datas="form"
                       v-model:open-suite-detail-dialog="openSuiteDetail"
                       :title="SuiteTitle"
                       :suiteId="configSuiteId"
                       show-close
                       :destroy-on-close="true">
    </SuiteDetailDialog>
  </div>
</template>

<script setup>
import {useI18n} from "vue-i18n";
import {addSuite, delSuite, getSuite, updateSuite} from "@/api/qtr/suite";
import {ElMessageBox} from "element-plus";
import {RunTypeEnum, StatusNewEnum} from "@/components/hrm/enum.js";
import RunDialog from "@/components/hrm/common/run/run_dialog.vue";
import SuiteDetailDialog from "@/components/qtr/suite-detail-dialog.vue";
import SuiteTableQuery from "@/components/qtr/util-data-table/suite-table-query.vue";


const {proxy} = getCurrentInstance();
const {t} = useI18n();
const {qtr_data_status} = proxy.useDict("qtr_data_status");

const suiteQueryViewRef = ref(null);
const open = ref(false);
const openSuiteDetail = ref(false);
const loading = ref(true);
const showSearch = ref(true);
const title = ref("");
const configSuiteId = ref(0);
const total = ref(0);
const runDialogShow = ref(false);
const runIds = ref([]);

const data = reactive({
  form: {},
  queryParams: {
    pageNum: 1,
    pageSize: 10,
    suiteName: undefined,
    status: undefined
  },
  rules: {
    suiteName: [{required: true, message: t("qtr.suite.ruleSuiteName"), trigger: "blur"}],
    orderNum: [{required: true, message: t("qtr.suite.ruleOrderNum"), trigger: "blur"}]
  },
});

const {queryParams, form, rules} = toRefs(data);

const SuiteTitle = computed(() => {
  return title.value;
});

function handleSelectionChange(selection) {
  runIds.value = selection.map(item => item.suiteId);
}


/** 取消按钮 */
function cancel() {
  open.value = false;
  reset();
}

/** 表单重置 */
function reset() {
  form.value = {
    suiteId: undefined,
    suiteName: undefined,
    orderNum: 0,
    simpleDesc: undefined,
    status: StatusNewEnum.normal.value
  };
  proxy.resetForm("suiteRef");
}

/** 新增按钮操作 */
function handleAdd(row) {
  reset();
  open.value = true;
  title.value = t("qtr.suite.addTitle");
}

/** 配置按钮操作 */
function handleConfigSuite(row) {
  const suiteId = row.suiteId;
  getSuite(suiteId).then(response => {
    if (!response.data || Object.keys(response.data).length === 0) {
      alert(t("qtr.suite.noDataAlert"));
      return;
    }
    form.value = response.data;
    openSuiteDetail.value = true;
    configSuiteId.value = row.suiteId;
    title.value = t("qtr.suite.configTitle", { name: response.data['suiteName'] });
  });
}


/** 运行套件 */
function handleRun(row) {
  // TODO

}


/** 修改按钮操作 */
function handleUpdate(row) {
  reset();
  getSuite(row.suiteId).then(response => {
    if (!response.data || Object.keys(response.data).length === 0) {
      alert(t("qtr.suite.noDataAlert"));
      return;
    }
    form.value = response.data;
    open.value = true;
    title.value = t("qtr.suite.updateTitle");
  });
}

/** 提交按钮 */
function submitForm() {
  proxy.$refs["suiteRef"].validate(valid => {
    if (valid) {
      if (form.value.suiteId !== undefined) {
        updateSuite(form.value).then(response => {
          proxy.$modal.msgSuccess(t("qtr.suite.updateSuccess"));
          open.value = false;
          suiteQueryViewRef.value.handleQuery();
        });
      } else {
        addSuite(form.value).then(response => {
          proxy.$modal.msgSuccess(t("qtr.suite.addSuccess"));
          open.value = false;
          suiteQueryViewRef.value.handleQuery();
        });
      }
    }
  });
}

/** 删除按钮操作 */
function handleDelete(row) {
  proxy.$modal.confirm(t('qtr.suite.deleteConfirm', { name: row.suiteName })).then(function () {
    return delSuite(row.suiteId);
  }).then(() => {
    suiteQueryViewRef.value.handleQuery();
    proxy.$modal.msgSuccess(t("qtr.suite.deleteSuccess"));
  }).catch(() => {
  });
}

function runTest(row) {
  if (row && "suiteId" in row && row.suiteId) {
    runIds.value = [row.suiteId];
  }
  if (!runIds.value || runIds.value.length === 0) {
    ElMessageBox.alert(t('qtr.suite.needSelectSuite'), t("qtr.suite.alertTitle"), {type: 'warning'});
    return;
  }
  runDialogShow.value = true;
}

</script>
