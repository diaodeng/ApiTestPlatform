/**
 * 剪贴板工具（App/H5/小程序通用）。
 * uni.setClipboardData 成功后各端框架默认自动弹「内容已复制」系统提示
 * （框架 showToast 默认 true），这里不叠加自定义 toast 避免双重提示；
 * 仅空文本与失败两条分支给出反馈，便于从提示判断执行了什么。
 */

/**
 * 复制文本到剪贴板。
 * @param {string} value 待复制文本
 * @returns {void}
 */
export function copyText(value) {
  const text = String(value ?? '').trim()
  if (!text) {
    uni.showToast({ title: '暂无内容可复制', icon: 'none' })
    return
  }
  uni.setClipboardData({
    data: text,
    fail: (e) => {
      console.warn('[clipboard] 复制到剪贴板失败', e)
      uni.showToast({ title: '复制失败，请重试', icon: 'none' })
    }
  })
}
