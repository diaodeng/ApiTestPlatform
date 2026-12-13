<template>
  <div class="app-container">
    <el-form :model="queryParams" ref="queryRef" :inline="true" v-show="showSearch">
      <el-form-item :label="$t('hrmViews.push.configId')" prop="pushId">
        <el-input
            v-model="queryParams.pushId"
            :placeholder="$t('hrmViews.push.configIdPlaceholder')"
            clearable
            style="width: 200px"
            @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item :label="$t('hrmViews.push.configName')" prop="name">
        <el-input
            v-model="queryParams.name"
            :placeholder="$t('hrmViews.push.configNamePlaceholder')"
            clearable
            style="width: 200px"
            @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item :label="$t('hrmViews.push.type')" prop="type">
        <el-select v-model="queryParams.type" :placeholder="$t('hrmViews.push.type')" clearable style="width: 100px">
          <el-option
              v-for="dict in qtr_push_type"
              :key="dict.value"
              :label="dict.label"
              :value="dict.value"
          />
        </el-select>
      </el-form-item>
      <el-form-item v-if="false">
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
            v-hasPermi="['hrm:push:add']"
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
            v-hasPermi="['hrm:push:delete']"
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
      <el-table-column :label="$t('hrmViews.push.configId')" prop="pushId" width="150px"/>
      <el-table-column :label="$t('hrmViews.push.configName')" prop="name" width="auto" min-width="200px"/>
      <!--      <el-table-column label="推送类型" prop="type" width="auto" min-width="200px"/>-->
      <el-table-column :label="$t('hrmViews.push.type')" align="center" prop="status" width="120">

        <template #default="scope">
          <dict-tag :options="qtr_push_type" :value="scope.row.type"/>
        </template>
      </el-table-column>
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
          <el-button link type="warning" icon="Edit" :loading="loading.edite" @click="handleUpdate(scope.row)"
                     v-hasPermi="['hrm:push:edite']" :title="$t('hrmViews.common.edit')">
          </el-button>
          <el-button link type="danger" icon="Delete" @click="handleDelete(scope.row)"
                     v-hasPermi="['hrm:push:delete']" :title="$t('hrmViews.common.delete')">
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


    <!-- 新增或者编辑推送配置 -->
    <el-dialog :title="title + ' >> ' + currentRuleId + form?.name"
               v-model="showDetailDialog"
               append-to-body
               destroy-on-close
    >
      <el-container style="height: 100%">
        <el-main style="max-height: calc(100vh - 95px);">

          <el-form label-width="auto" :rules="rules" ref="pushInfoRef" :model="form">
            <el-form-item :label="$t('hrmViews.push.nameLabel')" prop="name">
              <el-input v-model="form.name"></el-input>
            </el-form-item>

            <el-form-item :label="$t('hrmViews.push.statusLabel')" prop="allowPush">
              <el-select v-model="form.allowPush" :placeholder="$t('hrmViews.common.status')" clearable style="width: 150px">
                <el-option
                    key="0"
                    :label="$t('hrmViews.common.disabled')"
                    :value="0"
                />
                <el-option
                    key="1"
                    :label="$t('hrmViews.common.enabled')"
                    :value="1"
                />
              </el-select>
            </el-form-item>

            <el-form-item :label="$t('hrmViews.push.typeLabel')" prop="configContent.type">
              <el-select v-model="form.type" :placeholder="$t('hrmViews.push.type')" clearable style="width: 150px">
                <el-option
                    v-for="dict in qtr_push_type"
                    :key="dict.value"
                    :label="dict.label"
                    :value=dict.value*1
                />
              </el-select>
            </el-form-item>

            <el-form-item :label="$t('hrmViews.push.botUrlLabel')" prop="configContent.url">
              <el-input v-model="form.configContent.url"></el-input>
            </el-form-item>

            <el-form-item label="KEY：">
              <el-input v-model="form.configContent.secret"></el-input>
            </el-form-item>

            <el-form-item :label="$t('hrmViews.push.contentLabel')" prop="configContent.content">

              <template #label>
                <el-text>{{ $t('hrmViews.push.contentLabel') }}</el-text>
                <el-popover
                    :title="$t('hrmViews.push.availableVariables')"
                    placement="right-start"
                    :width="500"
                >
                  <el-text>{{ $t('hrmViews.push.variableFormat') }}</el-text>
                  <el-table :data="gridData">
                    <el-table-column width="150" property="name" :label="$t('hrmViews.push.variableName')" />
                    <el-table-column width="150" property="desc" :label="$t('hrmViews.common.description')" />
                    <el-table-column width="200" property="example" :label="$t('hrmViews.push.example')" />
                  </el-table>
                  <template #reference>
                    <el-text>
                      <el-icon>
                        <View/>
                      </el-icon>
                    </el-text>
                  </template>
                </el-popover>
                <el-text>：</el-text>
              </template>
              <el-input type="textarea" v-model="form.configContent.content"></el-input>
            </el-form-item>

            <el-form-item :label="$t('hrmViews.project.simpleDescLabel')">
              <el-input type="textarea" v-model="form.desc"></el-input>
            </el-form-item>
          </el-form>
        </el-main>
        <el-footer>
          <div class="dialog-footer">
            <el-button @click="showDetailDialog = false">{{ $t('hrmViews.common.cancel') }}</el-button>
            <el-button type="primary" @click="saveForwardPush">{{ $t('hrmViews.common.save') }}</el-button>
          </div>

        </el-footer>
      </el-container>
    </el-dialog>


  </div>
</template>

<script setup name="Push">
import * as pushConfigApi from "@/api/hrm/push.js";
import TagSelector from "@/components/hrm/common/tag-selector.vue";
import {initPushConfig} from "@/components/hrm/data-template";
import {ElMessage, ElMessageBox} from "element-plus";
import {Remove, View} from "@element-plus/icons-vue";
import DictTag from "@/components/DictTag/index.vue";
import { useI18n } from "vue-i18n";

const { t } = useI18n();

const {proxy} = getCurrentInstance();
const {qtr_push_type} = proxy.useDict("qtr_push_type");

const pushInfoRef = ref(null);
const ruleList = ref([]);
const showSearch = ref(true);
const single = ref(true);
const multiple = ref(true);
const total = ref(0);
const title = ref("");

const checkedIds = ref([]);

const showDetailDialog = ref(false);

const copyDialog = ref(false);
const copyPushInfo = ref(initPushConfig);

const queryParams = toRef({
  pageNum: 1,
  pageSize: 10,
  pushId: undefined,
  name: undefined,
  type: undefined,
  onlySelf: true
});

const form = ref(initPushConfig);
const loading = ref({
  page: false,
  edite: false,
  copy: false
});


const currentRuleId = computed(() => {
  return form.value.pushId ? '【' + form.value.pushId + '】' : "";
});

const rules = reactive({
  name: [
    {required: true, message: t('hrmViews.push.nameRequired'), trigger: 'blur'},
    // { min: 3, max: 5, message: 'Length should be 3 to 5', trigger: 'blur' },
  ],
  configContent: {
    url: [
      {required: true, message: t('hrmViews.push.urlRequired'), trigger: 'blur'}
    ],
    content: [
      {required: true, message: t('hrmViews.push.contentRequired'), trigger: 'blur'}
    ]
  }
});

const gridData = computed(() => [
  {
    example: t('hrmViews.push.exampleAdmin'),
    name: 'user',
    desc: t('hrmViews.push.varUser'),
  },{
    example: '2026-01-04 01:00:00',
    name: 'start_at',
    desc: t('hrmViews.push.varStartAt'),
  },{
    example: '100',
    name: 'total_count',
    desc: t('hrmViews.push.varTotalCount'),
  },{
    example: '99',
    name: 'success_count',
    desc: t('hrmViews.push.varSuccessCount'),
  },{
    example: '1',
    name: 'failed_count',
    desc: t('hrmViews.push.varFailedCount'),
  },{
    example: '1960446465473536',
    name: 'report_id',
    desc: t('hrmViews.push.varReportId'),
  },{
    example: t('hrmViews.push.exampleReportName'),
    name: 'report_name',
    desc: t('hrmViews.push.varReportName'),
  },
])


/*
* 换起推送配置复制弹窗
* */
function showCopyDialog(data) {
  copyDialog.value = true;
  copyPushInfo.value = structuredClone(toValue(toRaw(data)));
}


/** 查询列表 */
function getList() {
  loading.value.page = true;
  pushConfigApi.listPushConfig(queryParams.value).then(response => {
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
  checkedIds.value = selection.map(item => item.pushId);
  single.value = selection.length !== 1;
  multiple.value = !selection.length;
}

/** 新增按钮操作 */
function handleAdd() {

  title.value = t("hrmViews.push.addTitle");
  form.value = JSON.parse(JSON.stringify(initPushConfig));
  showDetailDialog.value = true;
}

/** 修改按钮操作 */
function handleUpdate(row) {
  loading.value.edite = true;
  const pushId = row.pushId || checkedIds.value;
  pushConfigApi.getPushConfig(pushId).then(response => {
    if (!response.data || Object.keys(response.data).length === 0) {
      ElMessage.warning(t("hrmViews.common.notFound"));
      return;
    }
    form.value = response.data;

    title.value = t("hrmViews.push.editTitle");
    showDetailDialog.value = true;
  }).finally(() => {
    loading.value.edite = false;
  });
}


/** 删除按钮操作 */
function handleDelete(row) {
  const pushIds = row.pushId ? [row.pushId] : checkedIds.value;
  proxy.$modal.confirm(t("hrmViews.mock.deleteConfirm", { ids: pushIds })).then(function () {
    return pushConfigApi.delPushConfig({"pushIds": pushIds});
  }).then(() => {
    getList();
    proxy.$modal.msgSuccess(t("hrmViews.common.deleteSuccess"));
  }).catch(() => {
  });
}

function saveForwardPush() {


  loading.value.edite = true;
  if (!pushInfoRef) {
    return;
  }
  pushInfoRef.value.validate((valid, fields) => {
    if (valid) {
      if (form.value.pushId) {
        pushConfigApi.updatePushConfig(form.value).then((response) => {
          ElMessage.success(response.msg);
          showDetailDialog.value = false;
        }).catch((e) => {
          ElMessage.error(t("hrmViews.agent.operateFailed", { error: e }));
        }).finally(() => {
          loading.value.edite = false;
        });
      } else {
        pushConfigApi.addPushConfig(form.value).then((response) => {
          ElMessage.success(response.msg);
          showDetailDialog.value = false;
        }).catch((e) => {
          ElMessage.error(t("hrmViews.agent.operateFailed", { error: e }));
        }).finally(() => {
          loading.value.edite = false;
        });
      }
    } else {
      console.log(valid, fields);
      ElMessage.error(t("hrmViews.push.fillRequired"));
    }
  });


}

onMounted(() => {
  getList();
})

</script>
