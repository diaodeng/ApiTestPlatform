<template>
  <!-- 更多筛选抽屉：低频筛选（外部工单号/项目/模块Code/人员）统一收口，底部半屏弹层 -->
  <view v-if="visible" class="tfd-mask" @click="$emit('close')">
    <view class="tfd-body" @click.stop>
      <view class="tfd-head">
        <text class="tfd-title">更多筛选</text>
        <text class="tfd-close" @click="$emit('close')">收起</text>
      </view>

      <scroll-view class="tfd-scroll" scroll-y>
        <!-- 外部工单号：模糊匹配工单编号（外部同步工单的 ticket_no 即外部编号） -->
        <view class="tfd-item">
          <text class="tfd-label">外部工单号</text>
          <input
            v-model="draftTicketNo"
            class="tfd-input"
            placeholder="输入外部工单号，模糊匹配"
            placeholder-class="tfd-input-placeholder"
            confirm-type="search"
          />
        </view>

        <!-- 项目多选：选项来自 /ticket/projects/options -->
        <view class="tfd-item">
          <view class="tfd-label-row">
            <text class="tfd-label">项目（可多选）</text>
            <text v-if="draftProjectIds.length" class="tfd-clear" @click="draftProjectIds = []">清空</text>
          </view>
          <view v-if="projectOptions.length" class="tfd-options">
            <view
              v-for="option in projectOptions"
              :key="option.value"
              class="tfd-option"
              :class="{ selected: draftProjectIds.includes(option.value) }"
              @click="toggleValue(draftProjectIds, option.value)"
            >
              <text>{{ option.label }}</text>
            </view>
          </view>
          <text v-else class="tfd-hint">{{ projectLoadFailed ? '项目选项加载失败，可下拉刷新抽屉重试' : '项目选项加载中…' }}</text>
        </view>

        <!-- 模块Code多选：选项由 /ticket/modules/options 按 moduleCode 去重派生 -->
        <view class="tfd-item">
          <view class="tfd-label-row">
            <text class="tfd-label">模块Code（可多选）</text>
            <text v-if="draftModuleCodes.length" class="tfd-clear" @click="draftModuleCodes = []">清空</text>
          </view>
          <view v-if="moduleCodeOptions.length" class="tfd-options">
            <view
              v-for="option in moduleCodeOptions"
              :key="option.value"
              class="tfd-option"
              :class="{ selected: draftModuleCodes.includes(option.value) }"
              @click="toggleValue(draftModuleCodes, option.value)"
            >
              <text>{{ option.label }}</text>
            </view>
          </view>
          <text v-else class="tfd-hint">{{ moduleLoadFailed ? '模块选项加载失败，可下拉刷新抽屉重试' : '模块选项加载中…' }}</text>
        </view>

        <!-- 人员筛选：选项命中按ID精确查询；选项搜不到时可直接输入姓名按姓名模糊查询（allow-create 语义） -->
        <view class="tfd-item">
          <text class="tfd-label">当前处理人</text>
          <searchable-select
            v-model="draftAssignee"
            :options="userOptions"
            panel-title="选择当前处理人"
            search-placeholder="输入姓名/账号过滤，可直接输入姓名"
            :allow-create="true"
            empty-text="无匹配人员，可直接输入姓名模糊搜索"
          />
        </view>
        <view class="tfd-item">
          <text class="tfd-label">提单人</text>
          <searchable-select
            v-model="draftReporter"
            :options="userOptions"
            panel-title="选择提单人"
            search-placeholder="输入姓名/账号过滤，可直接输入姓名"
            :allow-create="true"
            empty-text="无匹配人员，可直接输入姓名模糊搜索"
          />
        </view>
        <view class="tfd-item">
          <text class="tfd-label">内部负责人</text>
          <searchable-select
            v-model="draftInternalOwner"
            :options="userOptions"
            panel-title="选择内部负责人"
            search-placeholder="输入姓名/账号过滤，可直接输入姓名"
            :allow-create="true"
            empty-text="无匹配人员，可直接输入姓名模糊搜索"
          />
        </view>
        <text v-if="userLoadFailed" class="tfd-hint">
          人员选项接口无权限或加载失败，已降级：直接输入姓名将按姓名模糊查询
        </text>

        <!-- 排序设置：从筛选条挪入抽屉（字段 + 方向点选），节省筛选条行内空间 -->
        <view class="tfd-item">
          <view class="tfd-label-row">
            <text class="tfd-label">排序</text>
            <text class="tfd-clear" @click="resetSortDraft">恢复默认排序</text>
          </view>
          <view class="tfd-options">
            <view
              v-for="option in sortFieldOptions"
              :key="`sf${option.value}`"
              class="tfd-option"
              :class="{ selected: draftSortField === option.value }"
              @click="draftSortField = option.value"
            >
              <text>{{ option.label }}</text>
            </view>
          </view>
          <view class="tfd-options">
            <view
              v-for="dir in sortDirectionOptions"
              :key="`sd${dir.value}`"
              class="tfd-option"
              :class="{ selected: draftSortOrder === dir.value }"
              @click="draftSortOrder = dir.value"
            >
              <text>{{ dir.label }}</text>
            </view>
          </view>
        </view>
      </scroll-view>

      <view class="tfd-actions">
        <!-- 保存默认筛选：与查询同载荷提交（带 saveDefault 标记），父级先应用草稿再二次确认保存 -->
        <button class="tfd-btn" @click="onSaveDefault">存默认</button>
        <button class="tfd-btn" @click="onReset">重置</button>
        <button class="tfd-btn primary" @click="onApply">查询</button>
      </view>
    </view>
  </view>
</template>

<script>
/**
 * 工单列表「更多筛选」抽屉组件（easycom：components/ticket-filter-drawer/ticket-filter-drawer.vue）。
 * 职责：
 * - 承接低频筛选项：外部工单号（ticketNo 模糊）、项目（projectIds 多选）、
 *   模块Code（moduleCodes 多选）、当前处理人/提单人/内部负责人
 * - 人员选择复用 searchable-select（远程选项 + allow-create 手输）：
 *   选项命中时提交 ID 精确查询（currentAssigneeId/reporterId/internalOwnerId），
 *   未命中（手输姓名）时提交姓名模糊查询（currentAssigneeName/reporterName/internalOwnerName）
 * - 选项数据在首次打开时加载一次（users/projects/modules options），
 *   加载失败不阻断使用：人员降级为手输姓名模糊，项目/模块提示重试
 * Props:
 * - visible {boolean} 弹层可见性
 * - initial {object} 已生效筛选（回填草稿）：{ ticketNo, projectIds, moduleCodes, assignee, reporter, internalOwner,
 *   sortField, sortOrder }
 *   人员结构：{ value, label }（ID 精确）或 { text }（姓名模糊）或 null
 * Events:
 * - apply(payload) 点击查询或「存默认」：与 initial 同构的筛选载荷，另带 sortField/sortOrder；
 *   存默认时载荷附加 saveDefault=true，父级先应用草稿再走二次确认保存
 * - close 点击遮罩/收起
 */
import { listTicketUserOptions, listTicketProjectOptions, listTicketModuleOptions } from '../../api/ticket'

export default {
  name: 'TicketFilterDrawer',
  props: {
    visible: { type: Boolean, default: false },
    initial: { type: Object, default: () => ({}) },
    // 排序字段选项（label/value），由父级传入以保持选项口径单一
    sortFieldOptions: { type: Array, default: () => [] }
  },
  emits: ['apply', 'close'],
  data() {
    return {
      // 草稿值：打开抽屉时从 initial 同步，点查询才提交
      draftTicketNo: '',
      draftProjectIds: [],
      draftModuleCodes: [],
      draftAssignee: '',
      draftReporter: '',
      draftInternalOwner: '',
      // 存默认标记：onSaveDefault 置位、随下一次 apply 载荷发出后由父级语义消费
      saveDefaultPending: false,
      // 排序草稿
      draftSortField: 'submitTime',
      draftSortOrder: 'desc',
      // 排序方向选项
      sortDirectionOptions: [
        { label: '升序', value: 'asc' },
        { label: '降序', value: 'desc' }
      ],
      // 选项数据（首次打开加载一次）
      userOptions: [],
      projectOptions: [],
      moduleCodeOptions: [],
      // 加载状态与失败标记（失败时降级提示，不阻断手输）
      optionsLoaded: false,
      userLoadFailed: false,
      projectLoadFailed: false,
      moduleLoadFailed: false
    }
  },
  watch: {
    /** 打开时同步草稿并按需加载选项 */
    visible(val) {
      if (!val) return
      this.syncDrafts()
      if (!this.optionsLoaded) {
        this.loadOptions()
      }
    }
  },
  methods: {
    /** 从父级已生效筛选回填草稿值 */
    syncDrafts() {
      const init = this.initial || {}
      this.draftTicketNo = String(init.ticketNo || '')
      this.draftProjectIds = [...(init.projectIds || [])]
      this.draftModuleCodes = [...(init.moduleCodes || [])]
      // 人员草稿：ID 精确取 value，姓名模糊取 text（searchable-select 未命中选项时按原值回显）
      this.draftAssignee = this.personDraftValue(init.assignee)
      this.draftReporter = this.personDraftValue(init.reporter)
      this.draftInternalOwner = this.personDraftValue(init.internalOwner)
      // 排序草稿：非法值回退默认（提交时间降序）
      const sortField = String(init.sortField || 'submitTime')
      this.draftSortField = this.sortFieldOptions.some((option) => option.value === sortField)
        ? sortField
        : 'submitTime'
      this.draftSortOrder = init.sortOrder === 'asc' ? 'asc' : 'desc'
    },
    /** 排序草稿恢复默认（提交时间降序），点查询才生效 */
    resetSortDraft() {
      this.draftSortField = 'submitTime'
      this.draftSortOrder = 'desc'
    },
    /** 人员筛选回显值：ID 精确取 value，姓名模糊取 text，空取空串 */
    personDraftValue(person) {
      if (!person) return ''
      return String(person.value || person.text || '')
    },
    /**
     * 加载人员/项目/模块选项。
     * 任一失败只记录标记并降级（console.warn 保留排查线索），不影响其它选项与手输能力。
     */
    async loadOptions() {
      this.optionsLoaded = true
      this.userLoadFailed = false
      this.projectLoadFailed = false
      this.moduleLoadFailed = false
      try {
        const result = await listTicketUserOptions('', 100)
        const rows = (result && result.data) || []
        this.userOptions = rows
          .map((row) => ({
            // userId 为 BIGINT，统一字符串化，避免精度丢失与类型比较问题
            value: String(row.userId ?? ''),
            label: String(row.label || row.nickName || row.userName || (row.userId ?? ''))
          }))
          .filter((row) => row.value)
      } catch (e) {
        // 常见于无 ticket:ticket:assign 权限：降级为手输姓名模糊查询
        console.warn('[filter-drawer] 人员选项加载失败，降级为姓名模糊查询', e)
        this.userLoadFailed = true
      }
      try {
        const result = await listTicketProjectOptions()
        const rows = (result && result.data) || []
        this.projectOptions = rows
          .map((row) => ({
            value: String(row.projectId ?? ''),
            label: String(row.label || row.projectName || (row.projectId ?? ''))
          }))
          .filter((row) => row.value)
      } catch (e) {
        console.warn('[filter-drawer] 项目选项加载失败', e)
        this.projectLoadFailed = true
      }
      try {
        const result = await listTicketModuleOptions()
        const rows = (result && result.data) || []
        // 模块Code筛选项：按 moduleCode 去重派生，编码即筛选值
        const seen = new Set()
        this.moduleCodeOptions = []
        for (const row of rows) {
          const code = String(row.moduleCode || '').trim()
          if (!code || seen.has(code)) continue
          seen.add(code)
          this.moduleCodeOptions.push({ value: code, label: code })
        }
      } catch (e) {
        console.warn('[filter-drawer] 模块选项加载失败', e)
        this.moduleLoadFailed = true
      }
    },
    /**
     * 多选切换：值存在则移除，不存在则追加。
     * @param {string[]} list 草稿数组
     * @param {string} value 选项值
     */
    toggleValue(list, value) {
      if (!value) return
      const index = list.indexOf(value)
      if (index >= 0) {
        list.splice(index, 1)
      } else {
        list.push(value)
      }
    },
    /**
     * 解析人员草稿为查询载荷。
     * 值命中人员选项 → ID 精确（{ value, label }）；未命中（手输姓名）→ 姓名模糊（{ text }）。
     * @param {string} raw searchable-select 的 v-model 值
     * @returns {{value: string, label: string}|{text: string}|null}
     */
    resolvePerson(raw) {
      const value = String(raw || '').trim()
      if (!value) return null
      const hit = this.userOptions.find((option) => option.value === value)
      if (hit) {
        return { value: hit.value, label: hit.label }
      }
      return { text: value }
    },
    /**
     * 提交筛选：规范化载荷后交给父级（含排序设置与 saveDefault 标记）。
     * 「查询」与「存默认」共用本方法：存默认时载荷带 saveDefault=true，
     * 父级据此先应用草稿再走二次确认保存（保存内容与抽屉草稿完全一致）。
     */
    onApply() {
      const saveDefault = this.saveDefaultPending
      this.saveDefaultPending = false
      this.$emit('apply', {
        ticketNo: this.draftTicketNo.trim(),
        projectIds: [...this.draftProjectIds],
        moduleCodes: [...this.draftModuleCodes],
        assignee: this.resolvePerson(this.draftAssignee),
        reporter: this.resolvePerson(this.draftReporter),
        internalOwner: this.resolvePerson(this.draftInternalOwner),
        sortField: this.draftSortField,
        sortOrder: this.draftSortOrder,
        saveDefault
      })
    },
    /** 存默认：置标记后与查询同载荷提交（父级 apply 回调里分流保存） */
    onSaveDefault() {
      this.saveDefaultPending = true
      this.onApply()
    },
    /** 重置草稿并立即以空筛选+默认排序提交（父级清空后重新查询） */
    onReset() {
      this.draftTicketNo = ''
      this.draftProjectIds = []
      this.draftModuleCodes = []
      this.draftAssignee = ''
      this.draftReporter = ''
      this.draftInternalOwner = ''
      this.resetSortDraft()
      this.onApply()
    }
  }
}
</script>

<style scoped>
/* 遮罩与半屏抽屉：样式对齐列表页弹层规格 */
.tfd-mask {
  position: fixed;
  inset: 0;
  background-color: rgba(0, 0, 0, 0.5);
  display: flex;
  align-items: flex-end;
  z-index: 999;
}
.tfd-body {
  width: 100%;
  max-height: 80vh;
  display: flex;
  flex-direction: column;
  background-color: #ffffff;
  border-radius: 24rpx 24rpx 0 0;
  padding: 32rpx 32rpx calc(32rpx + env(safe-area-inset-bottom));
  box-sizing: border-box;
}
.tfd-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 24rpx;
}
.tfd-title {
  font-size: 32rpx;
  font-weight: 600;
  color: #303133;
}
.tfd-close {
  font-size: 26rpx;
  color: #909399;
}
.tfd-scroll {
  flex: 1;
  max-height: 52vh;
}
.tfd-item {
  margin-bottom: 28rpx;
}
.tfd-label-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.tfd-label {
  display: block;
  font-size: 26rpx;
  color: #606266;
  margin-bottom: 12rpx;
}
.tfd-clear {
  font-size: 24rpx;
  color: #909399;
  margin-bottom: 12rpx;
}
.tfd-input {
  height: 80rpx;
  padding: 0 20rpx;
  background-color: #f5f6fa;
  border-radius: 12rpx;
  font-size: 28rpx;
}
.tfd-input-placeholder {
  color: #c0c4cc;
}
.tfd-options {
  display: flex;
  flex-wrap: wrap;
}
.tfd-option {
  padding: 12rpx 24rpx;
  margin: 0 16rpx 16rpx 0;
  border-radius: 8rpx;
  background-color: #f0f2f5;
  font-size: 26rpx;
  color: #606266;
}
.tfd-option.selected {
  background-color: #409eff;
  color: #ffffff;
}
.tfd-hint {
  font-size: 24rpx;
  color: #e6a23c;
  line-height: 1.5;
}
.tfd-actions {
  display: flex;
  margin-top: 24rpx;
}
.tfd-btn {
  flex: 1;
  margin: 0 12rpx;
  height: 80rpx;
  line-height: 80rpx;
  border-radius: 12rpx;
  font-size: 28rpx;
  background-color: #f0f2f5;
  color: #303133;
}
.tfd-btn.primary {
  background-color: #409eff;
  color: #ffffff;
}
</style>
