<template>
  <!-- 图表容器：canvas 自绘，宽度自适应父容器（查询实际渲染宽度）。
       上下文获取分平台（条件编译）：
       - App：旧版 canvas 组件（不带 type="2d"）+ uni.createCanvasContext
         （App 运行时经 selectorQuery 拿到的 node 不带 getContext，实测 2026-10-10）；
       - H5/小程序：canvas 2d 组件 + node.getContext('2d')。
       绘制逻辑（paint）共用一份，通过适配器统一成 web 风格接口。 -->
  <view class="mini-chart">
    <view v-if="title" class="chart-title"><text>{{ title }}</text></view>
    <!-- #ifdef APP-PLUS -->
    <canvas
      v-if="!empty"
      :id="canvasId"
      :canvas-id="canvasId"
      class="chart-canvas"
      :style="{ height: `${height}px` }"
    />
    <!-- #endif -->
    <!-- #ifndef APP-PLUS -->
    <canvas
      v-if="!empty"
      :id="canvasId"
      :canvas-id="canvasId"
      type="2d"
      class="chart-canvas"
      :style="{ height: `${height}px` }"
    />
    <!-- #endif -->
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
 * 轻量 canvas 图表组件（移动端自绘，零三方依赖）。
 * 支持两种图：
 * - bar-line：分组柱状图（多系列柱）+ 可选折线（右轴百分比），用于首页近12日执行趋势；
 * - line：多系列折线图，用于工单统计趋势。
 * 平台适配（实测结论）：
 * - H5/小程序：canvas 2d，selectorQuery().fields({node:true}) 拿 node 后 getContext('2d')，
 *   按 DPR 放大物理像素保证清晰；
 * - App（app-vue）：运行时下发的 node 是普通对象（无 getContext，调用即抛
 *   "node.getContext is not a function"），必须走 uni.createCanvasContext 旧版 API，
 *   canvas 组件不带 type="2d"；旧版 API 为命令缓冲式（末尾 draw 提交），
 *   组件内用适配器转成 web 风格属性赋值，绘制代码 paint 只写一份。
 * 说明：
 * - 不做交互 tooltip（移动端小屏无 hover），关键数值通过顶部图例与柱顶标注表达；
 * - 组件内 watch 数据源自动重绘；容器尺寸未就绪（面板刚激活 v-show 刚切换）时有限次重试。
 */
// 调色板（与 web 端工单统计图表用色一致）
const PALETTE = ['#2563eb', '#16a34a', '#f59e0b', '#dc2626', '#0891b2', '#7c3aed', '#db2777', '#65a30d']
// 通过序号生成唯一 canvas id（避免同页多实例 id 冲突）
let instanceSeq = 0
// 画布尺寸未就绪时的最大重试次数与间隔（面板 v-show 刚激活时布局可能未完成）
const READY_RETRY_LIMIT = 3
const READY_RETRY_DELAY = 300

export default {
  name: 'MiniChart',
  props: {
    /** 图表类型：bar-line（柱+线）/ line（折线） */
    type: { type: String, default: 'line' },
    /** 图表标题（可选） */
    title: { type: String, default: '' },
    /** 类目轴标签数组（如日期） */
    labels: { type: Array, default: () => [] },
    /** 系列定义：[{ name, data:number[], axis?('left'|'right')，bar-line 类型下非右轴默认柱 }] */
    series: { type: Array, default: () => [] },
    /** 画布高度（px） */
    height: { type: Number, default: 220 },
    /** 数据为空时显示占位文案 */
    emptyText: { type: String, default: '暂无数据' }
  },
  data() {
    return {
      canvasId: `mini-chart-${++instanceSeq}`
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
    // 数据变化自动重绘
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
      this._readyRetries = 0
      // #ifdef APP-PLUS
      this.drawLegacy()
      // #endif
      // #ifndef APP-PLUS
      this.queryNodeAndPaint()
      // #endif
    },
    /**
     * H5/小程序路径：取 canvas 2d node 绘制（DPR 放大物理像素）。
     */
    queryNodeAndPaint() {
      uni
        .createSelectorQuery()
        .in(this)
        .select(`#${this.canvasId}`)
        .fields({ node: true, size: true }, (res) => {
          if (res && res.node && typeof res.node.getContext !== 'function') {
            // 部分平台运行时下发的 node 不带 getContext（App 实测），回退旧版画布 API
            this.drawLegacy()
            return
          }
          if (!res || !res.node || !res.width) {
            // 画布尚未布局完成（面板刚激活），有限次延迟重试
            if (this._readyRetries < READY_RETRY_LIMIT) {
              this._readyRetries += 1
              setTimeout(() => this.queryNodeAndPaint(), READY_RETRY_DELAY)
            }
            return
          }
          const width = Math.floor(res.width)
          const dpr = (uni.getSystemInfoSync().pixelRatio) || 2
          res.node.width = width * dpr
          res.node.height = this.height * dpr
          const ctx = res.node.getContext('2d')
          ctx.setTransform(1, 0, 0, 1, 0, 0)
          ctx.scale(dpr, dpr)
          this.paint(ctx, width, this.height)
        })
        .exec()
    },
    /**
     * App 路径：uni.createCanvasContext 旧版画布 API（App 运行时 canvas 2d node 无 getContext）。
     * 旧版画布以组件 CSS 尺寸为逻辑坐标系，无需 DPR 处理；全部命令缓冲、末尾 draw 提交。
     */
    drawLegacy() {
      uni
        .createSelectorQuery()
        .in(this)
        .select('.chart-canvas')
        .boundingClientRect((rect) => {
          if (!rect || !rect.width) {
            if (this._readyRetries < READY_RETRY_LIMIT) {
              this._readyRetries += 1
              setTimeout(() => this.drawLegacy(), READY_RETRY_DELAY)
            }
            return
          }
          const ctx = this.createLegacyAdapter()
          this.paint(ctx, Math.floor(rect.width), this.height)
          // 旧版 API 必须显式 draw 提交（reserve=false 清空重画）
          ctx.commit()
        })
        .exec()
    },
    /**
     * 构造旧版 CanvasContext 的 web 风格适配器：
     * 属性赋值（fillStyle/font 等）转发为旧版 setter 方法，方法名一致的直接转发。
     * @returns {object} web 风格上下文适配器（额外带 commit=draw）
     */
    createLegacyAdapter() {
      const legacy = uni.createCanvasContext(this.canvasId, this)
      // '10px sans-serif' → 10（旧版 API 只有 setFontSize，接受数值字号）
      const parseFont = (font) => {
        const match = /^(\d+(?:\.\d+)?)px/.exec(String(font || ''))
        return match ? Number(match[1]) : 10
      }
      return {
        set fillStyle(v) { legacy.setFillStyle(v) },
        set strokeStyle(v) { legacy.setStrokeStyle(v) },
        set font(v) { legacy.setFontSize(parseFont(v)) },
        set textAlign(v) { legacy.setTextAlign(v) },
        set textBaseline(v) { legacy.setTextBaseline(v) },
        set lineWidth(v) { legacy.setLineWidth(v) },
        clearRect(x, y, w, h) { legacy.clearRect(x, y, w, h) },
        fillRect(x, y, w, h) { legacy.fillRect(x, y, w, h) },
        beginPath() { legacy.beginPath() },
        moveTo(x, y) { legacy.moveTo(x, y) },
        lineTo(x, y) { legacy.lineTo(x, y) },
        stroke() { legacy.stroke() },
        fill() { legacy.fill() },
        arc(x, y, r, start, end) { legacy.arc(x, y, r, start || 0, end == null ? Math.PI * 2 : end) },
        fillText(text, x, y) { legacy.fillText(text, x, y) },
        commit() { legacy.draw() }
      }
    },
    /**
     * 核心绘制（平台共用）：在 CSS 像素坐标系内绘制，上下文为 web 风格接口
     * （H5/小程序为真实 2d 上下文——调用方已完成 DPR scale；App 为旧版适配器）。
     * @param {object} ctx web 风格上下文
     * @param {number} cssWidth 画布 CSS 宽度
     * @param {number} cssHeight 画布 CSS 高度
     */
    paint(ctx, cssWidth, cssHeight) {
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
