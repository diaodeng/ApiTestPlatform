<template>
  <el-dialog
    v-model="visible"
    :title="''"
    width="1280px"
    top="5vh"
    append-to-body
    destroy-on-close
    class="credential-dialog"
  >
    <div class="credential-editor">
      <div class="editor-head">
        <div class="editor-head-main">
          <div class="editor-kicker">{{ $t('sysAdmin.credentialDialog.kicker') }}</div>
          <div class="editor-title">
            {{ form.credentialId ? $t('sysAdmin.credential.editTitle') : $t('sysAdmin.credential.addTitle') }}
            <el-tag v-if="form.enabled" size="small" type="success">{{ $t('sysAdmin.credentialDialog.enabledTag') }}</el-tag>
            <el-tag v-else size="small" type="info">{{ $t('sysAdmin.credentialDialog.disabledTag') }}</el-tag>
          </div>
          <div class="editor-subtitle">
            {{ $t('sysAdmin.credentialDialog.subtitle') }}
          </div>
        </div>
        <div class="editor-head-meta">
          <span v-if="form.credentialId">Revision {{ form.revision }}</span>
          <span v-else>{{ $t('sysAdmin.credentialDialog.newCredential') }}</span>
        </div>
      </div>

      <div class="editor-steps">
        <button
          v-for="item in [
            { key: 'basic', no: '1', title: $t('sysAdmin.credentialDialog.stepBasicTitle'), desc: $t('sysAdmin.credentialDialog.stepBasicDesc') },
            { key: 'auth', no: '2', title: $t('sysAdmin.credentialDialog.stepAuthTitle'), desc: $t('sysAdmin.credentialDialog.stepAuthDesc') },
            { key: 'request', no: '3', title: $t('sysAdmin.credentialDialog.stepRequestTitle'), desc: $t('sysAdmin.credentialDialog.stepRequestDesc') },
            { key: 'lifecycle', no: '4', title: $t('sysAdmin.credentialDialog.stepLifecycleTitle'), desc: $t('sysAdmin.credentialDialog.stepLifecycleDesc') },
          ]"
          :key="item.key"
          type="button"
          class="editor-step"
          :class="{ active: activeSection === item.key }"
          @click="setSection(item.key)"
        >
          <span class="editor-step-no">{{ item.no }}</span>
          <span class="editor-step-copy">
            <b>{{ item.title }}</b>
            <small>{{ item.desc }}</small>
          </span>
        </button>
      </div>

      <div class="editor-body">
        <!-- 1. 基本信息 -->
        <section v-show="activeSection === 'basic'" class="editor-section">
          <div class="section-heading">
            <div>
              <h3>{{ $t('sysAdmin.credentialDialog.sectionBasic') }}</h3>
              <p>{{ $t('sysAdmin.credentialDialog.sectionBasicDesc') }}</p>
            </div>
          </div>

          <el-form :model="form" label-position="top" class="clean-form">
            <div class="field-card">
              <el-form-item :label="$t('sysAdmin.credential.credentialName')" required>
                <el-input
                  v-model="form.credentialName"
                  size="large"
                  :placeholder="$t('sysAdmin.credentialDialog.namePlaceholder')"
                  maxlength="100"
                  show-word-limit
                />
              </el-form-item>
            </div>

            <div class="field-card">
              <div class="field-label">{{ $t('sysAdmin.credentialDialog.credentialType') }}</div>
              <div class="choice-grid credential-type-grid">
                <button
                  v-for="item in credentialTypes"
                  :key="item.value"
                  type="button"
                  class="choice-card"
                  :class="{ active: form.credentialType === item.value }"
                  @click="form.credentialType = item.value"
                >
                  <span class="choice-radio"></span>
                  <span>
                    <b>{{ item.label }}</b>
                    <small>
                      {{
                        {
                          browser_storage: $t('sysAdmin.credentialDialog.typeBrowserStorageDesc'),
                          http_cookie: $t('sysAdmin.credentialDialog.typeHttpCookieDesc'),
                          http_token: $t('sysAdmin.credentialDialog.typeHttpTokenDesc'),
                          http_api_key: $t('sysAdmin.credentialDialog.typeApiKeyDesc'),
                          http_header: $t('sysAdmin.credentialDialog.typeHttpHeaderDesc'),
                          basic_auth: $t('sysAdmin.credentialDialog.typeBasicAuthDesc'),
                        }[item.value]
                      }}
                    </small>
                  </span>
                </button>
              </div>
            </div>

            <div class="field-card">
              <div class="field-card-head">
                <div>
                  <div class="field-label">{{ $t('sysAdmin.credentialDialog.credentialContent') }}</div>
                  <div class="field-hint">{{ $t('sysAdmin.credentialDialog.credentialContentHint') }}</div>
                </div>
              </div>

              <template v-if="form.credentialType === 'http_cookie'">
                <el-form-item label="Cookie">
                  <el-input
                    v-model="sensitive.cookie"
                    type="textarea"
                    :rows="3"
                    :placeholder="$t('sysAdmin.credentialDialog.cookiePlaceholder')"
                  />
                </el-form-item>
              </template>

              <template
                v-else-if="
                  form.credentialType === 'http_header' || form.credentialType === 'http_api_key'
                "
              >
                <div class="two-col">
                  <el-form-item :label="$t('sysAdmin.credentialDialog.headerName')">
                    <el-input
                      v-model="sensitive.headerName"
                      :placeholder="$t('sysAdmin.credentialDialog.headerNamePlaceholder')"
                    />
                  </el-form-item>
                  <el-form-item :label="$t('sysAdmin.credentialDialog.headerValue')">
                    <el-input
                      v-model="sensitive.headerValue"
                      type="password"
                      show-password
                      autocomplete="new-password"
                      :placeholder="$t('sysAdmin.credentialDialog.headerValuePlaceholder')"
                    />
                  </el-form-item>
                </div>
              </template>

              <template v-else-if="form.credentialType === 'http_token'">
                <div class="three-col">
                  <el-form-item :label="$t('sysAdmin.credentialDialog.headerName')">
                    <el-input v-model="sensitive.headerName" placeholder="Authorization" />
                  </el-form-item>
                  <el-form-item :label="$t('sysAdmin.credentialDialog.valuePrefix')">
                    <el-input v-model="sensitive.valuePrefix" placeholder="Bearer " />
                  </el-form-item>
                  <el-form-item label="Token">
                    <el-input
                      v-model="sensitive.token"
                      type="password"
                      show-password
                      autocomplete="new-password"
                      :placeholder="$t('sysAdmin.credentialDialog.tokenPlaceholder')"
                    />
                  </el-form-item>
                </div>
              </template>

              <template v-else-if="form.credentialType === 'basic_auth'">
                <div class="two-col">
                  <el-form-item :label="$t('sysAdmin.credentialDialog.username')">
                    <el-input v-model="sensitive.username" :placeholder="$t('sysAdmin.credentialDialog.basicUsernamePlaceholder')" />
                  </el-form-item>
                  <el-form-item :label="$t('sysAdmin.credentialDialog.passwordOrToken')">
                    <el-input
                      v-model="sensitive.password"
                      type="password"
                      show-password
                      autocomplete="new-password"
                      :placeholder="$t('sysAdmin.credentialDialog.basicPasswordPlaceholder')"
                    />
                  </el-form-item>
                </div>
              </template>

              <template v-else>
                <el-form-item label="storageState">
                  <el-input
                    v-model="storageStateText"
                    type="textarea"
                    :rows="6"
                    :placeholder="$t('sysAdmin.credentialDialog.storageStatePlaceholder')"
                  />
                </el-form-item>
              </template>
            </div>

            <div v-if="form.credentialType !== 'browser_storage'" class="advanced-card">
              <button
                type="button"
                class="advanced-head"
                @click="advancedVisible.basic = !advancedVisible.basic"
              >
                <span>
                  <b>{{ $t('sysAdmin.credentialDialog.additionalAuth') }}</b>
                  <small>{{ $t('sysAdmin.credentialDialog.additionalAuthDesc') }}</small>
                </span>
                <span class="advanced-toggle">{{ advancedVisible.basic ? $t('sysAdmin.credentialDialog.collapse') : $t('sysAdmin.credentialDialog.expand') }}</span>
              </button>

              <div v-show="advancedVisible.basic" class="advanced-body">
                <el-alert
                  v-if="hasCookieHeaderPrimary"
                  type="warning"
                  :closable="false"
                  show-icon
                  :title="$t('sysAdmin.credentialDialog.cookieHeaderConflict')"
                  class="compact-alert"
                />

                <el-form-item :label="$t('sysAdmin.credentialDialog.additionalHeaders')">
                  <div class="kv-list">
                    <div
                      v-for="(item, index) in additionalHeaders"
                      :key="`header-${index}`"
                      class="kv-row"
                    >
                      <el-input v-model="item.name" :placeholder="$t('sysAdmin.credentialDialog.headerNameExample')" />
                      <el-input
                        v-model="item.value"
                        type="password"
                        show-password
                        autocomplete="new-password"
                        :placeholder="$t('sysAdmin.credentialDialog.valuePlaceholder')"
                      />
                      <el-button
                        :icon="Delete"
                        text
                        type="danger"
                        @click="additionalHeaders.splice(index, 1)"
                        >{{ $t('sysAdmin.common.delete') }}</el-button
                      >
                    </div>
                    <el-button
                      :icon="Plus"
                      plain
                      @click="additionalHeaders.push({ name: '', value: '' })"
                      >{{ $t('sysAdmin.credentialDialog.addHeader') }}</el-button
                    >
                  </div>
                </el-form-item>

                <el-form-item :label="$t('sysAdmin.credentialDialog.additionalCookies')">
                  <div class="kv-list">
                    <div
                      v-for="(item, index) in additionalCookies"
                      :key="`cookie-${index}`"
                      class="kv-row"
                    >
                      <el-input
                        v-model="item.name"
                        :placeholder="$t('sysAdmin.credentialDialog.cookieNameExample')"
                        :disabled="hasCookieHeaderPrimary"
                      />
                      <el-input
                        v-model="item.value"
                        type="password"
                        show-password
                        autocomplete="new-password"
                        :placeholder="$t('sysAdmin.credentialDialog.valuePlaceholder')"
                        :disabled="hasCookieHeaderPrimary"
                      />
                      <el-button
                        :icon="Delete"
                        text
                        type="danger"
                        @click="additionalCookies.splice(index, 1)"
                        >{{ $t('sysAdmin.common.delete') }}</el-button
                      >
                    </div>
                    <el-button
                      :icon="Plus"
                      plain
                      :disabled="hasCookieHeaderPrimary"
                      @click="additionalCookies.push({ name: '', value: '' })"
                      >{{ $t('sysAdmin.credentialDialog.addCookie') }}</el-button
                    >
                  </div>
                </el-form-item>

                <el-form-item :label="$t('sysAdmin.credentialDialog.extraSecretJson')">
                  <el-input
                    v-model="advancedSecretText"
                    type="textarea"
                    :rows="4"
                    :placeholder="$t('sysAdmin.credentialDialog.extraSecretPlaceholder')"
                  />
                  <div class="field-hint">{{ $t('sysAdmin.credentialDialog.extraSecretHint') }}</div>
                </el-form-item>
              </div>
            </div>
          </el-form>
        </section>

        <!-- 2. 认证方式 -->
        <section v-show="activeSection === 'auth'" class="editor-section">
          <div class="section-heading">
            <div>
              <h3>{{ $t('sysAdmin.credentialDialog.sectionAuth') }}</h3>
              <p>
                {{ $t('sysAdmin.credentialDialog.sectionAuthDesc') }}
              </p>
            </div>
          </div>

          <el-form :model="form" label-position="top" class="clean-form">
            <div class="field-card">
              <div class="field-label">{{ $t('sysAdmin.credentialDialog.updateMode') }}</div>
              <div class="choice-grid auth-grid">
                <button
                  v-for="item in authModes"
                  :key="item.value"
                  type="button"
                  class="choice-card auth-choice"
                  :class="{ active: form.authMode === item.value }"
                  @click="form.authMode = item.value"
                >
                  <span class="choice-radio"></span>
                  <span>
                    <b>{{ item.title }}</b>
                    <small>{{ item.desc }}</small>
                  </span>
                </button>
              </div>
            </div>

            <div v-if="showLoginConfig" class="field-card">
              <div class="field-card-head">
                <div>
                  <div class="field-label">{{ $t('sysAdmin.credentialDialog.loginAccount') }}</div>
                  <div class="field-hint">
                    {{ loginAccountHint }}
                  </div>
                </div>
              </div>

              <div class="two-col">
                <el-form-item :label="$t('sysAdmin.credentialDialog.username')">
                  <el-input
                    v-model="sensitive.username"
                    autocomplete="off"
                    :placeholder="$t('sysAdmin.credentialDialog.loginUsernamePlaceholder')"
                  />
                </el-form-item>
                <el-form-item :label="$t('sysAdmin.credentialDialog.password')">
                  <el-input
                    v-model="sensitive.password"
                    type="password"
                    show-password
                    autocomplete="new-password"
                    :placeholder="$t('sysAdmin.credentialDialog.loginPasswordPlaceholder')"
                  />
                </el-form-item>
              </div>

              <div class="two-col">
                <el-form-item :label="$t('sysAdmin.credentialDialog.otpType')">
                  <el-select v-model="form.authConfig.otpType" style="width: 100%">
                    <el-option
                      v-for="item in otpTypes"
                      :key="item.value"
                      :label="item.label"
                      :value="item.value"
                    />
                  </el-select>
                </el-form-item>
                <el-form-item v-if="form.authConfig.otpType === 'totp'" :label="$t('sysAdmin.credentialDialog.totpSecret')">
                  <el-input
                    v-model="sensitive.otpSecret"
                    type="password"
                    show-password
                    autocomplete="new-password"
                    :placeholder="$t('sysAdmin.credentialDialog.totpSecretPlaceholder')"
                  />
                </el-form-item>
              </div>

              <div class="variable-hint">
                <span>{{ $t('sysAdmin.credentialDialog.useVariablesInTemplate') }}</span>
                <code>${secret.username}</code>
                <code>${secret.password}</code>
                <code>${secret.otp}</code>
                <span>{{ $t('sysAdmin.credentialDialog.variableNameHintPrefix') }}
                <code>"pwd": "${secret.password}"</code></span>
              </div>
            </div>

            <div v-if="isHttpMode" class="flow-intro">
              <div class="flow-intro-icon">↳</div>
              <div>
                <b>{{
                  form.authMode === 'http_refresh' ? $t('sysAdmin.credentialDialog.refreshFirstLoginFallback') : $t('sysAdmin.credentialDialog.httpAuthFlow')
                }}</b>
                <p>
                  {{
                    form.authMode === 'http_refresh'
                      ? $t('sysAdmin.credentialDialog.refreshFirstDesc')
                      : $t('sysAdmin.credentialDialog.httpFlowDesc')
                  }}
                </p>
              </div>
            </div>
          </el-form>
        </section>

        <!-- 3. 获取 / 刷新 -->
        <section v-show="activeSection === 'request'" class="editor-section">
          <div class="section-heading">
            <div>
              <h3>{{ $t('sysAdmin.credentialDialog.sectionRequest') }}</h3>
              <p>{{ $t('sysAdmin.credentialDialog.sectionRequestDesc') }}</p>
            </div>
          </div>

          <template v-if="requestEditors.length">
            <div v-for="editor in requestEditors" :key="editor.kind" class="request-card">
              <div class="request-card-head">
                <div class="request-title">
                  <span class="request-status-dot"></span>
                  <div>
                    <b>{{ editor.label }}</b>
                    <small>{{
                      editor.kind === 'login' ? $t('sysAdmin.credentialDialog.getLoginCredential') : $t('sysAdmin.credentialDialog.renewCurrentCredential')
                    }}</small>
                  </div>
                </div>
                <el-tag v-if="chainEnabled[editor.kind]" type="success" size="small"
                  >{{ $t('sysAdmin.credentialDialog.chainEnabledTag') }}</el-tag
                >
                <el-tag v-else type="info" size="small">{{ $t('sysAdmin.credentialDialog.singleApiTag') }}</el-tag>
              </div>

              <template v-if="editor.label === $t('sysAdmin.credentialDialog.editorFallbackLogin')">
                <div class="fallback-note">
                  {{ $t('sysAdmin.credentialDialog.fallbackNotePrefix') }}
                  <code>${secret.username}</code>、<code>${secret.password}</code>、<code
                    >${secret.otp}</code
                  >
                  {{ $t('sysAdmin.credentialDialog.fallbackNoteSuffix') }}
                </div>
              </template>

              <div class="chain-switch-row">
                <div>
                  <b>{{ $t('sysAdmin.credentialDialog.useAuthChain') }}</b>
                  <span>{{ $t('sysAdmin.credentialDialog.useAuthChainDesc') }}</span>
                </div>
                <el-switch v-model="chainEnabled[editor.kind]" />
              </div>

              <CredentialStepsEditor
                v-show="chainEnabled[editor.kind]"
                :ref="(element) => setStepsEditorRef(editor.kind, element)"
                v-model:enabled="chainEnabled[editor.kind]"
                :kind-label="editor.kind === 'login' ? $t('sysAdmin.credentialSteps.kindLogin') : $t('sysAdmin.credentialSteps.kindRefresh')"
              />

              <div v-if="chainEnabled[editor.kind] && form.credentialId" class="flow-test-row">
                <el-button
                  type="primary"
                  plain
                  :loading="flowTesting"
                  @click="testAuthFlow(editor.kind)"
                >
                  {{ editor.kind === 'login' ? $t('sysAdmin.credentialDialog.testLoginFlow') : $t('sysAdmin.credentialDialog.testRefreshFlow') }}
                </el-button>
                <el-input
                  v-if="['sms', 'email', 'manual'].includes(form.authConfig.otpType)"
                  v-model="flowTestOtpCode"
                  :placeholder="$t('sysAdmin.credentialDialog.testOtpPlaceholder')"
                  style="width: 220px"
                />
              </div>

              <div v-show="!chainEnabled[editor.kind]" class="single-request">
                <div class="request-tabs">
                  <button
                    type="button"
                    :class="{ active: requestTabs[editor.kind] === 'request' }"
                    @click="setRequestTab(editor.kind, 'request')"
                  >
                    {{ $t('sysAdmin.credentialSteps.tabRequest') }}
                  </button>
                  <button
                    type="button"
                    :class="{ active: requestTabs[editor.kind] === 'assertions' }"
                    @click="setRequestTab(editor.kind, 'assertions')"
                  >
                    {{ $t('sysAdmin.credentialSteps.tabAssertions') }} <em>{{ editor.request.assertions.length }}</em>
                  </button>
                  <button
                    type="button"
                    :class="{ active: requestTabs[editor.kind] === 'mappings' }"
                    @click="setRequestTab(editor.kind, 'mappings')"
                  >
                    {{ $t('sysAdmin.credentialDialog.tabMappings') }} <em>{{ editor.request.mappings.length }}</em>
                  </button>
                </div>

                <div v-show="requestTabs[editor.kind] === 'request'" class="request-panel">
                  <div class="two-col request-top">
                    <el-form-item :label="$t('sysAdmin.credentialSteps.method')">
                      <el-select v-model="editor.request.method" style="width: 100%">
                        <el-option v-for="method in requestMethods" :key="method" :value="method" />
                      </el-select>
                    </el-form-item>
                    <el-form-item :label="$t('sysAdmin.credentialSteps.url')" required>
                      <div class="url-editor">
                        <el-input
                          v-model="editor.request.url"
                          :placeholder="
                            editor.kind === 'login'
                              ? 'https://example.com/api/login'
                              : 'https://example.com/api/refresh'
                          "
                        />
                        <el-button
                          v-if="editor.kind === 'login'"
                          plain
                          @click="restoreLoginBodyTemplate"
                          >{{ $t('sysAdmin.credentialDialog.restoreTemplate') }}</el-button
                        >
                      </div>
                    </el-form-item>
                  </div>

                  <div class="template-block">
                    <div class="template-label">{{ $t('sysAdmin.credentialSteps.headers') }}</div>
                    <div class="template-editor">
                      <el-input
                        :ref="
                          (element) => setTemplateInputRef(`${editor.kind}:headersText`, element)
                        "
                        v-model="editor.request.headersText"
                        type="textarea"
                        :rows="3"
                        :placeholder="$t('sysAdmin.credentialSteps.headersPlaceholder')"
                      />
                      <el-dropdown
                        trigger="click"
                        @command="
                          (variable) =>
                            insertTemplateVariable(`${editor.kind}:headersText`, variable)
                        "
                      >
                        <el-button plain>{{ $t('sysAdmin.credentialDialog.insertVariable') }}</el-button>
                        <template #dropdown>
                          <el-dropdown-menu>
                            <el-dropdown-item
                              v-for="variable in templateVariables"
                              :key="variable.value"
                              :command="variable.value"
                            >
                              <code>{{ variable.value }}</code
                              >（{{ variable.label }}）
                            </el-dropdown-item>
                          </el-dropdown-menu>
                        </template>
                      </el-dropdown>
                    </div>
                  </div>

                  <div class="template-block">
                    <div class="template-label">{{ $t('sysAdmin.credentialDialog.queryParams') }}</div>
                    <div class="template-editor">
                      <el-input
                        :ref="(element) => setTemplateInputRef(`${editor.kind}:queryText`, element)"
                        v-model="editor.request.queryText"
                        type="textarea"
                        :rows="3"
                        :placeholder="$t('sysAdmin.credentialDialog.queryPlaceholder')"
                      />
                      <el-dropdown
                        trigger="click"
                        @command="
                          (variable) => insertTemplateVariable(`${editor.kind}:queryText`, variable)
                        "
                      >
                        <el-button plain>{{ $t('sysAdmin.credentialDialog.insertVariable') }}</el-button>
                        <template #dropdown>
                          <el-dropdown-menu>
                            <el-dropdown-item
                              v-for="variable in templateVariables"
                              :key="variable.value"
                              :command="variable.value"
                            >
                              <code>{{ variable.value }}</code
                              >（{{ variable.label }}）
                            </el-dropdown-item>
                          </el-dropdown-menu>
                        </template>
                      </el-dropdown>
                    </div>
                  </div>

                  <div class="template-block">
                    <div class="template-label">{{ $t('sysAdmin.credentialDialog.bodyType') }}</div>
                    <el-radio-group v-model="editor.request.bodyKind" size="small">
                      <el-radio-button value="json">JSON</el-radio-button>
                      <el-radio-button value="form">{{ $t('sysAdmin.credentialDialog.bodyForm') }}</el-radio-button>
                      <el-radio-button value="none">{{ $t('sysAdmin.credentialSteps.bodyNone') }}</el-radio-button>
                    </el-radio-group>
                  </div>

                  <div v-if="editor.request.bodyKind === 'json'" class="template-block">
                    <div class="template-label">{{ $t('sysAdmin.credentialDialog.jsonBody') }}</div>
                    <div class="template-editor">
                      <el-input
                        :ref="(element) => setTemplateInputRef(`${editor.kind}:bodyText`, element)"
                        v-model="editor.request.bodyText"
                        type="textarea"
                        :rows="5"
                        :placeholder="editor.bodyPlaceholder"
                      />
                      <el-dropdown
                        trigger="click"
                        @command="
                          (variable) =>
                            insertTemplateVariable(`${editor.kind}:bodyText`, variable)
                        "
                      >
                        <el-button plain>{{ $t('sysAdmin.credentialDialog.insertVariable') }}</el-button>
                        <template #dropdown>
                          <el-dropdown-menu>
                            <el-dropdown-item
                              v-for="variable in templateVariables"
                              :key="variable.value"
                              :command="variable.value"
                            >
                              <code>{{ variable.value }}</code
                              >（{{ variable.label }}）
                            </el-dropdown-item>
                          </el-dropdown-menu>
                        </template>
                      </el-dropdown>
                    </div>
                  </div>

                  <div v-if="editor.request.bodyKind === 'form'" class="template-block">
                    <div class="template-label">{{ $t('sysAdmin.credentialDialog.formBody') }}</div>
                    <div class="template-editor">
                      <el-input
                        :ref="(element) => setTemplateInputRef(`${editor.kind}:dataText`, element)"
                        v-model="editor.request.dataText"
                        type="textarea"
                        :rows="4"
                        :placeholder="$t('sysAdmin.credentialDialog.formBodyPlaceholder')"
                      />
                      <el-dropdown
                        trigger="click"
                        @command="
                          (variable) =>
                            insertTemplateVariable(`${editor.kind}:dataText`, variable)
                        "
                      >
                        <el-button plain>{{ $t('sysAdmin.credentialDialog.insertVariable') }}</el-button>
                        <template #dropdown>
                          <el-dropdown-menu>
                            <el-dropdown-item
                              v-for="variable in templateVariables"
                              :key="variable.value"
                              :command="variable.value"
                            >
                              <code>{{ variable.value }}</code
                              >（{{ variable.label }}）
                            </el-dropdown-item>
                          </el-dropdown-menu>
                        </template>
                      </el-dropdown>
                    </div>
                  </div>
                </div>

                <div v-show="requestTabs[editor.kind] === 'assertions'" class="request-panel">
                  <div class="panel-tip">
                    {{ $t('sysAdmin.credentialDialog.assertionsTip') }}
                  </div>
                  <div
                    v-for="(item, index) in editor.request.assertions"
                    :key="`assertion-${index}`"
                    class="assertion-card-row"
                  >
                    <el-input
                      v-model="item.source"
                      :placeholder="$t('sysAdmin.credentialDialog.assertionSourcePlaceholder')"
                    />
                    <el-select v-model="item.operator" :placeholder="$t('sysAdmin.credentialSteps.conditionOperator')">
                      <el-option
                        v-for="operator in assertionOperators"
                        :key="operator.value"
                        :label="operator.label"
                        :value="operator.value"
                      />
                    </el-select>
                    <el-input
                      v-model="item.expectedText"
                      :disabled="['exists', 'not_empty'].includes(item.operator)"
                      :placeholder="$t('sysAdmin.credentialSteps.expectedPlaceholder')"
                    />
                    <el-input v-model="item.message" :placeholder="$t('sysAdmin.credentialSteps.failMessagePlaceholder')" />
                    <el-button
                      :icon="Delete"
                      text
                      type="danger"
                      @click="editor.request.assertions.splice(index, 1)"
                      >{{ $t('sysAdmin.common.delete') }}</el-button
                    >
                  </div>
                  <el-button
                    :icon="Plus"
                    plain
                    @click="editor.request.assertions.push(emptyAssertion())"
                    >{{ $t('sysAdmin.credentialDialog.addSuccessAssertion') }}</el-button
                  >
                </div>

                <div v-show="requestTabs[editor.kind] === 'mappings'" class="request-panel">
                  <div class="panel-tip">
                    {{ $t('sysAdmin.credentialDialog.mappingsTip') }}
                  </div>
                  <div
                    v-for="(item, index) in editor.request.mappings"
                    :key="index"
                    class="mapping-card-row"
                  >
                    <div>
                      <el-input
                        v-model="item.target"
                        :placeholder="$t('sysAdmin.credentialDialog.mappingTargetPlaceholder')"
                      />
                      <el-tag
                        v-if="item.target.trim() === 'header.cookie'"
                        type="danger"
                        size="small"
                        >{{ $t('sysAdmin.credentialDialog.overwriteCookieTag') }}</el-tag
                      >
                    </div>
                    <el-input
                      v-model="item.source"
                      :placeholder="$t('sysAdmin.credentialDialog.mappingSourcePlaceholder')"
                    />
                    <el-button
                      :icon="Delete"
                      text
                      type="danger"
                      @click="editor.request.mappings.splice(index, 1)"
                      >{{ $t('sysAdmin.common.delete') }}</el-button
                    >
                  </div>
                  <el-button
                    :icon="Plus"
                    plain
                    @click="editor.request.mappings.push({ target: '', source: '' })"
                    >{{ $t('sysAdmin.credentialDialog.addMapping') }}</el-button
                  >
                </div>

                <div class="request-advanced">
                  <button
                    type="button"
                    @click="
                      requestAdvancedVisible[editor.kind] = !requestAdvancedVisible[editor.kind]
                    "
                  >
                    <span>{{ $t('sysAdmin.credentialDialog.advancedHelp') }}</span>
                    <span>{{ requestAdvancedVisible[editor.kind] ? $t('sysAdmin.credentialDialog.collapse') : $t('sysAdmin.credentialDialog.expand') }}</span>
                  </button>
                  <div v-show="requestAdvancedVisible[editor.kind]" class="request-advanced-body">
                    <p>
                      {{ $t('sysAdmin.credentialDialog.credentialVariables') }}<code>${secret.username}</code>、<code>${secret.password}</code>、<code>${secret.otp}</code>、<code>${secret.token}</code>、<code>${secret.cookie}</code>。
                    </p>
                    <p>
                      {{ $t('sysAdmin.credentialDialog.setCookieHelpPrefix') }} <code>cookie:xxx</code> {{ $t('sysAdmin.credentialDialog.setCookieHelpOr') }}
                      <code>header:set-cookie[n]</code> {{ $t('sysAdmin.credentialDialog.setCookieHelpSuffix') }}
                    </p>
                  </div>
                </div>
              </div>
            </div>
          </template>

          <div v-else class="empty-request">
            <div class="empty-request-icon">✓</div>
            <b>{{ $t('sysAdmin.credentialDialog.noHttpRequestTitle') }}</b>
            <p>{{ $t('sysAdmin.credentialDialog.noHttpRequestDesc') }}</p>
          </div>
        </section>

        <!-- 4. 生命周期 -->
        <section v-show="activeSection === 'lifecycle'" class="editor-section">
          <div class="section-heading">
            <div>
              <h3>{{ $t('sysAdmin.credentialDialog.sectionLifecycle') }}</h3>
              <p>{{ $t('sysAdmin.credentialDialog.sectionLifecycleDesc') }}</p>
            </div>
          </div>

          <el-form :model="form" label-position="top" class="clean-form">
            <div class="summary-card">
              <div class="summary-label">{{ $t('sysAdmin.credentialDialog.currentStrategy') }}</div>
              <div class="summary-title">{{ lifecycleStrategy.label }}</div>
              <div class="summary-desc">{{ lifecycleStrategy.desc }}</div>
            </div>

            <div class="field-card">
              <div class="two-col">
                <el-form-item :label="$t('sysAdmin.credentialDialog.autoMaintain')">
                  <div class="switch-line">
                    <el-switch v-model="form.autoRefreshEnabled" :disabled="!supportsAutoRefresh" />
                    <span>{{
                      supportsAutoRefresh ? $t('sysAdmin.credentialDialog.autoMaintainOn') : $t('sysAdmin.credentialDialog.autoMaintainUnsupported')
                    }}</span>
                  </div>
                </el-form-item>
                <el-form-item v-if="form.autoRefreshEnabled" :label="$t('sysAdmin.credentialDialog.refreshInterval')">
                  <div class="number-line">
                    <el-input-number v-model="form.refreshIntervalSec" :min="60" />
                    <span>{{ $t('sysAdmin.credentialDialog.secondsUnit') }}</span>
                  </div>
                </el-form-item>
              </div>
            </div>

            <div v-if="isBrowserRefreshMode && form.autoRefreshEnabled" class="field-card">
              <div class="two-col">
                <el-form-item :label="$t('sysAdmin.credentialDialog.browserRefreshMode')">
                  <el-select v-model="form.authConfig.refreshExecutionMode" style="width: 100%">
                    <el-option
                      v-for="item in refreshExecutionModes"
                      :key="item.value"
                      :label="item.label"
                      :value="item.value"
                    />
                  </el-select>
                </el-form-item>
                <el-form-item :label="$t('sysAdmin.credentialDialog.browserStartUrl')">
                  <el-input
                    v-model="form.authConfig.browserStartUrl"
                    :placeholder="$t('sysAdmin.credentialDialog.browserStartUrlPlaceholder')"
                  />
                </el-form-item>
              </div>
              <el-form-item :label="$t('sysAdmin.credentialDialog.probeUrls')">
                <el-input
                  v-model="refreshProbeUrlsText"
                  type="textarea"
                  :rows="2"
                  :placeholder="$t('sysAdmin.credentialDialog.probeUrlsPlaceholder')"
                />
              </el-form-item>
              <el-form-item :label="$t('sysAdmin.credentialDialog.probeAssertions')">
                <div class="probe-assertion-block">
                  <div class="panel-tip">
                    {{ $t('sysAdmin.credentialDialog.probeAssertionsTip') }}
                  </div>
                  <div
                    v-for="(item, index) in probeAssertions"
                    :key="`probe-assertion-${index}`"
                    class="assertion-card-row"
                  >
                    <el-input
                      v-model="item.source"
                      :placeholder="$t('sysAdmin.credentialDialog.probeSourcePlaceholder')"
                    />
                    <el-select v-model="item.operator" :placeholder="$t('sysAdmin.credentialSteps.conditionOperator')">
                      <el-option
                        v-for="operator in assertionOperators"
                        :key="operator.value"
                        :label="operator.label"
                        :value="operator.value"
                      />
                    </el-select>
                    <el-input
                      v-model="item.expectedText"
                      :disabled="['exists', 'not_empty'].includes(item.operator)"
                      :placeholder="$t('sysAdmin.credentialSteps.expectedPlaceholder')"
                    />
                    <el-input v-model="item.message" :placeholder="$t('sysAdmin.credentialSteps.failMessagePlaceholder')" />
                    <el-button
                      :icon="Delete"
                      text
                      type="danger"
                      @click="probeAssertions.splice(index, 1)"
                      >{{ $t('sysAdmin.common.delete') }}</el-button
                    >
                  </div>
                  <el-button
                    :icon="Plus"
                    plain
                    @click="probeAssertions.push(emptyAssertion())"
                    >{{ $t('sysAdmin.credentialDialog.addProbeAssertion') }}</el-button
                  >
                </div>
              </el-form-item>
            </div>

            <div class="field-card">
              <div class="two-col">
                <el-form-item :label="$t('sysAdmin.credential.sharingMode')">
                  <el-select v-model="form.sharingMode" style="width: 100%">
                    <el-option
                      v-for="item in sharingModes"
                      :key="item.value"
                      :label="item.label"
                      :value="item.value"
                    />
                  </el-select>
                </el-form-item>
                <el-form-item :label="$t('sysAdmin.credentialDialog.expireTime')">
                  <el-date-picker
                    v-model="form.expireTime"
                    type="datetime"
                    :placeholder="$t('sysAdmin.credentialDialog.expireTimePlaceholder')"
                    value-format="YYYY-MM-DD HH:mm:ss"
                    style="width: 100%"
                  />
                </el-form-item>
              </div>
              <el-form-item :label="$t('sysAdmin.credential.allowedHosts')">
                <el-input
                  v-model="targetHostsText"
                  :placeholder="$t('sysAdmin.credentialDialog.allowedHostsPlaceholder')"
                />
              </el-form-item>
            </div>

            <div class="advanced-card">
              <button
                type="button"
                class="advanced-head"
                @click="advancedVisible.lifecycle = !advancedVisible.lifecycle"
              >
                <span>
                  <b>{{ $t('sysAdmin.credentialDialog.otherSettings') }}</b>
                  <small>{{ $t('sysAdmin.credentialDialog.otherSettingsDesc') }}</small>
                </span>
                <span class="advanced-toggle">{{
                  advancedVisible.lifecycle ? $t('sysAdmin.credentialDialog.collapse') : $t('sysAdmin.credentialDialog.expand')
                }}</span>
              </button>
              <div v-show="advancedVisible.lifecycle" class="advanced-body">
                <el-form-item :label="$t('sysAdmin.common.enabled')">
                  <el-switch v-model="form.enabled" />
                </el-form-item>
                <el-form-item :label="$t('sysAdmin.common.remark')">
                  <el-input
                    v-model="form.remark"
                    type="textarea"
                    :rows="3"
                    :placeholder="$t('sysAdmin.credentialDialog.remarkPlaceholder')"
                  />
                </el-form-item>
              </div>
            </div>
          </el-form>
        </section>
      </div>

      <!-- 最近刷新记录：编辑已保存凭证时展示操作审计（手动/自动刷新、回写、版本冲突等） -->
      <el-collapse v-if="form.credentialId && refreshLogs.length" v-model="refreshLogsOpen" class="refresh-logs">
        <el-collapse-item name="logs" :title="$t('sysAdmin.credentialDialog.recentLogs', { n: refreshLogs.length })">
          <div v-for="log in refreshLogs" :key="log.operationId" class="refresh-log-row">
            <span class="refresh-log-time">{{ formatLogTime(log.createTime) }}</span>
            <el-tag size="small" :type="log.status === 'success' ? 'success' : log.status === 'conflict' ? 'warning' : 'danger'">
              {{ log.operationType === 'refresh' ? $t('sysAdmin.credentialDialog.logRefresh') : log.operationType === 'writeback' ? $t('sysAdmin.credentialDialog.logWriteback') : log.operationType }}
            </el-tag>
            <span class="refresh-log-message" :class="{ failed: log.status === 'failed' }">{{ log.message || '-' }}</span>
            <span class="refresh-log-operator">{{ log.operator || '-' }}</span>
          </div>
        </el-collapse-item>
      </el-collapse>

      <div class="editor-footer">
        <div class="footer-left">
          <el-tag
            v-if="form.authMode === 'http_login' && chainEnabled.login"
            type="success"
            size="small"
            >{{ $t('sysAdmin.credentialDialog.loginChainOn') }}</el-tag
          >
          <el-tag
            v-if="form.authMode === 'http_refresh' && chainEnabled.refresh"
            type="success"
            size="small"
            >{{ $t('sysAdmin.credentialDialog.refreshChainOn') }}</el-tag
          >
          <span class="footer-summary">{{ credentialResultSummary }}</span>
        </div>
        <div class="footer-actions">
          <el-button @click="visible = false">{{ $t('sysAdmin.common.cancel') }}</el-button>
          <el-button
            v-if="
              form.credentialId &&
              isHttpMode &&
              ((form.authMode === 'http_login' && chainEnabled.login) ||
                (form.authMode === 'http_refresh' && chainEnabled.refresh))
            "
            plain
            :loading="flowTesting"
            @click="testAuthFlow(form.authMode === 'http_login' ? 'login' : 'refresh')"
            >{{ $t('sysAdmin.credentialDialog.testAuthFlow') }}</el-button
          >
          <el-button type="primary" :loading="saving" @click="save">{{ $t('sysAdmin.common.save') }}</el-button>
        </div>
      </div>

      <!-- 流程测试结果 -->
      <el-dialog v-model="flowTestVisible" :title="$t('sysAdmin.credentialDialog.flowTestResultTitle')" width="680px" append-to-body>
        <template v-if="flowTestResult">
          <el-alert type="success" :closable="false" show-icon :title="flowTestResult.message" />
          <div class="test-timeline">
            <div v-for="row in flowTestResult.steps || []" :key="row.index" class="test-step">
              <span class="test-step-no">{{ row.index }}</span>
              <div class="test-step-main">
                <b>{{ row.name }}</b>
                <span v-if="row.skipped">{{ $t('sysAdmin.credentialDialog.stepSkipped', { reason: row.skipReason }) }}</span>
                <span v-else>HTTP {{ row.status }} · {{ row.elapsedMs }}ms</span>
                <small v-if="row.outputs && row.outputs.length"
                  >{{ row.persistOutputs ? $t('sysAdmin.credentialDialog.outputWriteback') : $t('sysAdmin.credentialDialog.outputPlain') }}：{{ row.outputs.join('、') }}</small
                >
              </div>
            </div>
          </div>
          <div
            v-if="flowTestResult.updatedFields && flowTestResult.updatedFields.length"
            class="test-fields"
          >
            {{ $t('sysAdmin.credentialDialog.willUpdateFields', { fields: flowTestResult.updatedFields.join('、') }) }}
          </div>
        </template>
        <template #footer>
          <el-button @click="flowTestVisible = false">{{ $t('sysAdmin.common.close') }}</el-button>
        </template>
      </el-dialog>
    </div>
  </el-dialog>
</template>

<script setup>
  import { Delete, Plus } from '@element-plus/icons-vue';
  import {
    addCredential,
    getCredentialSecret,
    listCredentialOperationLogs,
    testCredentialAuthFlow,
    updateCredential,
  } from '@/api/system/credential';
  import CredentialStepsEditor from './CredentialStepsEditor.vue';
  import { useI18n } from 'vue-i18n';

  const { t } = useI18n();
  const emit = defineEmits(['saved']);
  const { proxy } = getCurrentInstance();
  const visible = ref(false);
  const saving = ref(false);
  const storageStateText = ref('');
  const advancedSecretText = ref('');
  const targetHostsText = ref('');
  /* 浏览器刷新探活 URL 文本（逗号分隔），保存时拆分为数组。 */
  const refreshProbeUrlsText = ref('');
  /* 探活有效性断言行（编辑模型）：与 HTTP 刷新成功断言同构，保存时转为 refreshProbeAssertions。 */
  const probeAssertions = reactive([]);
  /* 最近刷新记录（操作审计）：编辑已保存凭证时加载，弹窗底部折叠区展示。 */
  const refreshLogs = ref([]);
  const refreshLogsOpen = ref(false);
  const advancedPanels = ref([]);
  const additionalAuthLoaded = ref(false);
  const preservedSecretKeys = ref(new Set());
  /* 编辑打开时已保存 secret 的字段快照：输入框被清空的字段会在保存时显式传空串，由后端从旧密文中删除。 */
  const savedSecretKeys = ref(new Set());
  const requestTemplateInputRefs = {};
  const sensitive = reactive({
    cookie: '',
    headerName: '',
    headerValue: '',
    valuePrefix: 'Bearer ',
    token: '',
    username: '',
    password: '',
    otpSecret: '',
  });
  const requestMethods = ['GET', 'POST', 'PUT', 'PATCH'];
  // 凭证类型选项（label 为展示文案走 i18n，value 保持原样）
  const credentialTypes = computed(() => [
    { value: 'browser_storage', label: t('sysAdmin.credential.typeBrowserStorage') },
    { value: 'http_cookie', label: t('sysAdmin.credential.typeHttpCookie') },
    { value: 'http_token', label: t('sysAdmin.credential.typeHttpToken') },
    { value: 'http_api_key', label: t('sysAdmin.credential.typeApiKey') },
    { value: 'http_header', label: t('sysAdmin.credential.typeHttpHeader') },
    { value: 'basic_auth', label: t('sysAdmin.credential.typeBasicAuth') },
  ]);
  const authModes = computed(() => [
    {
      value: 'manual',
      label: t('sysAdmin.credentialDialog.modeManualLabel'),
      title: t('sysAdmin.credential.modeManual'),
      desc: t('sysAdmin.credentialDialog.modeManualDesc'),
    },
    {
      value: 'http_login',
      label: t('sysAdmin.credentialDialog.modeHttpLoginLabel'),
      title: t('sysAdmin.credential.modeHttpLogin'),
      desc: t('sysAdmin.credentialDialog.modeHttpLoginDesc'),
    },
    {
      value: 'http_refresh',
      label: t('sysAdmin.credentialDialog.modeHttpRefreshLabel'),
      title: t('sysAdmin.credential.modeHttpRefresh'),
      desc: t('sysAdmin.credentialDialog.modeHttpRefreshDesc'),
    },
    {
      value: 'browser_login',
      label: t('sysAdmin.credentialDialog.modeBrowserLoginLabel'),
      title: t('sysAdmin.credential.modeBrowserLogin'),
      desc: t('sysAdmin.credentialDialog.modeBrowserLoginDesc'),
    },
    {
      value: 'browser_refresh',
      label: t('sysAdmin.credential.modeBrowserRefresh'),
      title: t('sysAdmin.credential.modeBrowserRefresh'),
      desc: t('sysAdmin.credentialDialog.modeBrowserRefreshDesc'),
    },
  ]);
  const otpTypes = computed(() => [
    { value: 'none', label: t('sysAdmin.credentialDialog.otpNone') },
    { value: 'totp', label: t('sysAdmin.credentialDialog.otpTotp') },
    { value: 'sms', label: t('sysAdmin.credentialDialog.otpSms') },
    { value: 'email', label: t('sysAdmin.credentialDialog.otpEmail') },
    { value: 'manual', label: t('sysAdmin.credentialDialog.otpManual') },
  ]);
  const sharingModes = computed(() => [
    { value: 'shared_read', label: t('sysAdmin.credential.shareSharedRead') },
    { value: 'exclusive_refresh', label: t('sysAdmin.credentialDialog.shareExclusiveRefresh') },
    { value: 'exclusive_use', label: t('sysAdmin.credentialDialog.shareExclusiveUse') },
  ]);
  const assertionOperators = computed(() => [
    { value: 'equals', label: t('sysAdmin.credentialSteps.opEquals') },
    { value: 'not_equals', label: t('sysAdmin.credentialSteps.opNotEquals') },
    { value: 'exists', label: t('sysAdmin.credentialSteps.opExists') },
    { value: 'not_empty', label: t('sysAdmin.credentialSteps.opNotEmpty') },
    { value: 'contains', label: t('sysAdmin.credentialSteps.opContains') },
    { value: 'in', label: t('sysAdmin.credentialSteps.opIn') },
  ]);
  const additionalHeaders = reactive([]);
  const additionalCookies = reactive([]);
  const emptyAssertion = () => ({ source: '', operator: 'equals', expectedText: '', message: '' });
  const emptyRequest = () => ({
    url: '',
    method: 'POST',
    headersText: '{}',
    queryText: '{}',
    bodyText: '{}',
    dataText: '{}',
    // 请求体类型：json / form / none，仅控制编辑器显示与保存时清空另一端，后端渲染结构不变。
    bodyKind: 'json',
    mappings: [],
    assertions: [],
  });
  const loginRequest = reactive(emptyRequest());
  const refreshRequest = reactive(emptyRequest());
  /* 多步认证链：按接口段（login/refresh）独立开关；开启后由步骤编辑器替代单接口配置。 */
  const chainEnabled = reactive({ login: false, refresh: false });
  const stepsEditorRefs = {};
  const flowTesting = ref(false);
  const flowTestOtpCode = ref('');
  const flowTestVisible = ref(false);
  const flowTestResult = ref(null);

  // UI-only state：不改变后端数据结构，仅控制新的分区/标签交互。
  const activeSection = ref('basic');
  const requestTabs = reactive({ login: 'request', refresh: 'request' });
  const advancedVisible = reactive({ basic: false, lifecycle: false });
  const requestAdvancedVisible = reactive({ login: false, refresh: false });

  function setSection(section) {
    activeSection.value = section;
  }

  function setRequestTab(kind, tab) {
    requestTabs[kind] = tab;
  }

  function resetUiState() {
    activeSection.value = 'basic';
    requestTabs.login = 'request';
    requestTabs.refresh = 'request';
    requestAdvancedVisible.login = false;
    requestAdvancedVisible.refresh = false;
    advancedVisible.basic = false;
    advancedVisible.lifecycle = false;
  }

  function setStepsEditorRef(kind, element) {
    if (element) stepsEditorRefs[kind] = element;
    else delete stepsEditorRefs[kind];
  }

  /** 测试多步认证链：真实执行各步骤并展示逐步明细，测试过程不写回凭证。 */
  async function testAuthFlow(kind) {
    try {
      flowTesting.value = true;
      const response = await testCredentialAuthFlow(form.credentialId, {
        flowType: kind,
        otpCode: flowTestOtpCode.value || null,
      });
      flowTestResult.value = response?.data || null;
      flowTestVisible.value = true;
    } catch (error) {
      proxy.$modal.msgError(error?.message || t('sysAdmin.credentialDialog.flowTestFailed'));
    } finally {
      flowTesting.value = false;
    }
  }
  const emptyForm = () => ({
    credentialId: '',
    revision: 0,
    credentialName: '',
    credentialType: 'http_cookie',
    authMode: 'manual',
    enabled: true,
    autoRefreshEnabled: false,
    refreshIntervalSec: 0,
    sharingMode: 'shared_read',
    expireTime: '',
    authConfig: {
      otpType: 'none',
      targetHostPatterns: [],
      refreshExecutionMode: 'auto',
      refreshProbeUrls: [],
      browserStartUrl: '',
    },
    remark: '',
  });
  const form = reactive(emptyForm());
  const isHttpMode = computed(() => ['http_login', 'http_refresh'].includes(form.authMode));
  const supportsAutoRefresh = computed(() =>
    ['http_login', 'http_refresh', 'browser_refresh'].includes(form.authMode)
  );
  const isBrowserRefreshMode = computed(() => form.authMode === 'browser_refresh');
  /* 浏览器刷新执行形态：probe=有头纯请求（秒级、不加载页面）；page=完整页面会话；auto=先纯请求失败后页面兜底。 */
  const refreshExecutionModes = computed(() => [
    { value: 'auto', label: t('sysAdmin.credentialDialog.refreshModeAuto') },
    { value: 'probe', label: t('sysAdmin.credentialDialog.refreshModeProbe') },
    { value: 'page', label: t('sysAdmin.credentialDialog.refreshModePage') },
  ]);
  /* 生命周期策略：由"获取方式 + 是否自动维护"共同决定，向用户解释当前组合的实际行为。 */
  const lifecycleStrategy = computed(() => {
    if (!supportsAutoRefresh.value)
      return {
        label: t('sysAdmin.credentialDialog.strategyManual'),
        desc: t('sysAdmin.credentialDialog.strategyManualDesc'),
      };
    if (!form.autoRefreshEnabled)
      return {
        label: t('sysAdmin.credentialDialog.strategyManualOnly'),
        desc: t('sysAdmin.credentialDialog.strategyManualOnlyDesc'),
      };
    if (form.authMode === 'http_login')
      return {
        label: t('sysAdmin.credentialDialog.strategyScheduledLogin'),
        desc: t('sysAdmin.credentialDialog.strategyScheduledLoginDesc', { n: form.refreshIntervalSec || 0 }),
      };
    if (form.authMode === 'browser_refresh')
      return {
        label: t('sysAdmin.credentialDialog.strategyScheduledBrowser'),
        desc: t('sysAdmin.credentialDialog.strategyScheduledBrowserDesc', { n: form.refreshIntervalSec || 0 }),
      };
    return {
      label: t('sysAdmin.credentialDialog.refreshFirstLoginFallback'),
      desc: t('sysAdmin.credentialDialog.strategyRefreshFirstDesc', {
        refreshChain: chainEnabled.refresh ? t('sysAdmin.credentialDialog.chainWord') : '',
        loginChain: chainEnabled.login ? t('sysAdmin.credentialDialog.chainWord') : ''
      }),
    };
  });
  /* 凭证结果摘要：告诉用户认证成功后系统实际保存哪些内容。 */
  const credentialResultSummary = computed(() => {
    if (form.authMode === 'http_login') {
      if (chainEnabled.login) return t('sysAdmin.credentialDialog.summaryChainSave');
      const targets = loginRequest.mappings
        .filter((item) => item.target.trim())
        .map((item) => item.target.trim());
      return targets.length ? targets.join('、') : t('sysAdmin.credentialDialog.summaryNoMappingLogin');
    }
    if (form.authMode === 'http_refresh') {
      if (chainEnabled.refresh) return t('sysAdmin.credentialDialog.summaryChainSaveRefresh');
      const targets = refreshRequest.mappings
        .filter((item) => item.target.trim())
        .map((item) => item.target.trim());
      return targets.length ? targets.join('、') : t('sysAdmin.credentialDialog.summaryNoMappingRefresh');
    }
    if (form.credentialType === 'browser_storage')
      return t('sysAdmin.credentialDialog.summaryStorageState');
    return t('sysAdmin.credentialDialog.summaryManualFields');
  });
  // HTTP 登录与 HTTP 刷新都需要账号/OTP 配置：http_login 供主登录接口，http_refresh 供兜底登录。
  const showLoginConfig = computed(() => isHttpMode.value);
  /* 账号卡片文案按模式区分，明确这些变量供哪个接口使用。 */
  const loginAccountHint = computed(() =>
    form.authMode === 'http_refresh'
      ? t('sysAdmin.credentialDialog.loginHintRefresh')
      : t('sysAdmin.credentialDialog.loginHintLogin')
  );
  // HTTP 登录和 HTTP 刷新都复用同一组请求编辑器；http_refresh 会同时展示刷新接口和兜底登录接口。
  const requestEditors = computed(() => {
    if (form.authMode === 'http_login') {
      return [
        {
          kind: 'login',
          label: t('sysAdmin.credentialDialog.editorLogin'),
          bodyPlaceholder: '{"username":"${secret.username}","password":"${secret.password}"}',
          request: loginRequest,
        },
      ];
    }
    if (form.authMode === 'http_refresh') {
      return [
        {
          kind: 'refresh',
          label: t('sysAdmin.credentialDialog.editorRefresh'),
          bodyPlaceholder: t('sysAdmin.credentialDialog.editorRefreshBodyPlaceholder'),
          request: refreshRequest,
        },
        {
          kind: 'login',
          label: t('sysAdmin.credentialDialog.editorFallbackLogin'),
          bodyPlaceholder: '{"username":"${secret.username}","password":"${secret.password}"}',
          request: loginRequest,
        },
      ];
    }
    return [];
  });
  const hasCookieHeaderPrimary = computed(
    () =>
      ['http_header', 'http_api_key'].includes(form.credentialType) &&
      sensitive.headerName.trim().toLowerCase() === 'cookie'
  );
  const templateVariables = computed(() => [
    { value: '${secret.username}', label: t('sysAdmin.credentialDialog.varUsername') },
    { value: '${secret.password}', label: t('sysAdmin.credentialDialog.varPassword') },
    { value: '${secret.otp}', label: t('sysAdmin.credentialDialog.varOtp') },
    { value: '${secret.token}', label: t('sysAdmin.credentialDialog.varToken') },
    { value: '${secret.cookie}', label: t('sysAdmin.credentialDialog.varCookie') },
    { value: '${secret.headerValue}', label: t('sysAdmin.credentialDialog.varHeaderValue'), advanced: true },
  ]);
  const templateVariableNamePattern = /^[A-Za-z_][A-Za-z0-9_]*$/;

  watch([() => form.authMode, () => form.authConfig.otpType], ([mode]) => {
    if (mode === 'http_login' || mode === 'http_refresh') ensureLoginRequestDefaults();
    if (!supportsAutoRefresh.value) form.autoRefreshEnabled = false;
  });
  function jsonText(value) {
    return JSON.stringify(value || {}, null, 2);
  }
  function jsonValueText(value) {
    return value === undefined ? '' : JSON.stringify(value);
  }
  function restoreRedacted(value) {
    if (Array.isArray(value)) return value.map(restoreRedacted);
    if (!value || typeof value !== 'object') return value;
    return Object.fromEntries(
      Object.entries(value).map(([key, item]) => [
        key,
        item === '******' ? `\${secret.${key}}` : restoreRedacted(item),
      ])
    );
  }
  function mappingRows(mapping) {
    return Object.entries(mapping || {}).map(([target, source]) => ({ target, source }));
  }
  function assertionRows(assertions) {
    return (assertions || []).map((item) => ({
      source: item?.source || '',
      operator: item?.operator || 'equals',
      expectedText: jsonValueText(item?.expected),
      message: item?.message || '',
    }));
  }
  function replaceRows(target, rows) {
    target.splice(0, target.length, ...rows);
  }
  function keyValueRows(value) {
    return value && typeof value === 'object' && !Array.isArray(value)
      ? Object.entries(value).map(([name, item]) => ({ name, value: String(item) }))
      : [];
  }
  function resetRequest(target, config, prefix) {
    const template = restoreRedacted(config?.[`${prefix}RequestTemplate`] || {});
    Object.assign(target, emptyRequest(), {
      url: config?.[`${prefix}Url`] || '',
      method: config?.[`${prefix}Method`] || config?.requestMethod || 'POST',
      headersText: jsonText(template.headers),
      queryText: jsonText(template.query || template.params),
      bodyText: jsonText(template.body),
      dataText: jsonText(template.data),
      // 请求体类型按已保存模板推断：表单数据优先（后端渲染 data 优先于 body），无请求体则 none。
      bodyKind: inferBodyKind(template),
      mappings: mappingRows(config?.[`${prefix}ResponseMapping`] || config?.responseMapping),
      assertions: assertionRows(config?.[`${prefix}SuccessAssertions`]),
    });
  }
  /** 按模板内容推断请求体类型；后端渲染 data 优先于 body，故表单有值即视为 form。 */
  function inferBodyKind(template) {
    const data = template?.data;
    const body = template?.body;
    if (data && typeof data === 'object' && !Array.isArray(data) && Object.keys(data).length) return 'form';
    if (body && typeof body === 'object' && !Array.isArray(body) && Object.keys(body).length) return 'json';
    if (typeof body === 'string' && body.trim()) return 'json';
    return 'none';
  }

  /** 将解密后的 secret 字典回填到表单敏感字段，编辑时用于回显。 */
  function populateFromSecret(secret) {
    if (!secret || typeof secret !== 'object' || !Object.keys(secret).length) return;
    savedSecretKeys.value = new Set(Object.keys(secret));
    if (secret.cookie != null) sensitive.cookie = String(secret.cookie);
    if (secret.headerName != null) sensitive.headerName = String(secret.headerName);
    if (secret.headerValue != null) sensitive.headerValue = String(secret.headerValue);
    if (secret.valuePrefix != null) sensitive.valuePrefix = String(secret.valuePrefix);
    if (secret.token != null) sensitive.token = String(secret.token);
    if (secret.username != null) sensitive.username = String(secret.username);
    if (secret.password != null) sensitive.password = String(secret.password);
    if (secret.otpSecret != null) sensitive.otpSecret = String(secret.otpSecret);
    replaceRows(additionalHeaders, keyValueRows(secret.headers));
    replaceRows(additionalCookies, keyValueRows(secret.cookies));
    preservedSecretKeys.value = new Set(Object.keys(secret));
    additionalAuthLoaded.value = true;
    if (secret.storageState != null)
      storageStateText.value = JSON.stringify(secret.storageState, null, 2);
    const standardKeys = [
      'cookie',
      'cookies',
      'headerName',
      'headerValue',
      'valuePrefix',
      'token',
      'username',
      'password',
      'otpSecret',
      'storageState',
      'headers',
    ];
    const extra = {};
    for (const [key, value] of Object.entries(secret)) {
      if (!standardKeys.includes(key)) extra[key] = value;
    }
    if (Object.keys(extra).length) advancedSecretText.value = JSON.stringify(extra, null, 2);
    if (additionalHeaders.length || additionalCookies.length || advancedSecretText.value.trim())
      advancedPanels.value = ['additional-auth'];
  }
  function ensureLoginRequestDefaults() {
    /* 默认登录模板仅在新增凭证时自动注入；编辑已有凭证时尊重用户已保存的内容，避免清空后被再次填回。 */
    if (!form.credentialId && loginRequest.bodyText.trim() === '{}') {
      loginRequest.bodyText = jsonText({
        username: '${secret.username}',
        password: '${secret.password}',
      });
    }
    if (form.authConfig.otpType !== 'totp') return;
    try {
      const body = parseObject(loginRequest.bodyText, t('sysAdmin.credentialDialog.labelJsonBody'));
      if (!Object.values(body).includes('${secret.otp}'))
        loginRequest.bodyText = jsonText({ ...body, otp: '${secret.otp}' });
    } catch (_) {
      /* 用户正在编辑 JSON 时不覆盖输入。 */
    }
  }
  /** 将登录接口的 JSON 请求体恢复为默认的账号密码占位模板，由用户显式触发。 */
  function restoreLoginBodyTemplate() {
    loginRequest.bodyText = jsonText({
      username: '${secret.username}',
      password: '${secret.password}',
    });
  }
  /** 刷新记录时间格式化：ISO 字符串转 yyyy-MM-dd HH:mm:ss。 */
  function formatLogTime(value) {
    if (!value) return '-';
    return String(value).replace('T', ' ').slice(0, 19);
  }
  function open(row) {
    resetUiState();
    Object.assign(form, emptyForm(), row || {}, {
      authConfig: { ...emptyForm().authConfig, ...(row?.authConfig || {}) },
    });
    Object.keys(sensitive).forEach((key) => {
      sensitive[key] = key === 'valuePrefix' ? 'Bearer ' : '';
    });
    storageStateText.value = '';
    advancedSecretText.value = '';
    additionalAuthLoaded.value = false;
    preservedSecretKeys.value = new Set();
    savedSecretKeys.value = new Set();
    advancedPanels.value = [];
    replaceRows(additionalHeaders, []);
    replaceRows(additionalCookies, []);
    targetHostsText.value = (form.authConfig.targetHostPatterns || []).join(', ');
    refreshProbeUrlsText.value = (form.authConfig.refreshProbeUrls || []).join(', ');
    /* 探活断言回填：后端存的是 {source, operator, expected, message}，编辑模型带 expectedText。 */
    replaceRows(
      probeAssertions,
      (form.authConfig.refreshProbeAssertions || []).map((item) => ({
        source: item?.source || '',
        operator: item?.operator || 'equals',
        expectedText:
          item?.expected === undefined || item?.expected === null ? '' : JSON.stringify(item.expected),
        message: item?.message || '',
      })),
    );
    if (!form.authConfig.refreshExecutionMode) form.authConfig.refreshExecutionMode = 'auto';
    resetRequest(loginRequest, form.authConfig, 'login');
    resetRequest(refreshRequest, form.authConfig, 'refresh');
    /* 多步认证链状态与步骤内容回填：已保存过步骤才默认开启，避免误导单接口用户。
       loginSteps 在 http_login 模式是主登录链，在 http_refresh 模式是兜底登录链，两种模式都回填。 */
    const savedLoginSteps = form.authConfig.loginSteps || [];
    const savedRefreshSteps = form.authConfig.refreshSteps || [];
    chainEnabled.login =
      ['http_login', 'http_refresh'].includes(form.authMode) && savedLoginSteps.length > 0;
    chainEnabled.refresh = form.authMode === 'http_refresh' && savedRefreshSteps.length > 0;
    flowTestOtpCode.value = '';
    flowTestResult.value = null;
    if (form.authMode === 'http_login' || form.authMode === 'http_refresh')
      ensureLoginRequestDefaults();
    nextTick(() => {
      if (stepsEditorRefs.login) stepsEditorRefs.login.loadSteps(chainEnabled.login ? savedLoginSteps : []);
      if (stepsEditorRefs.refresh)
        stepsEditorRefs.refresh.loadSteps(chainEnabled.refresh ? savedRefreshSteps : []);
    });
    visible.value = true;
    /* 编辑时从后端获取解密后的凭证明文并回填到表单，敏感字段默认 mask 可通过眼睛图标查看 */
    if (row?.credentialId) {
      /* 最近刷新记录同步加载：失败时静默（审计接口无权限不影响编辑主流程） */
      refreshLogs.value = [];
      refreshLogsOpen.value = false;
      listCredentialOperationLogs({ credentialId: row.credentialId, limit: 20 })
        .then((response) => {
          refreshLogs.value = response?.data || [];
        })
        .catch(() => {});
      getCredentialSecret(row.credentialId)
        .then((response) => {
          const secret = response?.data;
          if (secret) {
            populateFromSecret(secret);
            /* 同步 secret 字段名给步骤编辑器：脱敏值只有对应字段存在时才还原为 ${secret.xxx} 引用。 */
            nextTick(() => {
              const keys = [
                ...preservedSecretKeys.value,
                ...Object.keys(secret || {}),
                ...Object.keys(sensitive).filter((key) => String(sensitive[key] || '').trim()),
              ];
              stepsEditorRefs.login?.setAvailableSecretKeys?.(keys);
              stepsEditorRefs.refresh?.setAvailableSecretKeys?.(keys);
            });
          }
        })
        .catch(() => {
          /* 无权限或解密失败时保持字段为空，用户可手动填写 */
        });
    }
  }
  function parseObject(text, label) {
    const value = JSON.parse(text || '{}');
    if (!value || Array.isArray(value) || typeof value !== 'object')
      throw new Error(t('sysAdmin.credentialSteps.jsonObjectRequired', { label: label }));
    return value;
  }
  function setTemplateInputRef(field, component) {
    if (component) requestTemplateInputRefs[field] = component;
    else delete requestTemplateInputRefs[field];
  }
  function resolveRequestEditor(field) {
    const [kind, requestField] = String(field || '').split(':');
    return { request: kind === 'login' ? loginRequest : refreshRequest, requestField };
  }
  function isJsonStringPosition(source, position) {
    let insideString = false;
    let escaped = false;
    for (const character of source.slice(0, position)) {
      if (escaped) {
        escaped = false;
        continue;
      }
      if (insideString && character === '\\') {
        escaped = true;
        continue;
      }
      if (character === '"') insideString = !insideString;
    }
    return insideString;
  }
  function insertTemplateVariable(field, variable) {
    const { request, requestField } = resolveRequestEditor(field);
    const component = requestTemplateInputRefs[field];
    const input = component?.$el?.querySelector('textarea');
    const source = String(request[requestField] || '');
    const start = input?.selectionStart ?? source.length;
    const end = input?.selectionEnd ?? source.length;
    const insertion = isJsonStringPosition(source, start) ? variable : `"${variable}"`;
    request[requestField] = `${source.slice(0, start)}${insertion}${source.slice(end)}`;
    const cursor = start + insertion.length;
    nextTick(() => {
      const current = requestTemplateInputRefs[field]?.$el?.querySelector('textarea');
      if (!current) return;
      current.focus();
      current.setSelectionRange(cursor, cursor);
    });
  }
  function buildRequest(request) {
    /* 请求体类型选择器：json/form 互斥（后端渲染 data 优先于 body，双端有值会产生二义），none 全清。 */
    const bodyKind = request.bodyKind || 'json';
    return {
      headers: parseObject(request.headersText, t('sysAdmin.credentialSteps.headers')),
      query: parseObject(request.queryText, t('sysAdmin.credentialDialog.queryParams')),
      body: bodyKind === 'json' ? parseObject(request.bodyText, t('sysAdmin.credentialDialog.labelJsonBody')) : {},
      data: bodyKind === 'form' ? parseObject(request.dataText, t('sysAdmin.credentialDialog.formBody')) : {},
    };
  }
  function availableTemplateVariableKeys(secret) {
    const keys = new Set([...preservedSecretKeys.value, ...Object.keys(secret || {})]);
    const headerValueExists = keys.has('headerValue') || keys.has('header_value');
    if (hasCookieHeaderPrimary.value && headerValueExists) keys.add('cookie');
    if (form.authConfig.otpType !== 'none' && (keys.has('otpSecret') || keys.has('otp_secret')))
      keys.add('otp');
    return keys;
  }
  function collectTemplateVariables(value, location, variables) {
    if (typeof value === 'string') {
      const expressions = [...value.matchAll(/\$\{secret\.([^}]*)\}/g)];
      if ((value.match(/\$\{secret\./g) || []).length !== expressions.length)
        throw new Error(t('sysAdmin.credentialDialog.unclosedVariable', { location: location }));
      for (const expression of expressions)
        variables.push({ expression: expression[0], name: expression[1], location });
      return;
    }
    if (Array.isArray(value)) {
      value.forEach((item, index) =>
        collectTemplateVariables(item, `${location}[${index}]`, variables)
      );
      return;
    }
    if (value && typeof value === 'object')
      Object.entries(value).forEach(([key, item]) =>
        collectTemplateVariables(item, `${location}.${key}`, variables)
      );
  }
  function validateRequestTemplateVariables(authConfig, secret) {
    const availableKeys = availableTemplateVariableKeys(secret);
    /* 单步模板与多步链步骤（url/headers/body）统一校验 ${secret.*} 引用，
       防止引用不存在的凭证字段（如把密码写成 ${secret.pwd} 但密文里只有 password）静默落库。 */
    const templates = [
      [t('sysAdmin.credentialDialog.labelLoginTemplate'), authConfig.loginRequestTemplate],
      [t('sysAdmin.credentialDialog.labelRefreshTemplate'), authConfig.refreshRequestTemplate],
      ...buildChainTemplates(authConfig.loginSteps, t('sysAdmin.credentialDialog.labelLoginChain')),
      ...buildChainTemplates(authConfig.refreshSteps, t('sysAdmin.credentialDialog.labelRefreshChain')),
    ];
    for (const [label, template] of templates) {
      const variables = [];
      collectTemplateVariables(template, label, variables);
      for (const variable of variables) {
        if (!templateVariableNamePattern.test(variable.name))
          throw new Error(
            t('sysAdmin.credentialDialog.variableNameInvalid', { location: variable.location, expression: variable.expression })
          );
        if (!availableKeys.has(variable.name))
          throw new Error(
            t('sysAdmin.credentialDialog.variableNotAvailable', { location: variable.location, expression: variable.expression, name: variable.name })
          );
      }
    }
  }
  /** 把多步链每个步骤的 url/headers/body 包装成可校验模板，location 带步骤定位。 */
  function buildChainTemplates(steps, chainLabel) {
    return (steps || []).map((step, index) => {
      const position = t('sysAdmin.credentialDialog.chainStepPosition', { chain: chainLabel, n: index + 1 });
      return [
        position,
        {
          url: step?.url || '',
          headers: step?.headers || {},
          body: step?.body ?? {},
        },
      ];
    });
  }
  function validateResponseMappingTargets(authConfig) {
    if (!hasCookieHeaderPrimary.value) return;
    for (const [label, mapping] of [
      [t('sysAdmin.credentialDialog.labelLoginMapping'), authConfig.loginResponseMapping],
      [t('sysAdmin.credentialDialog.labelRefreshMapping'), authConfig.refreshResponseMapping],
    ]) {
      const target = Object.keys(mapping || {}).find(
        (item) => item === 'cookies' || item.startsWith('cookies.')
      );
      if (target)
        throw new Error(
          t('sysAdmin.credentialDialog.cookieMappingForbidden', { label: label, target: target })
        );
    }
  }
  function buildMapping(request) {
    return Object.fromEntries(
      request.mappings
        .filter((item) => item.target.trim() && item.source.trim())
        .map((item) => [item.target.trim(), item.source.trim()])
    );
  }
  function buildKeyValue(rows, label, caseInsensitive = false) {
    const result = {};
    const seen = new Set();
    for (const item of rows) {
      const name = item.name.trim();
      const value = item.value;
      if (!name && !value) continue;
      if (!name) throw new Error(t('sysAdmin.credentialDialog.keyNameRequired', { label: label }));
      const uniqueName = caseInsensitive ? name.toLowerCase() : name;
      if (seen.has(uniqueName)) throw new Error(t('sysAdmin.credentialDialog.keyNameDuplicate', { label: label, name: name }));
      seen.add(uniqueName);
      result[name] = value;
    }
    return result;
  }
  function buildAssertions(request, label = '') {
    return request.assertions
      .filter((item) => item.source.trim() || item.expectedText.trim() || item.message.trim())
      .map((item, index) => {
        const positionLabel = label ? `${t('sysAdmin.credentialDialog.itemAt', { n: index + 1 })}${label}` : '';
        const source = item.source.trim();
        if (!source) throw new Error(t('sysAdmin.credentialDialog.assertionSourceMissing', { position: positionLabel }));
        const requiresExpected = !['exists', 'not_empty'].includes(item.operator);
        if (requiresExpected && !item.expectedText.trim())
          throw new Error(t('sysAdmin.credentialDialog.assertionExpectedMissing', { position: positionLabel }));
        let expected = null;
        if (requiresExpected) {
          try {
            expected = JSON.parse(item.expectedText);
          } catch (_) {
            throw new Error(t('sysAdmin.credentialDialog.assertionExpectedJson', { position: positionLabel }));
          }
        }
        return { source, operator: item.operator, expected, message: item.message.trim() };
      });
  }
  function buildSecret() {
    const secret = {};
    if (form.credentialType === 'http_cookie' && sensitive.cookie.trim())
      secret.cookie = sensitive.cookie.trim();
    else if (form.credentialType === 'http_cookie' && savedSecretKeys.value.has('cookie'))
      secret.cookie = '';
    if (['http_header', 'http_api_key'].includes(form.credentialType)) {
      if (sensitive.headerName.trim()) secret.headerName = sensitive.headerName.trim();
      else if (savedSecretKeys.value.has('headerName')) secret.headerName = '';
      if (sensitive.headerValue) secret.headerValue = sensitive.headerValue;
      else if (savedSecretKeys.value.has('headerValue')) secret.headerValue = '';
    }
    if (form.credentialType === 'http_token') {
      if (sensitive.headerName.trim()) secret.headerName = sensitive.headerName.trim();
      else if (savedSecretKeys.value.has('headerName')) secret.headerName = '';
      if (sensitive.valuePrefix) secret.valuePrefix = sensitive.valuePrefix;
      else if (savedSecretKeys.value.has('valuePrefix')) secret.valuePrefix = '';
      if (sensitive.token) secret.token = sensitive.token;
      else if (savedSecretKeys.value.has('token')) secret.token = '';
    }
    if (storageStateText.value.trim())
      secret.storageState = parseObject(storageStateText.value, 'storageState');
    else if (savedSecretKeys.value.has('storageState')) secret.storageState = '';
    const headers = buildKeyValue(additionalHeaders, t('sysAdmin.credentialDialog.labelAdditionalHeaders'), true);
    const cookies = buildKeyValue(additionalCookies, t('sysAdmin.credentialDialog.labelAdditionalCookies'));
    const hasCookieHeader =
      hasCookieHeaderPrimary.value ||
      Object.keys(headers).some((name) => name.toLowerCase() === 'cookie');
    if (hasCookieHeader && Object.keys(cookies).length)
      throw new Error(t('sysAdmin.credentialDialog.cookieHeaderConflictSave'));
    if (Object.keys(headers).length || additionalAuthLoaded.value) secret.headers = headers;
    if (Object.keys(cookies).length || additionalAuthLoaded.value) secret.cookies = cookies;
    if (advancedSecretText.value.trim()) {
      const advanced = parseObject(advancedSecretText.value, t('sysAdmin.credentialDialog.labelExtraSecret'));
      if ('headers' in advanced || 'cookies' in advanced)
        throw new Error(t('sysAdmin.credentialDialog.extraHeadersForbidden'));
      Object.assign(secret, advanced);
    }
    for (const key of ['username', 'password', 'otpSecret']) {
      if (sensitive[key]) secret[key] = sensitive[key];
      else if (savedSecretKeys.value.has(key)) secret[key] = '';
    }
    return secret;
  }
  async function save() {
    try {
      if (!form.credentialName.trim()) return proxy.$modal.msgError(t('sysAdmin.credentialDialog.nameRequired'));
      if (form.autoRefreshEnabled && !supportsAutoRefresh.value)
        return proxy.$modal.msgError(t('sysAdmin.credentialDialog.autoRefreshUnsupported'));
      const secret = buildSecret();
      /* 多步链开启时段的单接口配置整体置空，避免两套配置同时存在产生歧义；关闭后恢复编辑器原值。 */
      /* 多步链开启时段的单接口配置整体置空，避免两套配置同时存在产生歧义；关闭后恢复编辑器原值。
         loginSteps 在 http_refresh 模式下是兜底登录链，因此 loginChainActive 覆盖两种 HTTP 模式。 */
      const loginChainActive =
        ['http_login', 'http_refresh'].includes(form.authMode) && chainEnabled.login;
      const refreshChainActive = form.authMode === 'http_refresh' && chainEnabled.refresh;
      const authConfig = {
        ...form.authConfig,
        targetHostPatterns: targetHostsText.value
          .split(',')
          .map((v) => v.trim())
          .filter(Boolean),
        loginUrl: loginChainActive ? '' : loginRequest.url,
        refreshUrl: refreshChainActive ? '' : refreshRequest.url,
        loginMethod: loginChainActive ? 'POST' : loginRequest.method,
        refreshMethod: refreshChainActive ? 'POST' : refreshRequest.method,
        loginRequestTemplate: loginChainActive ? {} : buildRequest(loginRequest),
        refreshRequestTemplate: refreshChainActive ? {} : buildRequest(refreshRequest),
        loginResponseMapping: loginChainActive ? {} : buildMapping(loginRequest),
        refreshResponseMapping: refreshChainActive ? {} : buildMapping(refreshRequest),
        loginSuccessAssertions: loginChainActive ? [] : buildAssertions(loginRequest),
        refreshSuccessAssertions: refreshChainActive ? [] : buildAssertions(refreshRequest),
        loginSteps:
          loginChainActive && stepsEditorRefs.login ? stepsEditorRefs.login.buildSteps() : [],
        refreshSteps:
          refreshChainActive && stepsEditorRefs.refresh ? stepsEditorRefs.refresh.buildSteps() : [],
        refreshExecutionMode: form.authConfig.refreshExecutionMode || 'auto',
        refreshProbeUrls: refreshProbeUrlsText.value
          .split(',')
          .map((v) => v.trim())
          .filter(Boolean),
        refreshProbeAssertions: buildAssertions({ assertions: probeAssertions }, t('sysAdmin.credentialDialog.labelProbeAssertion')),
      };
      validateRequestTemplateVariables(authConfig, secret);
      validateResponseMappingTargets(authConfig);
      const data = { ...form, expireTime: form.expireTime || null, secret, authConfig };
      saving.value = true;
      const request = form.credentialId
        ? updateCredential(form.credentialId, { ...data, expectedRevision: form.revision })
        : addCredential(data);
      await request;
      proxy.$modal.msgSuccess(t('sysAdmin.common.saveSuccess'));
      visible.value = false;
      emit('saved');
    } catch (error) {
      proxy.$modal.msgError(error?.message || t('sysAdmin.credentialDialog.configFormatError'));
    } finally {
      saving.value = false;
    }
  }

  defineExpose({ open });
</script>

<style scoped>
  .credential-editor {
    --editor-border: var(--el-border-color-light);
    --editor-muted: var(--el-text-color-secondary);
    --editor-soft: var(--el-fill-color-light);
    --editor-radius: 10px;
    display: flex;
    flex-direction: column;
    height: min(86vh, 820px);
    min-height: 620px;
    background: var(--el-bg-color);
    color: var(--el-text-color-primary);
    overflow: hidden;
  }

  .editor-head {
    flex: 0 0 auto;
    display: flex;
    justify-content: space-between;
    gap: 24px;
    padding: 20px 28px 16px;
    border-bottom: 1px solid var(--editor-border);
  }
  .editor-kicker {
    font-size: 12px;
    color: var(--el-color-primary);
    font-weight: 600;
    letter-spacing: 0.04em;
  }
  .editor-title {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-top: 4px;
    font-size: 22px;
    font-weight: 650;
  }
  .editor-subtitle,
  .editor-head-meta {
    color: var(--editor-muted);
    font-size: 13px;
  }
  .editor-subtitle {
    margin-top: 6px;
  }
  .editor-head-meta {
    padding-top: 4px;
    white-space: nowrap;
  }

  .editor-steps {
    flex: 0 0 auto;
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    padding: 12px 28px;
    gap: 8px;
    background: var(--editor-soft);
    border-bottom: 1px solid var(--editor-border);
  }
  .editor-step {
    appearance: none;
    border: 1px solid transparent;
    background: transparent;
    border-radius: 8px;
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 9px 12px;
    text-align: left;
    cursor: pointer;
    color: inherit;
  }
  .editor-step:hover {
    background: var(--el-bg-color);
  }
  .editor-step.active {
    background: var(--el-bg-color);
    border-color: var(--el-color-primary-light-5);
    box-shadow: 0 1px 2px rgba(0, 0, 0, 0.04);
  }
  .editor-step-no {
    width: 26px;
    height: 26px;
    border-radius: 50%;
    display: grid;
    place-items: center;
    background: var(--el-fill-color);
    color: var(--editor-muted);
    font-size: 12px;
    font-weight: 700;
  }
  .editor-step.active .editor-step-no {
    background: var(--el-color-primary);
    color: #fff;
  }
  .editor-step-copy {
    min-width: 0;
  }
  .editor-step-copy b,
  .editor-step-copy small {
    display: block;
  }
  .editor-step-copy b {
    font-size: 13px;
  }
  .editor-step-copy small {
    margin-top: 2px;
    color: var(--editor-muted);
    font-size: 11px;
    white-space: nowrap;
  }

  .editor-body {
    flex: 1 1 auto;
    min-height: 0;
    overflow: auto;
    padding: 24px 28px 32px;
    background: var(--el-bg-color-page);
  }
  .editor-section {
    max-width: 1100px;
    margin: 0 auto;
  }
  .section-heading {
    display: flex;
    justify-content: space-between;
    margin-bottom: 18px;
  }
  .section-heading h3 {
    margin: 0;
    font-size: 18px;
  }
  .section-heading p {
    margin: 5px 0 0;
    color: var(--editor-muted);
    font-size: 13px;
  }

  .clean-form :deep(.el-form-item) {
    margin-bottom: 16px;
  }
  .field-card,
  .request-card,
  .advanced-card,
  .summary-card {
    background: var(--el-bg-color);
    border: 1px solid var(--editor-border);
    border-radius: var(--editor-radius);
    padding: 18px 20px;
    margin-bottom: 14px;
  }
  .field-card-head,
  .request-card-head {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 12px;
    margin-bottom: 16px;
  }
  .field-label {
    font-size: 14px;
    font-weight: 650;
    margin-bottom: 4px;
  }
  .field-hint,
  .request-card-head small {
    color: var(--editor-muted);
    font-size: 12px;
    line-height: 1.5;
  }

  .choice-grid {
    display: grid;
    gap: 10px;
  }
  .credential-type-grid {
    grid-template-columns: repeat(5, 1fr);
  }
  .auth-grid {
    grid-template-columns: repeat(3, 1fr);
  }
  .choice-card {
    appearance: none;
    display: flex;
    align-items: flex-start;
    gap: 10px;
    text-align: left;
    padding: 13px;
    border: 1px solid var(--editor-border);
    background: var(--el-bg-color);
    border-radius: 9px;
    cursor: pointer;
    color: inherit;
    transition: 0.15s ease;
  }
  .choice-card:hover {
    border-color: var(--el-color-primary-light-5);
  }
  .choice-card.active {
    border-color: var(--el-color-primary);
    background: var(--el-color-primary-light-9);
  }
  .choice-radio {
    flex: 0 0 auto;
    width: 14px;
    height: 14px;
    border: 1px solid var(--el-border-color);
    border-radius: 50%;
    margin-top: 2px;
    position: relative;
  }
  .choice-card.active .choice-radio {
    border-color: var(--el-color-primary);
    box-shadow:
      inset 0 0 0 3px var(--el-bg-color),
      0 0 0 1px var(--el-color-primary);
    background: var(--el-color-primary);
  }
  .choice-card b,
  .choice-card small {
    display: block;
  }
  .choice-card b {
    font-size: 13px;
  }
  .choice-card small {
    margin-top: 4px;
    color: var(--editor-muted);
    font-size: 11px;
    line-height: 1.45;
  }

  .two-col {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 16px;
  }
  .three-col {
    display: grid;
    grid-template-columns: 1fr 1fr 1.2fr;
    gap: 16px;
  }
  .variable-hint,
  .flow-intro,
  .fallback-note,
  .panel-tip {
    border-radius: 8px;
    background: var(--el-fill-color-light);
    color: var(--editor-muted);
    font-size: 12px;
    line-height: 1.6;
    padding: 10px 12px;
  }
  .variable-hint {
    display: flex;
    gap: 8px;
    align-items: center;
    flex-wrap: wrap;
  }
  /* 探活有效性断言块：提示与断言行纵向堆叠，行内样式复用 assertion-card-row。 */
  .probe-assertion-block {
    width: 100%;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  code {
    font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
    background: var(--el-fill-color-darker);
    border-radius: 4px;
    padding: 2px 5px;
    font-size: 11px;
  }

  .advanced-card {
    padding: 0;
    overflow: hidden;
  }
  .advanced-head {
    width: 100%;
    border: 0;
    background: transparent;
    display: flex;
    justify-content: space-between;
    align-items: center;
    text-align: left;
    padding: 15px 18px;
    cursor: pointer;
    color: inherit;
  }
  .advanced-head b,
  .advanced-head small {
    display: block;
  }
  .advanced-head small {
    margin-top: 3px;
    color: var(--editor-muted);
    font-size: 11px;
  }
  .advanced-toggle {
    color: var(--el-color-primary);
    font-size: 12px;
  }
  .advanced-body {
    border-top: 1px solid var(--editor-border);
    padding: 18px 20px 4px;
  }

  .kv-list {
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .kv-row {
    display: grid;
    grid-template-columns: 1fr 1.4fr auto;
    gap: 8px;
    align-items: center;
  }

  .flow-intro {
    display: flex;
    gap: 12px;
    margin-bottom: 14px;
  }
  .flow-intro-icon {
    width: 26px;
    height: 26px;
    display: grid;
    place-items: center;
    border-radius: 50%;
    background: var(--el-color-primary-light-8);
    color: var(--el-color-primary);
    font-weight: 700;
  }
  .flow-intro p {
    margin: 3px 0 0;
  }

  .request-card {
    padding: 0;
    overflow: hidden;
  }
  .request-card-head {
    margin: 0;
    padding: 16px 18px;
    border-bottom: 1px solid var(--editor-border);
  }
  .request-title {
    display: flex;
    gap: 10px;
    align-items: center;
  }
  .request-status-dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: var(--el-color-success);
  }
  .request-title b,
  .request-title small {
    display: block;
  }
  .request-title small {
    margin-top: 2px;
    color: var(--editor-muted);
    font-size: 11px;
  }
  .chain-switch-row {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 12px 18px;
    background: var(--el-fill-color-light);
    border-bottom: 1px solid var(--editor-border);
  }
  .chain-switch-row b,
  .chain-switch-row span {
    display: block;
  }
  .chain-switch-row span {
    color: var(--editor-muted);
    font-size: 11px;
    margin-top: 2px;
  }
  .flow-test-row {
    display: flex;
    gap: 8px;
    padding: 12px 18px;
    border-bottom: 1px solid var(--editor-border);
  }
  .single-request {
    padding: 0 18px 18px;
  }
  .request-tabs {
    display: flex;
    gap: 2px;
    margin: 0 -18px 18px;
    padding: 0 18px;
    border-bottom: 1px solid var(--editor-border);
  }
  .request-tabs button {
    border: 0;
    background: transparent;
    padding: 11px 12px;
    color: var(--editor-muted);
    cursor: pointer;
    border-bottom: 2px solid transparent;
    font-size: 13px;
  }
  .request-tabs button.active {
    color: var(--el-color-primary);
    border-bottom-color: var(--el-color-primary);
    font-weight: 600;
  }
  .request-tabs em {
    font-style: normal;
    font-size: 10px;
    background: var(--el-fill-color);
    border-radius: 10px;
    padding: 1px 5px;
    margin-left: 4px;
  }
  .request-panel {
    min-height: 100px;
  }
  .request-top {
    margin-top: 4px;
  }
  .url-editor,
  .template-editor {
    display: flex;
    gap: 8px;
    align-items: flex-start;
  }
  .url-editor > .el-input,
  .template-editor > .el-input {
    flex: 1;
    min-width: 0;
  }
  .template-block {
    margin-top: 14px;
  }
  .template-label {
    font-size: 12px;
    font-weight: 600;
    margin-bottom: 6px;
  }
  .assertion-card-row,
  .mapping-card-row {
    display: grid;
    gap: 8px;
    align-items: center;
    margin-bottom: 8px;
  }
  .assertion-card-row {
    grid-template-columns: 1.2fr 110px 1fr 1fr auto;
  }
  .mapping-card-row {
    grid-template-columns: 1fr 1.3fr auto;
  }
  .mapping-card-row > div {
    min-width: 0;
  }
  .mapping-card-row .el-tag {
    margin-top: 4px;
  }
  .request-advanced {
    margin-top: 18px;
    border-top: 1px dashed var(--editor-border);
  }
  .request-advanced > button {
    width: 100%;
    display: flex;
    justify-content: space-between;
    padding: 10px 0;
    border: 0;
    background: transparent;
    color: var(--editor-muted);
    cursor: pointer;
    font-size: 12px;
  }
  .request-advanced-body {
    padding: 0 0 4px;
    color: var(--editor-muted);
    font-size: 12px;
    line-height: 1.7;
  }
  .request-advanced-body p {
    margin: 3px 0;
  }

  .empty-request {
    text-align: center;
    padding: 70px 20px;
    color: var(--editor-muted);
  }
  .empty-request-icon {
    width: 44px;
    height: 44px;
    margin: 0 auto 12px;
    border-radius: 50%;
    display: grid;
    place-items: center;
    background: var(--el-color-success-light-9);
    color: var(--el-color-success);
    font-weight: 700;
  }
  .empty-request p {
    font-size: 12px;
  }

  .summary-card {
    background: var(--el-color-primary-light-9);
    border-color: var(--el-color-primary-light-7);
  }
  .summary-label {
    color: var(--editor-muted);
    font-size: 12px;
  }
  .summary-title {
    font-size: 17px;
    font-weight: 650;
    margin-top: 5px;
  }
  .summary-desc {
    color: var(--editor-muted);
    font-size: 12px;
    line-height: 1.6;
    margin-top: 4px;
  }
  .switch-line,
  .number-line {
    display: flex;
    align-items: center;
    gap: 10px;
    min-height: 32px;
  }
  .switch-line span,
  .number-line span {
    color: var(--editor-muted);
    font-size: 12px;
  }

  /* 最近刷新记录折叠区：紧凑行式布局，失败消息红色强调 */
  .refresh-logs {
    flex: 0 0 auto;
    margin: 0 28px 8px;
    border-top: 1px solid var(--el-border-color-lighter);
    border-bottom: none;

    :deep(.el-collapse-item__header) {
      font-size: 13px;
      color: var(--el-text-color-secondary);
    }
  }

  .refresh-log-row {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 4px 0;
    font-size: 12px;
    line-height: 1.6;

    .refresh-log-time {
      flex: 0 0 150px;
      color: var(--el-text-color-secondary);
      font-family: monospace;
    }

    .refresh-log-message {
      flex: 1 1 auto;
      color: var(--el-text-color-regular);
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;

      &.failed {
        color: var(--el-color-danger);
      }
    }

    .refresh-log-operator {
      flex: 0 0 auto;
      color: var(--el-text-color-secondary);
    }
  }

  .editor-footer {
    flex: 0 0 auto;
    min-height: 60px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
    padding: 10px 28px;
    border-top: 1px solid var(--editor-border);
    background: var(--el-bg-color);
  }
  .footer-left {
    min-width: 0;
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .footer-summary {
    color: var(--editor-muted);
    font-size: 11px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    max-width: 500px;
  }
  .footer-actions {
    display: flex;
    gap: 8px;
    flex: 0 0 auto;
  }

  .test-timeline {
    margin-top: 16px;
  }
  .test-step {
    display: flex;
    gap: 12px;
    padding: 10px 0;
    border-bottom: 1px solid var(--editor-border);
  }
  .test-step-no {
    width: 26px;
    height: 26px;
    border-radius: 50%;
    background: var(--el-fill-color);
    display: grid;
    place-items: center;
    font-size: 11px;
    font-weight: 700;
    flex: 0 0 auto;
  }
  .test-step-main b,
  .test-step-main span,
  .test-step-main small {
    display: block;
  }
  .test-step-main span {
    color: var(--editor-muted);
    font-size: 12px;
    margin-top: 3px;
  }
  .test-step-main small {
    color: var(--el-color-primary);
    font-size: 11px;
    margin-top: 3px;
  }
  .test-fields {
    margin-top: 12px;
    color: var(--editor-muted);
    font-size: 12px;
  }

  .compact-alert {
    margin-bottom: 14px;
  }

  @media (max-width: 1000px) {
    .credential-type-grid {
      grid-template-columns: repeat(3, 1fr);
    }
    .auth-grid {
      grid-template-columns: repeat(2, 1fr);
    }
    .assertion-card-row {
      grid-template-columns: 1fr 120px 1fr;
    }
    .mapping-card-row {
      grid-template-columns: 1fr 1fr;
    }
  }
  @media (max-width: 760px) {
    .editor-head,
    .editor-body,
    .editor-footer {
      padding-left: 16px;
      padding-right: 16px;
    }
    .editor-steps {
      padding: 8px 16px;
      grid-template-columns: 1fr 1fr;
    }
    .editor-step-copy small {
      display: none;
    }
    .credential-type-grid,
    .auth-grid,
    .two-col,
    .three-col {
      grid-template-columns: 1fr;
    }
    .kv-row,
    .assertion-card-row,
    .mapping-card-row {
      grid-template-columns: 1fr;
    }
    .editor-footer {
      align-items: flex-end;
      flex-direction: column;
    }
    .footer-left {
      width: 100%;
    }
  }

  :deep(.credential-dialog .el-dialog__header) {
    display: none;
  }
  :deep(.credential-dialog .el-dialog__body) {
    padding: 0;
  }
  :deep(.credential-dialog .el-dialog__footer) {
    display: none;
  }
</style>
