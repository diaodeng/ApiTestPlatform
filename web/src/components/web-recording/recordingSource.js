/**
 * 录制来源公共定义（与后端 hrm_web_recording_session.source 白名单一致）。
 * 供公共录制列表组件、录制弹窗与转模板/追加阶段下拉共用，避免各处硬编码。
 */

/**
 * 录制来源选项。
 * @type {Array<{label: string, value: string, type: string}>}
 */
export const recordingSourceOptions = [
    { label: "用例录制", value: "web_case", type: "primary" },
    { label: "配置录制", value: "config_task", type: "warning" },
];

/**
 * 按来源值获取展示配置；空值/未知值按用例录制兜底（存量数据无来源标识）。
 * @param {string} source 来源值
 * @returns {{label: string, type: string}} 展示配置
 */
export function getRecordingSourceMeta(source) {
    const normalized = `${source || "web_case"}`.trim().toLowerCase();
    return (
        recordingSourceOptions.find((item) => item.value === normalized) || {
            label: normalized || "用例录制",
            type: "info",
        }
    );
}
