<template>
  <view class="dashboard-page">
    <!-- 顶部统计卡片：项目 / 模块 / 用例 / 套件（2×2 网格，与 web 首页四卡同源） -->
    <view class="stat-grid">
      <view class="stat-card" :class="`stat-${item.key}`" v-for="item in statCards" :key="item.key">
        <text class="stat-value">{{ item.value ?? 0 }}</text>
        <text class="stat-label">{{ item.label }}</text>
      </view>
    </view>

    <!-- 近12日用例执行趋势：失败/成功柱 + 通过率折线（web 首页同源数据） -->
    <view class="chart-card">
      <view class="chart-card-head">
        <text class="chart-card-title">近12日用例执行趋势</text>
        <text class="chart-refresh" @click="refresh()">刷新</text>
      </view>
      <view v-if="loading" class="chart-tip"><text>加载中...</text></view>
      <mini-chart
        v-else
        type="bar-line"
        :height="240"
        :labels="trendLabels"
        :series="trendSeries"
      />
    </view>
  </view>
</template>

<script>
/**
 * 首页面板（宿主页模块面板之一）：平台统计总览。
 * 对应 web 端首页（views/dashboard/index.vue + hrm/common/echarts.vue）：
 * - 四张统计卡：项目 / 模块 / 用例 / 套件总数（GET /hrm/common/countInfo）；
 * - 近12日用例执行趋势图：失败/成功柱状 + 通过率折线（同一接口的 total.pass/fail/percent）。
 * 面板契约：宿主首次激活调用 init()，下拉刷新调用 refresh()（scroll 形态）。
 * 无分页，无触底加载。
 */
import MiniChart from '../charts/mini-chart.vue'
import { getCountInfo } from '../../api/dashboard'

export default {
  name: 'PanelDashboard',
  components: { MiniChart },
  data() {
    return {
      loading: false,
      loaded: false,
      /** 平台基础计数 */
      projectCount: 0,
      moduleCount: 0,
      caseCount: 0,
      suiteCount: 0,
      /** 近12日趋势（数组，旧→新） */
      passList: [],
      failList: [],
      percentList: []
    }
  },
  computed: {
    /** 四张统计卡配置（顺序与 web 首页一致） */
    statCards() {
      return [
        { key: 'project', label: '项目', value: this.projectCount },
        { key: 'module', label: '模块', value: this.moduleCount },
        { key: 'case', label: '用例', value: this.caseCount },
        { key: 'suite', label: '套件', value: this.suiteCount }
      ]
    },
    /** 趋势图类目轴：近12日日期（MM-DD，旧→新，与 web 首页一致） */
    trendLabels() {
      const days = []
      const today = new Date()
      for (let i = 11; i >= 0; i--) {
        const d = new Date(today.getTime() - i * 24 * 3600 * 1000)
        const month = String(d.getMonth() + 1).padStart(2, '0')
        const day = String(d.getDate()).padStart(2, '0')
        days.push(`${month}-${day}`)
      }
      return days
    },
    /** 趋势图系列：失败柱 / 通过率线（右轴%）/ 成功柱，顺序与 web 一致 */
    trendSeries() {
      return [
        { name: '失败用例', data: this.failList },
        { name: '通过率', data: this.percentList, axis: 'right' },
        { name: '成功用例', data: this.passList }
      ]
    }
  },
  methods: {
    /**
     * 面板初始化（宿主首次激活调用一次）。
     */
    init() {
      if (!this.loaded) this.fetchData()
    },
    /**
     * 下拉刷新（宿主转发）。
     */
    refresh() {
      return this.fetchData()
    },
    /**
     * 拉取统计与趋势数据（countInfo 一次返回）。
     */
    async fetchData() {
      if (this.loading) return
      this.loading = true
      try {
        const res = await getCountInfo()
        const data = res && res.data ? res.data : {}
        this.projectCount = Number(data.projectCount || 0)
        this.moduleCount = Number(data.moduleCount || 0)
        this.caseCount = Number(data.caseCount || 0)
        this.suiteCount = Number(data.suiteCount || 0)
        const total = data.total || {}
        // 后端保证数组长度 12；防御性截断/补齐
        this.passList = this.normalizeList(total.pass)
        this.failList = this.normalizeList(total.fail)
        this.percentList = this.normalizeList(total.percent)
        this.loaded = true
      } catch (error) {
        // 请求层已 toast，静默保持旧值
      } finally {
        this.loading = false
      }
    },
    /**
     * 归一化趋势数组：补齐/截断到 12 位，非数值置 0。
     * @param {Array} list 原始数组
     * @returns {number[]} 长度 12 的数值数组
     */
    normalizeList(list) {
      const source = Array.isArray(list) ? list : []
      const result = []
      for (let i = 0; i < 12; i++) {
        const value = Number(source[i])
        result.push(Number.isFinite(value) ? value : 0)
      }
      return result
    },
    /**
     * 服务切换重置（宿主遍历调用）：清空数据，下次激活重新拉取。
     */
    resetForServerSwitch() {
      this.loaded = false
      this.projectCount = 0
      this.moduleCount = 0
      this.caseCount = 0
      this.suiteCount = 0
      this.passList = []
      this.failList = []
      this.percentList = []
      this.init()
    }
  }
}
</script>

<style scoped>
.dashboard-page {
  min-height: 100%;
  background-color: #f5f6fa;
  padding: 20rpx 24rpx 40rpx;
  box-sizing: border-box;
}
/* 统计卡 2×2 网格 */
.stat-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 20rpx;
}
.stat-card {
  width: calc((100% - 20rpx) / 2);
  box-sizing: border-box;
  padding: 28rpx 24rpx;
  border-radius: 16rpx;
  background-color: #ffffff;
  display: flex;
  flex-direction: column;
}
.stat-project {
  background: linear-gradient(135deg, #e9f5ff, #cfe7ff);
}
.stat-module {
  background: linear-gradient(135deg, #e8f8ef, #c8efd9);
}
.stat-case {
  background: linear-gradient(135deg, #eef0ff, #dcd9ff);
}
.stat-suite {
  background: linear-gradient(135deg, #fff8e6, #ffedbd);
}
.stat-value {
  font-size: 44rpx;
  font-weight: 700;
  color: #1f2937;
}
.stat-label {
  margin-top: 8rpx;
  font-size: 24rpx;
  color: #6b7280;
}
/* 趋势图卡片 */
.chart-card {
  margin-top: 20rpx;
  padding: 24rpx;
  background-color: #ffffff;
  border-radius: 16rpx;
}
.chart-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16rpx;
}
.chart-card-title {
  font-size: 28rpx;
  font-weight: 600;
  color: #303133;
}
.chart-refresh {
  font-size: 24rpx;
  color: #409eff;
}
.chart-tip {
  display: flex;
  justify-content: center;
  padding: 80rpx 0;
  font-size: 26rpx;
  color: #909399;
}
</style>
