<template>
  <div class="rule-editor">
    <el-form :model="ruleForm" label-width="120px">
      <!-- 基础信息 -->
      <el-card :header="$t('hrmViews.mockEdit.basicConfig')">
        <el-row :gutter="20">
          <el-col :span="8">
            <el-form-item :label="$t('hrmViews.mockEdit.ruleName')" required>
              <el-input v-model="ruleForm.name" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('hrmViews.module.belongProject')">
              <el-select v-model="ruleForm.project_id">
                <el-option v-for="p in projects" :key="p.id" :label="p.name" :value="p.id" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('hrmViews.mockEdit.priority')">
              <el-input-number v-model="ruleForm.priority" :min="1" :max="100" />
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="20">
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.mockEdit.requestPath')" required>
              <el-input v-model="ruleForm.path" placeholder="/api/users" />
            </el-form-item>
          </el-col>
          <el-col :span="6">
            <el-form-item :label="$t('hrmViews.mockEdit.httpMethod')">
              <el-select v-model="ruleForm.method">
                <el-option value="GET" />
                <el-option value="POST" />
                <el-option value="PUT" />
                <el-option value="DELETE" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="6">
            <el-form-item :label="$t('hrmViews.mockEdit.enableRule')">
              <el-switch v-model="ruleForm.is_active" />
            </el-form-item>
          </el-col>
        </el-row>
      </el-card>

      <!-- 匹配条件 -->
      <el-card :header="$t('hrmViews.mockEdit.matchConditions')">
        <div v-for="(cond, idx) in ruleForm.conditions" :key="idx" class="condition-item">
          <el-row :gutter="10">
            <el-col :span="5">
              <el-select v-model="cond.source" :placeholder="$t('hrmViews.mockEdit.paramSource')">
                <el-option :label="$t('hrmViews.mockEdit.sourceQuery')" value="query" />
                <el-option :label="$t('hrmViews.mockEdit.sourceHeader')" value="header" />
                <el-option :label="$t('hrmViews.mockEdit.sourceBody')" value="body" />
                <el-option :label="$t('hrmViews.mockEdit.sourcePath')" value="path" />
              </el-select>
            </el-col>

            <el-col :span="5">
              <el-input v-model="cond.key" :placeholder="$t('hrmViews.mockEdit.paramName')" />
            </el-col>

            <el-col :span="4">
              <el-select v-model="cond.operator" :placeholder="$t('hrmViews.mockEdit.operator')">
                <el-option :label="$t('hrmViews.mockEdit.opEquals')" value="=" />
                <el-option :label="$t('hrmViews.mockEdit.opNotEquals')" value="!=" />
                <el-option :label="$t('hrmViews.mockEdit.opGreaterThan')" value=">" />
                <el-option :label="$t('hrmViews.mockEdit.opLessThan')" value="<" />
                <el-option :label="$t('hrmViews.mockEdit.opContains')" value="contains" />
                <el-option :label="$t('hrmViews.mockEdit.opRegex')" value="regex" />
                <el-option :label="$t('hrmViews.mockEdit.opExists')" value="exists" />
              </el-select>
            </el-col>

            <el-col :span="5">
              <el-input
                v-model="cond.value"
                :disabled="cond.operator === 'exists'"
                :placeholder="$t('hrmViews.mockEdit.matchValue')"
              />
            </el-col>

            <el-col :span="3">
              <el-select v-model="cond.data_type" :placeholder="$t('hrmViews.mockEdit.dataType')">
                <el-option :label="$t('hrmViews.mockEdit.typeString')" value="str" />
                <el-option :label="$t('hrmViews.mockEdit.typeNumber')" value="number" />
                <el-option :label="$t('hrmViews.mockEdit.typeBool')" value="bool" />
              </el-select>
            </el-col>

            <el-col :span="2">
              <el-button @click="removeCondition(idx)" type="danger" icon="Delete" />
            </el-col>
          </el-row>
        </div>

        <el-button @click="addCondition" type="primary" icon="Plus">{{ $t('hrmViews.mockEdit.addCondition') }}</el-button>
      </el-card>

      <!-- 响应配置 -->
      <el-card :header="$t('hrmViews.mockEdit.responseConfig')">
        <el-row :gutter="20">
          <el-col :span="6">
            <el-form-item :label="$t('hrmViews.mockEdit.statusCode')">
              <el-input-number v-model="ruleForm.response.status_code" :min="100" :max="599" />
            </el-form-item>
          </el-col>
          <el-col :span="6">
            <el-form-item :label="$t('hrmViews.mockEdit.delayMs')">
              <el-input-number v-model="ruleForm.response.delay" :min="0" :max="10000" />
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item :label="$t('hrmViews.mockEdit.responseHeaders')">
          <div v-for="(header, idx) in ruleForm.response.headers" :key="idx" class="header-item">
            <el-input v-model="header.key" :placeholder="$t('hrmViews.mockEdit.headerName')" style="width: 200px;" />
            <span style="margin: 0 10px;">:</span>
            <el-input v-model="header.value" :placeholder="$t('hrmViews.mockEdit.headerValue')" style="width: 300px;" />
            <el-button @click="removeHeader(idx)" type="danger" icon="Delete" />
          </div>
          <el-button @click="addHeader" type="primary" icon="Plus">{{ $t('hrmViews.mockEdit.addResponseHeader') }}</el-button>
        </el-form-item>

        <el-form-item :label="$t('hrmViews.mockEdit.bodyTemplate')">
          <el-alert type="info" show-icon style="margin-bottom: 10px;">
<!--            支持模板语法：{{ "{{ request.args.id }}" }} | {{ "{{ random.int(1,100) }}" }} | {{ "{{ time.iso }}" }}-->
            {{ $t('hrmViews.mockEdit.templateSyntax') }}
          </el-alert>
          <el-input
            v-model="ruleForm.response.body_template"
            type="textarea"
            :rows="10"
            :placeholder="$t('hrmViews.mockEdit.bodyPlaceholder')"
          />
        </el-form-item>
      </el-card>

      <div class="form-actions">
        <el-button type="primary" @click="saveRule">{{ $t('hrmViews.mockEdit.saveRule') }}</el-button>
        <el-button @click="resetForm">{{ $t('hrmViews.common.reset') }}</el-button>
      </div>
    </el-form>
  </div>
</template>

<script setup>
import { reactive } from 'vue'
import { useI18n } from 'vue-i18n'

const { t } = useI18n()

// 初始表单结构
const initialForm = () => ({
  name: '',
  project_id: null,
  path: '',
  method: 'GET',
  priority: 1,
  is_active: true,
  conditions: [{
    source: 'query',
    key: '',
    operator: '=',
    value: '',
    data_type: 'str'
  }],
  response: {
    status_code: 200,
    headers: [{ key: 'Content-Type', value: 'application/json' }],
    body_template: '{\n  "id": "{{uuid}}",\n  "name": "{{request.args.name}}",\n  "status": "active"\n}',
    delay: 0
  }
})

const ruleForm = reactive(initialForm())
const projects = reactive([{id:111, name: 'test'}]) // 从API获取项目列表

// 条件操作
const addCondition = () => {
  ruleForm.conditions.push({
    source: 'query',
    key: '',
    operator: '=',
    value: '',
    data_type: 'str'
  })
}

const removeCondition = (index) => {
  ruleForm.conditions.splice(index, 1)
}

// 响应头操作
const addHeader = () => {
  ruleForm.response.headers.push({ key: '', value: '' })
}

const removeHeader = (index) => {
  ruleForm.response.headers.splice(index, 1)
}

// 保存规则
const saveRule = async () => {
  // 调用API保存规则
  console.log('保存规则:', ruleForm)
}

const resetForm = () => {
  Object.assign(ruleForm, initialForm())
}
</script>

<style scoped>
.rule-editor {
  padding: 20px;
  background: #fff;
  border-radius: 4px;
  box-shadow: 0 2px 12px rgba(0,0,0,0.1);
}

.condition-item, .header-item {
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