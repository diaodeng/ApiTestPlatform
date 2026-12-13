<template>
  <div class="app-container list-page ticket-log-pull-record-page">
    <el-form ref="queryRef" :model="queryParams" :inline="true" v-show="showSearch" class="mb16">
      <el-form-item :label="$t('ticketPages.logPullRecord.filter.ticket')" prop="ticketId">
        <el-select
          v-model="queryParams.ticketId"
          :placeholder="$t('ticketPages.logPullRecord.filter.ticketPlaceholder')"
          clearable
          filterable
          remote
          reserve-keyword
          :remote-method="searchTicketOptions"
          :loading="ticketLoading"
          style="width: 260px"
        >
          <el-option
            v-for="item in ticketOptions"
            :key="item.ticketId"
            :label="item.label"
            :value="item.ticketId"
          />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('ticketPages.logPullRecord.filter.environment')" prop="environment">
        <el-select v-model="queryParams.environment" :placeholder="$t('ticketPages.logPullRecord.filter.allEnvironments')" clearable style="width: 160px" @change="handleQueryEnvironmentChange">
          <el-option v-for="item in environmentOptions" :key="item.key" :label="item.label" :value="item.key" />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('ticketPages.logPullRecord.filter.status')" prop="status">
        <el-select v-model="queryParams.status" :placeholder="$t('ticketPages.logPullRecord.filter.allStatus')" clearable style="width: 160px">
          <el-option v-for="item in logPullStatusOptions" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('ticketPages.logPullRecord.filter.keyword')" prop="keyword">
        <el-input
          v-model="queryParams.keyword"
          :placeholder="$t('ticketPages.logPullRecord.filter.keywordPlaceholder')"
          clearable
          style="width: 240px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item :label="$t('ticketPages.logPullRecord.filter.vendor')" prop="vendorId">
        <el-select
          v-model="queryParams.vendorId"
          :placeholder="$t('ticketPages.logPullRecord.filter.selectVendor')"
          clearable
          filterable
          allow-create
          default-first-option
          style="width: 220px"
          @change="handleQueryVendorChange"
        >
          <el-option
            v-for="item in vendorOptions"
            :key="item.venderNo"
            :label="item.label"
            :value="item.venderNo"
          />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('ticketPages.logPullRecord.filter.store')" prop="storeId">
        <el-select
          v-model="queryParams.storeId"
          :placeholder="$t('ticketPages.logPullRecord.filter.selectVendorFirst')"
          clearable
          filterable
          allow-create
          default-first-option
          :disabled="!queryParams.vendorId"
          :loading="queryStoreLoading"
          style="width: 260px"
        >
          <el-option
            v-for="item in queryStoreOptions"
            :key="item.storeId"
            :label="item.label"
            :value="item.storeId"
          />
        </el-select>
      </el-form-item>
      <el-form-item label="POS" prop="posNo">
        <el-input-number v-model="queryParams.posNo" :min="1" controls-position="right" placeholder="posNo" style="width: 150px" />
      </el-form-item>
      <el-form-item :label="$t('ticketPages.logPullRecord.filter.pullDate')" prop="modifyTime">
        <el-date-picker
          v-model="queryParams.modifyTime"
          type="date"
          value-format="YYYY-MM-DD"
          :placeholder="$t('ticketPages.logPullRecord.filter.selectPullDate')"
          clearable
          style="width: 170px"
        />
      </el-form-item>
      <el-form-item>
        <el-button type="primary" icon="Search" @click="handleQuery">{{ $t('common.button.search') }}</el-button>
        <el-button icon="Refresh" @click="resetQuery">{{ $t('common.button.reset') }}</el-button>
      </el-form-item>
    </el-form>

    <el-row :gutter="10" class="mb8">
      <el-col :span="1.5">
        <el-button type="primary" plain icon="Plus" @click="openCreateDialog" v-hasPermi="['ticket:logpull:add']">
          {{ $t('ticketPages.logPullRecord.action.newPull') }}
        </el-button>
      </el-col>
      <el-col :span="1.5">
        <el-button type="success" plain icon="FolderOpened" @click="openStoreConfigDialog" v-hasPermi="['ticket:logpull:config']">
          {{ $t('ticketPages.logPullRecord.action.storeConfig') }}
        </el-button>
      </el-col>
      <el-col :span="1.5">
        <el-button type="warning" plain icon="Tools" @click="openVendorConfigDialog" v-hasPermi="['ticket:logpull:config']">
          {{ $t('ticketPages.logPullRecord.action.pullConfig') }}
        </el-button>
      </el-col>
      <right-toolbar v-model:showSearch="showSearch" @queryTable="getList" />
    </el-row>

    <div class="list-page__table">
      <el-table
        v-loading="loading"
        :data="recordList"
        row-key="id"
        class="log-pull-record-table"
        scrollbar-always-on
        height="100%"
      >
      <el-table-column :label="$t('ticketPages.logPullRecord.table.recordId')" prop="id" width="180" show-overflow-tooltip />
      <el-table-column :label="$t('ticketPages.logPullRecord.filter.environment')" width="150" align="center" show-overflow-tooltip>
        <template #default="scope">{{ getEnvironmentLabel(scope.row.environment) }}</template>
      </el-table-column>
      <el-table-column :label="$t('ticketPages.logPullRecord.filter.ticket')" min-width="220" show-overflow-tooltip>
        <template #default="scope">
          <div v-if="scope.row.ticketId" class="ticket-link" @click="openTicketDetail(scope.row)">
            <div class="ticket-title">{{ scope.row.ticketNo || '-' }}</div>
            <div class="ticket-subtitle">{{ scope.row.ticketTitle || '-' }}</div>
          </div>
          <span v-else>-</span>
        </template>
      </el-table-column>
      <el-table-column :label="$t('ticketPages.logPullRecord.filter.status')" width="120" align="center">
        <template #default="scope">
          <el-tag :type="getLogPullStatusTagType(scope.row.status)">
            {{ scope.row.statusDesc || getOptionLabel(logPullStatusOptions, scope.row.status) }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column :label="$t('ticketPages.logPullRecord.table.puller')" width="120" align="center" show-overflow-tooltip>
        <template #default="scope">
          <el-tooltip
            v-if="scope.row.pullSource === 'automation'"
            :content="$t('ticketPages.logPullRecord.table.autoPullTooltip', { scene: getLogPullSourceSceneLabel(scope.row.pullSourceScene) })"
            placement="top"
          >
            <el-tag type="primary" effect="plain">{{ $t('ticketPages.logPullRecord.table.autoPull') }}</el-tag>
          </el-tooltip>
          <span v-else>{{ scope.row.puller || scope.row.createBy || '-' }}</span>
        </template>
      </el-table-column>
      <el-table-column :label="$t('ticketPages.logPullRecord.table.dataType')" width="90" align="center">
        <template #default="scope">{{ getOptionLabel(logPullDataTypeOptions, scope.row.commandDataType) }}</template>
      </el-table-column>
      <el-table-column label="vendor/store/pos" width="150" show-overflow-tooltip>
        <template #default="scope">
          {{ scope.row.vendorId || '-' }}/{{ scope.row.storeId || '-' }}/{{ scope.row.posNo || '-' }}
        </template>
      </el-table-column>
      <el-table-column :label="$t('ticketPages.logPullRecord.table.storageMode')" width="100" align="center">
        <template #default="scope">{{ getOptionLabel(logPullStorageModeOptions, scope.row.storageMode) }}</template>
      </el-table-column>
      <el-table-column :label="$t('ticketPages.logPullRecord.table.pullParams')" min-width="180" show-overflow-tooltip>
        <template #default="scope">{{ formatLogPullParameter(scope.row) }}</template>
      </el-table-column>
      <el-table-column :label="$t('ticketPages.logPullRecord.table.archiveUrl')" min-width="180" show-overflow-tooltip>
        <template #default="scope">
          <el-link
            v-if="getLogPullArchiveDownloadUrl(scope.row)"
            type="primary"
            :href="getLogPullArchiveDownloadUrl(scope.row)"
            target="_blank"
            @click.prevent="downloadLogPullArchive(scope.row)"
            @contextmenu.prevent="copyLogPullArchiveDownloadUrl(scope.row)"
          >
            {{ getLogPullArchiveDisplayText(scope.row) }}
          </el-link>
          <span v-else>-</span>
        </template>
      </el-table-column>
      <el-table-column :label="$t('ticketPages.logPullRecord.table.originalArchive')" min-width="180" show-overflow-tooltip>
        <template #default="scope">
          <el-link
            v-if="getLogPullOriginalDownloadUrl(scope.row)"
            type="primary"
            :href="getLogPullOriginalDownloadUrl(scope.row)"
            target="_blank"
            @click.prevent="downloadLogPullOriginal(scope.row)"
            @contextmenu.prevent="copyLogPullOriginalDownloadUrl(scope.row)"
          >
            {{ getLogPullOriginalDownloadUrl(scope.row) }}
          </el-link>
          <span v-else>-</span>
        </template>
      </el-table-column>
      <el-table-column :label="$t('ticketPages.logPullRecord.table.summaryOrError')" min-width="240" prop="contentSummary" show-overflow-tooltip>
        <template #default="scope">{{ scope.row.errorMessage || scope.row.contentSummary || '-' }}</template>
      </el-table-column>
      <el-table-column :label="$t('ticketPages.logPullRecord.table.createTime')" width="170">
        <template #default="scope">{{ parseTime(scope.row.createTime) }}</template>
      </el-table-column>
      <el-table-column :label="$t('ticketPages.logPullRecord.table.actions')" width="270" align="center" fixed="right">
        <template #default="scope">
          <div class="log-pull-row-actions">
            <!-- 下载中显示进度环，替代查看入口 -->
            <el-tooltip
              v-if="getContentDownloadProgress(scope.row)"
              :content="getContentDownloadProgress(scope.row).message"
              placement="top"
            >
              <el-progress
                class="log-view-download-progress"
                type="circle"
                :percentage="getContentDownloadProgress(scope.row).percentage"
                :width="26"
                :stroke-width="3"
              />
            </el-tooltip>
            <!-- 高频主操作：DB 记录打开 DB 在线查看，日志记录打开日志查看器 -->
            <el-button
              v-else-if="isDbPullRecord(scope.row)"
              link
              type="primary"
              icon="Coin"
              :title="$t('ticketPages.logPullRecord.action.viewDb')"
              :aria-label="$t('ticketPages.logPullRecord.action.viewDb')"
              @click="openDbViewer(scope.row)"
              v-hasPermi="['ticket:logpull:query']"
            >DB</el-button>
            <!-- 高频主操作：查看日志，保持常显 -->
            <el-button
              v-else
              link
              type="primary"
              icon="View"
              :title="$t('ticketPages.logPullRecord.action.viewLog')"
              :aria-label="$t('ticketPages.logPullRecord.action.viewLog')"
              @click="openLogViewer(scope.row)"
              v-hasPermi="['ticket:logpull:query']"
            >{{ $t('ticketPages.logPullRecord.action.view') }}</el-button>
            <!-- 中频操作：资源曲线，保持常显，点击打开全局资源监控曲线 -->
            <el-button
              v-hasPermi="['ticket:logpull:query']"
              link
              type="success"
              icon="TrendCharts"
              :title="$t('ticketPages.logPullRecord.action.resourceCurve')"
              :aria-label="$t('ticketPages.logPullRecord.action.resourceCurve')"
              @click="openResourceCurve(scope.row)"
            >{{ $t('ticketPages.logPullRecord.action.curve') }}</el-button>
            <!-- 高频主操作：重新拉取，保持常显 -->
            <el-button
              v-hasPermi="['ticket:logpull:add']"
              link
              type="warning"
              icon="Refresh"
              :title="$t('ticketPages.logPullRecord.action.retry')"
              :aria-label="$t('ticketPages.logPullRecord.action.retry')"
              :disabled="actionLoading"
              @click="retryLogPull(scope.row)"
            >{{ $t('ticketPages.logPullRecord.action.retryBtn') }}</el-button>
            <!-- 其余低频操作统一收纳到「更多」下拉，常显保证可达性 -->
            <el-dropdown trigger="click" @command="(command) => handleRowCommand(command, scope.row)">
              <el-button link type="primary" icon="MoreFilled" :title="$t('ticketPages.logPullRecord.action.moreActions')" :aria-label="$t('ticketPages.logPullRecord.action.moreActions')" />
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item
                    command="copy"
                    :disabled="actionLoading || activeLogPullStatuses.includes(scope.row.status)"
                    v-hasPermi="['ticket:logpull:add']"
                  >
                    <el-icon><CopyDocument /></el-icon>{{ $t('ticketPages.logPullRecord.action.copyNew') }}
                  </el-dropdown-item>
                  <el-dropdown-item
                    command="stop"
                    :disabled="actionLoading || !activeLogPullStatuses.includes(scope.row.status)"
                    v-hasPermi="['ticket:logpull:remove']"
                  >
                    <el-icon><VideoPause /></el-icon>{{ $t('ticketPages.logPullRecord.action.stopTask') }}
                  </el-dropdown-item>
                  <el-dropdown-item
                    command="retry"
                    :disabled="actionLoading"
                    v-hasPermi="['ticket:logpull:add']"
                  >
                    <el-icon><Refresh /></el-icon>{{ $t('ticketPages.logPullRecord.action.retry') }}
                  </el-dropdown-item>
                  <el-dropdown-item
                    command="redownload"
                    :disabled="actionLoading || (!scope.row.commandResultUrl && !scope.row.storagePath)"
                    v-hasPermi="['ticket:logpull:add']"
                  >
                    <el-icon><Download /></el-icon>{{ $t('ticketPages.logPullRecord.action.redownload') }}
                  </el-dropdown-item>
                  <!-- 危险操作隔离：分隔线 + 标红置底 -->
                  <el-dropdown-item
                    command="delete"
                    divided
                    class="danger-dropdown-item"
                    :disabled="actionLoading"
                    v-hasPermi="['ticket:logpull:remove']"
                  >
                    <el-icon><Delete /></el-icon>{{ $t('common.button.delete') }}
                  </el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
          </div>
        </template>
      </el-table-column>
      </el-table>
    </div>

    <div class="list-page__pager">
      <pagination
        v-show="total > 0"
        :total="total"
        v-model:page="queryParams.pageNum"
        v-model:limit="queryParams.pageSize"
        @pagination="getList"
      />
    </div>

    <el-dialog
      v-model="createOpen"
      :title="$t('ticketPages.logPullRecord.create.title')"
      width="860px"
      append-to-body
      destroy-on-close
      :close-on-click-modal="false"
      @closed="resetCreateForm"
    >
      <el-form ref="createRef" :model="createForm" :rules="createRules" :label-width="labelWidth">
        <el-alert
          type="info"
          :closable="false"
          show-icon
          :title="$t('ticketPages.logPullRecord.create.alert')"
          class="mb16"
        />
        <el-row :gutter="16">
          <el-col :span="12">
            <el-form-item :label="$t('ticketPages.logPullRecord.filter.ticket')">
              <el-select
                v-model="createForm.ticketId"
                :placeholder="$t('ticketPages.logPullRecord.create.ticketPlaceholder')"
                clearable
                filterable
                remote
                reserve-keyword
                :remote-method="searchTicketOptions"
                :loading="ticketLoading"
                style="width: 100%"
                @change="handleCreateTicketChange"
              >
                <el-option
                  v-for="item in ticketOptions"
                  :key="item.ticketId"
                  :label="item.label"
                  :value="item.ticketId"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('ticketPages.logPullRecord.create.autoAi')">
              <el-switch
                v-model="createForm.autoAiEnabled"
                inline-prompt
                :active-text="$t('ticketPages.common.yes')"
                :inactive-text="$t('ticketPages.common.no')"
                :disabled="!createForm.ticketId"
              />
            </el-form-item>
          </el-col>
          <el-col v-if="createForm.autoAiEnabled" :span="12">
            <el-form-item :label="$t('ticketPages.logPullRecord.create.mcpSelfService')">
              <el-switch
                v-model="createForm.aiMcpEnabled"
                inline-prompt
                :active-text="$t('ticketPages.common.yes')"
                :inactive-text="$t('ticketPages.common.no')"
              />
              <div class="form-help-text">
                {{ $t('ticketPages.logPullRecord.create.mcpHelp') }}
              </div>
            </el-form-item>
          </el-col>
          <LogPullConfigFields
            v-model="createForm"
            :vendor-options="vendorOptions"
            :environment-options="environmentOptions"
            :parameter-examples="parameterExamples"
            :provider-options="providerOptions"
            :data-type-options="logPullDataTypeOptions"
            :storage-mode-options="logPullStorageModeOptions"
            :show-auto-ai="false"
            @store-match-change="handleCreateStoreMatchChange"
          />
          <LogPullNotifyConfigFields
            v-model="createForm.notifyConfig"
            :push-options="pushOptions"
          />
        </el-row>
      </el-form>
      <template #footer>
        <el-button @click="createOpen = false">{{ $t('common.button.cancel') }}</el-button>
        <el-button type="primary" :loading="submitting" @click="submitCreateForm">{{ $t('ticketPages.logPullRecord.create.submitPull') }}</el-button>
      </template>
    </el-dialog>

    <LogViewerDialog v-model="viewerVisible" :record="viewerRecord" />
    <DbViewerDialog v-model="dbViewerVisible" :record="dbViewerRecord" />
    <LogResourceCurveDialog v-model="curveVisible" :record="curveRecord" />
    <StoreSyncConfigDialog v-model="storeSyncConfigVisible" :environment-options="environmentOptions" @saved="loadStoreConfigList" />

    <el-dialog
      v-model="storeConfigOpen"
      :title="$t('ticketPages.logPullRecord.action.storeConfig')"
      width="88%"
      top="5vh"
      append-to-body
      destroy-on-close
      :close-on-click-modal="false"
      @closed="resetStoreConfigQuery"
    >
      <el-form :model="storeConfigQuery" :inline="true" class="mb16">
        <el-form-item :label="$t('ticketPages.logPullRecord.filter.environment')">
          <el-select v-model="storeConfigQuery.environment" :placeholder="$t('ticketPages.logPullRecord.filter.allEnvironments')" clearable style="width: 160px" @change="handleStoreConfigQuery">
            <el-option v-for="item in environmentOptions" :key="item.key" :label="item.label" :value="item.key" />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('ticketPages.logPullRecord.storeConfig.groupNo')">
          <el-input v-model="storeConfigQuery.groupNo" placeholder="group_no" clearable style="width: 180px" @keyup.enter="handleStoreConfigQuery" />
        </el-form-item>
        <el-form-item :label="$t('ticketPages.logPullRecord.storeConfig.venderNo')">
          <el-input v-model="storeConfigQuery.venderNo" placeholder="vender_no" clearable style="width: 180px" @keyup.enter="handleStoreConfigQuery" />
        </el-form-item>
        <el-form-item :label="$t('ticketPages.logPullRecord.storeConfig.orgNo')">
          <el-input v-model="storeConfigQuery.orgNo" placeholder="org_no" clearable style="width: 180px" @keyup.enter="handleStoreConfigQuery" />
        </el-form-item>
        <el-form-item :label="$t('ticketPages.logPullRecord.storeConfig.sapOrgNo')">
          <el-input v-model="storeConfigQuery.sapOrgNo" placeholder="sap_org_no" clearable style="width: 180px" @keyup.enter="handleStoreConfigQuery" />
        </el-form-item>
        <el-form-item :label="$t('ticketPages.logPullRecord.filter.keyword')">
          <el-input v-model="storeConfigQuery.keyword" :placeholder="$t('ticketPages.logPullRecord.storeConfig.keywordPlaceholder')" clearable style="width: 220px" @keyup.enter="handleStoreConfigQuery" />
        </el-form-item>
      <el-form-item>
        <el-button type="primary" icon="Search" @click="handleStoreConfigQuery">{{ $t('common.button.search') }}</el-button>
        <el-button icon="Refresh" @click="resetStoreConfigQuery">{{ $t('common.button.reset') }}</el-button>
        <el-button type="success" plain icon="Download" @click="downloadStoreConfigTemplate">{{ $t('ticketPages.logPullRecord.storeConfig.downloadTemplate') }}</el-button>
        <el-button type="warning" plain icon="Upload" @click="storeConfigImportOpen = true">{{ $t('ticketPages.logPullRecord.storeConfig.importConfig') }}</el-button>
        <el-button type="primary" plain icon="RefreshRight" :loading="storeSyncing" @click="handleStoreSyncFromUnidata">{{ $t('ticketPages.logPullRecord.storeConfig.syncFromUnidata') }}</el-button>
        <el-button plain icon="Setting" @click="storeSyncConfigVisible = true">{{ $t('ticketPages.logPullRecord.storeConfig.syncConfig') }}</el-button>
      </el-form-item>
      </el-form>

      <el-table v-loading="storeConfigLoading" :data="storeConfigList" row-key="id">
        <el-table-column label="ID" prop="id" width="110" />
        <el-table-column :label="$t('ticketPages.logPullRecord.filter.environment')" width="110" align="center">
          <template #default="scope">{{ getEnvironmentLabel(scope.row.environment) }}</template>
        </el-table-column>
        <el-table-column :label="$t('ticketPages.logPullRecord.storeConfig.groupNo')" prop="groupNo" width="120" show-overflow-tooltip />
        <el-table-column :label="$t('ticketPages.logPullRecord.storeConfig.venderNo')" prop="venderNo" width="140" show-overflow-tooltip />
        <el-table-column :label="$t('ticketPages.logPullRecord.storeConfig.regionNo')" prop="regionNo" width="120" show-overflow-tooltip />
        <el-table-column :label="$t('ticketPages.logPullRecord.storeConfig.orgNo')" prop="orgNo" width="140" show-overflow-tooltip />
        <el-table-column :label="$t('ticketPages.logPullRecord.storeConfig.sapOrgNo')" prop="sapOrgNo" width="150" show-overflow-tooltip />
        <el-table-column :label="$t('ticketPages.logPullRecord.storeConfig.orgName')" prop="orgName" min-width="180" show-overflow-tooltip />
        <el-table-column :label="$t('ticketPages.logPullRecord.storeConfig.platformNo')" prop="platformNo" width="110" show-overflow-tooltip />
        <el-table-column :label="$t('ticketPages.logPullRecord.storeConfig.companyNo')" prop="companyNo" width="120" show-overflow-tooltip />
        <el-table-column :label="$t('ticketPages.logPullRecord.filter.status')" prop="status" width="90" align="center" />
        <el-table-column :label="$t('ticketPages.logPullRecord.table.modifyTime')" prop="modifid" width="170">
          <template #default="scope">{{ parseTime(scope.row.modifid) }}</template>
        </el-table-column>
      </el-table>

      <pagination
        v-show="storeConfigTotal > 0"
        :total="storeConfigTotal"
        v-model:page="storeConfigQuery.pageNum"
        v-model:limit="storeConfigQuery.pageSize"
        @pagination="loadStoreConfigList"
      />
    </el-dialog>

    <el-dialog
      v-model="storeConfigImportOpen"
      :title="$t('ticketPages.logPullRecord.import.title')"
      width="560px"
      append-to-body
      destroy-on-close
      :close-on-click-modal="false"
      @closed="resetStoreConfigImportDialog"
    >
      <el-alert
        type="info"
        :closable="false"
        show-icon
        :title="$t('ticketPages.logPullRecord.import.alert')"
        class="mb16"
      />
      <el-form :model="storeConfigImportForm" :label-width="labelWidth">
        <el-form-item :label="$t('ticketPages.logPullRecord.filter.environment')" required>
          <el-select v-model="storeConfigImportEnvironment" :placeholder="$t('ticketPages.logPullRecord.import.selectEnvironment')" style="width: 100%">
            <el-option v-for="item in environmentOptions" :key="item.key" :label="item.label" :value="item.key" />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('ticketPages.logPullRecord.import.importMode')">
          <el-radio-group v-model="storeConfigImportMode">
            <el-radio value="incremental">{{ $t('ticketPages.logPullRecord.import.incremental') }}</el-radio>
            <el-radio value="overwrite">{{ $t('ticketPages.logPullRecord.import.overwrite') }}</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item :label="$t('ticketPages.logPullRecord.import.importFile')">
          <el-upload
            ref="storeConfigUploadRef"
            :auto-upload="false"
            :show-file-list="false"
            :limit="1"
            accept=".xlsx"
            :on-change="handleStoreConfigUploadChange"
          >
            <template #trigger>
              <el-button type="primary" plain icon="Upload">{{ $t('ticketPages.logPullRecord.import.selectFile') }}</el-button>
            </template>
          </el-upload>
        </el-form-item>
      </el-form>
      <el-alert
        v-if="storeConfigImportResult"
        type="success"
        :closable="false"
        show-icon
        class="mb16"
        :title="$t('ticketPages.logPullRecord.import.resultSummary', { inserted: storeConfigImportResult.insertedCount || 0, updated: storeConfigImportResult.updatedCount || 0, failed: storeConfigImportResult.failedRows?.length || 0 })"
      />
      <el-table v-if="storeConfigImportResult?.failedRows?.length" :data="storeConfigImportResult.failedRows" size="small" border>
        <el-table-column :label="$t('ticketPages.logPullRecord.import.rowNo')" prop="row" width="90" />
        <el-table-column :label="$t('ticketPages.logPullRecord.import.failReason')" prop="reason" min-width="280" show-overflow-tooltip />
      </el-table>
      <template #footer>
        <el-button @click="storeConfigImportOpen = false">{{ $t('common.button.cancel') }}</el-button>
        <el-button type="primary" :loading="storeConfigImporting" @click="submitStoreConfigImport">{{ $t('ticketPages.logPullRecord.import.startImport') }}</el-button>
      </template>
    </el-dialog>

    <!-- 拉取配置弹窗：商家清单（发起拉取的商家下拉来源）+ 参数示例（path/modifyTime 快捷输入） -->
    <el-dialog :title="$t('ticketPages.logPullRecord.action.pullConfig')" v-model="vendorConfigDialogOpen" width="760px" destroy-on-close>
      <el-alert
        type="info"
        :closable="false"
        show-icon
        style="margin-bottom: 12px"
        :title="$t('ticketPages.logPullRecord.vendorConfig.alert')"
      />
      <el-tabs v-model="vendorConfigActiveTab">
        <!-- Tab1：商家清单 -->
        <el-tab-pane :label="$t('ticketPages.logPullRecord.vendorConfig.vendorsTab')" name="vendors">
      <el-table :data="vendorConfigForm.vendors" size="small" border>
        <el-table-column :label="$t('ticketPages.logPullRecord.storeConfig.venderNo')" min-width="160">
          <template #default="{ row }">
            <el-input v-model="row.venderNo" :placeholder="$t('ticketPages.logPullRecord.vendorConfig.venderNoPlaceholder')" />
          </template>
        </el-table-column>
        <el-table-column :label="$t('ticketPages.logPullRecord.vendorConfig.vendorName')" min-width="200">
          <template #default="{ row }">
            <el-input v-model="row.vendorName" :placeholder="$t('ticketPages.logPullRecord.vendorConfig.vendorNamePlaceholder')" />
          </template>
        </el-table-column>
        <el-table-column :label="$t('ticketPages.logPullRecord.table.actions')" width="70" align="center">
          <template #default="{ $index }">
            <el-button link type="danger" @click="vendorConfigForm.vendors.splice($index, 1)">{{ $t('common.button.delete') }}</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-button class="mt8" size="small" plain icon="Plus" @click="vendorConfigForm.vendors.push({ venderNo: '', vendorName: '' })">
        {{ $t('ticketPages.logPullRecord.vendorConfig.addVendor') }}
      </el-button>
        </el-tab-pane>
        <!-- Tab2：参数示例 -->
        <el-tab-pane :label="$t('ticketPages.logPullRecord.vendorConfig.examplesTab')" name="examples">
      <el-table :data="vendorConfigForm.parameterExamples" size="small" border>
        <el-table-column :label="$t('ticketPages.logPullRecord.vendorConfig.exampleName')" min-width="180">
          <template #default="{ row }">
            <el-input v-model="row.name" :placeholder="$t('ticketPages.logPullRecord.vendorConfig.exampleNamePlaceholder')" />
          </template>
        </el-table-column>
        <el-table-column :label="$t('ticketPages.logPullRecord.vendorConfig.exampleValue')" min-width="260">
          <template #default="{ row }">
            <el-input v-model="row.value" :placeholder="$t('ticketPages.logPullRecord.vendorConfig.exampleValuePlaceholder')" />
          </template>
        </el-table-column>
        <el-table-column :label="$t('ticketPages.logPullRecord.table.actions')" width="70" align="center">
          <template #default="{ $index }">
            <el-button link type="danger" @click="vendorConfigForm.parameterExamples.splice($index, 1)">{{ $t('common.button.delete') }}</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-button class="mt8" size="small" plain icon="Plus" @click="vendorConfigForm.parameterExamples.push({ name: '', value: '' })">
        {{ $t('ticketPages.logPullRecord.vendorConfig.addExample') }}
      </el-button>
        </el-tab-pane>
      </el-tabs>

      <template #footer>
        <el-button @click="vendorConfigDialogOpen = false">{{ $t('common.button.cancel') }}</el-button>
        <el-button type="primary" :loading="vendorConfigSaving" @click="saveVendorConfig">{{ $t('common.button.save') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup name="TicketLogPullRecord">
import {
  delTicketLogPull,
  createTicketLogPullRecord,
  downloadTicketLogPull,
  downloadTicketLogPullStoreConfigTemplate,
  getTicketEditDetail,
  getTicketLogPullVendorStoreOptions,
  listTicket,
  listTicketLogPullStoreConfigs,
  listTicketLogPullRecords,
  importTicketLogPullStoreConfigs,
  redownloadTicketLogPull,
  retryTicketLogPull,
  stopTicketLogPull,
  syncStoreConfigsFromUnidata
} from '@/api/ticket/ticket'
import { getTicketLogPullVendorConfig, saveTicketLogPullVendorConfig } from '@/api/ticket/logPull'
import { allPushConfig as listAllPushConfig } from '@/api/hrm/push'
import { listAiProviderOptions } from '@/api/system/aiprovider'
import AgentSelect from '@/components/common/AgentSelect.vue'
import { saveAs } from 'file-saver'
import LogPullConfigFields from '@/components/ticket/LogPullConfigFields.vue'
import LogPullNotifyConfigFields from '@/components/ticket/LogPullNotifyConfigFields.vue'
import LogViewerDialog from '@/components/ticket/LogViewerDialog.vue'
import DbViewerDialog from '@/components/ticket/DbViewerDialog.vue'
import LogResourceCurveDialog from '@/components/ticket/LogResourceCurveDialog.vue'
import StoreSyncConfigDialog from '@/components/ticket/StoreSyncConfigDialog.vue'
import { getLogPullStatusTagType, getOptionLabel, getLogPullSourceSceneLabel, logPullDataTypeOptions, logPullStatusOptions, logPullStorageModeOptions } from '../constants'
import {
  applyLogPullRecordToForm,
  buildOptionalLogPullTimeRangePayload,
  createDefaultLogPullNotifyConfig,
  formatLogPullParameter,
  getOptionalLogPullTimeRangeError,
  normalizeLogPullNotifyConfig,
  resolveLogPullArchiveLink,
  resolveLogPullOriginalLink,
  isHttpDownloadUrl
} from '../logPull.shared'
import { useLogPrepareProgress } from '../hooks/useLogPrepareProgress'
import { blobValidate } from '@/utils/ruoyi'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'

const { proxy } = getCurrentInstance()
const router = useRouter()
const { t } = useI18n()
// 表单标签宽度：中文较宽、英文较窄，按语言自适应（响应式跟随 locale 切换）
const labelWidth = computed(() => (proxy?.$i18n?.locale === 'en' ? '150px' : '110px'))
const {
  prepareWithDownloadProgress,
  getDownloadProgress,
  observeDownloadProgress
} = useLogPrepareProgress()

const loading = ref(false)
const submitting = ref(false)
const actionLoading = ref(false)
const createOpen = ref(false)
const viewerVisible = ref(false)
const viewerRecord = ref(null)
// DB 在线查看弹窗状态
const dbViewerVisible = ref(false)
const dbViewerRecord = ref(null)
// 资源曲线弹窗状态
const curveVisible = ref(false)
const curveRecord = ref(null)
const showSearch = ref(true)
// 拉取配置弹窗状态（商家清单 + 参数示例，ticket:logpull:config 权限）
const vendorConfigDialogOpen = ref(false)
const vendorConfigSaving = ref(false)
const vendorConfigActiveTab = ref('vendors')
const vendorConfigForm = ref({ vendors: [], parameterExamples: [] })
const recordList = ref([])
const total = ref(0)
const ticketLoading = ref(false)
const ticketOptions = ref([])
const providerOptions = ref([])
const vendorOptions = ref([])
const queryStoreOptions = ref([])
const queryStoreLoading = ref(false)
const parameterExamples = ref([])
const environmentOptions = ref([])
// 环境展示名映射：{ 分组key: 分组名, '分组:子环境': '分组名 / 子环境名' }
const environmentLabelMap = ref({})
const pushOptions = ref([])
const selectedRecord = ref(null)
const storeConfigOpen = ref(false)
const storeConfigLoading = ref(false)
const storeConfigList = ref([])
const storeConfigTotal = ref(0)
const storeConfigImportOpen = ref(false)
const storeConfigImporting = ref(false)
const storeConfigImportResult = ref(null)
const storeConfigImportMode = ref('incremental')
const storeConfigImportEnvironment = ref('')
const storeConfigImportForm = ref({})
const storeConfigUploadRef = ref()
const storeSyncing = ref(false)
const storeSyncConfigVisible = ref(false)

const activeLogPullStatuses = ['created', 'submitting', 'polling', 'downloading', 'processing']

const queryParams = ref({
  pageNum: 1,
  pageSize: 10,
  ticketId: undefined,
  environment: '',
  status: '',
  keyword: '',
  vendorId: undefined,
  storeId: undefined,
  posNo: undefined,
  modifyTime: ''
})

const storeConfigQuery = ref({
  pageNum: 1,
  pageSize: 10,
  environment: '',
  groupNo: '',
  venderNo: '',
  orgNo: '',
  sapOrgNo: '',
  keyword: ''
})

const createForm = ref(createDefaultForm())

// 门店匹配状态（LogPullConfigFields 组件回报），提交前未匹配时二次确认
const createStoreMatchState = ref('empty')

function handleCreateStoreMatchChange(state) {
  createStoreMatchState.value = String(state || 'empty')
}

const createRules = {
  vendorId: [{ required: true, message: t('ticketPages.logPullRecord.rule.vendorId'), trigger: 'change' }],
  storeId: [{ required: true, message: t('ticketPages.logPullRecord.rule.storeId'), trigger: 'change' }],
  posNo: [{ required: true, message: t('ticketPages.logPullRecord.rule.posNo'), trigger: 'blur' }]
}

function createDefaultForm() {
  return {
    ticketId: undefined,
    environment: '',
    resolvedItemKey: undefined,
    vendorId: undefined,
    storeId: undefined,
    // 工单来源门店编码（store_code 空间），仅用于展示映射关系，不提交
    sourceStoreCode: '',
    posNo: undefined,
    commandDataType: 1,
    pullMethod: 'time',
    modifyTime: '',
    path: '',
    cutLogEnabled: false,
    timeRangeMode: 'between',
    logBeginTime: '',
    logEndTime: '',
    logPointTime: '',
    rangeBeforeMinutes: 30,
    rangeAfterMinutes: 30,
    fileMaxSize: 500,
    zipMaxSize: 500,
    storageMode: 'local',
    autoAiEnabled: false,
    aiMcpEnabled: false,
    aiAgentCode: '',
    aiProviderCode: '',
    notifyConfig: createDefaultLogPullNotifyConfig()
  }
}

function openLogViewer(row) {
  viewerRecord.value = row
  viewerVisible.value = true
}

/**
 * 判断日志拉取记录是否为 DB 数据类型（commandDataType=2）。
 * @param {object} row 日志拉取记录行数据
 * @returns {boolean} 是否为 DB 类型
 */
function isDbPullRecord(row) {
  return Number(row?.commandDataType ?? row?.command_data_type ?? 1) === 2
}

/**
 * 打开 DB 在线查看弹窗（表树 + 分页数据 + 只读 SQL）。
 * @param {object} row 日志拉取记录行数据
 * @returns {void} 无返回值
 */
function openDbViewer(row) {
  if (!row?.id) {
    proxy.$modal.msgWarning(t('ticketPages.logPullRecord.msg.noRecordIdForDb'))
    return
  }
  dbViewerRecord.value = row
  dbViewerVisible.value = true
}

/**
 * 打开日志拉取记录的资源曲线弹窗。
 * @param {object} row 日志拉取记录行数据
 * @returns {void} 无返回值
 */
function openResourceCurve(row) {
  curveRecord.value = row
  curveVisible.value = true
}

// 打开关联工单详情：优先通过命名路由生成站内地址，兼容打包后路径不一致的场景
function openTicketDetail(row) {
  const ticketId = row?.ticketId
  if (!ticketId) {
    return
  }
  const route = router.resolve({
    name: 'TicketDetail',
    params: { ticketId: String(ticketId) }
  })
  window.open(route.href, '_blank', 'noopener')
}

function getList() {
  loading.value = true
  listTicketLogPullRecords(queryParams.value).then(response => {
    recordList.value = response.rows || []
    total.value = response.total || 0
    recordList.value.forEach(row => {
      observeDownloadProgress(row.ticketId || row.ticket_id, row.id)
    })
  }).finally(() => {
    loading.value = false
  })
}

function handleQuery() {
  queryParams.value.pageNum = 1
  getList()
}

function resetQuery() {
  queryParams.value = {
    pageNum: 1,
    pageSize: 10,
    ticketId: undefined,
    environment: '',
    status: '',
    keyword: '',
    vendorId: undefined,
    storeId: undefined,
    posNo: undefined,
    modifyTime: ''
  }
  handleQuery()
}

function loadTicketOptions(keyword = '') {
  ticketLoading.value = true
  return listTicket({ keyword, pageNum: 1, pageSize: 20 }).then(response => {
    const rows = response.rows || []
    const options = rows.map(item => ({
      ticketId: item.ticketId,
      ticketNo: item.ticketNo,
      ticketTitle: item.title,
      label: `${item.ticketNo || item.ticketId} ${item.title || ''}`.trim()
    }))
    const currentMap = new Map(ticketOptions.value.map(item => [item.ticketId, item]))
    options.forEach(item => currentMap.set(item.ticketId, item))
    ticketOptions.value = Array.from(currentMap.values())
  }).finally(() => {
    ticketLoading.value = false
  })
}

function searchTicketOptions(keyword) {
  loadTicketOptions(keyword)
}

function openStoreConfigDialog() {
  storeConfigOpen.value = true
  loadStoreConfigList()
}

function loadStoreConfigList() {
  storeConfigLoading.value = true
  return listTicketLogPullStoreConfigs(storeConfigQuery.value).then(response => {
    const pageData = response.data || response
    storeConfigList.value = Array.isArray(pageData)
      ? pageData
      : (Array.isArray(pageData?.rows) ? pageData.rows : [])
    storeConfigTotal.value = pageData?.total || 0
  }).finally(() => {
    storeConfigLoading.value = false
  })
}

function handleStoreConfigQuery() {
  storeConfigQuery.value.pageNum = 1
  loadStoreConfigList()
}

function resetStoreConfigQuery() {
  storeConfigQuery.value = {
    pageNum: 1,
    pageSize: 10,
    environment: '',
    groupNo: '',
    venderNo: '',
    orgNo: '',
    sapOrgNo: '',
    keyword: ''
  }
  loadStoreConfigList()
}

/**
 * 环境值转展示名称，未匹配时回退原始值，空值显示占位符。
 *
 * 同时兼容两种来源：
 * 1. 日志拉取记录里的 `分组:子环境` 复合值（如 UAT:UAT1）→ 显示「分组名 / 子环境名」；
 * 2. 门店配置里的环境分组 key（如 UAT）→ 显示分组名。
 * @param {string} environment 环境值（分组 key 或 分组:子环境）
 * @returns {string} 展示名称
 */
function getEnvironmentLabel(environment) {
  const key = String(environment || '').trim()
  if (!key) return '-'
  return environmentLabelMap.value[key] || key
}

/**
 * 根据环境分组/子环境选项重建展示名映射，选项加载完成后调用。
 * 键包含分组 key 与 `分组:子环境` 复合值，值为对应中文名。
 */
function rebuildEnvironmentLabelMap() {
  const map = {}
  environmentOptions.value.forEach(group => {
    const groupKey = String(group?.key || '').trim()
    if (!groupKey) return
    const groupLabel = String(group?.label || groupKey).trim()
    map[groupKey] = groupLabel
    const items = Array.isArray(group?.items) ? group.items : []
    items.forEach(item => {
      const itemKey = String(item?.key || '').trim()
      if (!itemKey) return
      const itemLabel = String(item?.label || itemKey).trim()
      map[`${groupKey}:${itemKey}`] = `${groupLabel} / ${itemLabel}`
    })
  })
  environmentLabelMap.value = map
}

function resetStoreConfigImportDialog() {
  storeConfigImportForm.value = {}
  storeConfigImportResult.value = null
  storeConfigImportMode.value = 'incremental'
  // 环境保持上一次选择，方便同环境连续导入；选项加载后默认第一个环境。
  if (storeConfigUploadRef.value) {
    storeConfigUploadRef.value.clearFiles?.()
  }
}

function downloadStoreConfigTemplate() {
  downloadTicketLogPullStoreConfigTemplate().then(async blob => {
    if (!blobValidate(blob)) {
      try {
        const text = await blob.text()
        const payload = JSON.parse(text)
        proxy.$modal.msgError(payload.msg || t('ticketPages.logPullRecord.msg.templateDownloadFailed'))
      } catch (error) {
        proxy.$modal.msgError(t('ticketPages.logPullRecord.msg.templateDownloadFailed'))
      }
      return
    }
    saveAs(blob, t('ticketPages.logPullRecord.storeConfig.templateFileName'))
  }).catch(() => {
    proxy.$modal.msgError(t('ticketPages.logPullRecord.msg.templateDownloadFailed'))
  })
}

function handleStoreConfigUploadChange(uploadFile) {
  const rawFile = uploadFile?.raw
  if (!rawFile) {
    return
  }
  if (!rawFile.name?.toLowerCase().endsWith('.xlsx')) {
    proxy.$modal.msgWarning(t('ticketPages.logPullRecord.msg.onlyXlsx'))
    return
  }
  storeConfigImportForm.value = {
    file: rawFile
  }
  storeConfigImportOpen.value = true
}

function submitStoreConfigImport() {
  const rawFile = storeConfigImportForm.value?.file
  if (!rawFile) {
    proxy.$modal.msgWarning(t('ticketPages.logPullRecord.msg.selectXlsxFirst'))
    return
  }
  const environment = String(storeConfigImportEnvironment.value || '').trim()
  if (!environment) {
    proxy.$modal.msgWarning(t('ticketPages.logPullRecord.msg.selectEnvironmentFirst'))
    return
  }
  const formData = new FormData()
  formData.append('file', rawFile)
  formData.append('import_mode', storeConfigImportMode.value)
  formData.append('environment', environment)
  storeConfigImporting.value = true
  importTicketLogPullStoreConfigs(formData).then(response => {
    storeConfigImportResult.value = response.data || null
    proxy.$modal.msgSuccess(t('ticketPages.logPullRecord.msg.importSuccess'))
    loadStoreConfigList()
  }).catch(() => {
    proxy.$modal.msgError(t('ticketPages.logPullRecord.msg.importFailed'))
  }).finally(() => {
    storeConfigImporting.value = false
  })
}

// 从大数据平台手动同步门店配置：复用定时任务链路，完成后刷新列表并提示各链路结果
function handleStoreSyncFromUnidata() {
  storeSyncing.value = true
  syncStoreConfigsFromUnidata().then(response => {
    const result = response.data || {}
    const targets = Array.isArray(result.targets) ? result.targets : []
    const detail = targets.map(item => {
      if (!item.success) {
        return `${item.name}: ${t('ticketPages.logPullRecord.sync.failedItem', { reason: item.message || t('ticketPages.logPullRecord.sync.unknownReason') })}`
      }
      const failedRows = (item.failedRows || [])
      const rowHint = failedRows.length
        ? `${t('ticketPages.logPullRecord.sync.failedRowsHint', { rows: failedRows.slice(0, 3).map(row => `${t('ticketPages.logPullRecord.sync.rowPrefix')}${row.row}${t('ticketPages.logPullRecord.sync.rowSuffix')} ${row.reason}`).join('；') })}`
        : ''
      return `${item.name}: ${t('ticketPages.logPullRecord.sync.itemSummary', { inserted: item.insertedCount ?? 0, updated: item.updatedCount ?? 0, removed: item.removedCount ?? 0, failed: failedRows.length })}${rowHint}`
    })
    proxy.$modal.alert(detail.length ? detail.join('\n') : t('ticketPages.logPullRecord.sync.doneNoResult'))
    loadStoreConfigList()
  }).catch(error => {
    // 拦截器已对 code 500/601 弹出后端返回的可读 msg，这里只在无 msg 时兜底，避免覆盖真实原因
    const reason = error && error.message ? error.message : ''
    proxy.$modal.msgError(reason || t('ticketPages.logPullRecord.sync.failed'))
  }).finally(() => {
    storeSyncing.value = false
  })
}

function loadProviderOptions() {
  return listAiProviderOptions({ usage: 'ticket_analysis_worker' }).then(response => {
    providerOptions.value = response.data || []
  })
}

function loadPushOptions() {
  return listAllPushConfig({ pageNum: 1, pageSize: 500 }).then(response => {
    const rows = response.data || []
    pushOptions.value = Array.isArray(rows) ? rows : []
  })
}

function normalizeVendorOptions(rows = []) {
  return rows.map(item => ({
    venderNo: String(item.venderNo || '').trim(),
    vendorName: String(item.vendorName || '').trim(),
    label: buildVendorOptionLabel(item),
  })).filter(item => item.venderNo && item.vendorName)
}

function buildVendorOptionLabel(vendor) {
  const venderNo = String(vendor.venderNo || '').trim()
  const name = String(vendor.vendorName || '').trim()
  return [venderNo, name].filter(Boolean).join(' - ')
}

function buildStoreOptionLabel(store) {
  const name = String(store.storeName || store.storeId || '').trim()
  const code = String(store.storeCode || store.storeId || '').trim()
  const sapOrgNo = String(store.sapOrgNo || '').trim()
  return [name, code ? `[${code}]` : '', sapOrgNo ? `(${sapOrgNo})` : ''].filter(Boolean).join(' ')
}

function loadVendorOptions() {
  return getTicketLogPullVendorStoreOptions().then(response => {
    vendorOptions.value = normalizeVendorOptions(response.data?.vendors || [])
    environmentOptions.value = Array.isArray(response.data?.environments)
      ? response.data.environments
      : []
    // 环境下拉与列表展示共用同一份选项，选项刷新后同步重建展示名映射
    rebuildEnvironmentLabelMap()
    parameterExamples.value = Array.isArray(response.data?.parameterExamples)
      ? response.data.parameterExamples
      : []
  })
}

/** 打开拉取配置弹窗：拉取当前生效的商家清单与参数示例回填 */
function openVendorConfigDialog() {
  vendorConfigSaving.value = true
  vendorConfigDialogOpen.value = true
  getTicketLogPullVendorConfig()
    .then(response => {
      const data = response.data || {}
      vendorConfigForm.value = {
        vendors: (data.vendors || []).map(item => ({ venderNo: item.venderNo || '', vendorName: item.vendorName || '' })),
        parameterExamples: (data.parameterExamples || []).map(item => ({ name: item.name || '', value: item.value || '' }))
      }
    })
    .finally(() => {
      vendorConfigSaving.value = false
    })
}

/**
 * 保存拉取配置：成功后用清洗回显更新表单，并刷新发起弹窗的商家/参数示例下拉
 * （vendor-store-options 与保存接口同一数据源，保存即生效）。
 */
function saveVendorConfig() {
  vendorConfigSaving.value = true
  saveTicketLogPullVendorConfig({ ...vendorConfigForm.value })
    .then(response => {
      const data = response.data || {}
      vendorConfigForm.value = {
        vendors: (data.vendors || []).map(item => ({ venderNo: item.venderNo || '', vendorName: item.vendorName || '' })),
        parameterExamples: (data.parameterExamples || []).map(item => ({ name: item.name || '', value: item.value || '' }))
      }
      proxy.$modal.msgSuccess(t('ticketPages.logPullRecord.vendorConfig.saved'))
      loadVendorOptions()
    })
    .finally(() => {
      vendorConfigSaving.value = false
    })
}

function loadQueryStoreOptions(venderNo) {
  const resolvedVenderNo = String(venderNo || '').trim()
  queryStoreOptions.value = []
  if (!resolvedVenderNo) {
    return Promise.resolve()
  }
  // 查询区的门店随所选环境过滤；未选环境时后端返回全部环境门店。
  const queryEnvironment = String(queryParams.value.environment || '').trim()
  queryStoreLoading.value = true
  return getTicketLogPullVendorStoreOptions(resolvedVenderNo, queryEnvironment).then(response => {
    const rows = Array.isArray(response.data?.stores) ? response.data.stores : []
    queryStoreOptions.value = rows.map(store => ({
      storeId: String(store.storeId || '').trim(),
      storeCode: String(store.storeCode || '').trim(),
      sapOrgNo: String(store.sapOrgNo || '').trim(),
      storeName: String(store.storeName || store.storeId || '').trim(),
      label: buildStoreOptionLabel(store)
    })).filter(store => store.storeId)
  }).finally(() => {
    queryStoreLoading.value = false
  })
}

function handleQueryVendorChange(venderNo) {
  queryParams.value.storeId = undefined
  loadQueryStoreOptions(venderNo)
}

// 查询区环境变化后重新加载门店选项，避免门店列表跨环境混入旧数据
function handleQueryEnvironmentChange() {
  queryParams.value.storeId = undefined
  loadQueryStoreOptions(queryParams.value.vendorId)
}

function openCreateDialog() {
  createForm.value = createDefaultForm()
  if (queryParams.value.ticketId) {
    createForm.value.ticketId = queryParams.value.ticketId
  }
  if (queryParams.value.vendorId) {
    createForm.value.vendorId = queryParams.value.vendorId
  }
  if (queryParams.value.storeId) {
    createForm.value.storeId = queryParams.value.storeId
  }
  if (queryParams.value.posNo) {
    createForm.value.posNo = queryParams.value.posNo
  }
  createOpen.value = true
  loadTicketOptions()
  if (createForm.value.ticketId) {
    handleCreateTicketChange(createForm.value.ticketId)
  }
}

function pickFirstFilledValue(candidates = []) {
  for (const candidate of candidates) {
    if (candidate === null || candidate === undefined) {
      continue
    }
    if (typeof candidate === 'string' && !candidate.trim()) {
      continue
    }
    return candidate
  }
  return undefined
}

function resolveTicketSyncSource(detail) {
  const payload = detail || {}
  const extraData = payload.extraData || payload.extra_data || {}
  const externalSync = extraData.externalSync || extraData.external_sync || {}
  const source = externalSync.source || {}
  const logPullHints = extraData.logPullHints || extraData.log_pull_hints || {}
  const externalFieldMapping = extraData.externalFieldMapping || extraData.external_field_mapping || {}
  const ticketAutomation = extraData.ticketAutomation || extraData.ticket_automation || {}
  const automationLogPullConfig = ticketAutomation.logPullConfig || ticketAutomation.log_pull_config || {}
  const latestLogPull = payload.latestLogPull || payload.latest_log_pull || {}
  const directLogPullConfig = payload.logPullConfig || payload.log_pull_config || {}
  // 来源门店编码（store_code 空间）：仅用于展示映射关系，绝不回填 storeId 提交字段
  const sourceStoreCode = pickFirstFilledValue([
    logPullHints.sourceStoreCode,
    logPullHints.source_store_code,
    externalFieldMapping.ticketStore,
    externalFieldMapping.ticket_store
  ])
  return {
    sourceStoreCode,
    vendorId: pickFirstFilledValue([
      source.vendorId,
      source.vendor_id,
      logPullHints.vendorId,
      logPullHints.vendor_id,
      latestLogPull.vendorId,
      latestLogPull.vendor_id,
      automationLogPullConfig.vendorId,
      automationLogPullConfig.vendor_id,
      directLogPullConfig.vendorId,
      directLogPullConfig.vendor_id
    ]),
    storeId: pickFirstFilledValue([
      source.storeId,
      source.store_id,
      logPullHints.storeId,
      logPullHints.store_id,
      latestLogPull.storeId,
      latestLogPull.store_id,
      automationLogPullConfig.storeId,
      automationLogPullConfig.store_id,
      directLogPullConfig.storeId,
      directLogPullConfig.store_id
    ]),
    posNo: pickFirstFilledValue([
      source.posNo,
      source.pos_no,
      source.posId,
      source.pos_id,
      source.scoNo,
      source.sco_no,
      logPullHints.posNo,
      logPullHints.pos_no,
      latestLogPull.posNo,
      latestLogPull.pos_no,
      automationLogPullConfig.posNo,
      automationLogPullConfig.pos_no,
      automationLogPullConfig.posId,
      automationLogPullConfig.pos_id,
      automationLogPullConfig.scoNo,
      automationLogPullConfig.sco_no,
      directLogPullConfig.posNo,
      directLogPullConfig.pos_no,
      directLogPullConfig.posId,
      directLogPullConfig.pos_id,
      directLogPullConfig.scoNo,
      directLogPullConfig.sco_no
    ]),
    modifyTime: pickFirstFilledValue([
      logPullHints.modifyTime,
      logPullHints.modify_time,
      logPullHints.logDate,
      logPullHints.log_date,
      source.modifyTime,
      source.modify_time,
      source.logDate,
      source.log_date,
      automationLogPullConfig.modifyTime,
      automationLogPullConfig.modify_time,
      directLogPullConfig.modifyTime,
      directLogPullConfig.modify_time
    ])
  }
}

function applyTicketLogPullPrefill(ticketDetail) {
  const source = resolveTicketSyncSource(ticketDetail)
  const vendorId = Number(source.vendorId)
  if (Number.isFinite(vendorId) && vendorId > 0) {
    createForm.value.vendorId = vendorId
  }
  const storeId = String(source.storeId || '').trim()
  if (storeId) {
    createForm.value.storeId = storeId
  }
  // 来源门店编码只进展示位（store_code 空间），绝不回填 storeId 提交字段
  const sourceStoreCode = String(source.sourceStoreCode || '').trim()
  if (sourceStoreCode) {
    createForm.value.sourceStoreCode = sourceStoreCode
  }
  const posNo = Number(source.posNo)
  if (Number.isFinite(posNo) && posNo > 0) {
    createForm.value.posNo = posNo
  }
  const modifyTime = String(source.modifyTime || '').trim()
  if (modifyTime) {
    createForm.value.modifyTime = modifyTime.slice(0, 10)
  }
}

function handleCreateTicketChange(ticketId) {
  if (!ticketId) {
    createForm.value.autoAiEnabled = false
    createForm.value.aiMcpEnabled = false
    createForm.value.aiAgentCode = ''
    createForm.value.aiProviderCode = ''
    return
  }
  // 使用轻量编辑详情接口预填：只读取 extraData 与最近拉取摘要，避免加载消息快照相似工单
  getTicketEditDetail(ticketId).then(response => {
    applyTicketLogPullPrefill(response.data || {})
  }).catch(() => {})
}

function resetCreateForm() {
  createForm.value = createDefaultForm()
  if (proxy.$refs.createRef) {
    proxy.resetForm('createRef')
  }
}

function submitCreateForm() {
  proxy.$refs.createRef.validate(valid => {
    if (!valid) return
    if (createForm.value.pullMethod === 'path' && !createForm.value.path) {
      proxy.$modal.msgWarning(t('ticketPages.logViewer.pathRequired'))
      return
    }
    if (createForm.value.pullMethod !== 'path' && !createForm.value.modifyTime) {
      proxy.$modal.msgWarning(t('ticketPages.logViewer.modifyTimeRequired'))
      return
    }
    const timeRangeError = getOptionalLogPullTimeRangeError(createForm.value)
    if (timeRangeError) {
      proxy.$modal.msgWarning(timeRangeError)
      return
    }
    if (createForm.value.autoAiEnabled && !createForm.value.ticketId) {
      proxy.$modal.msgWarning(t('ticketPages.logPullRecord.msg.autoAiNeedsTicket'))
      return
    }
    if (
      createForm.value.autoAiEnabled
      && !String(createForm.value.aiAgentCode || '').trim()
      && !String(createForm.value.aiProviderCode || '').trim()
    ) {
      proxy.$modal.msgWarning(t('ticketPages.logViewer.aiRequired'))
      return
    }
    // 校验环境匹配：有环境但未匹配到子环境时警告
    const envKey = String(createForm.value.environment || '').trim()
    const resolvedKey = String(createForm.value.resolvedItemKey || '').trim()
    if (envKey && createForm.value.vendorId && !resolvedKey) {
      proxy.$modal.msgWarning(t('ticketPages.logViewer.subEnvRequired'))
      return
    }
    // 校验门店：不能为空
    const storeId = String(createForm.value.storeId || '').trim()
    if (!storeId) {
      proxy.$modal.msgWarning(t('ticketPages.logViewer.storeIdRequired'))
      return
    }
    // 门店未匹配到当前商家配置时二次确认：放行手输新店 org_no 的合法场景，
    // 同时拦住误填/残留的来源门店编码（store_code）被当 org_no 提交
    if (createStoreMatchState.value === 'unmatched') {
      proxy.$modal
        .confirm(t('ticketPages.logViewer.storeUnmatchedConfirm', { storeId }))
        .then(() => {
          doSubmitCreateForm()
        })
        .catch(() => {})
      return
    }
    doSubmitCreateForm()
  })
}

function doSubmitCreateForm() {
    submitting.value = true
    const payload = {
      ...createForm.value,
      ticketId: createForm.value.ticketId || null,
      // 环境字段拼接为 group:item 格式存储
      environment: String(createForm.value.environment || '').trim() && String(createForm.value.resolvedItemKey || '').trim()
        ? `${String(createForm.value.environment).trim()}:${String(createForm.value.resolvedItemKey).trim()}`
        : String(createForm.value.environment || '').trim() || undefined,
      notifyConfig: normalizeLogPullNotifyConfig(createForm.value.notifyConfig)
    }
    // 删除前端中间字段，不往后端传
    delete payload.resolvedItemKey
    // 来源门店编码仅用于展示（store_code 空间），不提交
    delete payload.sourceStoreCode
    if (payload.pullMethod === 'path') {
      delete payload.modifyTime
    } else {
      delete payload.path
    }
    delete payload.cutLogEnabled
    const timeRangePayload = buildOptionalLogPullTimeRangePayload(createForm.value)
    Object.assign(payload, timeRangePayload)
    if (!timeRangePayload.timeRangeMode) {
      delete payload.timeRangeMode
      delete payload.logBeginTime
      delete payload.logEndTime
      delete payload.logPointTime
      delete payload.rangeBeforeMinutes
      delete payload.rangeAfterMinutes
    } else if (timeRangePayload.timeRangeMode === 'between') {
      delete payload.logPointTime
      delete payload.rangeBeforeMinutes
      delete payload.rangeAfterMinutes
    } else {
      delete payload.logBeginTime
      delete payload.logEndTime
    }
    if (!payload.autoAiEnabled) {
      payload.aiAgentCode = ''
      payload.aiProviderCode = ''
      payload.aiMcpEnabled = false
    }
    createTicketLogPullRecord(payload).then(() => {
      proxy.$modal.msgSuccess(t('ticketPages.logViewer.submitSuccess'))
      createOpen.value = false
      handleQuery()
    }).finally(() => {
      submitting.value = false
    })
}

/**
 * 获取管理列表行当前可展示的日志远程下载进度。
 * @param {object} row 日志拉取记录行数据。
 * @returns {object|null} 正在下载时返回进度信息，否则返回 null。
 */
function getContentDownloadProgress(row) {
  return getDownloadProgress(row?.ticketId || row?.ticket_id, row?.id)
}

function handleCopyLogPull(row) {
  if (!row) return
  if (activeLogPullStatuses.includes(row.status)) {
    proxy.$modal.msgWarning(t('ticketPages.logViewer.copyWhileRunning'))
    return
  }
  createForm.value = createDefaultForm()
  createForm.value.ticketId = row.ticketId || undefined
  applyLogPullRecordToForm(createForm.value, row)
  createOpen.value = true
}

function runAction(request, successMessage) {
  if (actionLoading.value) {
    return
  }
  actionLoading.value = true
  request.then(() => {
    proxy.$modal.msgSuccess(successMessage)
    handleQuery()
  }).finally(() => {
    actionLoading.value = false
  })
}

function resolveDownloadFileName(row) {
  let remoteName = ''
  if (row?.commandResultUrl) {
    try {
      remoteName = new URL(String(row.commandResultUrl)).pathname.split('/').pop() || ''
    } catch (error) {
      remoteName = String(row.commandResultUrl).split('/').pop() || ''
    }
  }
  const candidates = [
    row?.downloadFileName,
    row?.storagePath ? String(row.storagePath).split(/[\\/]/).pop() : '',
    remoteName,
    `ticket_log_pull_${row?.id || Date.now()}.zip`
  ]
  for (const candidate of candidates) {
    const text = String(candidate || '').trim()
    if (text) {
      return text
    }
  }
  return `ticket_log_pull_${row?.id || Date.now()}.zip`
}

function openBrowserDownload(url) {
  const targetUrl = String(url || '').trim()
  if (!targetUrl) {
    return false
  }
  window.open(targetUrl, '_blank', 'noopener')
  return true
}

function getLogPullArchiveDownloadUrl(row) {
  return resolveLogPullArchiveLink(row, 'service').url
}

function getLogPullArchiveDisplayText(row) {
  const link = resolveLogPullArchiveLink(row, 'service')
  return link.text || link.url
}

function getLogPullOriginalDownloadUrl(row) {
  return resolveLogPullOriginalLink(row).url
}

/**
 * 复制文本到系统剪贴板，优先使用 Clipboard API，不支持时回退到临时输入框。
 * @param {string} text 需要复制的文本
 * @returns {Promise<boolean>} 是否复制成功
 */
async function copyTextToClipboard(text) {
  const copyText = String(text || '').trim()
  if (!copyText) {
    return false
  }
  if (navigator.clipboard?.writeText && window.isSecureContext) {
    await navigator.clipboard.writeText(copyText)
    return true
  }
  const textarea = document.createElement('textarea')
  textarea.value = copyText
  textarea.setAttribute('readonly', 'readonly')
  textarea.style.position = 'fixed'
  textarea.style.left = '-9999px'
  document.body.appendChild(textarea)
  textarea.select()
  const copied = document.execCommand('copy')
  document.body.removeChild(textarea)
  return copied
}

async function copyResolvedLogPullUrl(link, emptyMessage) {
  if (!link?.url) {
    proxy.$modal.msgWarning(emptyMessage)
    return
  }
  try {
    const copied = await copyTextToClipboard(link.url)
    if (!copied) {
      proxy.$modal.msgError(t('ticketPages.logViewer.copyFailed'))
      return
    }
    proxy.$modal.msgSuccess(link.needLogin ? t('ticketPages.logViewer.copySuccessWithLogin') : t('ticketPages.logViewer.copySuccess'))
  } catch (error) {
    console.error(error)
    proxy.$modal.msgError(t('ticketPages.logViewer.copyFailed'))
  }
}

function copyLogPullArchiveDownloadUrl(row) {
  return copyResolvedLogPullUrl(resolveLogPullArchiveLink(row, 'service'), t('ticketPages.logViewer.noServiceArchive'))
}

function copyLogPullOriginalDownloadUrl(row) {
  return copyResolvedLogPullUrl(resolveLogPullOriginalLink(row), t('ticketPages.logViewer.noOriginalUrl'))
}

function downloadLogPullArchive(row) {
  if (!row?.storagePath) {
    proxy.$modal.msgWarning(t('ticketPages.logViewer.noServiceArchive'))
    return
  }
  if (isHttpDownloadUrl(row.storagePath)) {
    openBrowserDownload(row.storagePath)
    return
  }
  downloadLogPull(row)
}

function downloadLogPullOriginal(row) {
  if (!row?.commandResultUrl) {
    proxy.$modal.msgWarning(t('ticketPages.logViewer.noOriginalUrl'))
    return
  }
  openBrowserDownload(row.commandResultUrl)
}

async function downloadLogPull(row) {
  if (!row?.id) {
    return
  }
  if (!row.commandResultUrl && !row.storagePath) {
    proxy.$modal.msgWarning(t('ticketPages.logPullRecord.msg.noDownloadableArchive'))
    return
  }
  if (!row.storagePath && row.commandResultUrl) {
    openBrowserDownload(row.commandResultUrl)
    return
  }
  if (isHttpDownloadUrl(row.storagePath)) {
    openBrowserDownload(row.storagePath)
    return
  }
  try {
    actionLoading.value = true
    const blob = await downloadTicketLogPull(row.id, 'auto')
    if (!blobValidate(blob)) {
      try {
        const text = await blob.text()
        const payload = JSON.parse(text)
        proxy.$modal.msgError(payload.msg || t('ticketPages.logViewer.downloadFailed'))
      } catch (error) {
        proxy.$modal.msgError(t('ticketPages.logViewer.downloadFailed'))
      }
      return
    }
    saveAs(blob, resolveDownloadFileName(row))
  } catch (error) {
    console.error(error)
    proxy.$modal.msgError(t('ticketPages.logViewer.downloadFailed'))
  } finally {
    actionLoading.value = false
  }
}


function stopLogPull(row) {
  if (!row?.id) return
  proxy.$modal.confirm(t('ticketPages.logPullRecord.msg.stopConfirm')).then(() => {
    actionLoading.value = true
    return stopTicketLogPull(row.id)
  }).then(() => {
    proxy.$modal.msgSuccess(t('ticketPages.logViewer.stopSuccess'))
    return getList()
  }).catch(error => {
    proxy.$modal.msgError(error?.msg || error?.message || t('ticketPages.logPullRecord.msg.stopFailed'))
  }).finally(() => {
    actionLoading.value = false
  })
}
function retryLogPull(row) {
  if (!row?.id) return
  runAction(retryTicketLogPull(row.id), t('ticketPages.logViewer.retrySuccess'))
}

function redownloadLogPull(row) {
  if (!row?.id) return
  runAction(redownloadTicketLogPull(row.id), t('ticketPages.logViewer.redownloadSuccess'))
}

/**
 * 处理操作列「更多」下拉的命令分发，统一调用既有的单行操作函数。
 * @param {string} command 下拉命令标识
 * @param {Object} row 当前日志拉取记录行数据
 * @returns {void} 无返回值
 */
function handleRowCommand(command, row) {
  switch (command) {
    case 'copy':
      handleCopyLogPull(row)
      break
    case 'stop':
      stopLogPull(row)
      break
    case 'retry':
      retryLogPull(row)
      break
    case 'redownload':
      redownloadLogPull(row)
      break
    case 'delete':
      deleteLogPull(row)
      break
    default:
      break
  }
}

function deleteLogPull(row) {
  if (!row?.id) {
    return
  }
  proxy.$modal.confirm(t('ticketPages.logPullRecord.msg.deleteConfirm', { id: row.id })).then(() => {
    actionLoading.value = true
    return delTicketLogPull(row.id)
  }).then(() => {
    proxy.$modal.msgSuccess(t('ticketPages.logViewer.deleteSuccess'))
    if (selectedRecord.value?.id === row.id) {
      viewerVisible.value = false
      dbViewerVisible.value = false
      selectedRecord.value = null
    }
    return getList()
  }).catch(() => {}).finally(() => {
    actionLoading.value = false
  })
}

onMounted(() => {
  loadTicketOptions()
  loadProviderOptions()
  loadVendorOptions()
  loadPushOptions()
  getList()
})
</script>

<style scoped>
.mb16 {
  margin-bottom: 16px;
}

.ticket-link {
  cursor: pointer;
}

.ticket-link:hover .ticket-title {
  color: var(--el-color-primary);
}

.ticket-title {
  font-weight: 600;
}

.ticket-subtitle {
  color: #8c8c8c;
  font-size: 12px;
}

.time-range-inline {
  display: flex;
  align-items: center;
  gap: 8px;
}

.time-range-inline :deep(.el-input-number) {
  width: 140px;
}

.log-view-download-progress {
  display: inline-flex;
  width: 26px;
  height: 26px;
  margin: 0 7px;
  pointer-events: none;
  vertical-align: middle;
}

.log-view-download-progress :deep(.el-progress__text) {
  font-size: 8px !important;
}

.log-pull-record-table :deep(.el-scrollbar__bar.is-horizontal) {
  height: 12px;
}

.log-pull-record-table :deep(.el-scrollbar__bar.is-horizontal .el-scrollbar__thumb) {
  min-width: 48px;
}

/* 操作列：按钮保持常显并固定单行布局 */
.log-pull-row-actions {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  white-space: nowrap;
}

/* 下拉菜单内危险操作：标红警示 */
.log-pull-record-table :deep(.el-dropdown-menu__item.danger-dropdown-item) {
  color: var(--el-color-danger);
}

.log-pull-record-table :deep(.el-dropdown-menu__item.danger-dropdown-item:not(.is-disabled):hover) {
  color: var(--el-color-danger);
  background-color: var(--el-color-danger-light-9);
}
</style>
