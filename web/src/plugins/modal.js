import { ElMessage, ElMessageBox, ElNotification, ElLoading } from 'element-plus'
import i18n from '@/language/i18n'

// modal 插件运行在组件上下文之外，直接用 i18n 全局实例取当前语言文案
const gt = (key) => i18n.global.t(key)

let loadingInstance;

export default {
  // 消息提示
  msg(content) {
    ElMessage.info(content)
  },
  // 错误消息
  msgError(content) {
    ElMessage.error(content)
  },
  // 成功消息
  msgSuccess(content) {
    ElMessage.success(content)
  },
  // 警告消息
  msgWarning(content) {
    ElMessage.warning(content)
  },
  // 弹出提示
  alert(content) {
    ElMessageBox.alert(content, gt("request.systemTip"))
  },
  // 错误提示
  alertError(content) {
    ElMessageBox.alert(content, gt("request.systemTip"), { type: 'error' })
  },
  // 成功提示
  alertSuccess(content) {
    ElMessageBox.alert(content, gt("request.systemTip"), { type: 'success' })
  },
  // 警告提示
  alertWarning(content) {
    ElMessageBox.alert(content, gt("request.systemTip"), { type: 'warning' })
  },
  // HTML 警告提示（content 含 <br/> 等标签时使用；仅用于内部拼装的受控内容）
  alertWarningHtml(content) {
    ElMessageBox.alert(content, gt("request.systemTip"), { type: 'warning', dangerouslyUseHTMLString: true })
  },
  // 通知提示
  notify(content) {
    ElNotification.info(content)
  },
  // 错误通知
  notifyError(content) {
    ElNotification.error(content);
  },
  // 成功通知
  notifySuccess(content) {
    ElNotification.success(content)
  },
  // 警告通知
  notifyWarning(content) {
    ElNotification.warning(content)
  },
  // 确认窗体
  confirm(content) {
    return ElMessageBox.confirm(content, gt("request.systemTip"), {
      confirmButtonText: gt("common.navbar.confirm"),
      cancelButtonText: gt("common.navbar.cancel"),
      type: "warning",
    })
  },
  // 提交内容
  prompt(content) {
    return ElMessageBox.prompt(content, gt("request.systemTip"), {
      confirmButtonText: gt("common.navbar.confirm"),
      cancelButtonText: gt("common.navbar.cancel"),
      type: "warning",
    })
  },
  // 打开遮罩层
  loading(content) {
    loadingInstance = ElLoading.service({
      lock: true,
      text: content,
      background: "rgba(0, 0, 0, 0.7)",
    })
  },
  // 关闭遮罩层
  closeLoading() {
    loadingInstance.close();
  }
}
