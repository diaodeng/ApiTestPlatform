// 全局共享的 Agent 选项加载逻辑（模块级单例）。
// 所有需要"选择执行 Agent"的场景统一经由公共组件 AgentSelect 或本 composable 取列表，
// 避免各页面重复请求 /qtr/agent/list，并保证在线/离线状态口径一致。
import { ref } from "vue";
import { all as listAllAgents } from "@/api/hrm/agent";

// 模块级单例：同一页面多个组件共享同一份列表与加载状态。
const agentOptions = ref([]);
const loaded = ref(false);
const loading = ref(false);
// 数据新鲜度：下拉展开时若超过该时长会静默重取一次，保证在线状态尽量新鲜。
const FRESH_DURATION_MS = 30 * 1000;
let loadedAt = 0;

/**
 * 确保 Agent 列表已加载；已加载且未过期时直接复用。
 * force 为 true 时跳过缓存强制重取（打开弹窗等需要最新在线状态的场景）。
 * 内部吞掉异常（console.warn 记录），首次加载失败清空并保持未加载态
 * （下次展开下拉会重试），刷新失败则保留旧列表避免下拉被清空。
 */
async function ensureAgentOptions(force = false) {
    if (loading.value) return;
    if (!force && loaded.value && Date.now() - loadedAt < FRESH_DURATION_MS) return;
    loading.value = true;
    try {
        const res = await listAllAgents();
        agentOptions.value = Array.isArray(res.data) ? res.data : [];
        loaded.value = true;
        loadedAt = Date.now();
    } catch (e) {
        console.warn("[useAgentOptions] Agent 列表查询失败", e);
        if (!loaded.value) {
            agentOptions.value = [];
        }
    } finally {
        loading.value = false;
    }
}

export function useAgentOptions() {
    return { agentOptions, ensureAgentOptions, agentsLoading: loading };
}

// 具名导出：调用方无需拿列表引用、只想触发一次刷新时使用（如弹窗打开时）。
export { ensureAgentOptions };
