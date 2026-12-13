<template>
  <template v-if="model">
    <el-col :span="24">
      <el-divider content-position="left">{{ $t('ticketMain.notify.sectionTitle') }}</el-divider>
    </el-col>
    <el-col :span="12">
      <el-form-item :label="$t('ticketMain.notify.enablePush')" :prop="getProp('allowPush')">
        <el-switch
          v-model="model.allowPush"
          inline-prompt
          :active-value="1"
          :inactive-value="0"
          :active-text="$t('ticketMain.common.yes')"
          :inactive-text="$t('ticketMain.common.no')"
        />
      </el-form-item>
    </el-col>
    <el-col v-if="model.allowPush" :span="12">
      <el-form-item :label="$t('ticketMain.notify.pushItems')" :prop="getProp('pushIds')">
        <el-select
          v-model="model.pushIds"
          multiple
          filterable
          clearable
          collapse-tags
          collapse-tags-tooltip
          :placeholder="$t('ticketMain.notify.placeholderSelectPush')"
        >
          <el-option
            v-for="item in pushOptions"
            :key="item.pushId"
            :label="`${item.name || item.pushId} [${item.pushId}]`"
            :value="item.pushId"
          />
        </el-select>
      </el-form-item>
    </el-col>
    <el-col v-if="model.allowPush" :span="12">
      <el-form-item :label="$t('ticketMain.notify.successPush')" :prop="getProp('success.push')">
        <el-switch
          v-model="model.success.push"
          inline-prompt
          :active-value="true"
          :inactive-value="false"
          :active-text="$t('ticketMain.common.yes')"
          :inactive-text="$t('ticketMain.common.no')"
        />
      </el-form-item>
    </el-col>
    <el-col v-if="model.allowPush" :span="12">
      <el-form-item :label="$t('ticketMain.notify.failedPush')" :prop="getProp('failed.push')">
        <el-switch
          v-model="model.failed.push"
          inline-prompt
          :active-value="true"
          :inactive-value="false"
          :active-text="$t('ticketMain.common.yes')"
          :inactive-text="$t('ticketMain.common.no')"
        />
      </el-form-item>
    </el-col>
  </template>
</template>

<script setup>
const props = defineProps({
  fieldPrefix: {
    type: String,
    default: ''
  },
  pushOptions: {
    type: Array,
    default: () => []
  }
})

const model = defineModel({
  type: Object,
  default: () => ({})
})

function getProp(name) {
  return props.fieldPrefix ? `${props.fieldPrefix}.${name}` : name
}

watch(
  () => model.value?.allowPush,
  allowPush => {
    if (!allowPush) {
      model.value.pushIds = []
    }
  }
)
</script>
