<template>
  <div class="app-container">
    <el-form :model="queryParams" ref="queryRef" :inline="true" v-show="showSearch">
      <el-form-item :label="$t('hrmViews.forward.ruleId')" prop="ruleId">
        <el-input
            v-model="queryParams.ruleId"
            :placeholder="$t('hrmViews.forward.ruleIdPlaceholder')"
            clearable
            style="width: 200px"
            @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item :label="$t('hrmViews.forward.ruleName')" prop="ruleName">
        <el-input
            v-model="queryParams.ruleName"
            :placeholder="$t('hrmViews.forward.ruleNamePlaceholder')"
            clearable
            style="width: 200px"
            @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item>
        <el-checkbox v-model="queryParams.onlySelf" @change="handleQuery">{{ $t('hrmViews.report.onlySelf') }}</el-checkbox>
      </el-form-item>
      <el-form-item>
        <el-button type="primary" icon="Search" @click="handleQuery" :loading="loading.page" :disabled="loading.page">
          {{ $t('hrmViews.common.search') }}
        </el-button>
        <el-button type="default" icon="Refresh" @click="resetQuery">{{ $t('hrmViews.common.reset') }}</el-button>
      </el-form-item>
    </el-form>

    <el-row :gutter="10" class="mb8">
      <el-col :span="1.5">
        <el-button
            type="primary"
            plain
            icon="Plus"
            @click="handleAdd"
            v-hasPermi="['qtr:forwardRules:add']"
        >{{ $t('hrmViews.common.add') }}
        </el-button>
      </el-col>
      <el-col :span="1.5">
        <el-button
            type="danger"
            plain
            icon="Delete"
            :disabled="multiple"
            @click="handleDelete"
            v-hasPermi="['qtr:forwardRules:remove']"
        >{{ $t('hrmViews.common.delete') }}
        </el-button>
      </el-col>
      <right-toolbar v-model:showSearch="showSearch" @queryTable="getList"></right-toolbar>
    </el-row>

    <el-table v-loading="loading.page" :data="ruleList"
              @selection-change="handleSelectionChange"
              border
              table-layout="fixed"
              max-height="calc(100vh - 280px)"
    >
      <el-table-column type="selection" width="55" align="center"/>
      <el-table-column :label="$t('hrmViews.forward.ruleId')" prop="ruleId" width="150px"/>
      <el-table-column :label="$t('hrmViews.forward.ruleName')" prop="ruleName" width="auto" min-width="200px"/>
      <el-table-column :label="$t('hrmViews.common.creator')" align="center" prop="createBy" width="80px"></el-table-column>
      <el-table-column :label="$t('hrmViews.common.createTime')" align="center" prop="createTime" class-name="small-padding fixed-width"
                       width="150px">
        <template #default="scope">
          <span>{{ parseTime(scope.row.createTime) }}</span>
        </template>
      </el-table-column>
      <el-table-column :label="$t('hrmViews.common.updateTime')" align="center" prop="createTime" class-name="small-padding fixed-width"
                       width="150px">
        <template #default="scope">
          <span>{{ parseTime(scope.row.updateTime) }}</span>
        </template>
      </el-table-column>
      <el-table-column :label="$t('hrmViews.common.operate')" width="170" align="center" class-name="small-padding fixed-width" fixed="right">
        <template #default="scope">
          <el-button link type="warning" icon="Histogram" :loading="loading.edite" @click="showDetail(scope.row)"
                     v-hasPermi="['qtr:forwardRules:edit']" :title="$t('hrmViews.common.detail')">
          </el-button>
          <el-button link type="warning" icon="Edit" :loading="loading.edite" @click="handleUpdate(scope.row)"
                     v-hasPermi="['qtr:forwardRules:edit']" :title="$t('hrmViews.common.edit')">
          </el-button>
          <el-button link type="warning" icon="CopyDocument" :loading="loading.copy" @click="showCopyDialog(scope.row)"
                     v-hasPermi="['qtr:forwardRules:copy']" :title="$t('hrmViews.common.copy')">
          </el-button>
          <el-button link type="danger" icon="Delete" @click="handleDelete(scope.row)"
                     v-hasPermi="['qtr:forwardRules:remove']" :title="$t('hrmViews.common.delete')">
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


    <!-- 新增或者编辑转发规则 -->
    <el-dialog :title="title + ' >> ' + currentRuleId + form?.ruleName"
               v-model="showDetailDialog" append-to-body destroy-on-close>
      <el-container style="height: 100%">
        <el-main style="max-height: calc(100vh - 95px);">

          <el-form>
            <el-form-item :label="$t('hrmViews.forward.ruleNameLabel')">
              <el-input v-model="form.ruleName"></el-input>
            </el-form-item>

            <el-form-item :label="$t('hrmViews.project.simpleDescLabel')">
              <el-input v-model="form.simpleDesc"></el-input>
            </el-form-item>
          </el-form>
        </el-main>
        <el-footer>
          <div class="dialog-footer">
            <el-button @click="showDetailDialog = false">{{ $t('hrmViews.common.cancel') }}</el-button>
            <el-button type="primary" @click="saveForwardRules">{{ $t('hrmViews.common.save') }}</el-button>
          </div>

        </el-footer>
      </el-container>
    </el-dialog>


    <el-dialog :title="copyRulesInfo?.ruleName" v-model="copyDialog" append-to-body destroy-on-close>
      <el-container style="height: 100%">
        <el-main style="max-height: calc(100vh - 95px);">
          <el-input :placeholder="$t('hrmViews.forward.ruleNamePlaceholder')" v-model="copyRulesInfo.ruleName">
            <template #suffix>
              <el-button @click="copyRulesHandle">{{ $t('hrmViews.common.save') }}</el-button>
            </template>
          </el-input>
        </el-main>
      </el-container>
    </el-dialog>

    <!-- 转发规则详情列表 -->
    <el-dialog fullscreen :title="title + ' >> ' + currentEditRulesDialogTitle"
               v-model="showDetailListDialog" append-to-body destroy-on-close>
      <el-container style="height: 100%">
        <el-main style="max-height: calc(100vh - 95px);">
          <ForwardDetailIndex :rules-id="currentEditRules?.ruleId"></ForwardDetailIndex>
        </el-main>
      </el-container>
    </el-dialog>

  </div>
</template>

<script setup name="Rules">
import * as forwardApi from "@/api/hrm/forward";
import TagSelector from "@/components/hrm/common/tag-selector.vue";
import {initForwardRulesFormData} from "@/components/hrm/data-template";
import {ElMessage, ElMessageBox} from "element-plus";
import {Remove} from "@element-plus/icons-vue";
import { useI18n } from "vue-i18n";
import ForwardDetailIndex from "@/views/hrm/forward/forward_detail_index.vue";

const { t } = useI18n();

const {proxy} = getCurrentInstance();


const ruleList = ref([]);
const showSearch = ref(true);
const single = ref(true);
const multiple = ref(true);
const total = ref(0);
const title = ref("");

const checkedIds = ref([]);

const showDetailDialog = ref(false);
const showDetailListDialog = ref(false);
const currentEditRules = ref(initForwardRulesFormData);

const copyDialog = ref(false);
const copyRulesInfo = ref(initForwardRulesFormData);

const queryParams = toRef({
  pageNum: 1,
  pageSize: 10,
  ruleId: undefined,
  ruleName: undefined,
  status: undefined,
  onlySelf: true
});

const form = ref(initForwardRulesFormData);
const loading = ref({
  page: false,
  edite: false,
  copy: false
});


const currentRuleId = computed(() => {
  return form.value.ruleId ? '【' + form.value.ruleId + '】' : "";
});

const currentEditRulesDialogTitle = computed(() => {
  const id_info = currentEditRules.value.ruleId ? '【' + currentEditRules.value.ruleId + '】' : "";
  return id_info + currentEditRules.value.ruleName;
});


function lineStatusChange(selectValue, dataSource) {
  changeRulesStatus({ruleId: dataSource.ruleId, status: selectValue}).then((response) => {
    ElMessage.success(t("hrmViews.common.updateSuccess"));
  }).catch(() => {
    ElMessage.error(t("hrmViews.common.updateFailed"));
  });
}

function showDetail(row) {
  showDetailListDialog.value = true;
  currentEditRules.value = row;

}

/*
* 换起转发规则复制弹窗
* */
function showCopyDialog(data) {
  copyDialog.value = true;
  copyRulesInfo.value = structuredClone(toValue(toRaw(data)));
}


/*
* 复制转发规则
* */
function copyRulesHandle() {
  copyDialog.value = true;
  let data = {
    ruleId: copyRulesInfo.value.ruleId,
    ruleName: copyRulesInfo.value.ruleName,
  }
  forwardApi.copyRules(data).then(response => {
    ElMessage.success(t("hrmViews.mock.copySuccess"));
  }).finally(() => {
    copyDialog.value = false;
  });
}


/** 查询列表 */
function getList() {
  loading.value.page = true;
  forwardApi.list(queryParams.value).then(response => {
    ruleList.value = response.rows;
    total.value = response.total;
  }).finally(() => {
    loading.value.page = false;
  });
}


/** 搜索按钮操作 */
function handleQuery() {
  queryParams.value.pageNum = 1;
  getList();
}

/** 重置按钮操作 */
function resetQuery() {
  proxy.resetForm("queryRef");
  handleQuery();
}

/** 多选框选中数据 */
function handleSelectionChange(selection) {
  checkedIds.value = selection.map(item => item.ruleId);
  single.value = selection.length !== 1;
  multiple.value = !selection.length;
}

/** 新增按钮操作 */
function handleAdd() {

  title.value = t("hrmViews.forward.addTitle");
  form.value = JSON.parse(JSON.stringify(initForwardRulesFormData));
  showDetailDialog.value = true;
}

/** 修改按钮操作 */
function handleUpdate(row) {
  loading.value.edite = true;
  const ruleId = row.ruleId || checkedIds.value;
  forwardApi.getDetail(ruleId).then(response => {
    if (!response.data || Object.keys(response.data).length === 0) {
      ElMessage.warning(t("hrmViews.common.notFound"));
      return;
    }
    form.value = response.data;

    title.value = t("hrmViews.forward.editTitle");
    showDetailDialog.value = true;
  }).finally(() => {
    loading.value.edite = false;
  });
}

/*
* 更新转发规则状态
* */
function changeStatus(row) {

  forwardApi.changeRulesStatus({ruleId: row.ruleId, status: row.status}).then((response) => {
    ElMessage.success(t("hrmViews.common.updateSuccess"));
  }).catch(() => {
    ElMessage.error(t("hrmViews.common.updateFailed"));
  });
}

/** 删除按钮操作 */
function handleDelete(row) {
  const ruleIds = row.ruleId ? [row.ruleId] : checkedIds.value;
  proxy.$modal.confirm(t("hrmViews.mock.deleteConfirm", { ids: ruleIds })).then(function () {
    return forwardApi.delRules({"ruleId": ruleIds});
  }).then(() => {
    getList();
    proxy.$modal.msgSuccess(t("hrmViews.common.deleteSuccess"));
  }).catch(() => {
  });
}

// 新增、编辑详情页相关
// >>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>
function addOriginUrl() {
  form.value.originUrl.push("");
}

function removeOriginUrl(index) {
  if (form.value.originUrl.length <= 1) {
    form.value.originUrl[0] = "";
    return;
  }
  form.value.originUrl.splice(index, 1);
}

function saveForwardRules() {
  loading.value.edite = true;

  if (form.value.ruleId) {
    forwardApi.updateRules(form.value).then((response) => {
      ElMessage.success(response.msg);
      showDetailDialog.value = false;
    }).catch((e) => {
      ElMessage.error(t("hrmViews.agent.operateFailed", { error: e }));
    }).finally(() => {
      loading.value.edite = false;
    });
  } else {
    forwardApi.addRules(form.value).then((response) => {
      ElMessage.success(response.msg);
      showDetailDialog.value = false;
    }).catch((e) => {
      ElMessage.error(t("hrmViews.agent.operateFailed", { error: e }));
    }).finally(() => {
      loading.value.edite = false;
    });
  }


}

// <<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<


onMounted(() => {
  getList();
})

</script>
