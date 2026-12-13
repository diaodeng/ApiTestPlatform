<script setup>
import {useI18n} from "vue-i18n";

const {t} = useI18n();

const tableDataList = ref([]);
const loading = ref(true);
const ids = ref([]);
const single = ref(true);
const multiple = ref(true);
const total = ref(0);

const queryParams = ref({
    pageNum: 1,
    pageSize: 10,
    id: undefined,
    status: undefined
  })
</script>

<template>
  <el-table v-loading="loading" :data="tableDataList"
            @selection-change="handleSelectionChange"
            border
  >
    <el-table-column type="selection" width="55" align="center"/>
    <el-table-column :label="t('hrmWidgets.dataTable.caseIdLabel')" align="center" prop="caseId"/>
    <el-table-column :label="t('hrmWidgets.dataTable.caseNameLabel')" align="center" prop="caseName"/>
    <el-table-column :label="t('hrmWidgets.dataTable.belongProjectLabel')" align="center" prop="projectName"/>
    <el-table-column :label="t('hrmWidgets.dataTable.belongModuleLabel')" align="center" prop="moduleName"/>
    <!--         <el-table-column label="用例排序" align="center" prop="sort" />-->
    <el-table-column :label="t('hrmWidgets.common.status')" align="center" prop="status">
      <template #default="scope">
        <dict-tag :options="sys_normal_disable" :value="scope.row.status"/>
      </template>
    </el-table-column>
    <el-table-column :label="t('hrmWidgets.common.createTime')" align="center" prop="createTime" class-name="small-padding fixed-width">
      <template #default="scope">
        <span>{{ parseTime(scope.row.createTime) }}</span>
      </template>
    </el-table-column>
    <el-table-column :label="t('hrmWidgets.common.updateTime')" align="center" prop="createTime" class-name="small-padding fixed-width">
      <template #default="scope">
        <span>{{ parseTime(scope.row.updateTime) }}</span>
      </template>
    </el-table-column>
    <el-table-column :label="t('hrmWidgets.common.operate')" width="200" align="center" class-name="small-padding fixed-width">
      <template #default="scope">
        <el-button link type="primary" icon="Histogram" @click="showHistory(scope.row)"
                   v-hasPermi="['hrm:case:history']"
                   :title="t('hrmWidgets.run.history')">

        </el-button>
        <!--          <el-button link type="primary" icon="View" @click="handleUpdate(scope.row)" v-hasPermi="['hrm:case:detail']"-->
        <!--                     title="查看">-->

        <!--          </el-button>-->
        <el-button link type="warning" icon="Edit" v-loading="loading" @click="handleUpdate(scope.row)"
                   v-hasPermi="['hrm:case:edit']" :title="t('hrmWidgets.common.edit')">
        </el-button>
        <el-button link type="warning" icon="CaretRight" v-loading="loading" @click="runTest(scope.row)"
                   v-hasPermi="['hrm:case:edit']" :title="t('hrmWidgets.common.run')">
        </el-button>
        <el-button link type="danger" icon="Delete" @click="handleDelete(scope.row)"
                   v-hasPermi="['hrm:case:remove']" :title="t('hrmWidgets.common.delete')">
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
</template>

<style scoped lang="scss">

</style>