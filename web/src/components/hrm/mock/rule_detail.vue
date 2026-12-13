<template>
  <el-dialog
    fullscreen
    :title="ruleForm.name"
    v-model="openDialog"
    :before-close="beforeCloseDialog"
    append-to-body
  >
    <div class="rule-editor">
      <el-form :model="ruleForm" label-width="120px">
        <!-- 基础信息 -->
        <el-card style="margin-bottom: 10px" :header="t('hrmWidgets.mock.rule.baseConfig')">
          <el-row :gutter="20">
            <el-col :span="8">
              <el-form-item :label="t('hrmWidgets.mock.rule.ruleNameLabel')" required>
                <el-input v-model="ruleForm.name" />
              </el-form-item>
            </el-col>
            <el-col :span="8" v-if="false">
              <el-form-item :label="t('hrmWidgets.mock.rule.belongProjectLabel')">
                <el-select v-model="ruleForm.project_id">
                  <el-option v-for="p in projects" :key="p.id" :label="p.name" :value="p.id" />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item :label="t('hrmWidgets.common.priority')">
                <el-input-number v-model="ruleForm.priority" :min="1" :max="100" />
              </el-form-item>
            </el-col>
            <el-col :span="6">
              <el-form-item :label="t('hrmWidgets.mock.rule.mockTypeLabel')">
                <el-select v-model="ruleForm.mockType">
                  <el-option :value="1" :label="t('hrmWidgets.enum.mockOnlyResponse')" />
                  <el-option :value="2" :label="t('hrmWidgets.enum.mockOnlyRequest')" />
                  <el-option :value="3" :label="t('hrmWidgets.enum.mockRequestAndResponse')" />
                  <el-option :value="4" :label="t('hrmWidgets.enum.mockOriginalRequest')" />
                </el-select>
              </el-form-item>
            </el-col>
          </el-row>

          <el-row :gutter="20">
            <el-col :span="12">
              <el-form-item :label="t('hrmWidgets.mock.rule.requestPathLabel')" required>
                <el-input v-model="ruleForm.path" placeholder="/api/users" />
              </el-form-item>
            </el-col>
            <el-col :span="6">
              <el-form-item :label="t('hrmWidgets.mock.rule.httpMethodLabel')">
                <el-select v-model="ruleForm.method">
                  <el-option value="GET" />
                  <el-option value="POST" />
                  <el-option value="PUT" />
                  <el-option value="DELETE" />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="6">
              <el-form-item :label="t('hrmWidgets.mock.rule.enableRuleLabel')">
                <el-radio-group v-model="ruleForm.status">
                  <el-radio :value="1">{{ t('hrmWidgets.enum.statusDisabled') }}</el-radio>
                  <el-radio :value="2">{{ t('hrmWidgets.enum.statusNormal') }}</el-radio>
                </el-radio-group>
              </el-form-item>
            </el-col>
          </el-row>
        </el-card>

        <MockConditionEditor
          style="margin-bottom: 20px"
          v-model="ruleForm.ruleCondition"
          :title="t('hrmWidgets.mock.rule.matchConditionTitle')"
          :add-button-text="t('hrmWidgets.mock.condition.addCondition')"
        ></MockConditionEditor>

        <MockResponseEditor v-model="ruleForm.response">
          <template #header>
            {{ t('hrmWidgets.mock.response.fallbackHeader') }}
            <el-select
              v-model="ruleForm.response.ruleResponseId"
              filterable
              remote
              reserve-keyword
              :placeholder="t('hrmWidgets.mock.rule.nameKeywordPlaceholder')"
              remote-show-suffix
              :remote-method="getResponseList"
              :loading="doing.loadingResponseList"
              style="width: 240px"
              @change="getResponseDetail"
            >
              <el-option
                v-for="item in ruleResponseData"
                :key="item.ruleResponseId"
                :label="item.name"
                :value="item.ruleResponseId"
              />
            </el-select>
            <el-text style="margin-left: 10px">{{ t('hrmWidgets.common.name') }}</el-text>
            <el-input v-model="ruleForm.response.name" style="width: 120px" />
            <el-text style="margin-left: 10px">{{ t('hrmWidgets.common.tag') }}</el-text>
            <el-input v-model="ruleForm.response.responseTag" style="width: 120px" />
            <el-button
              style="margin-left: 5px"
              @click="openCopyResponseDialog = !openCopyResponseDialog"
              type="primary"
              :disabled="!ruleForm.ruleId || doing.saving"
              :title="t('hrmWidgets.mock.rule.saveAsLabel')"
              >{{ t('hrmWidgets.mock.rule.saveAsLabel') }}
            </el-button>

            <el-button
              style="margin-left: 5px"
              @click="addResponse"
              type="success"
              :disabled="!ruleForm.ruleId || doing.saving"
              :title="t('hrmWidgets.common.save')"
              >{{ t('hrmWidgets.common.save') }}
            </el-button>
            <el-button
              style="margin-left: 5px"
              @click="setRuleDefaultResponse(ruleForm.response.ruleResponseId)"
              type="success"
              :disabled="!ruleForm.ruleId || doing.saving"
              :title="t('hrmWidgets.mock.rule.setDefaultButtonLabel')"
              >{{ t('hrmWidgets.mock.rule.setDefaultButtonLabel') }}
            </el-button>
            <el-button
              style="margin-left: 5px"
              @click="getConditionResponse"
              type="success"
              :disabled="!ruleForm.ruleId || doing.saving || doing.loadingResponseList"
              :title="t('hrmWidgets.mock.rule.viewRuleResponseTitle')"
              >{{ t('hrmWidgets.mock.rule.matchLabel') }}
            </el-button>
            <el-button
              style="margin-left: 5px"
              @click="showResponseListDialog"
              type="primary"
              :disabled="!ruleForm.ruleId || doing.saving"
              :title="t('hrmWidgets.mock.rule.responseListLabel')"
              >{{ t('hrmWidgets.mock.rule.responseListLabel') }}
            </el-button>
          </template>
        </MockResponseEditor>

        <div class="form-actions">
          <el-button type="primary" @click="saveRule" :loading="doing.saving">{{ t('hrmWidgets.mock.rule.saveRuleLabel') }}</el-button>
          <el-button @click="resetForm" v-if="!ruleForm.ruleId && !doing.saving">{{ t('hrmWidgets.common.reset') }}</el-button>
        </div>
      </el-form>
    </div>
  </el-dialog>

  <el-dialog
    :title="t('hrmWidgets.mock.rule.copyRuleResponseTitle')"
    v-model="openCopyResponseDialog"
    append-to-body
    destroy-on-close
  >
    <el-input v-model="copyResponseName" :placeholder="t('hrmWidgets.mock.rule.responseNamePlaceholder')"></el-input>
    <template #footer>
      <el-button @click="saveAsResponse" type="primary">{{ t('hrmWidgets.common.save') }}</el-button>
    </template>
  </el-dialog>

  <el-dialog
    v-model="isShow.dialogConditionMatchVisible"
    :title="t('hrmWidgets.mock.rule.matchedResponseTitle')"
    width="800"
    append-to-body
    destroy-on-close
  >
    <template #header>
      {{ ruleForm.ruleId }}--{{ ruleForm.name }}
      <el-button @click="getConditionResponse" type="primary" :disabled="doing.loadingResponseList"
        >{{ t('hrmWidgets.mock.list.refreshList') }}</el-button
      >
    </template>
    <el-table :data="matchedData">
      <el-table-column property="name" :label="t('hrmWidgets.common.name')" />
      <el-table-column property="responseTag" :label="t('hrmWidgets.common.tag')" width="200" />
      <el-table-column property="priority" :label="t('hrmWidgets.common.priority')" width="80">
        <template #default="scope">
          <el-input
            v-model="scope.row.priority"
            type="number"
            @blur="setResponsePriority(scope.row)"
            min="1"
            max="999"
            step="1"
          />
        </template>
      </el-table-column>
      <el-table-column property="isDefault" :label="t('hrmWidgets.mock.rule.defaultValueLabel')" width="80" />
      <el-table-column :label="t('hrmWidgets.common.operate')" width="120">
        <template #default="scope">
          <el-button
            type="primary"
            :disabled="!!scope.row.isDefault || doing.saving"
            @click="setRuleDefaultResponse(scope.row.ruleResponseId)"
            >{{ t('hrmWidgets.mock.rule.setAsDefaultLabel') }}</el-button
          >
        </template>
      </el-table-column>
    </el-table>
  </el-dialog>

  <MockResponseListDialog
    v-model:open-dialog="openResponseListDialog"
    :rule-id="ruleForm.ruleId"
    :rule-name="ruleForm.name"
  ></MockResponseListDialog>
</template>

<script setup>
  import { reactive } from 'vue';
  import { useI18n } from 'vue-i18n';
  import {
    addMockRule,
    getMockRule,
    updateMockRule,
    listMockRuleResponse,
    getRuleResponseDetail,
    addResponseDetail,
    editResponseDetail,
    listMockRuleResponseByCondition,
    setDefaultResponse,
    editResponsePriority,
  } from '@/api/hrm/mock.js';
  import MockConditionEditor from '@/components/hrm/mock/condition_editor.vue';
  import MockResponseEditor from '@/components/hrm/mock/response_editor.vue';
  import MockResponseListDialog from '@/components/hrm/mock/response_list_dialog.vue';
  import { ElMessage, ElMessageBox } from 'element-plus';
  import { initMockRuleFormData } from '@/components/hrm/data-template.js';

  const { t } = useI18n();

  // 初始表单结构
  const initialForm = () => JSON.parse(JSON.stringify(initMockRuleFormData));

  const openDialog = defineModel('openDialog');
  const props = defineProps(['ruleId', 'isAdd']);
  const doing = reactive({
    saving: false,
    loadingDetail: false,
    loadingResponseList: false,
  });
  const isShow = reactive({
    dialogConditionMatchVisible: false,
  });

  const ruleForm = reactive(initialForm());
  const projects = reactive([{ id: 111, name: 'test' }]); // 从API获取项目列表
  const ruleResponseData = ref([]);
  const openCopyResponseDialog = ref(false);
  const copyResponseName = ref('');
  const matchedData = ref([]); // 按条件匹配到的响应数据
  const openResponseListDialog = ref(false);

  function beforeCloseDialog(done) {
    // if (props.dataType === HrmDataTypeEnum.run_detail || !dataChange.value) {
    //   done();
    //   return;
    // }

    ElMessageBox.confirm(t('hrmWidgets.mock.rule.saveBeforeExit'), t('hrmWidgets.mock.rule.exitConfirmTitle'), {
      type: 'warning',
      cancelButtonText: t('hrmWidgets.mock.rule.backToSave'),
      confirmButtonText: t('hrmWidgets.mock.rule.continueExit'),
    })
      .then(() => {
        // resetForm();
        done();
      })
      .catch(() => {});
  }

  // 保存规则
  const saveRule = async () => {
    // 调用API保存规则
    doing.saving = true;
    if (ruleForm.ruleId) {
      await updateMockRule(ruleForm)
        .then((res) => {
          ElMessage.success(t('hrmWidgets.mock.rule.updateSuccess'));
        })
        .finally(() => {
          doing.saving = false;
        });
    } else {
      await addMockRule(ruleForm)
        .then((response) => {
          Object.assign(ruleForm, response.data);
          ElMessage.success(t('hrmWidgets.mock.rule.saveSuccess'));
        })
        .catch((error) => {})
        .finally(() => {
          doing.saving = false;
        });
    }
  };

  const setRuleDefaultResponse = async (responseId) => {
    ElMessageBox.confirm(t('hrmWidgets.mock.list.setDefaultConfirm'), t('hrmWidgets.common.notice'), {
      confirmButtonText: t('hrmWidgets.common.confirm'),
      cancelButtonText: t('hrmWidgets.common.cancel'),
      type: 'warning',
    })
      .then(() => {
        doing.saving = true;
        if (!ruleForm.response.ruleId) {
          doing.saving = false;
          return;
        }
        let data = {
          ruleResponseId: responseId,
          ruleId: ruleForm.ruleId,
          responseCondition: ruleForm.response.responseCondition,
        };
        setDefaultResponse(data)
          .then((res) => {
            if (
              ruleForm.response &&
              ruleForm.response.ruleResponseId &&
              ruleForm.response.ruleResponseId === responseId
            ) {
              ruleForm.response.isDefault = 1;
            }
            ElMessage.success(t('hrmWidgets.mock.rule.updateSuccess'));
          })
          .finally(() => {
            doing.saving = false;
          })
          .catch((error) => {
            ElMessage.error(error.message);
          });
      })
      .catch(() => {});
  };

  const setResponsePriority = async (row) => {
    doing.saving = true;
    if (!row.ruleResponseId) {
      doing.saving = false;
      return;
    }
    let data = { ruleResponseId: row.ruleResponseId, priority: row.priority };
    editResponsePriority(data)
      .then((res) => {
        if (
          ruleForm.response &&
          ruleForm.response.ruleResponseId &&
          ruleForm.response.ruleResponseId === row.ruleResponseId
        ) {
          ruleForm.response.priority = row.priority;
        }
        ElMessage.success(t('hrmWidgets.mock.rule.updateSuccess'));
      })
      .finally(() => {
        doing.saving = false;
      })
      .catch((error) => {
        ElMessage.error(error.message);
      });
  };

  const getConditionResponse = async () => {
    doing.loadingResponseList = true;
    if (!ruleForm.response.ruleId) {
      doing.loadingResponseList = false;
      return;
    }
    await listMockRuleResponseByCondition(ruleForm.response)
      .then((res) => {
        matchedData.value = res.data;
        isShow.dialogConditionMatchVisible = true;
      })
      .finally(() => {
        doing.loadingResponseList = false;
      });
  };

  const showResponseListDialog = () => {
    if (!ruleForm.ruleId) {
      ElMessage.warning(t('hrmWidgets.mock.rule.saveRuleFirst'));
      return;
    }
    openResponseListDialog.value = true;
  };

  const getResponseList = async (name) => {
    if (!ruleForm.ruleId) {
      return;
    }
    doing.loadingResponseList = true;
    await listMockRuleResponse({
      ruleId: ruleForm.ruleId,
      name: name,
    })
      .then((response) => {
        ruleResponseData.value = response.data;
      })
      .catch((error) => {})
      .finally(() => {
        doing.loadingResponseList = false;
      });
  };

  const getResponseDetail = async (ruleId) => {
    if (!ruleId) {
      return;
    }
    doing.loadingDetail = true;
    await getRuleResponseDetail({
      ruleResponseId: ruleId,
    })
      .then((response) => {
        ruleForm.response = response.data;
      })
      .catch((error) => {})
      .finally(() => {
        doing.loadingDetail = false;
      });
  };

  const addResponse = async () => {
    if (!ruleForm.ruleId) {
      return;
    }
    doing.loadingDetail = true;
    let copyData = JSON.parse(JSON.stringify(ruleForm.response));
    copyData.ruleId = ruleForm.ruleId;
    if (!copyData.ruleResponseId) {
      copyData.ruleResponseId = null;
      copyData.id = null;

      await addResponseDetail(copyData)
        .then((response) => {
          ruleForm.response = response.data;
          ElMessage.success(t('hrmWidgets.mock.rule.mockResponseSaved'));
        })
        .catch((error) => {})
        .finally(() => {
          doing.loadingDetail = false;
          copyResponseName.value = '';
        });
    } else {
      await editResponseDetail(copyData)
        .then((response) => {
          // ruleForm.response = response.data;
          ElMessage.success(t('hrmWidgets.mock.rule.mockResponseUpdated'));
        })
        .catch((error) => {})
        .finally(() => {
          doing.loadingDetail = false;
          copyResponseName.value = '';
        });
    }
  };

  const saveAsResponse = async () => {
    if (!ruleForm.ruleId) {
      return;
    }
    doing.loadingDetail = true;
    let copyData = JSON.parse(JSON.stringify(ruleForm.response));
    copyData.ruleId = ruleForm.ruleId;
    copyData.ruleResponseId = null;
    copyData.id = null;
    copyData.name = copyResponseName.value;
    await addResponseDetail(copyData)
      .then((response) => {
        ruleForm.response = response.data;
        openCopyResponseDialog.value = false;
        ElMessage.success(t('hrmWidgets.mock.rule.updateSuccess'));
      })
      .catch((error) => {})
      .finally(() => {
        doing.loadingDetail = false;
        copyResponseName.value = '';
      });
  };

  const resetForm = () => {
    Object.assign(ruleForm, JSON.parse(JSON.stringify(initMockRuleFormData)));
    ruleForm.id = null;
    ruleForm.ruleId = null;
  };

  onBeforeMount(() => {});

  watch(openDialog, (value, oldValue, onCleanup) => {
    if (props.ruleId && !props.isAdd) {
      doing.loadingDetail = true;
      getMockRule(props.ruleId)
        .then((response) => {
          Object.assign(ruleForm, response.data);
        })
        .finally(() => {
          doing.loadingDetail = false;
        });
    } else {
      resetForm();
    }
  });

  onMounted(() => {});
</script>

<style scoped>
  .rule-editor {
    padding: 20px;
    background: #fff;
    border-radius: 4px;
    box-shadow: 0 2px 12px rgba(0, 0, 0, 0.1);
  }

  .condition-item,
  .header-item {
    margin-bottom: 15px;
    padding: 10px;
    border: 1px solid #eee;
    border-radius: 4px;
  }

  .form-actions {
    margin-top: 20px;
    text-align: center;
  }
</style>
