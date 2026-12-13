<script setup>
import {useI18n} from "vue-i18n";
import DictSelect from '@/components/select/dict_select.vue'

const {t} = useI18n();
const props = defineProps({placeholder: {default: undefined}, options: {require: true, type: Array}})
const selectValue = defineModel()

const editing = ref(false);

function update(e) {
  editing.value = false;
}

const selectRef = ref(null);
const selectLabel = computed(()=>{
  const optionList = Array.isArray(props.options) ? props.options : [];
  const curVal = optionList.find((item)=>item.value === selectValue.value);
  return curVal?curVal.label:null;
});

watch(()=>editing.value, (newValue)=>{
  if (newValue){
    nextTick(()=>{
      selectRef.value.focus();
    });
  }
});




</script>

<template>

  <div class="cell" :title="selectLabel" @click="editing = true">
    <!--    <input-->
    <!--        v-if="editing"-->
    <!--        :value="cellData"-->
    <!--        @change="update"-->
    <!--        @blur="update"-->
    <!--        @vue:mounted="({ el }) => el.focus()"-->
    <!--    >-->
    <!--    <span v-else>{{ cellData }}</span>-->

    <template v-if="editing">
      <DictSelect :options-dict="options"
                  ref="selectRef"
                  v-model="selectValue"
                  :placeholder="placeholder || t('hrmWidgets.common.inputPlaceholder')"
                  @blur="()=>{editing = false}"
      ></DictSelect>
    </template>
    <template v-else>
      <span style="width: 100%;">{{ selectLabel }}</span>
    </template>
  </div>
</template>


<style scoped lang="scss">

</style>
