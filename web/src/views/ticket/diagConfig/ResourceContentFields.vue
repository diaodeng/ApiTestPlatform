<script setup>
  /** 资源类型专属控件，所有值由上层表单管理；未显示的字段不主动清空。 */
  import { computed } from 'vue';
  import FormFieldHelp from '@/components/common/FormFieldHelp.vue';
  import PlaybookStepsEditor from './PlaybookStepsEditor.vue';

  const props = defineProps({ form: { type: Object, required: true }, appCodeOptions: { type: Array, default: () => [] } });
  const type = computed(() => props.form.resourceType);
  const db = computed(() => ['database', 'sqlite'].includes(type.value));
</script>

<template>
  <div>
    <el-row :gutter="12">
      <el-col v-if="type === 'backend_app'" :xs="24" :sm="12">
        <el-form-item label="应用编码" required>
          <div class="control-with-help">
            <el-select v-model="form.appCode" filterable allow-create default-first-option placeholder="从探查配置选择，或手动输入" style="flex: 1; min-width: 0">
              <el-option v-for="item in appCodeOptions" :key="item.value" :label="item.label" :value="item.value" />
            </el-select>
            <FormFieldHelp content="应用编码来源：同步自动化配置 → 来源与拉取 → 后端日志探查卡 → 应用注册表；清单未覆盖时可直接键入。" />
          </div>
        </el-form-item>
      </el-col>
      <el-col v-if="db" :xs="24" :sm="12">
        <el-form-item label="数据库标识" required>
          <el-input v-model="form.dbKey" placeholder="如 pos_db / payment_db；关联字段字典/数据源编码" />
        </el-form-item>
      </el-col>
      <el-col v-if="type === 'identifier'" :xs="24" :sm="12">
        <el-form-item label="标识名" required><el-input v-model="form.name" placeholder="如 tid / order_no" /></el-form-item>
      </el-col>
      <el-col v-if="type === 'code_repo'" :xs="24" :sm="12">
        <el-form-item label="关联应用">
          <div class="control-with-help">
            <el-select v-model="form.appCode" filterable allow-create clearable default-first-option placeholder="可选：选择该仓库对应的应用" style="flex: 1; min-width: 0">
              <el-option v-for="item in appCodeOptions" :key="item.value" :label="item.label" :value="item.value" />
            </el-select>
            <FormFieldHelp content="仅声明仓库与应用的候选事实关系，方便 AI 识别；并不代表仓库已挂载到 Agent。" />
          </div>
        </el-form-item>
      </el-col>
    </el-row>
    <el-form-item v-if="type === 'database'" label="数据库类型">
      <el-select v-model="form.dbKind" placeholder="选择数据库类型" style="width: 100%">
        <el-option label="只读 MySQL" value="readonly_mysql" />
        <el-option label="SQLite 快照" value="sqlite_snapshot" />
      </el-select>
    </el-form-item>
    <template v-if="type === 'code_repo'">
      <el-form-item label="Git URL"><el-input v-model="form.repoUrl" placeholder="https://git.example.com/team/repo.git（可选）" /></el-form-item>
      <el-form-item label="默认分支"><el-input v-model="form.defaultBranch" placeholder="如 main / master（可选）" /></el-form-item>
      <el-form-item label="仓库用途"><el-input v-model="form.purpose" placeholder="如 POS 收银主服务；什么工单优先参考" /></el-form-item>
      <el-alert type="warning" :closable="false" show-icon title="此处是给 AI 的候选仓库事实，不是已挂载仓库；实际执行仓库/分支由仓库映射表与 Agent 本地仓库配置决定，填写 URL 不会自动克隆或授权。" style="margin-bottom: 12px" />
    </template>
    <el-form-item v-if="type === 'playbook'" label="适用场景"><el-input v-model="form.appliesTo" placeholder="如：工单含支付超时且订单待支付" /></el-form-item>
    <el-form-item v-if="type === 'playbook'" label="排查步骤"><PlaybookStepsEditor v-model="form.steps" /></el-form-item>
    <el-form-item label="说明"><el-input v-model="form.description" type="textarea" :rows="2" placeholder="资源职责说明（注入 prompt）" /></el-form-item>
    <el-form-item v-if="type === 'backend_app'" label="常见日志路径"><el-input v-model="form.defaultLogPathsText" type="textarea" :rows="2" placeholder="每行一条路径提示" /></el-form-item>
    <el-row v-if="type === 'pos_log_profile'" :gutter="12">
      <el-col :xs="24" :sm="12"><el-form-item label="数据类型"><el-radio-group v-model="form.commandDataType"><el-radio :value="1">日志</el-radio><el-radio :value="2">DB</el-radio></el-radio-group></el-form-item></el-col>
      <el-col :xs="24" :sm="12"><el-form-item label="默认时间窗"><el-input-number v-model="form.defaultWindowMinutes" :min="5" :max="1440" controls-position="right" /><span class="form-tip">分钟</span></el-form-item></el-col>
    </el-row>
    <el-form-item v-if="type === 'pos_log_profile'" label="提取要点"><el-input v-model="form.extractHintsText" type="textarea" :rows="2" placeholder="每行一条，如：提取TID" /></el-form-item>
    <el-form-item v-if="db || type === 'backend_app'" label="查询/访问说明"><el-input v-model="form.accessDesc" placeholder="只读查询入口或访问方式说明" /></el-form-item>
    <el-form-item label="资源键"><el-input v-model="form.resourceKey" placeholder="覆盖合并键，留空用标题" /></el-form-item>
  </div>
</template>

<style scoped>
  .control-with-help { display: flex; align-items: center; gap: 4px; width: 100%; }
  .form-tip { margin-left: 8px; color: #909399; font-size: 12px; }
</style>
