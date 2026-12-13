<template>
    <el-form>
        <el-form-item>
            <el-radio v-model='radioValue' :label="1">
                {{ $t('misc.crontab.monthAny') }}
            </el-radio>
        </el-form-item>

        <el-form-item>
            <el-radio v-model='radioValue' :label="2">
                {{ $t('misc.crontab.minCyclePrefix') }}
                <el-input-number v-model='cycle01' :min="1" :max="11" /> -
                <el-input-number v-model='cycle02' :min="cycle01 + 1" :max="12" /> {{ $t('misc.crontab.monthCycleSuffix') }}
            </el-radio>
        </el-form-item>

        <el-form-item>
            <el-radio v-model='radioValue' :label="3">
                {{ $t('misc.crontab.minFromPrefix') }}
                <el-input-number v-model='average01' :min="1" :max="11" /> {{ $t('misc.crontab.monthFromMiddle') }}
                <el-input-number v-model='average02' :min="1" :max="12 - average01" /> {{ $t('misc.crontab.monthEverySuffix') }}
            </el-radio>
        </el-form-item>

        <el-form-item>
            <el-radio v-model='radioValue' :label="4">
                {{ $t('misc.crontab.monthAssign') }}
                <el-select clearable v-model="checkboxList" :placeholder="$t('misc.crontab.multiSelectPlaceholder')" multiple :multiple-limit="8">
                    <el-option v-for="item in monthList" :key="item.key" :label="item.value" :value="item.key" />
                </el-select>
            </el-radio>
        </el-form-item>
    </el-form>
</template>

<script setup>
import { useI18n } from 'vue-i18n'

const { t } = useI18n()
const emit = defineEmits(['update'])
const props = defineProps({
    cron: {
        type: Object,
        default: {
            second: "*",
            min: "*",
            hour: "*",
            day: "*",
            month: "*",
            week: "?",
            year: "",
        }
    },
    check: {
        type: Function,
        default: () => {
        }
    }
})
const radioValue = ref(1)
const cycle01 = ref(1)
const cycle02 = ref(2)
const average01 = ref(1)
const average02 = ref(1)
const checkboxList = ref([])
const checkCopy = ref([1])
// 月份下拉选项：value 存 i18n key，展示时翻译（computed 保证语言切换后刷新）
const monthList = computed(() => [
    {key: 1, value: t('misc.crontab.month1')},
    {key: 2, value: t('misc.crontab.month2')},
    {key: 3, value: t('misc.crontab.month3')},
    {key: 4, value: t('misc.crontab.month4')},
    {key: 5, value: t('misc.crontab.month5')},
    {key: 6, value: t('misc.crontab.month6')},
    {key: 7, value: t('misc.crontab.month7')},
    {key: 8, value: t('misc.crontab.month8')},
    {key: 9, value: t('misc.crontab.month9')},
    {key: 10, value: t('misc.crontab.month10')},
    {key: 11, value: t('misc.crontab.month11')},
    {key: 12, value: t('misc.crontab.month12')}
])
const cycleTotal = computed(() => {
    cycle01.value = props.check(cycle01.value, 1, 11)
    cycle02.value = props.check(cycle02.value, cycle01.value + 1, 12)
    return cycle01.value + '-' + cycle02.value
})
// Celery crontab 不支持"数字/步长"形式（如 1/1），必须生成"起点-上限/步长"
const averageTotal = computed(() => {
    average01.value = props.check(average01.value, 1, 11)
    average02.value = props.check(average02.value, 1, 12 - average01.value)
    return average01.value + '-12/' + average02.value
})
const checkboxString = computed(() => {
    return checkboxList.value.join(',')
})
watch(() => props.cron.month, value => changeRadioValue(value))
watch([radioValue, cycleTotal, averageTotal, checkboxString], () => onRadioChange())
function changeRadioValue(value) {
    if (value === '*') {
        radioValue.value = 1
    } else if (value.indexOf('/') > -1) {
        // 兼容"起点-上限/步长"形式，取起点展示
        const indexArr = value.split('/')
        average01.value = Number(indexArr[0].split('-')[0])
        average02.value = Number(indexArr[1])
        radioValue.value = 3
    } else if (value.indexOf('-') > -1) {
        const indexArr = value.split('-')
        cycle01.value = Number(indexArr[0])
        cycle02.value = Number(indexArr[1])
        radioValue.value = 2
    } else {
        checkboxList.value = [...new Set(value.split(',').map(item => Number(item)))]
        radioValue.value = 4
    }
}
function onRadioChange() {
    switch (radioValue.value) {
        case 1:
            emit('update', 'month', '*', 'month')
            break
        case 2:
            emit('update', 'month', cycleTotal.value, 'month')
            break
        case 3:
            emit('update', 'month', averageTotal.value, 'month')
            break
        case 4:
            if (checkboxList.value.length === 0) {
                checkboxList.value.push(checkCopy.value[0])
            } else {
                checkCopy.value = checkboxList.value
            }
            emit('update', 'month', checkboxString.value, 'month')
            break
    }
}
</script>

<style lang="scss" scoped>
.el-input-number--small, .el-select, .el-select--small {
    margin: 0 0.2rem;
}
.el-select, .el-select--small {
    width: 18.8rem;
}
</style>