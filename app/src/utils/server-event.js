/**
 * 服务切换事件总线（极简版）。
 * 背景：storage.applyServerEntry（切换/删除/编辑激活服务时触发）需要通知
 * request 层自增服务纪元号（使旧服务在途回调静默失效），但 storage 与 request
 * 互相依赖会形成循环引用（request → storage → request），故用事件解耦：
 * - storage 只发事件，不 import request；
 * - request 模块加载时订阅，收到后自增纪元。
 * 事件为同步派发（uni.$emit 在 App/H5 端均为同步调用），保证切换完成后
 * 立刻发起的新请求快照到新纪元。
 */

/** 服务切换事件名 */
export const SERVER_SWITCHED_EVENT = 'app_server_switched'

/**
 * 订阅服务切换事件。
 * @param {Function} handler 回调（无参数）
 */
export function onServerSwitchedEvent(handler) {
  uni.$on(SERVER_SWITCHED_EVENT, handler)
}

/**
 * 派发服务切换事件（storage.applyServerEntry 内部调用）。
 */
export function emitServerSwitchedEvent() {
  uni.$emit(SERVER_SWITCHED_EVENT)
}
