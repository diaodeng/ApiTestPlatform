// 门店配置独立录制弹窗的选项加载。
// 录制凭证投影复用统一凭证的 Web 绑定；绑定列表接口返回 writebackEnabled，
// 供"回写原凭证/保存新凭证"开关语义切换使用。
// Agent 列表加载已收敛到公共组件 AgentSelect（@/components/common/useAgentOptions）。
import { listCredentialBindings } from "@/api/system/credential";

// 加载 Web 凭证投影绑定选项：只保留 playwright_storage 类型（浏览器登录态投影）。
// 返回完整绑定对象（含 writebackEnabled/credentialName），供弹窗按回写能力控制开关。
export function listWebCredentialOptions() {
    return listCredentialBindings({ businessType: "web_case" }).then(
        (response) =>
            (response.data || []).filter((item) => item.projectionType === "playwright_storage")
    );
}
