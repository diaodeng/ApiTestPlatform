import { computed, onBeforeUnmount, ref, watch } from "vue";
import i18n from "@/language/i18n";

/**
 * 录制业务域组合式逻辑。
 * @param {Object} options 依赖项
 * @returns {Object} 录制相关状态与方法
 */
export function useRecordingManager(options) {
    const {
        ElMessage,
        ElMessageBox,
        loading,
        activeTab,
        webCredentialBindingOptions,
        allCaseOptions,
        caseSelectOptions,
        runDetail,
        syncCaseOptions,
        refreshRecordingTab,
        refreshCaseTab,
        refreshRunTab,
        loadAllCaseOptions,
        handleEdit,
        cloneData,
        isPlainObject,
        isSameId,
        normalizeIdValue,
        parseBooleanFlag,
        normalizeManualLoginWaitSec,
        normalizeOptionalPositiveInt,
        normalizeLocatorIndexMode,
        safeJsonStringify,
        getCaseName,
        getActionLabel,
        describeStepTarget,
        summarizeStepParams,
        getRecordingStatusMeta,
        formatTime,
        getRunRowFailureReason,
        getStepStatusTagType,
        getStepFailureReason,
        formatDuration,
        canUseRecordingResult,
        shouldStopRecordingPoll,
        getRecordingSummaryPayload,
        mergeCaseOptions,
        confirmAndContinueRecordingManualLogin,
        searchCaseOptions,
        handleCaseSelectVisibleChange,
        moduleOptions,
        startWebRecording,
        stopWebRecording,
        getWebRecording,
        deleteWebRecordingStep,
        saveWebRecordingAsCase,
        applyWebRecording,
        replayWebRecording,
        createCredentialFromWebRecording,
    } = options;

    const selectedCase = ref(null);
    const selectedRecording = ref(null);
    const recordingEvents = ref([]);
    const liveRecordingSteps = ref([]);
    const hiddenRecordingStepKeys = ref([]);
    const recordingDetail = ref(null);
    const replayResult = ref(null);
    const recordingDetailText = ref("");

    const showRecordingDialog = ref(false);
    const showRecordingDetailDialog = ref(false);
    const showRecordingActionDialog = ref(false);
    const showReplayDialog = ref(false);
    const showReplayResultDialog = ref(false);

    const recordingLiveTab = ref("steps");
    const recordingDetailTab = ref("steps");
    const recordingAdvancedPanels = ref([]);

    const recordingActionMode = ref("create");
    const recordingActionForm = ref({
        recordingId: undefined,
        webCaseId: undefined,
        caseName: "",
        projectId: undefined,
        moduleId: undefined,
        startUrl: "",
        browserName: "chromium",
        headless: false,
        notes: "",
    });

    const recordingForm = ref({
        webCaseId: undefined,
        sessionName: "",
        agentId: undefined,
        browserName: "chromium",
        headless: false,
        startUrl: "",
        credentialBindingId: undefined,
        saveCredentialAfterRecording: false,
        credentialName: "",
        persistContextEnabled: false,
        persistContextAutoSyncSession: false,
        manualLoginEnabled: false,
        manualLoginRequireConfirm: false,
        manualLoginWaitSec: 120,
        windowMaximize: false,
        windowWidth: undefined,
        windowHeight: undefined,
        closeBrowserOnStop: true,
        captureAssertions: true,
        attachAssertionsToPreviousStep: true,
        autoAssertTextOnClick: false,
        recordingId: undefined,
    });

    const replayForm = ref({
        recordingId: undefined,
        agentId: undefined,
        browserName: "chromium",
        headless: false,
        closeBrowserOnFinish: true,
        immediateLocatorIndexMode: false,
        credentialBindingId: undefined,
        persistContextEnabled: false,
        persistContextAutoSyncSession: false,
    });

    let recordingTimer = null;
    let recordingDetailTimer = null;

    const filteredRecordingActionModules = computed(() => {
        if (!recordingActionForm.value.projectId) {
            return moduleOptions.value;
        }
        return moduleOptions.value.filter((item) =>
            isSameId(item.projectId, recordingActionForm.value.projectId),
        );
    });

    const replayLinkedCase = computed(() => {
        const replayRecording = selectedRecording.value;
        const replayCaseId = normalizeIdValue(replayRecording?.webCaseId);
        if (!replayCaseId) return null;
        return (
            mergeCaseOptions(
                allCaseOptions.value,
                runDetail.value ? [runDetail.value] : [],
                recordingDetail.value ? [recordingDetail.value] : [],
            ).find((item) => isSameId(item.webCaseId, replayCaseId)) || null
        );
    });

    const recordingLinkedCaseLabel = computed(() => {
        if (!recordingForm.value.webCaseId) return i18n.global.t("hrmViews.recordingManager.standalone");
        return `${getCaseName(recordingForm.value.webCaseId) || recordingForm.value.webCaseId} [${recordingForm.value.webCaseId}]`;
    });

    const recordingDialogTitle = computed(() =>
        recordingForm.value.recordingId
            ? i18n.global.t("hrmViews.recordingManager.dialogTitleWithId", { id: recordingForm.value.recordingId })
            : i18n.global.t("hrmViews.recordingManager.dialogTitle"),
    );

    const recordingDetailTitle = computed(() => {
        if (!recordingDetail.value) return i18n.global.t("hrmViews.recordingManager.detailTitle");
        return `${i18n.global.t("hrmViews.recordingManager.detailTitle")} - ${recordingDetail.value.sessionName || recordingDetail.value.recordingId}`;
    });

    const recordingPreviewSteps = computed(() =>
        Array.isArray(recordingDetail.value?.steps)
            ? recordingDetail.value.steps
            : [],
    );

    const recordingEventRows = computed(() =>
        Array.isArray(recordingDetail.value?.events)
            ? recordingDetail.value.events
            : [],
    );

    const recordingDetailJsonText = computed(() =>
        safeJsonStringify(recordingDetail.value || {}),
    );

    /**
     * 获取录制步骤的本地隐藏标识。
     * @param {Record<string, any>} step 录制步骤
     * @returns {string} 稳定的本地标识
     */
    function getRecordingStepKey(step) {
        const stepId = normalizeIdValue(step?.stepId ?? step?.step_id);
        if (stepId) {
            return `id:${stepId}`;
        }

        const stepIndex = Number(step?.stepIndex ?? step?.step_index);
        if (Number.isInteger(stepIndex) && stepIndex > 0) {
            return `index:${stepIndex}`;
        }

        const actionType = String(
            step?.actionType ?? step?.action_type ?? "",
        ).trim();
        const stepName = String(step?.stepName ?? step?.step_name ?? "").trim();
        const targetText = String(describeStepTarget(step) || "").trim();
        const paramsText = String(summarizeStepParams(step) || "").trim();
        return `fallback:${actionType}|${stepName}|${targetText}|${paramsText}`;
    }

    /**
     * 过滤当前已被本地删除的录制步骤。
     * @param {Array<Record<string, any>>} steps 录制步骤列表
     * @returns {Array<Record<string, any>>} 可见步骤列表
     */
    function filterVisibleRecordingSteps(steps) {
        if (!Array.isArray(steps) || !steps.length) {
            return [];
        }
        const hiddenKeys = new Set(hiddenRecordingStepKeys.value);
        return steps.filter((step) => !hiddenKeys.has(getRecordingStepKey(step)));
    }

    /**
     * 同步录制弹窗中的可见步骤和步骤 JSON。
     * @param {Record<string, any>|null} detail 录制详情
     * @returns {void}
     */
    function syncVisibleRecordingDetail(detail = recordingDetail.value) {
        if (!detail) {
            recordingDetail.value = null;
            liveRecordingSteps.value = [];
            recordingDetailText.value = "";
            return;
        }
        const visibleSteps = filterVisibleRecordingSteps(detail.steps);
        recordingDetail.value = {
            ...detail,
            steps: visibleSteps,
        };
        liveRecordingSteps.value = visibleSteps;
        recordingDetailText.value = safeJsonStringify({
            ...detail,
            steps: visibleSteps,
        });
    }

    /**
     * 获取当前录制视图可用的详情数据。
     * @param {Record<string, any>} detail 录制详情
     * @returns {Record<string, any>} 过滤后的详情
     */
    function getVisibleRecordingDetail(detail) {
        if (!detail) {
            return detail;
        }
        const currentRecordingId = normalizeIdValue(recordingForm.value.recordingId);
        const detailRecordingId = normalizeIdValue(detail.recordingId);
        if (!currentRecordingId || currentRecordingId !== detailRecordingId) {
            return detail;
        }
        return {
            ...detail,
            steps: filterVisibleRecordingSteps(detail.steps),
        };
    }

    const recordingLiveStatusMeta = computed(() =>
        getRecordingStatusMeta(
            recordingDetail.value?.status ||
                (recordingForm.value.recordingId ? 2 : 1),
        ),
    );

    const recordingResultReady = computed(
        () =>
            canUseRecordingResult(recordingDetail.value?.status) &&
            liveRecordingSteps.value.length > 0,
    );

    const recordingAssertionTipText = computed(() => {
        if (!recordingForm.value.captureAssertions) {
            return i18n.global.t("hrmViews.recordingManager.tipDisabled");
        }
        const pickTip = recordingForm.value.attachAssertionsToPreviousStep
            ? i18n.global.t("hrmViews.recordingManager.tipAppendPrevious")
            : i18n.global.t("hrmViews.recordingManager.tipAppendSameLevel");
        if (recordingForm.value.autoAssertTextOnClick) {
            return i18n.global.t("hrmViews.recordingManager.tipAutoAssert", { tip: pickTip });
        }
        return i18n.global.t("hrmViews.recordingManager.tipBatchValidate", { tip: pickTip });
    });

    const recordingLiveStatusText = computed(() => {
        if (!recordingForm.value.recordingId) {
            return i18n.global.t("hrmViews.recordingManager.fillParamsFirst");
        }
        if (recordingDetail.value?.status === 5) {
            const summaryPayload = getRecordingSummaryPayload(
                recordingDetail.value,
            );
            const summaryStatus = `${summaryPayload?.status || ""}`
                .trim()
                .toLowerCase();
            if (["cancelled", "canceled"].includes(summaryStatus)) {
                return i18n.global.t("hrmViews.recordingManager.statusCancelled");
            }
            if (["stopped", "finished", "failed"].includes(summaryStatus)) {
                return i18n.global.t("hrmViews.recordingManager.statusEnded");
            }
            return i18n.global.t("hrmViews.recordingManager.statusStopSent");
        }
        return i18n.global.t("hrmViews.recordingManager.statusWithLabel", { label: recordingLiveStatusMeta.value.label });
    });

    const recordingLiveStatusType = computed(
        () => recordingLiveStatusMeta.value.type,
    );

    const recordingActionDialogTitle = computed(() => {
        if (recordingActionMode.value === "create") return i18n.global.t("hrmViews.recordingManager.actionCreateTitle");
        if (recordingActionMode.value === "append") return i18n.global.t("hrmViews.recordingManager.actionAppendTitle");
        return i18n.global.t("hrmViews.recordingManager.actionReplaceTitle");
    });

    const recordingActionDialogTip = computed(() => {
        if (recordingActionMode.value === "create")
            return i18n.global.t("hrmViews.recordingManager.actionCreateTip");
        if (recordingActionMode.value === "append")
            return i18n.global.t("hrmViews.recordingManager.actionAppendTip");
        return i18n.global.t("hrmViews.recordingManager.actionReplaceTip");
    });

    const recordingActionSubmitText = computed(() =>
        recordingActionMode.value === "create"
            ? i18n.global.t("hrmViews.recordingManager.actionCreateSubmit")
            : i18n.global.t("hrmViews.recordingManager.actionConfirmSubmit"),
    );

    const selectedReplayLabel = computed(() => {
        if (!selectedRecording.value) return "";
        return `${selectedRecording.value.sessionName || i18n.global.t("hrmViews.recordingManager.replayFallbackName")} [${selectedRecording.value.recordingId}]`;
    });

    const replayResultTitle = computed(() => {
        if (!replayResult.value) return i18n.global.t("hrmViews.recordingManager.replayResultTitle");
        return `${replayResult.value.sessionName || i18n.global.t("hrmViews.recordingManager.replayFallbackName")} - ${replayResult.value.status === "passed" ? i18n.global.t("hrmViews.runStatus.success") : i18n.global.t("hrmViews.runStatus.failed")}`;
    });

    const replayStepResults = computed(() =>
        Array.isArray(replayResult.value?.result?.steps)
            ? replayResult.value.result.steps
            : [],
    );

    const replayFailureMessage = computed(() =>
        getRunRowFailureReason(replayResult.value),
    );

    const replayResultJsonText = computed(() =>
        safeJsonStringify(replayResult.value?.result || replayResult.value || {}),
    );

    /**
     * 重置录制弹窗状态。
     * @param {Record<string, any>|null} row 关联用例
     * @returns {void}
     */
    function resetRecordingDialogState(row = null) {
        stopRecordingPoll();
        selectedCase.value = row || null;
        recordingLiveTab.value = "steps";
        recordingEvents.value = [];
        liveRecordingSteps.value = [];
        hiddenRecordingStepKeys.value = [];
        recordingDetail.value = null;
        recordingDetailText.value = "";
        const runtimeSettings = isPlainObject(
            row?.runtimeSettings || row?.runtime_settings,
        )
            ? cloneData(row.runtimeSettings || row.runtime_settings)
            : {};
        const credentialBindingId = normalizeIdValue(
            runtimeSettings.credentialBindingId ?? runtimeSettings.credential_binding_id,
        );
        const manualLoginEnabled = parseBooleanFlag(
            runtimeSettings.manualLoginEnabled ??
                runtimeSettings.manual_login_enabled ??
                runtimeSettings.manualLoginGate ??
                runtimeSettings.manual_login_gate,
            false,
        );
        const manualLoginRequireConfirm = parseBooleanFlag(
            runtimeSettings.manualLoginRequireConfirm ??
                runtimeSettings.manual_login_require_confirm ??
                runtimeSettings.manualLoginNeedConfirm ??
                runtimeSettings.manual_login_need_confirm,
            false,
        );
        const manualLoginWaitSec = normalizeManualLoginWaitSec(
            runtimeSettings.manualLoginWaitSec ??
                runtimeSettings.manual_login_wait_sec ??
                runtimeSettings.manualLoginTimeoutSec ??
                runtimeSettings.manual_login_timeout_sec,
            120,
        );
        const windowMaximize = parseBooleanFlag(
            runtimeSettings.windowMaximize ??
                runtimeSettings.window_maximize ??
                runtimeSettings.recordWindowMaximize ??
                runtimeSettings.record_window_maximize,
            false,
        );
        const windowWidth = normalizeOptionalPositiveInt(
            runtimeSettings.windowWidth ??
                runtimeSettings.window_width ??
                runtimeSettings.recordWindowWidth ??
                runtimeSettings.record_window_width,
        );
        const windowHeight = normalizeOptionalPositiveInt(
            runtimeSettings.windowHeight ??
                runtimeSettings.window_height ??
                runtimeSettings.recordWindowHeight ??
                runtimeSettings.record_window_height,
        );
        const persistContextEnabled = parseBooleanFlag(
            runtimeSettings.persistContextEnabled ??
                runtimeSettings.persist_context_enabled ??
                runtimeSettings.preserveBrowserContext ??
                runtimeSettings.preserve_browser_context ??
                runtimeSettings.keepBrowserCache ??
                runtimeSettings.keep_browser_cache,
            false,
        );
        const persistContextAutoSyncSession = parseBooleanFlag(
            runtimeSettings.persistContextAutoSyncSession ??
                runtimeSettings.persist_context_auto_sync_session ??
                runtimeSettings.persistContextSyncToSession ??
                runtimeSettings.persist_context_sync_to_session,
            true,
        );
        recordingForm.value = {
            webCaseId: row?.webCaseId,
            sessionName: row ? i18n.global.t("hrmViews.recordingManager.sessionNameFromCase", { name: row.caseName }) : "",
            agentId: undefined,
            browserName: row?.browserName || "chromium",
            headless: false,
            startUrl: row?.startUrl || "",
            credentialBindingId,
            persistContextEnabled: Boolean(credentialBindingId && persistContextEnabled),
            persistContextAutoSyncSession,
            manualLoginEnabled,
            manualLoginRequireConfirm: manualLoginEnabled
                ? manualLoginRequireConfirm
                : false,
            manualLoginWaitSec,
            windowMaximize,
            windowWidth,
            windowHeight,
            closeBrowserOnStop: true,
            captureAssertions: true,
            attachAssertionsToPreviousStep: true,
            autoAssertTextOnClick: false,
            recordingId: undefined,
        };
    }

    /**
     * 打开录制弹窗。
     * @param {Record<string, any>|null} row 关联用例
     * @returns {void}
     */
    function openRecordingDialog(row = null) {
        resetRecordingDialogState(row);
        recordingAdvancedPanels.value = [];
        showRecordingDialog.value = true;
    }

    /**
     * 启动录制轮询。
     * @returns {void}
     */
    function startRecordingPoll() {
        stopRecordingPoll();
        recordingTimer = window.setInterval(() => {
            if (recordingForm.value.recordingId) {
                refreshRecording();
            }
        }, 3000);
    }

    /**
     * 停止录制轮询。
     * @returns {void}
     */
    function stopRecordingPoll() {
        if (recordingTimer) {
            window.clearInterval(recordingTimer);
            recordingTimer = null;
        }
    }

    /**
     * 更新录制实时数据。
     * @param {Record<string, any>} detail 录制详情
     * @returns {void}
     */
    function updateLiveRecording(detail) {
        recordingDetail.value = detail;
        recordingEvents.value = detail.events || [];
        syncVisibleRecordingDetail(detail);
        if (shouldStopRecordingPoll(detail)) {
            stopRecordingPoll();
        }
    }

    /**
     * 获取录制详情。
     * @param {string|number} recordingId 录制ID
     * @returns {Promise<Record<string, any>>} 详情数据
     */
    function fetchRecordingDetail(recordingId) {
        return getWebRecording(recordingId).then((response) => response.data || {});
    }

    /**
     * 启动录制。
     * @returns {Promise<void>} 启动完成
     */
    async function startRecording() {
        if (!recordingForm.value.agentId) {
            ElMessage.error(i18n.global.t("hrmViews.runManager.selectAgentRequired"));
            return;
        }
        if (!recordingForm.value.startUrl?.trim()) {
            ElMessage.error(i18n.global.t("hrmViews.recordingManager.startUrlRequired"));
            return;
        }

        const manualLoginEnabled = Boolean(recordingForm.value.manualLoginEnabled);
        const manualLoginRequireConfirm =
            manualLoginEnabled &&
            Boolean(recordingForm.value.manualLoginRequireConfirm);
        const manualLoginWaitSec = normalizeManualLoginWaitSec(
            recordingForm.value.manualLoginWaitSec,
            120,
        );
        const credentialBindingId = normalizeIdValue(recordingForm.value.credentialBindingId);
        const persistContextEnabled = Boolean(
            credentialBindingId && recordingForm.value.persistContextEnabled,
        );
        const persistContextAutoSyncSession = Boolean(
            persistContextEnabled && recordingForm.value.persistContextAutoSyncSession,
        );
        const windowMaximize = Boolean(recordingForm.value.windowMaximize);
        const hasWindowWidthInput =
            recordingForm.value.windowWidth !== undefined &&
            recordingForm.value.windowWidth !== null &&
            recordingForm.value.windowWidth !== "";
        const hasWindowHeightInput =
            recordingForm.value.windowHeight !== undefined &&
            recordingForm.value.windowHeight !== null &&
            recordingForm.value.windowHeight !== "";
        let windowWidth = normalizeOptionalPositiveInt(recordingForm.value.windowWidth);
        let windowHeight = normalizeOptionalPositiveInt(
            recordingForm.value.windowHeight,
        );
        if (!windowMaximize && (hasWindowWidthInput || hasWindowHeightInput)) {
            if (!windowWidth || !windowHeight) {
                ElMessage.error(i18n.global.t("hrmViews.recordingManager.windowSizeInvalid"));
                return;
            }
        }
        if (windowMaximize) {
            windowWidth = undefined;
            windowHeight = undefined;
        }

        loading.value.recording = true;
        if (manualLoginEnabled && !manualLoginRequireConfirm) {
            ElMessage.info(
                i18n.global.t("hrmViews.recordingManager.manualLoginWaitHint", { seconds: manualLoginWaitSec }),
            );
        }
        try {
            const response = await startWebRecording({
                webCaseId: recordingForm.value.webCaseId,
                // 用例页录制固定标记来源，供录制记录列表按来源区分展示。
                source: "web_case",
                agentId: recordingForm.value.agentId,
                sessionName: recordingForm.value.sessionName || undefined,
                browserName: recordingForm.value.browserName,
                headless: recordingForm.value.headless,
                startUrl: recordingForm.value.startUrl,
                credentialBindingId,
                persistContextEnabled,
                persistContextAutoSyncSession,
                manualLoginEnabled,
                manualLoginRequireConfirm,
                manualLoginWaitSec,
                recordingOptions: {
                    closeBrowserOnStop: recordingForm.value.closeBrowserOnStop,
                    captureAssertions: recordingForm.value.captureAssertions,
                    assertionAttachMode: recordingForm.value.captureAssertions
                        ? recordingForm.value.attachAssertionsToPreviousStep
                            ? "inside_step"
                            : "parallel_step"
                        : "parallel_step",
                    autoAssertTextOnClick:
                        recordingForm.value.captureAssertions &&
                        recordingForm.value.autoAssertTextOnClick,
                    windowMaximize,
                    windowWidth,
                    windowHeight,
                },
            });
            recordingForm.value.recordingId = response.data?.recordingId;
            ElMessage.success(response.msg || i18n.global.t("hrmViews.recordingManager.started"));
            refreshRecording();
            startRecordingPoll();
            await refreshRecordingTab();
            if (manualLoginRequireConfirm && recordingForm.value.recordingId) {
                await confirmAndContinueRecordingManualLogin({
                    recordingId: recordingForm.value.recordingId,
                    agentId: recordingForm.value.agentId,
                    sessionName: recordingForm.value.sessionName,
                });
                ElMessage.success(i18n.global.t("hrmViews.recordingManager.confirmedContinue"));
                refreshRecording();
                await refreshRecordingTab();
            }
        } catch (error) {
            const msg =
                error?.response?.data?.msg || error?.message || i18n.global.t("hrmViews.recordingManager.startFailed");
            ElMessage.error(msg);
        } finally {
            loading.value.recording = false;
        }
    }

    /**
     * 停止录制。
     * @returns {void}
     */
    function stopRecording() {
        if (!recordingForm.value.recordingId) return;
        stopWebRecording({
            recordingId: recordingForm.value.recordingId,
            agentId: recordingForm.value.agentId,
            closeBrowserOnStop: recordingForm.value.closeBrowserOnStop,
        }).then((response) => {
            ElMessage.success(response.msg || i18n.global.t("hrmViews.recordingManager.stopSent"));
            refreshRecording();
            refreshRecordingTab();
            if (recordingForm.value.saveCredentialAfterRecording) {
                window.setTimeout(() => createCredentialFromWebRecording(recordingForm.value.recordingId, { credentialName: recordingForm.value.credentialName || i18n.global.t("hrmViews.recordingManager.credentialFallbackName", { id: recordingForm.value.recordingId }), bindingName: recordingForm.value.credentialName || i18n.global.t("hrmViews.recordingManager.credentialFallbackName", { id: recordingForm.value.recordingId }), targetUrl: recordingForm.value.startUrl }).then(() => ElMessage.success(i18n.global.t("hrmViews.recordingManager.credentialCreated"))).catch((error) => ElMessage.warning(error?.msg || i18n.global.t("hrmViews.recordingManager.credentialRetryHint"))), 3000);
            }
        });
    }

    /**
     * 刷新录制详情。
     * @returns {Promise<Record<string, any>|null>} 最新录制详情
     */
    function refreshRecording() {
        if (!recordingForm.value.recordingId) return Promise.resolve(null);
        return fetchRecordingDetail(recordingForm.value.recordingId).then((detail) => {
            updateLiveRecording(detail);
            return detail;
        });
    }

    /**
     * 停止录制详情轮询。
     * @returns {void}
     */
    function stopRecordingDetailPoll() {
        if (recordingDetailTimer) {
            window.clearInterval(recordingDetailTimer);
            recordingDetailTimer = null;
        }
    }

    /**
     * 刷新录制详情弹窗数据。
     * @returns {Promise<Record<string, any>|null>} 最新详情
     */
    function refreshRecordingDetail() {
        const recordingId = normalizeIdValue(recordingDetail.value?.recordingId);
        if (!recordingId || !showRecordingDetailDialog.value) {
            return Promise.resolve(null);
        }
        return fetchRecordingDetail(recordingId).then((detail) => {
            syncVisibleRecordingDetail(detail);
            syncCaseOptions(recordingDetail.value);
            selectedRecording.value = recordingDetail.value;
            if (shouldStopRecordingPoll(detail)) {
                stopRecordingDetailPoll();
            }
            return recordingDetail.value;
        });
    }

    /**
     * 删除当前录制视图中的某个步骤。
     * @param {Record<string, any>} step 录制步骤
     * @returns {Promise<void>}
     */
    async function handleDeleteLiveRecordingStep(step) {
        if (!recordingForm.value.recordingId) {
            ElMessage.warning(i18n.global.t("hrmViews.recordingManager.noStepToDelete"));
            return;
        }
        const stepName = step?.stepName || step?.step_name || i18n.global.t("hrmViews.stageEditor.unnamedStep");
        const stepKey = getRecordingStepKey(step);
        if (!stepKey) {
            ElMessage.warning(i18n.global.t("hrmViews.recordingManager.stepNotRecognized"));
            return;
        }

        try {
            await ElMessageBox.confirm(
                i18n.global.t("hrmViews.recordingManager.deleteStepConfirm", { name: stepName }),
                i18n.global.t("hrmViews.common.notice"),
                {
                    confirmButtonText: i18n.global.t("hrmViews.common.delete"),
                    cancelButtonText: i18n.global.t("hrmViews.common.cancel"),
                    type: "warning",
                },
            );
        } catch {
            return;
        }

        loading.value.recordingDetail = true;
        try {
            const response = await deleteWebRecordingStep({
                recordingId: recordingForm.value.recordingId,
                stepId: normalizeIdValue(step?.stepId ?? step?.step_id),
                stepIndex: Number(step?.stepIndex ?? step?.step_index) || undefined,
                eventId: normalizeIdValue(step?.eventId ?? step?.event_id),
                eventIndex: Number(step?.eventIndex ?? step?.event_index) || undefined,
            });
            if (!hiddenRecordingStepKeys.value.includes(stepKey)) {
                hiddenRecordingStepKeys.value = [
                    ...hiddenRecordingStepKeys.value,
                    stepKey,
                ];
            }
            syncVisibleRecordingDetail();
            await refreshRecording();
            ElMessage.success(response.msg || i18n.global.t("hrmViews.recordingManager.stepDeleted"));
        } catch (error) {
            const msg =
                error?.response?.data?.msg ||
                error?.message ||
                i18n.global.t("hrmViews.recordingManager.stepDeleteFailed");
            ElMessage.error(msg);
        } finally {
            loading.value.recordingDetail = false;
        }

    }

    /**
     * 启动录制详情轮询。
     * @returns {void}
     */
    function startRecordingDetailPoll() {
        stopRecordingDetailPoll();
        if (
            !recordingDetail.value?.recordingId ||
            shouldStopRecordingPoll(recordingDetail.value)
        ) {
            return;
        }
        recordingDetailTimer = window.setInterval(() => {
            refreshRecordingDetail();
        }, 3000);
    }

    /**
     * 打开录制详情。
     * @param {number|Record<string, any>} recordingSource 录制来源
     * @returns {void}
     */
    function openRecordingDetail(recordingSource) {
        const recordingId =
            typeof recordingSource === "number"
                ? recordingSource
                : recordingSource?.recordingId;
        if (!recordingId) return;
        stopRecordingDetailPoll();
        loading.value.recordingDetail = true;
        fetchRecordingDetail(recordingId)
            .then((detail) => {
                syncVisibleRecordingDetail(detail);
                syncCaseOptions(recordingDetail.value);
                selectedRecording.value = recordingDetail.value;
                showRecordingDetailDialog.value = true;
                startRecordingDetailPoll();
            })
            .finally(() => {
                loading.value.recordingDetail = false;
            });
    }

    /**
     * 构造录制结果应用默认值。
     * @param {Record<string, any>} detail 录制详情
     * @returns {Record<string, any>} 默认表单
     */
    function buildRecordingActionDefaults(detail) {
        const linkedCase = mergeCaseOptions(
            allCaseOptions.value,
            caseSelectOptions.value,
        ).find((item) => isSameId(item.webCaseId, detail.webCaseId));
        return {
            recordingId: detail.recordingId,
            webCaseId: normalizeIdValue(
                detail.webCaseId || selectedCase.value?.webCaseId,
            ),
            caseName: i18n.global.t("hrmViews.recordingManager.caseNameFromRecording", { name: linkedCase?.caseName || detail.sessionName || i18n.global.t("hrmViews.recordingManager.recordingResultName"), id: detail.recordingId }),
            projectId: linkedCase?.projectId,
            moduleId: linkedCase?.moduleId,
            startUrl: detail.startUrl || linkedCase?.startUrl || "",
            browserName:
                detail.browserName || linkedCase?.browserName || "chromium",
            headless: detail.headless ?? linkedCase?.headless ?? false,
            notes:
                linkedCase?.notes ||
                i18n.global.t("hrmViews.recordingManager.notesFromRecording", { name: detail.sessionName || detail.recordingId }),
        };
    }

    /**
     * 解析录制来源。
     * @param {number|Record<string, any>} recordingSource 录制来源
     * @returns {Promise<Record<string, any>|null>} 录制详情
     */
    function resolveRecordingSource(recordingSource) {
        if (typeof recordingSource === "number") {
            return fetchRecordingDetail(recordingSource).then((detail) =>
                getVisibleRecordingDetail(detail),
            );
        }
        if (recordingSource?.recordingId && Array.isArray(recordingSource.steps)) {
            return Promise.resolve(getVisibleRecordingDetail(recordingSource));
        }
        if (recordingSource?.recordingId) {
            return fetchRecordingDetail(recordingSource.recordingId).then((detail) =>
                getVisibleRecordingDetail(detail),
            );
        }
        return Promise.resolve(null);
    }

    /**
     * 打开录制结果应用弹窗。
     * @param {"create"|"append"|"replace"} mode 应用模式
     * @param {number|Record<string, any>} recordingSource 录制来源
     * @returns {void}
     */
    function openRecordingActionDialog(mode, recordingSource) {
        resolveRecordingSource(recordingSource).then((detail) => {
            if (!detail?.recordingId) {
                ElMessage.error(i18n.global.t("hrmViews.recordingManager.noUsableRecording"));
                return;
            }
            if (!canUseRecordingResult(detail.status)) {
                ElMessage.warning(i18n.global.t("hrmViews.recordingManager.recordingStillRunning"));
                return;
            }
            if (!Array.isArray(detail.steps) || !detail.steps.length) {
                ElMessage.warning(i18n.global.t("hrmViews.recordingManager.noStepsToSave"));
                return;
            }
            recordingActionMode.value = mode;
            selectedRecording.value = detail;
            recordingActionForm.value = buildRecordingActionDefaults(detail);
            showRecordingActionDialog.value = true;
        });
    }

    /**
     * 提交录制结果应用。
     * @returns {void}
     */
    function submitRecordingAction() {
        if (!recordingActionForm.value.recordingId) {
            ElMessage.error(i18n.global.t("hrmViews.recordingManager.missingRecordingId"));
            return;
        }

        const mode = recordingActionMode.value;
        if (mode === "create" && !recordingActionForm.value.caseName?.trim()) {
            ElMessage.error(i18n.global.t("hrmViews.recordingManager.caseNameRequired"));
            return;
        }
        if (mode !== "create" && !recordingActionForm.value.webCaseId) {
            ElMessage.error(i18n.global.t("hrmViews.recordingManager.targetCaseRequired"));
            return;
        }

        loading.value.recordingAction = true;
        const promise =
            mode === "create"
                ? saveWebRecordingAsCase({
                      recordingId: recordingActionForm.value.recordingId,
                      caseName: recordingActionForm.value.caseName,
                      projectId: recordingActionForm.value.projectId,
                      moduleId: recordingActionForm.value.moduleId,
                      startUrl: recordingActionForm.value.startUrl,
                      browserName: recordingActionForm.value.browserName,
                      headless: recordingActionForm.value.headless,
                      notes: recordingActionForm.value.notes,
                  })
                : applyWebRecording({
                      recordingId: recordingActionForm.value.recordingId,
                      webCaseId: recordingActionForm.value.webCaseId,
                      replaceSteps: mode === "replace",
                  });

        promise
            .then(async (response) => {
                ElMessage.success(response.msg || i18n.global.t("hrmViews.common.operationSuccess"));
                showRecordingActionDialog.value = false;
                await loadAllCaseOptions(true);
                await refreshCaseTab();
                await refreshRecordingTab();
                if (mode === "create" && response.data?.webCaseId) {
                    activeTab.value = "case";
                    handleEdit(response.data);
                }
            })
            .finally(() => {
                loading.value.recordingAction = false;
            });
    }

    /**
     * 打开录制回放弹窗。
     * @param {number|Record<string, any>} recordingSource 录制来源
     * @returns {void}
     */
    function openReplayDialog(recordingSource) {
        resolveRecordingSource(recordingSource).then((detail) => {
            if (!detail?.recordingId) {
                ElMessage.error(i18n.global.t("hrmViews.recordingManager.noUsableRecording"));
                return;
            }
            if (!canUseRecordingResult(detail.status)) {
                ElMessage.warning(i18n.global.t("hrmViews.recordingManager.recordingStillRunning"));
                return;
            }
            if (!Array.isArray(detail.steps) || !detail.steps.length) {
                ElMessage.warning(i18n.global.t("hrmViews.recordingManager.noStepsToReplay"));
                return;
            }
            const recordingOptions = isPlainObject(detail.options)
                ? cloneData(detail.options)
                : {};
            const runtimeSettings = isPlainObject(
                recordingOptions.runtimeOptions ||
                    recordingOptions.runtime_options,
            )
                ? cloneData(
                      recordingOptions.runtimeOptions ||
                          recordingOptions.runtime_options,
                  )
                : {};
            const credentialBindingId = normalizeIdValue(
                runtimeSettings.credentialBindingId ?? runtimeSettings.credential_binding_id,
            );
            const persistContextEnabled = parseBooleanFlag(
                runtimeSettings.persistContextEnabled ??
                    runtimeSettings.persist_context_enabled ??
                    runtimeSettings.preserveBrowserContext ??
                    runtimeSettings.preserve_browser_context ??
                    runtimeSettings.keepBrowserCache ??
                    runtimeSettings.keep_browser_cache,
                false,
            );
            const persistContextAutoSyncSession = parseBooleanFlag(
                runtimeSettings.persistContextAutoSyncSession ??
                    runtimeSettings.persist_context_auto_sync_session ??
                    runtimeSettings.persistContextSyncToSession ??
                    runtimeSettings.persist_context_sync_to_session,
                true,
            );
            const locatorIndexMode = normalizeLocatorIndexMode(
                runtimeSettings.locatorIndexMode ??
                    runtimeSettings.locator_index_mode ??
                    runtimeSettings.locatorIndexStrategy ??
                    runtimeSettings.locator_index_strategy ??
                    runtimeSettings.locatorImmediateIndex ??
                    runtimeSettings.locator_immediate_index,
            );
            selectedRecording.value = detail;
            replayForm.value = {
                recordingId: detail.recordingId,
                agentId: undefined,
                browserName: detail.browserName || "chromium",
                headless: detail.headless ?? false,
                closeBrowserOnFinish: true,
                immediateLocatorIndexMode: locatorIndexMode === "always",
                credentialBindingId,
                persistContextEnabled: Boolean(credentialBindingId && persistContextEnabled),
                persistContextAutoSyncSession,
            };
            showReplayDialog.value = true;
        });
    }

    /**
     * 提交录制回放。
     * @returns {void}
     */
    function submitReplay() {
        if (!replayForm.value.recordingId) {
            ElMessage.error(i18n.global.t("hrmViews.recordingManager.missingRecordingId"));
            return;
        }
        if (!replayForm.value.agentId) {
            ElMessage.error(i18n.global.t("hrmViews.runManager.selectAgentRequired"));
            return;
        }

        const credentialBindingId = normalizeIdValue(replayForm.value.credentialBindingId);
        const persistContextEnabled = Boolean(
            credentialBindingId && replayForm.value.persistContextEnabled,
        );
        const persistContextAutoSyncSession = Boolean(
            persistContextEnabled && replayForm.value.persistContextAutoSyncSession,
        );
        const runtimeOverrides = {
            locatorIndexMode: replayForm.value.immediateLocatorIndexMode
                ? "always"
                : "auto",
        };

        loading.value.replay = true;
        replayWebRecording({
            recordingId: replayForm.value.recordingId,
            agentId: replayForm.value.agentId,
            browserName: replayForm.value.browserName,
            headless: replayForm.value.headless,
            closeBrowserOnFinish: replayForm.value.closeBrowserOnFinish,
            credentialBindingId,
            persistContextEnabled,
            persistContextAutoSyncSession,
            runtimeOverrides,
        })
            .then(async (response) => {
                // 回放已异步化：接口只负责创建执行记录并立即返回，真正的执行
                // 进度与结果由 Agent 事件推进，到「执行记录」里查看。
                showReplayDialog.value = false;
                ElMessage.success(response.msg || i18n.global.t("hrmViews.recordingManager.replayStarted"));
                await refreshRecordingTab();
                if (typeof refreshRunTab === "function") {
                    await refreshRunTab();
                }
            })
            .catch((error) => {
                // 提交阶段失败（校验/下发前失败）必须自己提示：本页关闭了全局错误弹窗。
                const message =
                    error?.message ||
                    error?.msg ||
                    i18n.global.t("hrmViews.recordingManager.replayRequestFailed");
                ElMessage.error(i18n.global.t("hrmViews.recordingManager.replaySubmitFailed", { message }));
            })
            .finally(() => {
                loading.value.replay = false;
            });
    }

    watch(
        () => recordingActionForm.value.projectId,
        (projectId) => {
            if (!projectId) return;
            if (
                !filteredRecordingActionModules.value.some((item) =>
                    isSameId(item.moduleId, recordingActionForm.value.moduleId),
                )
            ) {
                recordingActionForm.value.moduleId = undefined;
            }
        },
    );

    onBeforeUnmount(() => {
        stopRecordingPoll();
        stopRecordingDetailPoll();
    });

    return {
        selectedRecording,
        recordingDetail,
        replayResult,
        showRecordingDialog,
        showRecordingDetailDialog,
        showRecordingActionDialog,
        showReplayDialog,
        showReplayResultDialog,
        recordingLiveTab,
        recordingDetailTab,
        recordingAdvancedPanels,
        recordingActionMode,
        recordingActionForm,
        recordingForm,
        replayForm,
        filteredRecordingActionModules,
        webCredentialBindingOptions,
        recordingLinkedCaseLabel,
        recordingDialogTitle,
        recordingDetailTitle,
        recordingPreviewSteps,
        recordingEventRows,
        recordingDetailJsonText,
        recordingResultReady,
        recordingAssertionTipText,
        recordingLiveStatusText,
        recordingLiveStatusType,
        recordingActionDialogTitle,
        recordingActionDialogTip,
        recordingActionSubmitText,
        selectedReplayLabel,
        replayResultTitle,
        replayStepResults,
        replayFailureMessage,
        replayResultJsonText,
        recordingDetailText,
        liveRecordingSteps,
        handleDeleteLiveRecordingStep,
        searchCaseOptions,
        handleCaseSelectVisibleChange,
        caseSelectOptions,
        openRecordingDialog,
        stopRecordingPoll,
        startRecording,
        stopRecording,
        refreshRecording,
        openRecordingDetail,
        stopRecordingDetailPoll,
        refreshRecordingDetail,
        openRecordingActionDialog,
        submitRecordingAction,
        openReplayDialog,
        submitReplay,
        getActionLabel,
        describeStepTarget,
        summarizeStepParams,
        getCaseName,
        getRecordingStatusMeta,
        formatTime,
        getStepStatusTagType,
        getStepFailureReason,
        formatDuration,
        canUseRecordingResult,
    };
}
