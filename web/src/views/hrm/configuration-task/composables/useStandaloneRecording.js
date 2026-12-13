// 门店配置任务页的独立录制组合函数。
//
// 设计说明：
// - Web 测试管理页的 useRecordingManager 承载了录制/回放/存为用例/凭证落库等完整能力，
//   强耦合用例管理状态（40+ 依赖项）；门店配置只需要"录一段操作、转成版本草稿"，
//   因此这里只实现 开始录制 → 轮询进度 → 停止 的最小闭环，复用同一套后端接口，
//   录制记录仍然落在 hrm_web_recording_session，与 Web 测试管理共用一条数据链路。
// - 不关联 Web 用例（webCaseId 留空）：后端 hrm_web_recording_session.web_case_id
//   本来就是 nullable，录制转模板只依赖录制步骤重建，与来源用例无关。
import { ref } from "vue";
import { ElMessage } from "element-plus";
import i18n from "@/language/i18n";
import {
    startWebRecording,
    stopWebRecording,
    getWebRecording,
    createCredentialFromWebRecording,
    writebackRecordingCredential
} from "@/api/hrm/web_case.js";

// 录制状态展示 key 映射，与 Web 用例录制页保持一致；value 走 i18n，枚举值原样保留。
export const RECORDING_STATUS = {
    1: "hrmViews.recordingStatus.draft",
    2: "hrmViews.recordingStatus.running",
    3: "hrmViews.recordingStatus.done",
    4: "hrmViews.recordingStatus.failed",
    5: "hrmViews.recordingStatus.stopped"
};

/**
 * 获取录制状态展示文案：枚举值命中映射时走 i18n，否则原样返回。
 * @param {number|string} status 录制状态枚举值
 * @returns {string} 展示文案
 */
export function recordingStatusText(status) {
    const key = RECORDING_STATUS[status];
    return key ? i18n.global.t(key) : `${status ?? ""}`;
}

export function useStandaloneRecording({ credentialBindingOptions } = {}) {
    // 弹窗与表单状态（弹窗显隐由父组件 v-model 控制，这里只管内容状态）
    const submitting = ref(false);
    const recordingId = ref(undefined);
    const liveStatusText = ref("");
    const liveStatusType = ref("info");
    const recordedSteps = ref([]);
    // 启动/录制失败后的复位标记：弹窗回到表单态（可修改参数重新开始），保留失败原因展示。
    const startFailed = ref(false);
    const startFailedReason = ref("");
    // 录制会话已收敛到终态（已完成/已停止/失败）：控制底部按钮从"停止录制"切回表单态。
    // 轮询收敛后置位；不自动复位 recordingId，转模板提示语仍依赖它展示。
    const finished = ref(false);

    const recordingForm = ref({
        sessionName: "",
        agentId: undefined,
        browserName: "chromium",
        headless: false,
        startUrl: "",
        credentialBindingId: undefined,
        manualLoginEnabled: false,
        manualLoginWaitSec: 120,
        closeBrowserOnStop: true,
        captureAssertions: true,
        // 停止后把最终浏览器状态保存为新统一凭证（与 Web 录制页"停止后保存凭证"同语义）。
        saveCredentialAfterRecording: false,
        credentialName: "",
        recordingId: undefined
    });

    let pollTimer = null;

    function stopPoll() {
        if (pollTimer) {
            window.clearInterval(pollTimer);
            pollTimer = null;
        }
    }

    // 复位到全新状态：清空表单、录制 ID、步骤、实时状态与失败标记。
    // 由弹窗组件在"弹窗打开"时调用（弹窗内容由父组件 v-model 控制，
    // 状态不随 el-dialog 关闭销毁，必须显式复位，避免残留上一次的数据）。
    function resetRecordingState() {
        recordingForm.value = {
            sessionName: "",
            agentId: undefined,
            browserName: "chromium",
            headless: false,
            startUrl: "",
            credentialBindingId: undefined,
            manualLoginEnabled: false,
            manualLoginWaitSec: 120,
            closeBrowserOnStop: true,
            captureAssertions: true,
            saveCredentialAfterRecording: false,
            credentialName: "",
            recordingId: undefined
        };
        recordingId.value = undefined;
        recordedSteps.value = [];
        liveStatusText.value = "";
        liveStatusType.value = "info";
        startFailed.value = false;
        startFailedReason.value = "";
        finished.value = false;
    }

    // 轮询录制会话状态：录制中每 3 秒刷新一次，收敛到终态后停止轮询；
    // 失败终态同时复位按钮状态（startFailed 标记），允许直接重新填写并再次开始录制。
    // 步骤数取详情接口实时重建的 steps 数组（录制中事件实时落库并重建），
    // resultSummary 只在录制结束时写入且不含步骤数，不能作为录制中的计数来源。
    function startPoll() {
        stopPoll();
        pollTimer = window.setInterval(async () => {
            if (!recordingId.value) return;
            try {
                const res = await getWebRecording(recordingId.value);
                const detail = res.data || {};
                const status = detail.status;
                if (status === 2) {
                    const steps = Array.isArray(detail.steps) ? detail.steps : [];
                    recordedSteps.value = steps;
                    liveStatusText.value = i18n.global.t("hrmViews.standaloneRecording.liveCapturing", { count: steps.length });
                    liveStatusType.value = "warning";
                } else {
                    stopPoll();
                    finished.value = true;
                    if (status === 3) {
                        const steps = Array.isArray(detail.steps) ? detail.steps : [];
                        recordedSteps.value = steps;
                        liveStatusText.value = i18n.global.t("hrmViews.standaloneRecording.liveFinished", { count: steps.length });
                        liveStatusType.value = "success";
                    } else if (status === 5) {
                        liveStatusText.value = i18n.global.t("hrmViews.standaloneRecording.liveStopped");
                        liveStatusType.value = "info";
                    } else {
                        // 失败（4）或其他异常终态：给出原因并复位到可重新录制的状态。
                        liveStatusText.value = "";
                        liveStatusType.value = "danger";
                        startFailed.value = true;
                        startFailedReason.value = detail.errorMessage || i18n.global.t("hrmViews.standaloneRecording.abnormalEnd", { status: status ?? i18n.global.t("hrmViews.standaloneRecording.unknownStatus") });
                    }
                }
            } catch {
                // 轮询失败不中断录制，下一轮重试。
            }
        }, 3000);
    }

    // 开始录制：校验必填项后调用与 Web 测试管理相同的开始录制接口。
    async function startRecording() {
        const form = recordingForm.value;
        if (!form.agentId) {
            ElMessage.error(i18n.global.t("hrmViews.runManager.selectAgentRequired"));
            return;
        }
        if (!form.startUrl?.trim()) {
            ElMessage.error(i18n.global.t("hrmViews.recordingManager.startUrlRequired"));
            return;
        }
        if (form.manualLoginEnabled && (!form.manualLoginWaitSec || form.manualLoginWaitSec < 1)) {
            ElMessage.error(i18n.global.t("hrmViews.standaloneRecording.loginWaitInvalid"));
            return;
        }
        submitting.value = true;
        startFailed.value = false;
        startFailedReason.value = "";
        finished.value = false;
        try {
            const response = await startWebRecording({
                // 不关联 Web 用例：门店配置的录制只用于转版本草稿。
                webCaseId: undefined,
                // 标记来源为配置任务录制，供录制记录列表按来源区分展示。
                source: "config_task",
                agentId: form.agentId,
                sessionName: form.sessionName || undefined,
                browserName: form.browserName,
                headless: form.headless,
                startUrl: form.startUrl.trim(),
                credentialBindingId: form.credentialBindingId || undefined,
                manualLoginEnabled: Boolean(form.manualLoginEnabled),
                manualLoginWaitSec: form.manualLoginWaitSec,
                recordingOptions: {
                    closeBrowserOnStop: form.closeBrowserOnStop,
                    captureAssertions: form.captureAssertions,
                    assertionAttachMode: form.captureAssertions ? "inside_step" : "parallel_step",
                    autoAssertTextOnClick: false
                }
            });
            recordingId.value = response.data?.recordingId;
            recordingForm.value.recordingId = recordingId.value;
            liveStatusText.value = i18n.global.t("hrmViews.standaloneRecording.browserLaunched");
            liveStatusType.value = "warning";
            ElMessage.success(i18n.global.t("hrmViews.recordingManager.started"));
            startPoll();
        } catch (e) {
            ElMessage.error(e.message || i18n.global.t("hrmViews.recordingManager.startFailed"));
        } finally {
            submitting.value = false;
        }
    }

    // 停止录制：与 Web 测试管理相同的停止接口，状态由轮询收敛。
    // "停止后保存凭证"开关按是否选择了登录凭证分派：
    // - 未选凭证 → 保存为新统一凭证（显式创建接口）；
    // - 已选凭证 → 回写到该凭证（要求绑定开启"允许回写"，revision 由服务端读取）。
    // 两种动作都延迟 3 秒等待 Agent 上报最终状态（record_finished）。
    async function stopRecording() {
        if (!recordingId.value) return;
        submitting.value = true;
        const form = recordingForm.value;
        // 选中的凭证绑定对象（含 writebackEnabled），由弹窗组件通过 options 传入。
        const selectedBinding = (credentialBindingOptions?.value || []).find(
            (item) => String(item.bindingId) === String(form.credentialBindingId || "")
        );
        try {
            await stopWebRecording({
                recordingId: recordingId.value,
                agentId: form.agentId,
                closeBrowserOnStop: form.closeBrowserOnStop
            });
            ElMessage.success(i18n.global.t("hrmViews.recordingManager.stopSent"));
            if (!form.saveCredentialAfterRecording) return;
            const delay = 3000;
            if (selectedBinding) {
                // 回写原凭证：新路由内部取录制最终状态并按凭证当前 revision 回写。
                window.setTimeout(() => {
                    writebackRecordingCredential(recordingId.value, selectedBinding.bindingId)
                        .then((res) =>
                            ElMessage.success(res?.msg || i18n.global.t("hrmViews.standaloneRecording.writebackSuccess"))
                        )
                        .catch((error) =>
                            ElMessage.warning(
                                error?.message ||
                                    i18n.global.t("hrmViews.standaloneRecording.writebackFailed")
                            )
                        );
                }, delay);
            } else {
                // 保存为新凭证。
                const credentialName = form.credentialName?.trim() || i18n.global.t("hrmViews.recordingManager.credentialFallbackName", { id: recordingId.value });
                window.setTimeout(() => {
                    createCredentialFromWebRecording(recordingId.value, {
                        credentialName,
                        bindingName: credentialName,
                        targetUrl: form.startUrl
                    })
                        .then(() =>
                            ElMessage.success(
                                i18n.global.t("hrmViews.standaloneRecording.credentialSaved", { name: credentialName })
                            )
                        )
                        .catch((error) =>
                            ElMessage.warning(
                                error?.message || i18n.global.t("hrmViews.standaloneRecording.credentialSaveFailed")
                            )
                        );
                }, delay);
            }
        } catch (e) {
            ElMessage.error(e.message || i18n.global.t("hrmViews.standaloneRecording.stopFailed"));
        } finally {
            submitting.value = false;
        }
    }

    // 关闭弹窗时停止轮询；录制会话本身继续由 Agent 侧执行，不随弹窗关闭中断。
    function handleDialogClose() {
        stopPoll();
    }

    return {
        submitting,
        recordingId,
        recordingForm,
        liveStatusText,
        liveStatusType,
        recordedSteps,
        startFailed,
        startFailedReason,
        finished,
        resetRecordingState,
        startRecording,
        stopRecording,
        handleDialogClose
    };
}
