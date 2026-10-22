import request from '@/utils/request'

// 配置任务 API 封装：任务/版本/阶段/运行/产物/报告/定时。
// 后端所有 BIGINT ID 均以字符串返回，前端不得使用 Number() 转换。

function silent(config) {
  return request({
    ...config,
    headers: { showErrorMessage: false, showErrorNotification: false, ...(config.headers || {}) }
  })
}

// ---------- 任务 ----------

export function listTasks(query) {
  return silent({ url: '/configuration-tasks', method: 'get', params: query })
}

export function getTask(taskId) {
  return silent({ url: '/configuration-tasks/' + taskId, method: 'get' })
}

export function addTask(data) {
  return silent({ url: '/configuration-tasks', method: 'post', data })
}

export function updateTask(taskId, data) {
  return silent({ url: '/configuration-tasks/' + taskId, method: 'put', data })
}

// ---------- 版本 ----------

export function createVersion(taskId, data) {
  return silent({ url: `/configuration-tasks/${taskId}/versions`, method: 'post', data })
}

export function listVersions(taskId, limit = 50) {
  return silent({ url: `/configuration-tasks/${taskId}/versions`, method: 'get', params: { limit } })
}

export function getVersion(versionId) {
  return silent({ url: `/configuration-tasks/versions/${versionId}`, method: 'get' })
}

export function updateVersion(versionId, data) {
  return silent({ url: `/configuration-tasks/versions/${versionId}`, method: 'put', data })
}

export function publishVersion(versionId) {
  return silent({ url: `/configuration-tasks/versions/${versionId}/publish`, method: 'post' })
}

export function copyVersion(versionId) {
  return silent({ url: `/configuration-tasks/versions/${versionId}/copy`, method: 'post' })
}

export function deleteVersion(versionId) {
  return silent({ url: `/configuration-tasks/versions/${versionId}`, method: 'delete' })
}

export function deprecateVersion(versionId) {
  return silent({ url: `/configuration-tasks/versions/${versionId}/deprecate`, method: 'post' })
}

export function unpublishVersion(versionId) {
  return silent({ url: `/configuration-tasks/versions/${versionId}/unpublish`, method: 'post' })
}

export function getCredentialMappings(taskId) {
  return silent({ url: `/configuration-tasks/${taskId}/credential-mappings`, method: 'get' })
}

export function saveCredentialMappings(taskId, mappings) {
  return silent({ url: `/configuration-tasks/${taskId}/credential-mappings`, method: 'put', data: { mappings } })
}

// ---------- 阶段 ----------

export function saveVersionStages(versionId, stages) {
  return silent({ url: `/configuration-tasks/versions/${versionId}/stages`, method: 'post', data: stages })
}

export function listVersionStages(versionId) {
  return silent({ url: `/configuration-tasks/versions/${versionId}/stages`, method: 'get' })
}

export function listRunStages(taskRunId) {
  return silent({ url: `/configuration-tasks/runs/${taskRunId}/stages`, method: 'get' })
}

// 把一条录制会话追加为草稿版本的新阶段（步骤拼接到版本末尾，阶段顺序在最后）
export function appendRecordingStage(versionId, data) {
  return silent({ url: `/configuration-tasks/versions/${versionId}/stages/append-recording`, method: 'post', data })
}

// 按提交顺序重排版本阶段（stage_keys 为全部阶段标识的新顺序）
export function reorderVersionStages(versionId, stageKeys, reorderSteps = false) {
  return silent({ url: `/configuration-tasks/versions/${versionId}/stages/reorder`, method: 'post', data: { stageKeys, reorderSteps } })
}


export function approveRunStage(runStageId, data) {
  return silent({ url: `/configuration-tasks/runs/stages/${runStageId}/approve`, method: 'post', data })
}

export function retryRunStage(runStageId) {
  return silent({ url: `/configuration-tasks/runs/stages/${runStageId}/retry`, method: 'post' })
}

// ---------- 运行 ----------

export function createRun(taskId, data) {
  return silent({ url: `/configuration-tasks/${taskId}/runs`, method: 'post', data })
}

export function stopRun(taskRunId, data = {}) {
  return silent({ url: `/configuration-tasks/runs/${taskRunId}/stop`, method: 'post', data })
}

// 运行记录查询：taskId 为空时走全量接口，此时 taskId 仅作为可选筛选参数。
export function listRuns(taskId, query = {}) {
  if (taskId) {
    return silent({ url: `/configuration-tasks/${taskId}/runs`, method: 'get', params: query })
  }
  return silent({ url: '/configuration-tasks/runs', method: 'get', params: query })
}

// 手动登录确认继续：登录完成后通知 Agent 续跑剩余步骤。
export function confirmRun(taskRunId) {
  return silent({ url: `/configuration-tasks/runs/${taskRunId}/confirm`, method: 'post' })
}

export function getRun(taskRunId) {
  return silent({ url: `/configuration-tasks/runs/${taskRunId}`, method: 'get' })
}

// ---------- 产物与报告 ----------

export function listRunArtifacts(taskRunId) {
  return silent({ url: `/configuration-tasks/runs/${taskRunId}/artifacts`, method: 'get' })
}

export function generateRunReport(taskRunId, notifyFeishu = false) {
  return silent({
    url: `/configuration-tasks/runs/${taskRunId}/report`,
    method: 'post',
    params: { notifyFeishu }
  })
}

// 产物正文下载：返回 Blob（agent_local 实时经 Agent file_read 取回；report 读服务端归档）。
// 后端失败响应是 HTTP 200 + JSON（code=601），需按 content-type 甄别转成异常。
async function requestArtifactBlob(config) {
  const instance = await import('@/utils/request').then((m) => m.default)
  const res = await instance({
    ...config,
    responseType: 'blob',
    headers: { showErrorMessage: false, showErrorNotification: false, ...(config.headers || {}) }
  })
  if (res && res.type === 'application/json') {
    const text = await res.text()
    let msg = '产物访问失败'
    try {
      const body = JSON.parse(text)
      msg = body.msg || msg
    } catch {
      /* 保留默认消息 */
    }
    throw new Error(msg)
  }
  return res
}

export function downloadArtifact(artifactId) {
  return requestArtifactBlob({
    url: `/configuration-tasks/artifacts/${artifactId}/download`,
    method: 'get'
  })
}

// 产物受控预览：仅限 png/jpeg/webp/text/json，返回 Blob 供弹层展示。
export function previewArtifact(artifactId) {
  return requestArtifactBlob({
    url: `/configuration-tasks/artifacts/${artifactId}/preview`,
    method: 'get'
  })
}

// ---------- 定时触发 ----------

export function getTaskSchedule(taskId) {
  return silent({ url: `/configuration-tasks/${taskId}/schedule`, method: 'get' })
}

export function saveTaskSchedule(taskId, data) {
  return silent({ url: `/configuration-tasks/${taskId}/schedule`, method: 'put', data })
}

// ---------- 录制转模板 ----------

export function convertRecordingToTemplate(data) {
  return silent({ url: '/configuration-tasks/templates/from-recording', method: 'post', data })
}

// ---------- 资源管理 ----------

export function listResources(query) {
  return silent({ url: '/configuration-tasks/resources', method: 'get', params: query })
}

export function getResource(resourceId) {
  return silent({ url: `/configuration-tasks/resources/${resourceId}`, method: 'get' })
}

// 登记资源元数据（PENDING），随后走 begin/chunk/commit 把文件分片推送到 Agent。
export function addResource(data) {
  return silent({ url: '/configuration-tasks/resources', method: 'post', data })
}

export function deleteResource(resourceId, data) {
  return silent({ url: `/configuration-tasks/resources/${resourceId}/delete`, method: 'post', data })
}

export function beginResourceTransfer(resourceId, data) {
  return silent({ url: `/configuration-tasks/resources/${resourceId}/transfers`, method: 'post', data })
}

// 单块上限 512KiB，服务端按 Base64 校验，超出会被拒绝。
export function sendResourceTransferChunk(resourceId, transferId, data) {
  return silent({
    url: `/configuration-tasks/resources/${resourceId}/transfers/${transferId}/chunks`,
    method: 'post',
    data
  })
}

export function commitResourceTransfer(resourceId, transferId, data) {
  return silent({
    url: `/configuration-tasks/resources/${resourceId}/transfers/${transferId}/commit`,
    method: 'post',
    data
  })
}

// 浏览 Agent 受控上传目录（upload_inputs），编辑器"Agent 目录文件"模式使用。
export function listAgentUploadFiles(query) {
  return silent({ url: '/configuration-tasks/agent-upload-files', method: 'get', params: query })
}

// ---------- 步骤片段 ----------

export function listStepFragments(query = {}) {
  return silent({ url: '/configuration-tasks/fragments', method: 'get', params: query })
}

export function getStepFragment(fragmentId) {
  return silent({ url: `/configuration-tasks/fragments/${fragmentId}`, method: 'get' })
}

export function addStepFragment(data) {
  return silent({ url: '/configuration-tasks/fragments', method: 'post', data })
}

export function updateStepFragment(fragmentId, data) {
  return silent({ url: `/configuration-tasks/fragments/${fragmentId}`, method: 'put', data })
}

export function deleteStepFragment(fragmentId) {
  return silent({ url: `/configuration-tasks/fragments/${fragmentId}`, method: 'delete' })
}

export function listStepFragmentCategories() {
  return silent({ url: '/configuration-tasks/fragments/categories', method: 'get' })
}

// 从版本沉淀片段：指定阶段（优先）或一组 stepIds 作为沉淀范围。
export function createStepFragmentFromVersion(data) {
  return silent({ url: '/configuration-tasks/fragments/from-version', method: 'post', data })
}

// 版本的片段引用状态（编辑器同步提示数据源）。
export function listVersionFragmentRefs(versionId) {
  return silent({ url: `/configuration-tasks/versions/${versionId}/fragment-refs`, method: 'get' })
}

// 把片段插入为草稿版本新阶段（步骤展开追加到版本末尾）。
export function insertFragmentRef(versionId, data) {
  return silent({ url: `/configuration-tasks/versions/${versionId}/fragment-refs/insert`, method: 'post', data })
}

// 把引用阶段步骤刷新为片段当前内容（显式同步）。
export function refreshFragmentRef(versionId, stageKey, data = {}) {
  return silent({ url: `/configuration-tasks/versions/${versionId}/fragment-refs/${stageKey}/refresh`, method: 'post', data })
}

// 解除片段引用：阶段降级为普通阶段，步骤原样保留。
export function detachFragmentRef(versionId, stageKey) {
  return silent({ url: `/configuration-tasks/versions/${versionId}/fragment-refs/${stageKey}/detach`, method: 'post' })
}
