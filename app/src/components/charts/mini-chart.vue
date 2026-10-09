<template>
  <!-- 图表容器：canvas 2d 自绘，宽度自适应父容器（uni.getRectInfo 获取实际宽度） -->
  <view class="mini-chart">
    <view v-if="title" class="chart-title"><text>{{ title }}</text></view>
    <canvas
      v-if="!empty"
      :id="canvasId"
      :canvas-id="canvasId"
      type="2d"
      class="chart-canvas"
      :style="{ height: `${height}px` }"
    />
    <view v-if="legend.length && !empty" class="chart-legend">
      <view v-for="item in legend" :key="item.name" class="legend-item">
        <view class="legend-dot" :style="{ backgroundColor: item.color }" />
        <text class="legend-name">{{ item.name }}</text>
      </view>
    </view>
    <view v-if="empty" class="chart-empty"><text>{{ emptyText }}</text></view>
  </view>
</template>

<script>
/**
 * 轻量 canvas 2d 图表组件（移动端自绘，零三方依赖）。
 * 支持两种图：
 * - bar-line：分组柱状图（多系列柱）+ 可选折线（右轴百分比），用于首页近12日执行趋势；
 * - line：多系列折线图，用于工单统计趋势。
 * 说明：
 * - 不做交互 tooltip（移动端小屏无 hover），关键数值通过顶部图例与柱顶标注表达；
 * - H5 与 App 均使用 canvas 2d 接口（uni.createSelectorQuery().fields({ node: true })）；
 * - 组件内 watch 数据源重绘；容器宽度变化（切面板）由宿主在激活后通过 key 重建或
 *   调用组件方法 redraw() 触发。
 */
// 调色板（与 web 端工单统计图表用色一致）
const PALETTE = ['#2563eb', '#16a34a', '#f59e0b', '#dc2626', '#0891b2', '#7c3aed', '#db2777', '#65a30d']
// 通过序号生成唯一 canvas id（避免同页多实例 id 冲突）
let instanceSeq = 0

export default {
  name: 'MiniChart',
  props: {
    /** 图表类型：bar-line（柱+线）/ line（折线） */
    type: { type: String, default: 'line' },
    /** 图表标题（可选） */
    title: { type: String, default: '' },
    /** 类目轴标签数组（如日期） */
    labels: { type: Array, default: () => [] },
    /** 系列定义：[{ name, data:number[], axis?('left'|'right'), type?('bar'|'line')，bar-line 类型下默认 bar }] */
    series: { type: Array, default: () => [] },
    /** 画布高度（px） */
    height: { type: Number, default: 220 },
    /** 数据为空时显示占位文案 */
    emptyText: { type: String, default: '暂无数据' }
  },
  data() {
    return {
      canvasId: `mini-chart-${++instanceSeq}`,
      /** 最近一次成功绘制的容器宽度（重绘复用，避免重复查询） */
      cachedWidth: 0
    }
  },
  computed: {
    /** 是否无有效数据（全部系列全 0 或无数据点） */
    empty() {
      const series = this.series || []
      if (!this.labels || this.labels.length === 0 || series.length === 0) return true
      return !series.some((s) => (s.data || []).some((v) => Number(v || 0) !== 0))
    },
    /** 图例数据（系列名 + 颜色） */
    legend() {
      return (this.series || []).map((s, idx) => ({
        name: s.name,
        color: PALETTE[idx % PALETTE.length]
      }))
    }
  },
  watch: {
    // 数据变化自动重绘（深比较开销可接受：数据点少）
    series: {
      handler() {
        this.redraw()
      },
      deep: true
    },
    labels() {
      this.redraw()
    }
  },
  mounted() {
    this.$nextTick(() => this.redraw())
  },
  methods: {
    /**
     * 对外重绘入口（面板切换/容器宽度变化后由父级调用）。
     */
    redraw() {
      if (this.empty) return
      this.queryWidthAndDraw()
    },
    /**
     * 查询容器实际宽度并绘制（首次绘制前必须实测，rpx 换算不可靠）。
     */
    queryWidthAndDraw() {
      const query = uni.createSelectorQuery().in(this)
      query
        .select(`#${this.canvasId}`)
        .fields({ node: true, size: true }, (res) => {
          if (!res || !res.node) return
          const width = Math.floor(res.width)
          if (!width) return
          this.cachedWidth = width
          this.draw(res.node, width, this.height)
        })
        .exec()
    },
    /**
     * 执行绘制。
     * @param {object} node canvas 2d 节点
     * @param {number} cssWidth 容器 CSS 宽度
     * @param {number} cssHeight 容器 CSS 高度
     */
    draw(node, cssWidth, cssHeight) {
      // 按设备像素比放大画布物理尺寸，保证文字与线条清晰
      const dpr = (uni.getSystemInfoSync().pixelRatio) || 2
      node.width = cssWidth * dpr
      node.height = cssHeight * dpr
      const ctx = node.getContext('2d')
      ctx.setTransform(1, 0, 0, 1, 0, 0)
      ctx.scale(dpr, dpr)
      ctx.clearRect(0, 0, cssWidth, cssHeight)

      const labels = this.labels || []
      const series = (this.series || []).filter((s) => Array.isArray(s.data))
      if (!labels.length || !series.length) return

      // 布局常量：左轴留白、右轴留白、底部类目留白、顶部标注留白
      const padLeft = 34
      const padRight = 34
      const padTop = 18
      const padBottom = 30
      const plotW = cssWidth - padLeft - padRight
      const plotH = cssHeight - padTop - padBottom
      if (plotW <= 10 || plotH <= 10) return

      const isBarLine = this.type === 'bar-line'
      // 柱线图：右轴固定 0-100（百分比）；折线图只有左轴
      const leftValues = []
      series.forEach((s) => {
        if (isBarLine && s.axis === 'right') return
        ;(s.data || []).forEach((v) => leftValues.push(Number(v || 0)))
      })
      const leftMax = leftValues.length ? Math.max(...leftValues) : 0
      // 左轴上限向上取整到 10 的倍数，最少 10，留 15% 顶部空间放柱顶数值
      const leftTop = Math.max(10, Math.ceil((leftMax * 1.15) / 10) * 10)

      // 网格线（4 条横线）+ 左轴刻度
      ctx.strokeStyle = '#ebeef5'
      ctx.fillStyle = '#909399'
      ctx.font = '10px sans-serif'
      ctx.textAlign = 'right'
      ctx.textBaseline = 'middle'
      for (let i = 0; i <= 4; i++) {
        const y = padTop + (plotH * i) / 4
        ctx.beginPath()
        ctx.moveTo(padLeft, y)
        ctx.lineTo(cssWidth - padRight, y)
        ctx.stroke()
        const value = Math.round(leftTop - (leftTop * i) / 4)
        ctx.fillText(String(value), padLeft - 4, y)
      }
      // 右轴（仅柱线图）：0-100%
      if (isBarLine) {
        ctx.textAlign = 'left'
        for (let i = 0; i <= 4; i++) {
          const y = padTop + (plotH * i) / 4
          ctx.fillText(`${100 - (25 * i)}%`, cssWidth - padRight + 4, y)
        }
      }

      // 类目轴标签（超过 6 个抽稀显示，避免小屏重叠）
      ctx.fillStyle = '#909399'
      ctx.textAlign = 'center'
      ctx.textBaseline = 'top'
      const labelStep = labels.length > 6 ? Math.ceil(labels.length / 6) : 1
      const slotW = plotW / labels.length
      labels.forEach((label, idx) => {
        if (idx % labelStep !== 0 && idx !== labels.length - 1) return
        const x = padLeft + slotW * idx + slotW / 2
        ctx.fillText(String(label ?? ''), x, cssHeight - padBottom + 6)
      })

      // 绘制系列
      series.forEach((s, sIdx) => {
        const color = PALETTE[sIdx % PALETTE.length]
        const data = (s.data || []).map((v) => Number(v || 0))
        const useRight = isBarLine && s.axis === 'right'
        // 数值映射为 y 坐标
        const toY = (value) => {
          if (useRight) return padTop + plotH * (1 - value / 100)
          return padTop + plotH * (1 - value / leftTop)
        }
        if (isBarLine && !useRight) {
          // 分组柱：每类目槽内按柱数均分宽度
          const barSeries = series.filter((x) => !(x.axis === 'right'))
          const barSlots = barSeries.length
          const barW = Math.max(2, (slotW * 0.62) / barSlots)
          const groupW = barW * barSlots
          // 本系列在柱组中的序号
          const barSeriesIdx = barSeries.indexOf(s)
          // 逐类目逐柱绘制
          data.forEach((value, idx) => {
            const slotLeft = padLeft + slotW * idx
            const drawX = slotLeft + (slotW - groupW) / 2 + barW * barSeriesIdx
            const y = toY(value)
            ctx.fillStyle = color
            ctx.fillRect(drawX, y, barW - 1, padTop + plotH - y)
            // 柱顶数值（0 不标，避免密集）
            if (value !== 0) {
              ctx.fillStyle = '#606266'
              ctx.font = '9px sans-serif'
              ctx.textAlign = 'center'
              ctx.textBaseline = 'bottom'
              ctx.fillText(String(value), drawX + (barW - 1) / 2, y - 1)
            }
          })
        } else {
          // 折线系列（line 类型全部系列 / bar-line 的右轴线）
          ctx.strokeStyle = color
          ctx.lineWidth = 2
          ctx.beginPath()
          data.forEach((value, idx) => {
            const x = padLeft + slotW * idx + slotW / 2
            const y = toY(value)
            if (idx === 0) ctx.moveTo(x, y)
            else ctx.lineTo(x, y)
          })
          ctx.stroke()
          // 数据点圆点
          data.forEach((value, idx) => {
            const x = padLeft + slotW * idx + slotW / 2
            const y = toY(value)
            ctx.fillStyle = color
            ctx.beginPath()
            ctx.arc(x, y, 2.5, 0, Math.PI * 2)
            ctx.fill()
          })
        }
      })
    }
  }
}
</script>

<style scoped>
.mini-chart {
  position: relative;
  width: 100%;
}
.chart-title {
  padding: 0 8rpx 12rpx;
  font-size: 28rpx;
  font-weight: 600;
  color: #303133;
}
.chart-canvas {
  width: 100%;
}
.chart-legend {
  display: flex;
  flex-wrap: wrap;
  padding-top: 12rpx;
}
.legend-item {
  display: flex;
  align-items: center;
  margin-right: 24rpx;
  margin-bottom: 8rpx;
}
.legend-dot {
  width: 16rpx;
  height: 16rpx;
  border-radius: 4rpx;
  margin-right: 8rpx;
}
.legend-name {
  font-size: 22rpx;
  color: #606266;
}
.chart-empty {
  display: flex;
  justify-content: center;
  align-items: center;
  height: 160rpx;
  font-size: 26rpx;
  color: #c0c4cc;
}
</style>
