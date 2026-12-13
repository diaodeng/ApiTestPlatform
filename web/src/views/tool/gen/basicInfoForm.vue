<template>
  <el-form ref="basicInfoForm" :model="info" :rules="rules" label-width="150px">
    <el-row>
      <el-col :span="12">
        <el-form-item :label="$t('tool.gen.tableName')" prop="tableName">
          <el-input :placeholder="$t('tool.gen.tableNamePlaceholder')" v-model="info.tableName" />
        </el-form-item>
      </el-col>
      <el-col :span="12">
        <el-form-item :label="$t('tool.gen.tableComment')" prop="tableComment">
          <el-input :placeholder="$t('tool.gen.inputPlaceholder')" v-model="info.tableComment" />
        </el-form-item>
      </el-col>
      <el-col :span="12">
        <el-form-item :label="$t('tool.gen.className')" prop="className">
          <el-input :placeholder="$t('tool.gen.inputPlaceholder')" v-model="info.className" />
        </el-form-item>
      </el-col>
      <el-col :span="12">
        <el-form-item :label="$t('tool.gen.author')" prop="functionAuthor">
          <el-input :placeholder="$t('tool.gen.inputPlaceholder')" v-model="info.functionAuthor" />
        </el-form-item>
      </el-col>
      <el-col :span="24">
        <el-form-item :label="$t('tool.gen.remark')" prop="remark">
          <el-input type="textarea" :rows="3" v-model="info.remark"></el-input>
        </el-form-item>
      </el-col>
    </el-row>
  </el-form>
</template>

<script setup>
import { useI18n } from "vue-i18n";

defineProps({
  info: {
    type: Object,
    default: null
  }
});

const { t } = useI18n();

// 表单校验
const rules = ref({
  tableName: [{ required: true, message: t("tool.gen.ruleTableName"), trigger: "blur" }],
  tableComment: [{ required: true, message: t("tool.gen.ruleTableComment"), trigger: "blur" }],
  className: [{ required: true, message: t("tool.gen.ruleClassName"), trigger: "blur" }],
  functionAuthor: [{ required: true, message: t("tool.gen.ruleAuthor"), trigger: "blur" }]
});
</script>
