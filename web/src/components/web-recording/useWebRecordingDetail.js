/**
 * 公共录制详情数据加载组合函数。
 *
 * 从 useRecordingManager 抽出与用例管理无关的最小详情闭环：
 * 加载详情 → 终态前每 3 秒轮询 → 终态收敛后停止。
 * Web 测试管理页沿用其既有管理器（含本地隐藏步骤等复杂状态），
 * 本组合函数供配置任务页的录制详情/回放弹窗等轻量场景复用。
 */
import { onBeforeUnmount, ref } from "vue";
import { getWebRecording } from "@/api/hrm/web_case.js";

/**
 * 判断录制是否已到终态（不再轮询）。
 * @param {Record<string, any>} detail 录制详情
 * @returns {boolean} 是否终态
 */
export function isRecordingTerminalStatus(detail) {
    return [3, 4, 5].includes(Number(detail?.status));
}

/**
 * @param {Object} options 依赖项
 * @param {(detail: Record<string, any>) => boolean} [options.shouldStop] 自定义停止轮询条件（默认按状态终态）
 * @returns 录制详情状态与刷新方法
 */
export function useWebRecordingDetail({ shouldStop } = {}) {
    const recordingDetail = ref(null);
    const detailLoading = ref(false);
    let detailTimer = null;

    function stopDetailPoll() {
        if (detailTimer) {
            window.clearInterval(detailTimer);
            detailTimer = null;
        }
    }

    /**
     * 拉取一次录制详情。
     * @param {string|number} recordingId 录制会话 ID
     * @returns {Promise<Record<string, any>>} 详情数据
     */
    function fetchDetail(recordingId) {
        return getWebRecording(recordingId).then((response) => response.data || {});
    }

    /**
     * 加载录制详情（loading 态，供弹窗打开时调用）。
     * @param {string|number} recordingId 录制会话 ID
     * @returns {Promise<Record<string, any>>} 详情数据
     */
    function loadDetail(recordingId) {
        detailLoading.value = true;
        return fetchDetail(recordingId)
            .then((detail) => {
                recordingDetail.value = detail;
                if (shouldStop ? shouldStop(detail) : isRecordingTerminalStatus(detail)) {
                    stopDetailPoll();
                }
                return detail;
            })
            .finally(() => {
                detailLoading.value = false;
            });
    }

    /**
     * 静默刷新详情（保留旧数据展示）。
     * @returns {Promise<Record<string, any>|null>} 最新详情
     */
    function refreshDetail() {
        const recordingId = recordingDetail.value?.recordingId;
        if (!recordingId) return Promise.resolve(null);
        return fetchDetail(recordingId).then((detail) => {
            recordingDetail.value = detail;
            if (shouldStop ? shouldStop(detail) : isRecordingTerminalStatus(detail)) {
                stopDetailPoll();
            }
            return detail;
        });
    }

    /**
     * 启动 3 秒轮询（录制未到终态时由弹窗侧调用）。
     * @returns {void}
     */
    function startDetailPoll() {
        stopDetailPoll();
        detailTimer = window.setInterval(() => {
            refreshDetail();
        }, 3000);
    }

    onBeforeUnmount(stopDetailPoll);

    return {
        recordingDetail,
        detailLoading,
        loadDetail,
        refreshDetail,
        startDetailPoll,
        stopDetailPoll,
    };
}
