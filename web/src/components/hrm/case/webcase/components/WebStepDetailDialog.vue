<template>
  <el-dialog
    v-model="visible"
    :title="stepDetailTitle"
    width="90%"
    destroy-on-close
    append-to-body
    :close-on-click-modal="false"
    :close-on-press-escape="false"
  >
    <template v-if="currentStep && currentStep.params">
      <!-- 分区一：步骤概览——只放身份信息（名称/序号/启用），永远一行，把版面让给核心区 -->
      <div class="step-overview-row">
        <span class="step-overview-index">#{{ stepIndex >= 0 ? stepIndex + 1 : '-' }}</span>
        <el-input
          v-model="currentStep.stepName"
          class="step-overview-name"
          :placeholder="t('hrmCase.webEditor.stepNamePlaceholder')"
        />
        <el-switch
          v-model="currentStep.enabled"
          inline-prompt
          :active-text="t('hrmCase.common.enable')"
          :inactive-text="t('hrmCase.common.disable')"
        />
      </div>

      <!-- 分区二：动作配置——左栏动作类型 + 右栏该类型专属参数，同一视觉分组 -->
      <el-card class="panel-card action-config-card" shadow="never">
        <template #header>
          <div class="panel-header">
            <span>{{ t('hrmCase.webStepDialog.actionConfig') }}</span>
          </div>
        </template>
        <div class="action-config-row">
          <div class="action-config-type">
            <div class="action-config-type-label">
              <span class="action-config-type-label-text">{{ t('hrmCase.webStepDialog.actionType') }}</span>
              <el-popover
                placement="top-start"
                :width="280"
                trigger="click"
                popper-class="action-type-hint-popover"
              >
                <template #reference>
                  <el-icon class="action-config-type-help"><QuestionFilled /></el-icon>
                </template>
                {{ currentActionTypeHint }}
              </el-popover>
            </div>
            <el-select
              v-model="currentStep.actionType"
              filterable
              style="width: 100%"
              @change="handleStepActionTypeChange(currentStep)"
            >
              <el-option
                v-for="item in actionOptions"
                :key="item.value"
                :label="item.label"
                :value="item.value"
              />
            </el-select>
          </div>
          <div class="action-config-params">
            <el-form :model="currentStep" label-width="100px" class="action-params-form">
              <el-row :gutter="16">
                <el-col v-if="currentStep.actionType === 'goto'" :span="24">
                  <el-form-item :label="t('hrmCase.webStepDialog.paramUrl')">
                    <el-input v-model="currentStep.params.url" placeholder="https://example.com/path" />
                  </el-form-item>
                </el-col>
                <el-col v-else-if="currentStep.actionType === 'capture_screenshot'" :span="24">
                  <el-row :gutter="12">
                    <el-col :span="8">
                      <el-form-item :label="t('hrmCase.webStepDialog.paramEvidenceType')">
                        <el-select v-model="currentStep.params.evidenceType" style="width: 100%">
                          <el-option
                            v-for="item in getScreenshotEvidenceTypes()"
                            :key="item.value"
                            :label="item.label"
                            :value="item.value"
                          />
                        </el-select>
                      </el-form-item>
                    </el-col>
                    <el-col :span="8">
                      <el-form-item :label="t('hrmCase.webStepDialog.paramEvidenceKey')">
                        <el-input v-model="currentStep.params.evidenceKey" :placeholder="t('hrmCase.webStepDialog.paramEvidenceKeyPlaceholder')" />
                      </el-form-item>
                    </el-col>
                    <el-col :span="8">
                      <el-form-item :label="t('hrmCase.webStepDialog.paramLabel')">
                        <el-input v-model="currentStep.params.label" :placeholder="t('hrmCase.webStepDialog.paramLabelPlaceholder')" />
                      </el-form-item>
                    </el-col>
                    <el-col :span="6">
                      <el-form-item :label="t('hrmCase.webStepDialog.paramRequired')">
                        <el-switch v-model="currentStep.params.required" />
                      </el-form-item>
                    </el-col>
                    <el-col :span="6">
                      <el-form-item :label="t('hrmCase.webStepDialog.paramFullPage')">
                        <el-switch v-model="currentStep.params.fullPage" />
                      </el-form-item>
                    </el-col>
                    <el-col :span="6">
                      <el-form-item :label="t('hrmCase.webStepDialog.paramWaitMs')">
                        <el-input-number v-model="currentStep.params.waitMs" :min="0" :step="100" controls-position="right" style="width: 100%" />
                      </el-form-item>
                    </el-col>
                    <el-col :span="6">
                      <el-form-item :label="t('hrmCase.webStepDialog.paramMaskSelectors')">
                        <el-input
                          :model-value="(currentStep.params.maskSelectors || []).join(', ')"
                          :placeholder="t('hrmCase.webStepDialog.paramMaskSelectorsPlaceholder')"
                          @update:model-value="(value) => (currentStep.params.maskSelectors = value.split(',').map((item) => item.trim()).filter(Boolean))"
                        />
                      </el-form-item>
                    </el-col>
                    <el-col :span="24">
                      <el-form-item :label="t('hrmCase.webStepDialog.paramNote')">
                        <el-input v-model="currentStep.params.note" type="textarea" :rows="2" :placeholder="t('hrmCase.webStepDialog.paramNotePlaceholder')" />
                      </el-form-item>
                    </el-col>
                  </el-row>
                  <div class="locator-tip">{{ t('hrmCase.webStepDialog.screenshotTip') }}</div>
                </el-col>
                <el-col v-else-if="currentStep.actionType === 'set_window_size'" :span="24">
                  <el-row :gutter="12">
                    <el-col :span="12">
                      <el-form-item :label="t('hrmCase.webStepDialog.paramWindowWidth')">
                        <el-input-number
                          v-model="currentStep.params.width"
                          :min="1"
                          :step="100"
                          controls-position="right"
                          style="width: 100%"
                        />
                      </el-form-item>
                    </el-col>
                    <el-col :span="12">
                      <el-form-item :label="t('hrmCase.webStepDialog.paramWindowHeight')">
                        <el-input-number
                          v-model="currentStep.params.height"
                          :min="1"
                          :step="100"
                          controls-position="right"
                          style="width: 100%"
                        />
                      </el-form-item>
                    </el-col>
                  </el-row>
                </el-col>
                <el-col v-else-if="currentStep.actionType === 'fill'" :span="24">
                  <el-form-item :label="t('hrmCase.webStepDialog.paramInput')">
                    <el-input
                      v-model="currentStep.params.value"
                      type="textarea"
                      :rows="3"
                      :placeholder="t('hrmCase.webStepDialog.paramInput')"
                    />
                  </el-form-item>
                </el-col>
                <el-col v-else-if="currentStep.actionType === 'upload_file'" :span="24">
                  <el-row :gutter="12">
                    <el-col :span="8">
                      <el-form-item :label="t('hrmCase.webStepDialog.paramMultiple')">
                        <el-switch v-model="currentStep.params.multiple" />
                      </el-form-item>
                    </el-col>
                  </el-row>
                  <el-form-item :label="t('hrmCase.webStepDialog.paramFileSource')">
                    <UploadFileSourceEditor
                      :params="currentStep.params"
                      :agent-code="uploadResourceAgentCode"
                      @change="emitChange"
                    />
                  </el-form-item>
                  <div class="locator-tip">{{ t('hrmCase.webStepDialog.fileSourceTip') }}</div>
                </el-col>
                <el-col v-else-if="currentStep.actionType === 'type_text'" :span="24">
                  <el-form-item :label="t('hrmCase.webStepDialog.paramInput')">
                    <el-input
                      v-model="currentStep.params.text"
                      :placeholder="t('hrmCase.hints.typeTextPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col v-else-if="currentStep.actionType === 'press'" :span="24">
                  <el-form-item :label="t('hrmCase.webStepDialog.paramPressKey')">
                    <el-select
                      v-model="currentStep.params.key"
                      filterable
                      allow-create
                      default-first-option
                      style="width: 100%"
                      :placeholder="t('hrmCase.webStepDialog.paramPressKey')"
                    >
                      <el-option
                        v-for="item in keyboardKeyOptions"
                        :key="item.value"
                        :label="item.label"
                        :value="item.value"
                      />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col v-else-if="currentStep.actionType === 'select_option'" :span="24">
                  <el-form-item :label="t('hrmCase.webStepDialog.paramSelectValues')">
                    <el-select
                      v-model="currentStep.params.values"
                      multiple
                      filterable
                      allow-create
                      default-first-option
                      collapse-tags
                      collapse-tags-tooltip
                      style="width: 100%"
                      :placeholder="t('hrmCase.webStepDialog.paramSelectValuesPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col v-else-if="['sleep', 'wait'].includes(currentStep.actionType)" :span="24">
                  <el-form-item :label="t('hrmCase.webStepDialog.paramWaitDuration')">
                    <el-input-number
                      v-model="currentStep.params.waitMs"
                      :min="0"
                      :step="100"
                      controls-position="right"
                      style="width: 100%"
                    />
                  </el-form-item>
                </el-col>
                <el-col
                  v-else-if="
                    ['assert_page_contains', 'assert_page_not_contains'].includes(currentStep.actionType)
                  "
                  :span="24"
                >
                  <el-form-item :label="t('hrmCase.webStepDialog.paramPageText')">
                    <el-input
                      v-model="currentStep.params.text"
                      type="textarea"
                      :rows="2"
                      :placeholder="t('hrmCase.webStepDialog.paramPageTextPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col v-else-if="currentStep.actionType === 'assert_title_contains'" :span="24">
                  <el-form-item :label="t('hrmCase.webStepDialog.paramTitleKeyword')">
                    <el-input v-model="currentStep.params.title" :placeholder="t('hrmCase.webStepDialog.paramTitleKeyword')" />
                  </el-form-item>
                </el-col>
                <el-col v-else-if="currentStep.actionType === 'assert_url_contains'" :span="24">
                  <el-form-item :label="t('hrmCase.webStepDialog.paramUrlKeyword')">
                    <el-input
                      v-model="currentStep.params.urlPart"
                      :placeholder="t('hrmCase.webStepDialog.paramUrlKeywordPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col
                  v-else-if="
                    ['assert_text_equals', 'assert_text_contains'].includes(currentStep.actionType)
                  "
                  :span="24"
                >
                  <el-form-item :label="t('hrmCase.webStepDialog.paramExpectedText')">
                    <el-input
                      v-model="currentStep.params.expected"
                      type="textarea"
                      :rows="2"
                      :placeholder="t('hrmCase.webStepDialog.expectedPlaceholder')"
                    />
                  </el-form-item>
                </el-col>
                <el-col v-else :span="24">
                  <div class="action-no-params-tip">
                    {{ stepNeedsTarget(currentStep.actionType)
                      ? t('hrmCase.webStepDialog.noParamsNeedsTarget')
                      : t('hrmCase.webStepDialog.noParams') }}
                  </div>
                </el-col>
              </el-row>
            </el-form>
          </div>
        </div>
        <!-- 步骤通用执行参数：相对少改，弱化样式收成一行 -->
        <div class="step-common-params">
          <span class="step-common-params-label">{{ t('hrmCase.webStepDialog.commonParams') }}</span>
          <div class="step-common-params-item">
            <span class="step-common-params-field">{{ t('hrmCase.webStepDialog.timeoutMs') }}</span>
            <el-input-number
              v-model="currentStep.timeoutMs"
              :min="0"
              :step="1000"
              controls-position="right"
              style="width: 130px"
            />
          </div>
          <div class="step-common-params-item">
            <span class="step-common-params-field">{{ t('hrmCase.webStepDialog.thinkMs') }}</span>
            <el-input-number
              v-model="currentStep.params.thinkTimeMs"
              :min="0"
              :step="100"
              controls-position="right"
              style="width: 110px"
            />
          </div>
          <div class="step-common-params-item">
            <span class="step-common-params-field">{{ t('hrmCase.webStepDialog.continueOnFailure') }}</span>
            <el-switch v-model="currentStep.continueOnFailure" />
          </div>
          <div class="step-common-params-item">
            <span class="step-common-params-field">{{ t('hrmCase.webStepDialog.recordOrigin') }}</span>
            <el-tag size="small" type="info" class="step-record-origin-tag">
              {{ currentStep.recordOrigin || 'manual' }}
            </el-tag>
          </div>
        </div>
      </el-card>

      <el-card
        v-if="stepNeedsTarget(currentStep.actionType)"
        class="panel-card locator-panel-card"
        shadow="never"
      >
        <template #header>
          <div class="panel-header locator-panel-header" @click="locatorCollapsed = !locatorCollapsed">
            <el-icon class="locator-collapse-arrow">
              <CaretBottom v-if="!locatorCollapsed" />
              <CaretRight v-else />
            </el-icon>
            <span>{{ t('hrmCase.webStepDialog.locatorPanel') }}</span>
            <span v-if="!locatorCollapsed" class="locator-context-hint"
              >{{ t('hrmCase.webStepDialog.locatorContextHint', { action: currentActionTypeLabel }) }}</span
            >
            <!-- 收起时显示首选定位器摘要，方便不展开也能确认定位 -->
            <span v-else class="locator-collapsed-summary">{{
              locatorPrimarySummary
            }}</span>
            <div class="panel-header-spacer"></div>
            <el-button
              type="primary"
              plain
              icon="MagicStick"
              size="small"
              @click.stop="openBuilder(null)"
              >{{ t('hrmCase.webStepDialog.builderAdd') }}
            </el-button>
            <el-button
              type="primary"
              plain
              icon="Plus"
              size="small"
              @click.stop="addLocator(currentStep)"
              >{{ t('hrmCase.webStepDialog.addLocator') }}
            </el-button>
          </div>
        </template>

        <div v-show="!locatorCollapsed">
        <div class="locator-tip">
          {{ t('hrmCase.webStepDialog.locatorTip') }}
        </div>

        <el-row :gutter="16" class="mb16">
          <el-col :span="24">
            <el-form-item :label="t('hrmCase.webStepDialog.elementText')" label-width="90px">
              <el-input
                v-model="currentStep.targetSnapshot.elementText"
                :placeholder="t('hrmCase.webStepDialog.elementTextPlaceholder')"
              />
            </el-form-item>
          </el-col>
        </el-row>

        <!-- 快照详情折叠区：录制时自动生成的辅助字段，执行只依赖定位器列表，
             全部可留空；展开可见各字段作用说明，避免无用字段常驻干扰判断 -->
        <div class="snapshot-detail">
          <div class="snapshot-detail-header" @click="snapshotCollapsed = !snapshotCollapsed">
            <el-icon class="snapshot-detail-arrow">
              <CaretBottom v-if="!snapshotCollapsed" />
              <CaretRight v-else />
            </el-icon>
            <span>{{ t('hrmCase.webStepDialog.snapshotDetail') }}</span>
            <span class="snapshot-detail-hint">{{ t('hrmCase.webStepDialog.snapshotDetailHint') }}</span>
          </div>
          <div v-show="!snapshotCollapsed" class="snapshot-detail-body">
            <el-row :gutter="16">
              <el-col v-if="showFingerprint" :span="12">
                <el-form-item :label="t('hrmCase.webStepDialog.fingerprint')" label-width="90px">
                  <el-input v-model="currentStep.targetSnapshot.fingerprint" :placeholder="t('hrmCase.webStepDialog.fingerprintPlaceholder')" />
                  <div class="snapshot-field-hint">
                    {{ t('hrmCase.webStepDialog.fingerprintHint') }}
                  </div>
                </el-form-item>
              </el-col>
              <el-col :span="showFingerprint ? 12 : 24">
                <el-form-item :label="t('hrmCase.webStepDialog.stableScore')" label-width="90px">
                  <el-input-number
                    v-model="currentStep.targetSnapshot.stableScore"
                    :min="0"
                    :step="1"
                    controls-position="right"
                    style="width: 100%"
                  />
                  <div class="snapshot-field-hint">{{ t('hrmCase.webStepDialog.stableScoreHint') }}</div>
                </el-form-item>
              </el-col>
              <el-col :span="12">
                <el-form-item :label="t('hrmCase.webStepDialog.pageUrl')" label-width="90px">
                  <el-input
                    v-model="currentStep.targetSnapshot.context.pageUrl"
                    :placeholder="t('hrmCase.webStepDialog.pageUrlPlaceholder')"
                  />
                  <div class="snapshot-field-hint">{{ t('hrmCase.webStepDialog.pageUrlHint') }}</div>
                </el-form-item>
              </el-col>
              <el-col :span="12">
                <el-form-item label="Frame URL" label-width="90px">
                  <el-input
                    v-model="currentStep.targetSnapshot.context.frameUrl"
                    placeholder="Frame URL"
                  />
                  <div class="snapshot-field-hint">{{ t('hrmCase.webStepDialog.frameUrlHint') }}</div>
                </el-form-item>
              </el-col>
            </el-row>
          </div>
        </div>

        <div v-if="currentStep.targetSnapshot?.locators?.length" class="locator-list">
          <div
            v-for="(locator, locatorIndex) in currentStep.targetSnapshot.locators"
            :key="
              locator.locatorSnapshotId ||
              `${currentStep.stepIndex || stepIndex}-${locatorIndex}`
            "
            class="locator-item"
          >
            <div class="locator-header">
              <div class="locator-title">
                <span>{{ t('hrmCase.webStepDialog.locatorNo', { no: locatorIndex + 1 }) }}</span>
                <el-tag v-if="locatorIndex === 0" size="small" type="success">{{ t('hrmCase.webStepDialog.primaryTag') }}</el-tag>
                <!-- 健康度徽标：录制快照 uniqueness 或最近运行 rawCount 推导 -->
                <el-tooltip
                  v-if="locatorHealth(locator).level"
                  :content="locatorHealth(locator).tooltip"
                  placement="top"
                >
                  <el-tag size="small" :type="locatorHealth(locator).tagType" effect="plain">
                    {{ locatorHealth(locator).label }}
                  </el-tag>
                </el-tooltip>
              </div>
              <div class="locator-actions">
                <el-button
                  link
                  type="primary"
                  icon="MagicStick"
                  @click="openBuilder(locator)"
                  >{{ t('hrmCase.webStepDialog.builderButton') }}
                </el-button>
                <el-switch
                  v-model="locator.enabled"
                  inline-prompt
                  :active-text="t('hrmCase.common.enable')"
                  :inactive-text="t('hrmCase.common.disable')"
                />
                <el-button
                  link
                  type="primary"
                  :disabled="locatorIndex === 0"
                  @click="setPrimaryLocator(currentStep, locatorIndex)"
                  >{{ t('hrmCase.webStepDialog.setPrimary') }}
                </el-button>
                <el-button
                  link
                  icon="Top"
                  :disabled="locatorIndex === 0"
                  @click="moveLocator(currentStep, locatorIndex, -1)"
                />
                <el-button
                  link
                  icon="Bottom"
                  :disabled="locatorIndex === currentStep.targetSnapshot.locators.length - 1"
                  @click="moveLocator(currentStep, locatorIndex, 1)"
                />
                <el-button
                  link
                  type="danger"
                  icon="Delete"
                  @click="removeLocator(currentStep, locatorIndex)"
                />
              </div>
            </div>

            <el-row :gutter="12">
              <el-col :span="6">
                <el-form-item :label="t('hrmCase.webStepDialog.fieldType')" label-width="60px">
                  <el-select
                    v-model="locator.locatorType"
                    style="width: 100%"
                    @change="handleLocatorTypeChange(locator)"
                  >
                    <el-option
                      v-for="item in locatorTypeOptions"
                      :key="item.value"
                      :label="item.label"
                      :value="item.value"
                    />
                  </el-select>
                </el-form-item>
              </el-col>
              <el-col v-if="locator.locatorType === 'role'" :span="8">
                <el-form-item :label="t('hrmCase.webStepDialog.fieldRole')" label-width="60px">
                  <el-input v-model="locator.locatorValue.role" :placeholder="t('hrmCase.webStepDialog.fieldRolePlaceholder')" />
                </el-form-item>
              </el-col>
              <el-col v-if="locator.locatorType === 'role'" :span="6">
                <el-form-item :label="t('hrmCase.webStepDialog.fieldName')" label-width="60px">
                  <el-input v-model="locator.locatorValue.name" :placeholder="t('hrmCase.webStepDialog.fieldNamePlaceholder')" />
                </el-form-item>
              </el-col>
              <el-col v-if="locator.locatorType === 'role'" :span="4">
                <el-form-item :label="t('hrmCase.webStepDialog.fieldExact')" label-width="60px">
                  <el-switch v-model="locator.locatorValue.exact" />
                </el-form-item>
              </el-col>
              <el-col
                v-if="['label', 'placeholder', 'text'].includes(locator.locatorType)"
                :span="14"
              >
                <el-form-item :label="t('hrmCase.webStepDialog.fieldText')" label-width="60px">
                  <el-input v-model="locator.locatorValue.text" :placeholder="t('hrmCase.webStepDialog.fieldTextPlaceholder')" />
                </el-form-item>
              </el-col>
              <el-col
                v-if="['label', 'placeholder', 'text'].includes(locator.locatorType)"
                :span="4"
              >
                <el-form-item :label="t('hrmCase.webStepDialog.fieldExact')" label-width="60px">
                  <el-switch v-model="locator.locatorValue.exact" />
                </el-form-item>
              </el-col>
              <el-col v-if="locator.locatorType === 'test_id'" :span="14">
                <el-form-item label="Test ID" label-width="70px">
                  <el-input v-model="locator.locatorValue.testId" placeholder="data-testid" />
                </el-form-item>
              </el-col>
              <el-col v-if="locator.locatorType === 'id'" :span="14">
                <el-form-item label="ID" label-width="70px">
                  <el-input v-model="locator.locatorValue.id" :placeholder="t('hrmCase.locatorBuilder.attrPlaceholderId')" />
                </el-form-item>
              </el-col>
              <el-col v-if="locator.locatorType === 'name'" :span="14">
                <el-form-item label="Name" label-width="70px">
                  <el-input v-model="locator.locatorValue.name" :placeholder="t('hrmCase.locatorBuilder.attrPlaceholderName')" />
                </el-form-item>
              </el-col>
              <el-col v-if="['css', 'xpath'].includes(locator.locatorType)" :span="18">
                <el-form-item :label="t('hrmCase.webStepDialog.fieldSelector')" label-width="60px">
                  <el-input
                    v-model="locator.locatorValue.selector"
                    :placeholder="
                      locator.locatorType === 'xpath'
                        ? '//*[@id=&quot;login&quot;]'
                        : '.login-button'
                    "
                  />
                </el-form-item>
              </el-col>
              <el-col :span="6">
                <el-form-item :label="t('hrmCase.webStepDialog.fieldNth')" label-width="70px">
                  <el-input-number
                    :model-value="resolveLocatorIndex(locator.locatorValue)"
                    :min="0"
                    :step="1"
                    :value-on-clear="null"
                    controls-position="right"
                    style="width: 100%"
                    @update:model-value="(value) => updateLocatorNth(locator, value)"
                  />
                </el-form-item>
              </el-col>
            </el-row>
          </div>
        </div>
        <el-empty v-else :description="t('hrmCase.webEditor.noStepLocator')" :image-size="70" />
        </div>
      </el-card>

      <el-card class="panel-card" shadow="never">
        <template #header>
          <div class="panel-header">
            <span>{{ t('hrmCase.webStepDialog.assertionPanel') }}</span>
            <el-button type="primary" plain icon="Plus" @click="addAssertion(currentStep)"
              >{{ t('hrmCase.webStepDialog.addAssertion') }}
            </el-button>
          </div>
        </template>

        <div v-if="currentStep.assertions?.length">
          <el-table
            :data="currentStep.assertions"
            border
            table-layout="fixed"
            class="assertion-edit-table"
          >
            <el-table-column type="expand" width="56">
              <template #default="scope">
                <template v-if="assertionNeedsTarget(scope.row.assertType)">
                  <div class="locator-tip">
                    {{ t('hrmCase.webStepDialog.assertionLocatorTip') }}
                  </div>
                  <div v-if="getAssertionLocatorList(scope.row).length" class="locator-list">
                    <div
                      v-for="(locator, locatorIndex) in getAssertionLocatorList(scope.row)"
                      :key="
                        locator.locatorSnapshotId ||
                        `${stepIndex}-${scope.$index}-${locatorIndex}`
                      "
                      class="locator-item"
                    >
                      <div class="locator-header">
                        <div class="locator-title">
                          <span>{{ t('hrmCase.webStepDialog.locatorNo', { no: locatorIndex + 1 }) }}</span>
                          <el-tag v-if="locatorIndex === 0" size="small" type="success"
                            >{{ t('hrmCase.webStepDialog.primaryTag') }}
                          </el-tag>
                        </div>
                        <div class="locator-actions">
                          <el-switch
                            v-model="locator.enabled"
                            inline-prompt
                            :active-text="t('hrmCase.common.enable')"
                            :inactive-text="t('hrmCase.common.disable')"
                          />
                          <el-button
                            link
                            type="primary"
                            :disabled="locatorIndex === 0"
                            @click="setAssertionPrimaryLocator(scope.row, locatorIndex)"
                            >{{ t('hrmCase.webStepDialog.setPrimary') }}
                          </el-button>
                          <el-button
                            link
                            icon="Top"
                            :disabled="locatorIndex === 0"
                            @click="moveAssertionLocator(scope.row, locatorIndex, -1)"
                          />
                          <el-button
                            link
                            icon="Bottom"
                            :disabled="
                              locatorIndex === getAssertionLocatorList(scope.row).length - 1
                            "
                            @click="moveAssertionLocator(scope.row, locatorIndex, 1)"
                          />
                          <el-button
                            link
                            type="danger"
                            icon="Delete"
                            @click="removeAssertionLocator(scope.row, locatorIndex)"
                          />
                        </div>
                      </div>

                      <el-row :gutter="12">
                        <el-col :span="6">
                          <el-form-item :label="t('hrmCase.webStepDialog.fieldType')" label-width="60px">
                            <el-select
                              v-model="locator.locatorType"
                              style="width: 100%"
                              @change="handleLocatorTypeChange(locator)"
                            >
                              <el-option
                                v-for="item in locatorTypeOptions"
                                :key="item.value"
                                :label="item.label"
                                :value="item.value"
                              />
                            </el-select>
                          </el-form-item>
                        </el-col>
                        <el-col v-if="locator.locatorType === 'role'" :span="8">
                          <el-form-item :label="t('hrmCase.webStepDialog.fieldRole')" label-width="60px">
                            <el-input
                              v-model="locator.locatorValue.role"
                              :placeholder="t('hrmCase.webStepDialog.fieldRolePlaceholder')"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col v-if="locator.locatorType === 'role'" :span="6">
                          <el-form-item :label="t('hrmCase.webStepDialog.fieldName')" label-width="60px">
                            <el-input v-model="locator.locatorValue.name" :placeholder="t('hrmCase.webStepDialog.fieldNamePlaceholder')" />
                          </el-form-item>
                        </el-col>
                        <el-col v-if="locator.locatorType === 'role'" :span="4">
                          <el-form-item :label="t('hrmCase.webStepDialog.fieldExact')" label-width="60px">
                            <el-switch v-model="locator.locatorValue.exact" />
                          </el-form-item>
                        </el-col>
                        <el-col
                          v-if="['label', 'placeholder', 'text'].includes(locator.locatorType)"
                          :span="14"
                        >
                          <el-form-item :label="t('hrmCase.webStepDialog.fieldText')" label-width="60px">
                            <el-input v-model="locator.locatorValue.text" :placeholder="t('hrmCase.webStepDialog.fieldTextPlaceholder')" />
                          </el-form-item>
                        </el-col>
                        <el-col
                          v-if="['label', 'placeholder', 'text'].includes(locator.locatorType)"
                          :span="4"
                        >
                          <el-form-item :label="t('hrmCase.webStepDialog.fieldExact')" label-width="60px">
                            <el-switch v-model="locator.locatorValue.exact" />
                          </el-form-item>
                        </el-col>
                        <el-col v-if="locator.locatorType === 'test_id'" :span="14">
                          <el-form-item label="Test ID" label-width="70px">
                            <el-input
                              v-model="locator.locatorValue.testId"
                              placeholder="data-testid"
                            />
                          </el-form-item>
                        </el-col>
                        <el-col v-if="locator.locatorType === 'id'" :span="14">
                          <el-form-item label="ID" label-width="70px">
                            <el-input v-model="locator.locatorValue.id" :placeholder="t('hrmCase.locatorBuilder.attrPlaceholderId')" />
                          </el-form-item>
                        </el-col>
                        <el-col v-if="locator.locatorType === 'name'" :span="14">
                          <el-form-item label="Name" label-width="70px">
                            <el-input v-model="locator.locatorValue.name" :placeholder="t('hrmCase.locatorBuilder.attrPlaceholderName')" />
                          </el-form-item>
                        </el-col>
                        <el-col v-if="['css', 'xpath'].includes(locator.locatorType)" :span="18">
                          <el-form-item :label="t('hrmCase.webStepDialog.fieldSelector')" label-width="60px">
                            <el-input
                              v-model="locator.locatorValue.selector"
                              :placeholder="
                                locator.locatorType === 'xpath'
                                  ? '//*[@id=&quot;login&quot;]'
                                  : '.login-button'
                              "
                            />
                          </el-form-item>
                        </el-col>
                        <el-col :span="6">
                          <el-form-item :label="t('hrmCase.webStepDialog.fieldNth')" label-width="70px">
                            <el-input-number
                              :model-value="resolveLocatorIndex(locator.locatorValue)"
                              :min="0"
                              :step="1"
                              :value-on-clear="null"
                              controls-position="right"
                              style="width: 100%"
                              @update:model-value="(value) => updateLocatorNth(locator, value)"
                            />
                          </el-form-item>
                        </el-col>
                      </el-row>
                    </div>
                  </div>
                  <el-empty v-else :description="t('hrmCase.webStepDialog.assertionNoLocatorEmpty')" :image-size="60" />
                </template>
                <span v-else class="step-cell-placeholder">{{ t('hrmCase.webStepDialog.assertionNoIndependentLocator') }}</span>
              </template>
            </el-table-column>
            <el-table-column :label="t('hrmCase.webEditor.columnNo')" width="76">
              <template #default="scope">#{{ scope.$index + 1 }} </template>
            </el-table-column>
            <el-table-column :label="t('hrmCase.webStepDialog.columnEnable')" width="90">
              <template #default="scope">
                <el-switch v-model="scope.row.enabled" />
              </template>
            </el-table-column>
            <el-table-column :label="t('hrmCase.webStepDialog.columnAssertType')" width="170">
              <template #default="scope">
                <el-select
                  v-model="scope.row.assertType"
                  style="width: 100%"
                  @change="handleAssertionTypeChange(scope.row)"
                >
                  <el-option
                    v-for="item in assertionTypeOptions"
                    :key="item.value"
                    :label="item.label"
                    :value="item.value"
                  />
                </el-select>
              </template>
            </el-table-column>
            <el-table-column :label="t('hrmCase.webStepDialog.columnExpected')" min-width="220">
              <template #default="scope">
                <el-input v-model="scope.row.expected" :placeholder="t('hrmCase.webStepDialog.expectedPlaceholder')" />
              </template>
            </el-table-column>
            <el-table-column :label="t('hrmCase.webStepDialog.columnWaitMs')" width="130">
              <template #default="scope">
                <el-input-number
                  v-model="scope.row.waitMs"
                  :min="200"
                  :step="100"
                  controls-position="right"
                  style="width: 100%"
                />
              </template>
            </el-table-column>
            <el-table-column :label="t('hrmCase.webStepDialog.columnPrimaryLocator')" min-width="340">
              <template #default="scope">
                <template
                  v-if="
                    assertionNeedsTarget(scope.row.assertType) &&
                    getAssertionPrimaryLocator(scope.row)
                  "
                >
                  <div class="step-inline-target" @click.stop>
                    <el-select
                      :model-value="getAssertionPrimaryLocator(scope.row)?.locatorType"
                      style="width: 110px"
                      @update:model-value="updateAssertionPrimaryLocatorType(scope.row, $event)"
                    >
                      <el-option
                        v-for="item in locatorTypeOptions"
                        :key="item.value"
                        :label="item.label"
                        :value="item.value"
                      />
                    </el-select>
                    <template v-if="getAssertionPrimaryLocator(scope.row)?.locatorType === 'role'">
                      <el-input
                        :model-value="
                          getAssertionPrimaryLocator(scope.row)?.locatorValue?.role || ''
                        "
                        :placeholder="t('hrmCase.webStepDialog.fieldRole')"
                        @update:model-value="
                          updateAssertionPrimaryLocatorValue(scope.row, 'role', $event)
                        "
                      />
                      <el-input
                        :model-value="
                          getAssertionPrimaryLocator(scope.row)?.locatorValue?.name || ''
                        "
                        :placeholder="t('hrmCase.webStepDialog.fieldName')"
                        @update:model-value="
                          updateAssertionPrimaryLocatorValue(scope.row, 'name', $event)
                        "
                      />
                    </template>
                    <el-input
                      v-else-if="
                        ['label', 'placeholder', 'text'].includes(
                          getAssertionPrimaryLocator(scope.row)?.locatorType
                        )
                      "
                      :model-value="getAssertionPrimaryLocator(scope.row)?.locatorValue?.text || ''"
                      :placeholder="t('hrmCase.webStepDialog.fieldTextPlaceholder')"
                      @update:model-value="
                        updateAssertionPrimaryLocatorValue(scope.row, 'text', $event)
                      "
                    />
                    <el-input
                      v-else-if="getAssertionPrimaryLocator(scope.row)?.locatorType === 'test_id'"
                      :model-value="
                        getAssertionPrimaryLocator(scope.row)?.locatorValue?.testId || ''
                      "
                      placeholder="Test ID"
                      @update:model-value="
                        updateAssertionPrimaryLocatorValue(scope.row, 'testId', $event)
                      "
                    />
                    <el-input
                      v-else-if="getAssertionPrimaryLocator(scope.row)?.locatorType === 'id'"
                      :model-value="getAssertionPrimaryLocator(scope.row)?.locatorValue?.id || ''"
                      :placeholder="t('hrmCase.locatorBuilder.attrPlaceholderId')"
                      @update:model-value="
                        updateAssertionPrimaryLocatorValue(scope.row, 'id', $event)
                      "
                    />
                    <el-input
                      v-else-if="getAssertionPrimaryLocator(scope.row)?.locatorType === 'name'"
                      :model-value="getAssertionPrimaryLocator(scope.row)?.locatorValue?.name || ''"
                      :placeholder="t('hrmCase.locatorBuilder.attrPlaceholderName')"
                      @update:model-value="
                        updateAssertionPrimaryLocatorValue(scope.row, 'name', $event)
                      "
                    />
                    <el-input
                      v-else
                      :model-value="
                        getAssertionPrimaryLocator(scope.row)?.locatorValue?.selector || ''
                      "
                      :placeholder="
                        getAssertionPrimaryLocator(scope.row)?.locatorType === 'xpath'
                          ? '//*[@id=&quot;login&quot;]'
                          : '.login-button'
                      "
                      @update:model-value="
                        updateAssertionPrimaryLocatorValue(scope.row, 'selector', $event)
                      "
                    />
                  </div>
                </template>
                <span v-else class="step-cell-placeholder">{{ t('hrmCase.webStepDialog.assertionNoLocator') }}</span>
              </template>
            </el-table-column>
            <el-table-column :label="t('hrmCase.webEditor.columnOp')" width="170" fixed="right">
              <template #default="scope">
                <el-button
                  link
                  type="primary"
                  :disabled="!assertionNeedsTarget(scope.row.assertType)"
                  @click="addAssertionLocator(scope.row)"
                >
                  {{ t('hrmCase.webStepDialog.addLocatorButton') }}
                </el-button>
                <el-button
                  link
                  type="danger"
                  icon="Delete"
                  @click="removeAssertion(currentStep, scope.$index)"
                  >{{ t('hrmCase.common.delete') }}
                </el-button>
              </template>
            </el-table-column>
          </el-table>
          <div class="step-detail-tip mt8">{{ t('hrmCase.webStepDialog.assertionExpandTip') }}</div>
        </div>
        <el-empty v-else :description="t('hrmCase.webEditor.noStepAssertion')" :image-size="70" />
      </el-card>

      <el-card class="panel-card" shadow="never">
        <template #header>
          <div class="panel-header">
            <span>{{ t('hrmCase.webStepDialog.rawEventPanel') }}</span>
            <span class="step-detail-tip">{{ t('hrmCase.webStepDialog.rawEventTip') }}</span>
          </div>
        </template>
        <AceEditor
          :content="safeJsonStringify(currentStep.rawEvent || {})"
          lang="json"
          :read-only="true"
          height="220px"
        />
      </el-card>
    </template>
    <template #footer>
      <el-button @click="visible = false">{{ t('hrmCase.common.close') }} </el-button>
    </template>
  </el-dialog>

  <!-- 定位器生成器抽屉：分四段拼接选择器 + Agent 实测命中（append-to-body 跟随弹窗层级规范） -->
  <LocatorBuilder
    v-model="builderVisible"
    :target-text="currentStep?.targetSnapshot?.elementText || ''"
    :initial-locator="builderInitialLocator"
    :on-save="handleBuilderSave"
  />
</template>

<script setup>
  import { computed, ref, watch } from 'vue';
  import { ElMessage } from 'element-plus';
  import { useI18n } from 'vue-i18n';
  import { CaretBottom, CaretRight, QuestionFilled } from '@element-plus/icons-vue';
  import AceEditor from '@/components/hrm/common/ace-editor.vue';
  import UploadFileSourceEditor from './UploadFileSourceEditor.vue';
  import {
    actionOptions,
    actionTypeHints,
    keyboardKeyOptions,
    safeJsonStringify,
    locatorTypeOptions,
    assertionTypeOptions,
  } from '../utils/shared.js';
  import { getScreenshotEvidenceTypes, stepNeedsTarget, normalizeStepParams } from '../domain/stepDomain.js';
  import { createDefaultTargetSnapshot } from '../domain/snapshotDomain.js';
  import {
    addAssertion,
    removeAssertion,
    assertionNeedsTarget,
    handleAssertionTypeChange,
    getAssertionLocatorList,
    getAssertionPrimaryLocator,
    updateAssertionPrimaryLocatorType,
    updateAssertionPrimaryLocatorValue,
    addAssertionLocator,
    moveAssertionLocator,
    setAssertionPrimaryLocator,
    removeAssertionLocator,
  } from '../domain/assertDomain.js';
  import {
    addLocator,
    setPrimaryLocator,
    moveLocator,
    removeLocator,
    handleLocatorTypeChange,
    resolveLocatorIndex,
    updateLocatorNth,
    insertLocator,
  } from '../domain/locatorDomain.js';
  import LocatorBuilder from './LocatorBuilder.vue';

  const { t } = useI18n();

  // ---------- 定位器生成器接入 ----------
  // 生成器抽屉显隐与预填目标：编辑既有候选时传该定位器对象，新增传 null。
  const builderVisible = ref(false);
  const builderInitialLocator = ref(null);

  function openBuilder(locator) {
    builderInitialLocator.value = locator;
    builderVisible.value = true;
  }

  // 生成器保存回调：编辑既有候选时原位替换；新增时追加；设为首选时同时置顶。
  function handleBuilderSave(locator, setPrimary) {
    if (!props.currentStep?.targetSnapshot) return;
    insertLocator(props.currentStep, locator, setPrimary, builderInitialLocator.value);
    emit('change', props.currentStep);
    ElMessage.success(setPrimary ? t('hrmCase.webStepDialog.savedPrimary') : t('hrmCase.webStepDialog.savedLocator'));
  }

  // ---------- 定位器健康度徽标 ----------
  // 数据源两层：录制快照 uniqueness（锚点功能已落）优先；无快照信息时
  // 不显示徽标（运行记录 rawCount 回填属后续增强，需要运行详情接口联动）。
  const LOCATOR_HEALTH_META = {
    unique: { label: t('hrmCase.webStepDialog.healthUnique'), tagType: 'success', tooltip: t('hrmCase.webStepDialog.healthUniqueTooltip') },
    indexed: { label: t('hrmCase.webStepDialog.healthIndexed'), tagType: 'warning', tooltip: t('hrmCase.webStepDialog.healthIndexedTooltip') },
    ambiguous: { label: t('hrmCase.webStepDialog.healthAmbiguous'), tagType: 'warning', tooltip: t('hrmCase.webStepDialog.healthAmbiguousTooltip') },
    missing: { label: t('hrmCase.webStepDialog.healthMissing'), tagType: 'danger', tooltip: t('hrmCase.webStepDialog.healthMissingTooltip') },
  };

  function locatorHealth(locator) {
    const uniqueness = locator?.uniqueness;
    if (!uniqueness) return { level: '' };
    const meta = LOCATOR_HEALTH_META[uniqueness];
    if (!meta) return { level: '' };
    return { level: uniqueness, ...meta };
  }

  const props = defineProps({
    // 弹窗显隐（v-model）
    modelValue: { type: Boolean, default: false },
    // 当前编辑的步骤对象；调用方负责在打开前完成 normalizeStep 标准化，
    // 本组件直接改写对象内部字段（与原用例编辑器行为一致）。
    currentStep: { type: Object, required: true },
    // 步骤在数组中的下标，用于生成稳定的定位器列表 key。
    stepIndex: { type: Number, default: -1 },
    // 是否显示"指纹"字段：用例管理显示（服务端已落库），
    // 门店配置版本步骤不落指纹，隐藏避免误导。
    showFingerprint: { type: Boolean, default: true },
    // 上传步骤文件来源使用的执行 Agent 编码（由版本编辑器透传）；
    // 为空时文件来源编辑器降级为只展示样本。
    uploadResourceAgentCode: { type: String, default: '' },
  });

  const emit = defineEmits(['update:modelValue', 'change']);

  const visible = computed({
    get: () => props.modelValue,
    set: (value) => emit('update:modelValue', value),
  });

  const stepDetailTitle = computed(() =>
    props.stepIndex >= 0 ? t('hrmCase.step.editDialogTitleWithNo', { no: props.stepIndex + 1 }) : t('hrmCase.step.editDialogTitle'),
  );

  // 当前动作类型的说明文案：左栏下拉下方展示，未登记类型用兜底文案。
  // 注意 currentStep 是 prop 而非 ref，须读 props.currentStep，否则运行时 ReferenceError。
  const currentActionTypeHint = computed(
    () => actionTypeHints[props.currentStep?.actionType] || t('hrmCase.webStepDialog.actionTypeHintFallback'),
  );

  // 当前动作类型的展示名：定位卡片头部上下文提示用。
  const currentActionTypeLabel = computed(
    () =>
      actionOptions.find((item) => item.value === props.currentStep?.actionType)?.label ||
      props.currentStep?.actionType ||
      '-',
  );

  // 元素定位卡片收起状态：每次打开弹窗重置为收起，保持弹窗紧凑；
  // 收起时 header 显示首选定位器摘要，确认定位无需展开。
  const locatorCollapsed = ref(true);

  // 快照详情折叠区状态：指纹/稳定分/页面URL/FrameURL 等辅助字段，
  // 打开弹窗默认收起，避免低频字段干扰主要编辑动线。
  const snapshotCollapsed = ref(true);

  watch(
    () => props.modelValue,
    (opened) => {
      if (opened) {
        locatorCollapsed.value = true;
        snapshotCollapsed.value = true;
      }
    },
  );

  // 首选定位器摘要：收起态展示用，格式「类型: 值」；定位器值可能是对象，按类型取主值。
  const locatorPrimarySummary = computed(() => {
    const locators = props.currentStep?.targetSnapshot?.locators || [];
    const locatorTypeOptionsMap = {
      css: 'CSS',
      xpath: 'XPath',
      id: 'ID',
      name: 'Name',
      role: 'Role',
      label: 'Label',
      placeholder: 'Placeholder',
      text: 'Text',
      test_id: 'Test ID',
    };
    for (const locator of locators) {
      if (locator?.enabled === false) continue;
      const valueSource = locator?.locatorValue;
      let value = '';
      if (typeof valueSource === 'string') {
        value = valueSource;
      } else if (valueSource && typeof valueSource === 'object') {
        value =
          valueSource.selector ??
          valueSource.id ??
          valueSource.name ??
          valueSource.text ??
          valueSource.testId ??
          valueSource.role ??
          '';
        // role 形态补充名称，如 Role: button / "Query"
        if (valueSource.role && valueSource.name) {
          value = `${valueSource.role} / "${valueSource.name}"`;
        }
      }
      value = String(value || '').trim();
      if (!value) continue;
      const typeLabel = locatorTypeOptionsMap[locator?.locatorType] || locator?.locatorType || '?';
      return `${typeLabel}: ${value}`;
    }
    return t('hrmCase.common.noEnabledLocator');
  });

  // 动作类型切换时重置参数结构并补齐定位快照，与表格内联切换行为一致。
  function handleStepActionTypeChange(step) {
    step.params = normalizeStepParams(step.actionType, step.params);
    if (stepNeedsTarget(step.actionType) && !step.targetSnapshot) {
      step.targetSnapshot = createDefaultTargetSnapshot();
    }
    emit('change', step);
  }
</script>

<style scoped lang="scss">
  @import '../styles/web-step-editor.scss';
</style>
