<template>
  <div class="app-container app-log-page">
    <!-- 顶部：用户选择 + 上传批次选择 -->
    <el-card shadow="never" class="filter-card">
      <el-form :inline="true" @submit.prevent>
        <el-form-item :label="$t('monitor.appLog.user')">
          <el-select
            v-model="userId"
            filterable
            :placeholder="$t('monitor.appLog.userPlaceholder')"
            style="width: 240px"
            :loading="usersLoading"
            @change="handleUserChange"
          >
            <el-option
              v-for="user in userOptions"
              :key="user.userId"
              :label="$t('monitor.appLog.userOptionLabel', { name: user.userName || user.userId, n: user.count, latest: user.latestAt })"
              :value="user.userId"
            />
          </el-select>
          <el-button icon="Refresh" circle style="margin-left: 8px" @click="loadUsers" />
        </el-form-item>
        <el-form-item :label="$t('monitor.appLog.uploadBatch')">
          <el-select
            v-model="file"
            :placeholder="$t('monitor.appLog.batchPlaceholder')"
            style="width: 300px"
            :disabled="!userId"
            :loading="uploadsLoading"
            @change="loadContent"
          >
            <el-option
              v-for="item in uploadOptions"
              :key="item.file"
              :label="$t('monitor.appLog.batchOptionLabel', { time: item.uploadedAt, size: formatSize(item.size), extra: item.reason ? `，${item.reason}` : '' })"
              :value="item.file"
            />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('monitor.serverLog.keyword')">
          <el-input
            v-model="keyword"
            :placeholder="$t('monitor.appLog.keywordPlaceholder')"
            clearable
            style="width: 200px"
            :disabled="!content"
          />
        </el-form-item>
      </el-form>
      <el-alert
        type="info"
        :closable="false"
        show-icon
        :title="$t('monitor.appLog.uploadAlert')"
      />
    </el-card>

    <!-- 日志内容面板 -->
    <el-card v-if="content" shadow="never" class="result-card">
      <template #header>
        <div class="result-header">
          <span>
            {{ $t('monitor.appLog.logSummary', { name: userName, n: totalLines }) }}
            <el-tag v-if="truncated" type="warning" size="small" class="trunc-tag">
              {{ $t('monitor.appLog.truncatedTag', { kb: Math.round(size / 1024) }) }}
            </el-tag>
          </span>
        </div>
      </template>
      <div class="log-viewer">
        <div v-for="(line, index) in filteredLines" :key="index" class="log-line" :class="lineClass(line)">
          <span class="log-line-content">{{ line }}</span>
        </div>
        <el-empty v-if="!filteredLines.length" :description="$t('monitor.appLog.noMatchedLog')" :image-size="60" />
      </div>
    </el-card>
    <el-empty v-else-if="!userId" :description="$t('monitor.appLog.selectUserEmpty')" :image-size="80" />
    <el-empty v-else-if="!file" :description="$t('monitor.appLog.selectBatchEmpty')" :image-size="80" />
  </div>
</template>

<script setup name="AppLog">
import { computed, ref } from 'vue';
import { ElMessage } from 'element-plus';
import { useI18n } from 'vue-i18n';
import { getAppLogContent, listAppLogUploads, listAppLogUsers } from '@/api/monitor/appLog';

const { t } = useI18n();

// 用户清单与当前选择
const userOptions = ref([]);
const usersLoading = ref(false);
const userId = ref(null);
const userName = ref('');
// 上传批次
const uploadOptions = ref([]);
const uploadsLoading = ref(false);
const file = ref('');
// 内容状态
const content = ref('');
const size = ref(0);
const truncated = ref(false);
// 过滤
const keyword = ref('');

const filteredLines = computed(() => {
  const lines = content.value ? content.value.split('\n') : [];
  const kw = keyword.value.trim().toLowerCase();
  return kw ? lines.filter(line => line.toLowerCase().includes(kw)) : lines;
});

const totalLines = computed(() => {
  const lines = content.value ? content.value.split('\n') : [];
  const kw = keyword.value.trim().toLowerCase();
  return kw ? lines.filter(line => line.toLowerCase().includes(kw)).length : lines.length;
});

function lineClass(line) {
  if (line.includes('[ERROR]') || line.includes('| ERROR')) return 'line-error';
  if (line.includes('[WARN]') || line.includes('| WARNING')) return 'line-warning';
  return '';
}

function formatSize(sizeValue) {
  const value = Number(sizeValue || 0);
  if (value >= 1024 * 1024) return `${(value / 1024 / 1024).toFixed(1)} MB`;
  if (value >= 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${value} B`;
}

// 拉取有上传日志的用户清单，默认选最近上传的一位
async function loadUsers() {
  usersLoading.value = true;
  try {
    const res = await listAppLogUsers();
    userOptions.value = res.data || [];
    if (!userId.value && userOptions.value.length) {
      await selectUser(userOptions.value[0]);
    }
  } catch (e) {
    ElMessage.error(e.message || t('monitor.appLog.loadUsersFailed'));
  } finally {
    usersLoading.value = false;
  }
}

// 选中用户后拉取其上传批次，默认选最新一批
async function selectUser(user) {
  userId.value = user.userId;
  userName.value = user.userName || String(user.userId);
  file.value = '';
  content.value = '';
  uploadsLoading.value = true;
  try {
    const res = await listAppLogUploads(user.userId);
    uploadOptions.value = res.data || [];
    if (uploadOptions.value.length) {
      file.value = uploadOptions.value[0].file;
      await loadContent();
    }
  } catch (e) {
    ElMessage.error(e.message || t('monitor.appLog.loadUploadsFailed'));
  } finally {
    uploadsLoading.value = false;
  }
}

function handleUserChange(selectedUserId) {
  const user = userOptions.value.find(u => u.userId === selectedUserId);
  if (user) {
    selectUser(user);
  }
}

// 加载日志内容（默认尾部）
async function loadContent() {
  if (!userId.value || !file.value) return;
  try {
    const res = await getAppLogContent({ userId: userId.value, file: file.value, tailChars: 200000 });
    const data = res.data || {};
    content.value = data.content || '';
    size.value = data.size || 0;
    truncated.value = !!data.truncated;
  } catch (e) {
    ElMessage.error(e.message || t('monitor.appLog.readFailed'));
  }
}

loadUsers();
</script>

<style scoped>
.app-log-page .filter-card {
  margin-bottom: 12px;
}

.app-log-page .result-card :deep(.el-card__body) {
  padding: 0;
}

.result-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.trunc-tag {
  margin-left: 8px;
}

.log-viewer {
  height: calc(100vh - 360px);
  min-height: 320px;
  overflow: auto;
  background: #1e1e28;
  font-family: 'JetBrains Mono', Consolas, Menlo, monospace;
  font-size: 12px;
  line-height: 1.6;
  padding: 8px 0;
}

.log-line {
  display: flex;
  padding: 0 12px;
  white-space: pre-wrap;
  word-break: break-all;
}

.log-line-content {
  flex: 1;
  color: #c8c8d4;
}

.line-warning .log-line-content {
  color: #e6a23c;
}

.line-error .log-line-content {
  color: #f56c6c;
}
</style>
