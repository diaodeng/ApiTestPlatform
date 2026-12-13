<template>
  <div class="app-container">
    <el-form :model="queryParams" ref="queryRef" :inline="true" v-show="showSearch">
      <el-form-item :label="$t('hrmViews.env.name')" prop="envName">
        <el-input
            v-model="queryParams.envName"
            :placeholder="$t('hrmViews.env.namePlaceholder')"
            clearable
            style="width: 200px"
            @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item :label="$t('hrmViews.common.status')" prop="status">
        <el-select v-model="queryParams.status" :placeholder="$t('hrmViews.env.statusPlaceholder')" clearable style="width: 200px">
          <el-option
              v-for="dict in sys_normal_disable"
              :key="dict.value"
              :label="dict.label"
              :value="dict.value"
          />
        </el-select>
      </el-form-item>
      <el-form-item>
        <el-checkbox>{{ $t('hrmViews.report.onlySelf') }}</el-checkbox>
      </el-form-item>
      <el-form-item>
        <el-button type="primary" icon="Search" @click="handleQuery">{{ $t('hrmViews.common.search') }}</el-button>
        <el-button icon="Refresh" @click="resetQuery">{{ $t('hrmViews.common.reset') }}</el-button>
      </el-form-item>
    </el-form>

    <el-row :gutter="10" class="mb8">
      <el-col :span="1.5">
        <el-button
            type="primary"
            plain
            icon="Plus"
            @click="handleAdd"
            v-hasPermi="['hrm:env:add']"
        >{{ $t('hrmViews.common.add') }}
        </el-button>
      </el-col>
      <right-toolbar v-model:showSearch="showSearch" @queryTable="getList"></right-toolbar>
    </el-row>

    <el-table
        border
        v-if="refreshTable"
        v-loading="loading"
        :data="envList"
        row-key="envId"
        :default-expand-all="isExpandAll"
        table-layout="fixed"
        max-height="calc(100vh - 280px)"
    >
      <el-table-column prop="envId" label="ID" width="160"></el-table-column>
      <el-table-column prop="envName" :label="$t('hrmViews.env.name')"></el-table-column>
      <el-table-column prop="envUrl" :label="$t('hrmViews.env.url')"></el-table-column>
      <el-table-column prop="orderNum" :label="$t('hrmViews.env.sort')" width="70"></el-table-column>
      <el-table-column prop="status" :label="$t('hrmViews.common.status')" width="70">
        <template #default="scope">
          <dict-tag :options="sys_normal_disable" :value="scope.row.status"/>
        </template>
      </el-table-column>
      <el-table-column :label="$t('hrmViews.common.createTime')" align="center" prop="createTime" class-name="small-padding fixed-width"
                       width="150">
        <template #default="scope">
          <span>{{ parseTime(scope.row.createTime) }}</span>
        </template>
      </el-table-column>
      <el-table-column :label="$t('hrmViews.common.updateTime')" align="center" prop="updateTime" class-name="small-padding fixed-width"
                       width="150">
        <template #default="scope">
          <span>{{ parseTime(scope.row.updateTime) }}</span>
        </template>
      </el-table-column>
      <el-table-column :label="$t('hrmViews.common.operate')" align="center" class-name="small-padding fixed-width" width="110px" fixed="right">
        <template #default="scope">
          <el-button link type="primary" icon="Edit" @click="handleUpdate(scope.row)"
                     v-hasPermi="['hrm:env:edit', 'hrm:env:detail']">
          </el-button>
          <el-button link type="warning" icon="CopyDocument" @click="handleCopy(scope.row)"
                     v-hasPermi="['hrm:env:copy']">
          </el-button>
          <el-button link type="danger" icon="Delete" @click="handleDelete(scope.row)" v-hasPermi="['hrm:env:remove']">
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

    <!-- 添加或修改环境对话框 -->
    <el-dialog :title="title" v-model="open" width="70%" append-to-body>
      <el-form ref="envRef" :model="form" :rules="rules" label-width="80px">
        <el-row>
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.env.name')" prop="envName">
              <el-input v-model="form.envName" :placeholder="$t('hrmViews.env.namePlaceholder')"/>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.project.orderNum')" prop="orderNum">
              <el-input-number v-model="form.orderNum" controls-position="right" :min="0"/>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.env.url')" prop="envUrl">
              <el-input v-model="form.envUrl" :placeholder="$t('hrmViews.env.urlPlaceholder')" maxlength="200"/>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.env.desc')" prop="simpleDesc">
              <el-input v-model="form.simpleDesc" :placeholder="$t('hrmViews.common.descPlaceholder')" maxlength="400"/>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.env.status')">
              <el-radio-group v-model="form.status">
                <el-radio
                    v-for="dict in sys_normal_disable"
                    :key="dict.value"
                    :value="dict.value"
                >{{ dict.label }}
                </el-radio>
              </el-radio-group>
            </el-form-item>
          </el-col>
        </el-row>
        <el-row style="padding-bottom: 20px">
          <el-col>
            <el-text>{{ $t('hrmViews.env.addGroup') }}</el-text>
            <el-tooltip :content="$t('hrmViews.env.addGroupTip')"
                        placement="top-start"
            >
              <el-button size="small" type="success" icon="Plus" @click="addEnvGroup"></el-button>
            </el-tooltip>
          </el-col>
        </el-row>

        <el-row>

          <el-col v-for="(item, index) in form.envConfig.variables" :key="index" style="padding-bottom: 20px">
            <div style="padding-bottom: 10px">
              <el-text>{{ $t('hrmViews.env.groupName') }}</el-text>
              <EditLabelText v-model:content="item.key"></EditLabelText>

              <el-tooltip :content="$t('hrmViews.env.deleteGroupTip')"
                          placement="top-start"
              >
                <el-button size="small" type="danger" icon="Delete" @click="delEnvGroup(index)"></el-button>
              </el-tooltip>
            </div>
            <TableVariables v-model="item.value"></TableVariables>
          </el-col>

        </el-row>
      </el-form>
      <template #footer>
        <el-affix position="bottom" :offset="20">
          <div class="dialog-footer">
            <el-button type="primary" @click="submitForm" v-hasPermi="['hrm:env:edit']">{{ $t('hrmViews.common.ok') }}</el-button>
            <el-button @click="cancel">{{ $t('hrmViews.common.cancel') }}</el-button>
          </div>
        </el-affix>

      </template>
    </el-dialog>
  </div>
</template>

<script setup name="Env">
import {listEnv, getEnv, delEnv, addEnv, updateEnv, copyEnv} from "@/api/hrm/env";
import TableVariables from '../../../components/hrm/table-variables.vue';
import EditLabelText from "@/components/hrm/common/edit-label-text.vue";
import {ElMessage} from "element-plus";
import { useI18n } from "vue-i18n";

const { t } = useI18n();

const {proxy} = getCurrentInstance();
const {sys_normal_disable} = proxy.useDict("sys_normal_disable");
const {hrm_data_type} = proxy.useDict("hrm_data_type");

provide("hrm_data_type", hrm_data_type);

const envList = ref([]);
const open = ref(false);
const loading = ref(true);
const showSearch = ref(true);
const title = ref("");
const isExpandAll = ref(true);
const refreshTable = ref(true);
const total = ref(0);

const data = reactive({
  queryParams: {
    pageNum: 1,
    pageSize: 10,
    envName: undefined,
    status: undefined
  },
  rules: {
    envName: [{required: true, message: t("hrmViews.env.nameRequired"), trigger: "blur"}],
    orderNum: [{required: true, message: t("hrmViews.project.orderNumRequired"), trigger: "blur"}],
    envUrl: [{required: true, message: t("hrmViews.env.urlRequired"), trigger: "blur"}]
  },
});

const {queryParams, rules} = toRefs(data);
const form = ref({
  envConfig: {variables: [{key: "default", value: []}]},
  envName: "",
  envUrl: "",
  orderNum: 0,
  simpleDesc: ""
});


function addEnvGroup() {
  form.value.envConfig.variables.push({
    key: "default",
    desc: "",
    value: []
  })
}

function delEnvGroup(index) {
  form.value.envConfig.variables.splice(index, 1);
}

/** 查询环境列表 */
function getList() {
  loading.value = true;
  listEnv(queryParams.value).then(response => {
    envList.value = response.rows;
    total.value = response.total;
    loading.value = false;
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
    envId: undefined,
    envName: undefined,
    orderNum: 0,
    envUrl: undefined,
    simpleDesc: undefined,
    status: "0",
    envConfig: {variables: [{value: [], key: "default"}]}
  };
  proxy.resetForm("envRef");
}

/** 搜索按钮操作 */
function handleQuery() {
  getList();
}

/** 重置按钮操作 */
function resetQuery() {
  proxy.resetForm("queryRef");
  handleQuery();
}

/** 新增按钮操作 */
function handleAdd(row) {
  reset();
  // listEnv().then(response => {
  //   envOptions.value = proxy.handleTree(response.data, "envId");
  // });
  open.value = true;
  title.value = t("hrmViews.env.addTitle");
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
  reset();
  getEnv(row.envId).then(response => {
    form.value = response.data;
    open.value = true;
    title.value = response.data.envId + "  >>  " + response.data.envName;
  });
}

/** 提交按钮 */
function submitForm() {
  proxy.$refs["envRef"].validate(valid => {
    if (valid) {
      if (form.value.envId != undefined) {
        updateEnv(form.value).then(response => {
          proxy.$modal.msgSuccess(t("hrmViews.common.updateSuccess"));
          open.value = false;
          getList();
        });
      } else {
        addEnv(form.value).then(response => {
          proxy.$modal.msgSuccess(t("hrmViews.common.addSuccess"));
          open.value = false;
          getList();
        });
      }
    }
  });
}

/** 删除按钮操作 */
function handleDelete(row) {
  proxy.$modal.confirm(t("hrmViews.env.deleteConfirm", { name: row.envName })).then(function () {
    return delEnv(row.envId);
  }).then(() => {
    getList();
    proxy.$modal.msgSuccess(t("hrmViews.common.deleteSuccess"));
  }).catch(() => {
  });
}

/** 删除按钮操作 */
function handleCopy(row) {
  copyEnv({envId: row.envId}).then(()=>{
    ElMessage.success(t("hrmViews.mock.copySuccess"));
  }).catch((e)=>{
    ElMessage.error(t("hrmViews.env.copyFailed"));
  });
}

getList();
</script>
