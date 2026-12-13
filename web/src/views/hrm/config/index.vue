<template>
  <CaseView :data-type="HrmDataTypeEnum.config" :form-rules="formRules"></CaseView>
</template>

<script setup name="RunDetail">
import { useI18n } from 'vue-i18n';
import CaseView from '@/views/hrm/case/index.vue';
import {HrmDataTypeEnum} from '@/components/hrm/enum.js';

const { t } = useI18n();

const formRules = {
      caseName: [{required: true, message: t('hrmViews.config.nameRequired'), trigger: "blur"}]
    }

</script>
