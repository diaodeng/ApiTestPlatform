<script setup name="TicketDiagConfig">
  /**
   * 工单AI诊断配置管理页（工单域菜单）。
   *
   * 三个页签：
   * - 资源映射 / 排查知识：ai_diag_config_entry 的 CRUD，
   *   按四层作用域（global/project/module_common/module_project）维护，
   *   resource 条目 content 为 JSON 表单生成，knowledge 条目正文为 Markdown 编辑器；
   * - 字段字典：ai_diag_db_column_dict 的 CRUD（全局唯一键 db_key+table+column）；
   * - 解析预览：按项目+模块执行四层合并，调试配置生效结果。
   */
  import { getCurrentInstance, reactive, ref, onMounted, computed } from 'vue';
  import { View, Edit, Delete } from '@element-plus/icons-vue';
  import useAppStore from '@/store/modules/app';
  import MarkdownView from '@/components/common/MarkdownView.vue';
  import { useOptions } from '@/views/ticket/hooks/useOptions';
  import {
    listDiagEntries,
    createDiagEntry,
    editDiagEntry,
    deleteDiagEntry,
    resolveDiagContext,
    listDiagDicts,
    createDiagDict,
    editDiagDict,
    deleteDiagDict,
    parseDictDdl,
    batchImportDicts,
  } from '@/api/ticket/diagConfig';
  import { getTicketBackendLogConfig } from '@/api/ticket/logPull';
  import EntryForm from './EntryForm.vue';
  import ResourceDetail from './ResourceDetail.vue';
  import {
    emptyResourceFields, parseResourceContent, resourceFieldsFromContent,
    buildResourceContent, unsupportedResourceKeys, changedResourceKeys, previewPlaybookSteps,
  } from './resourceContent.js';
  import { parseEnumValues } from './enumValues.js';
  import { useI18n } from 'vue-i18n';

  const { proxy } = getCurrentInstance();
  const { t } = useI18n();
  const { projectOptions, loadProjectOptions, loadFormModuleOptions, formModuleOptions } = useOptions();

  // 设备判定：操作列在移动端收纳为「更多」三点下拉（与 AI 执行审计页同款交互）
  const appStore = useAppStore();
  const isMobile = computed(() => appStore.device === 'mobile');

  // 表单 label 宽度：英文文案比中文长，按当前语言动态调整
  const labelWidth = computed(() => (proxy?.$i18n?.locale === 'en' ? '150px' : '100px'));

  // ==================== 通用常量 ====================

  // 作用域选项：与后端 VO 常量一致（label/tip 用 getter 在访问时实时翻译）
  const scopeTypeOptions = [
    { value: 'global', get label() { return t('diagConfig.scope.global'); }, get tip() { return t('diagConfig.scope.globalTip'); } },
    { value: 'project', get label() { return t('diagConfig.scope.project'); }, get tip() { return t('diagConfig.scope.projectTip'); } },
    { value: 'module_common', get label() { return t('diagConfig.scope.moduleCommon'); }, get tip() { return t('diagConfig.scope.moduleCommonTip'); } },
    { value: 'module_project', get label() { return t('diagConfig.scope.moduleProject'); }, get tip() { return t('diagConfig.scope.moduleProjectTip'); } },
  ];

  // 资源类型选项：resource 条目可选
  const resourceTypeOptions = [
    { value: 'backend_app', get label() { return t('diagConfig.resourceType.backend_app'); } },
    { value: 'database', get label() { return t('diagConfig.resourceType.database'); } },
    { value: 'sqlite', get label() { return t('diagConfig.resourceType.sqlite'); } },
    { value: 'pos_log_profile', get label() { return t('diagConfig.resourceType.pos_log_profile'); } },
    { value: 'code_repo', get label() { return t('diagConfig.resourceType.code_repo'); } },
    { value: 'identifier', get label() { return t('diagConfig.resourceType.identifier'); } },
    { value: 'playbook', get label() { return t('diagConfig.resourceType.playbook'); } },
  ];

  // label 映射改为 getter 惰性取值，保持切换语言后无需刷新即可生效
  const resourceTypeLabelMap = new Proxy({}, { get: (target, key) => resourceTypeOptions.find(item => item.value === key)?.label });
  const scopeLabelMap = new Proxy({}, { get: (target, key) => scopeTypeOptions.find(item => item.value === key)?.label });

  // ==================== 条目页签状态 ====================

  const entryTabLoading = ref(false);
  const entryRows = ref([]);
  const entryTotal = ref(0);
  const entryQuery = reactive({
    pageNum: 1,
    pageSize: 20,
    entryType: '',
    scopeType: '',
    projectId: undefined,
    moduleCode: '',
    keyword: '',
  });

  const entryDialogVisible = ref(false);
  const entryDialogTitle = ref('');
  const entrySubmitting = ref(false);
  const resourceDetailVisible = ref(false);
  const resourceDetailRow = ref(null);
  const originalResourceContent = ref({});
  const unsupportedKeys = ref([]);
  // 条目表单：resource 与 knowledge 共用，按 entryType 联动
  const entryForm = reactive({
    entryId: undefined,
    scopeType: 'global',
    projectId: undefined,
    moduleCode: '',
    entryType: 'knowledge',
    resourceType: 'backend_app',
    resourceKey: '',
    title: '',
    // knowledge：Markdown 正文；resource：JSON 表单生成的对象
    contentMarkdown: '',
    // resource 表单字段（按 resourceType 联动显示）
    ...emptyResourceFields(),
    tags: '',
    sourceUrl: '',
    enabled: true,
    sort: 0,
    remark: '',
  });

  // 作用域联动：需要选项目的scope
  const entryNeedProject = computed(() => ['project', 'module_project'].includes(entryForm.scopeType));
  // 作用域联动：需要选模块编码的scope
  const entryNeedModule = computed(() => ['module_common', 'module_project'].includes(entryForm.scopeType));

  // ==================== 应用编码统一来源 ====================
  // 应用编码唯一权威来源 = 后端日志探查配置的应用注册表（工单管理→后端日志拉取→探查配置 apps），
  // 诊断配置此处只做"引用选择"，避免两处手输口径漂移；保留 allow-create 兜底（清单未及时维护时可手输）。
  const appCodeOptions = ref([]);
  const loadAppCodeOptions = () => {
    // 加载失败静默降级为纯手输（探查配置权限不足/未配置时不阻塞表单）
    getTicketBackendLogConfig()
      .then(res => {
        appCodeOptions.value = (res?.data?.apps || [])
          .filter(app => app && app.appCode && app.enabled !== false)
          .map(app => ({
            value: app.appCode,
            label: app.name ? `${app.name} (${app.appCode})` : app.appCode,
          }));
      })
      .catch(() => {
        appCodeOptions.value = [];
      });
  };
  // ==================== 条目列表 ====================

  const loadEntries = async () => {
    entryTabLoading.value = true;
    try {
      const params = {
        pageNum: entryQuery.pageNum,
        pageSize: entryQuery.pageSize,
      };
      if (entryQuery.entryType) params.entryType = entryQuery.entryType;
      if (entryQuery.scopeType) params.scopeType = entryQuery.scopeType;
      if (entryQuery.projectId) params.projectId = entryQuery.projectId;
      if (entryQuery.moduleCode) params.moduleCode = entryQuery.moduleCode;
      if (entryQuery.keyword) params.keyword = entryQuery.keyword;
      const res = await listDiagEntries(params);
      entryRows.value = res?.rows || [];
      entryTotal.value = res?.total || 0;
    } catch (e) {
      proxy.$modal.msgError(t('diagConfig.msg.loadEntriesFailed'));
    } finally {
      entryTabLoading.value = false;
    }
  };

  const searchEntries = () => {
    entryQuery.pageNum = 1;
    loadEntries();
  };

  // 切换作用域仅控制字段显示，不清理隐藏值；提交时依作用域组装有效字段。
  const handleEntryScopeChange = () => {
    if (entryNeedProject.value && entryForm.projectId) loadFormModuleOptions(entryForm.projectId);
  };

  // 项目变化时联动加载该项目模块选项
  const handleEntryProjectChange = projectId => {
    if (projectId) {
      loadFormModuleOptions(projectId);
    } else {
      formModuleOptions.value = [];
    }
  };

  // ==================== 条目表单 ====================

  const resetEntryForm = () => {
    Object.assign(entryForm, {
      entryId: undefined,
      scopeType: 'global',
      projectId: undefined,
      moduleCode: '',
      entryType: 'knowledge',
      resourceType: 'backend_app',
      resourceKey: '',
      title: '',
      contentMarkdown: '',
      ...emptyResourceFields(),
      tags: '',
      sourceUrl: '',
      enabled: true,
      sort: 0,
      remark: '',
    });
    originalResourceContent.value = {};
    unsupportedKeys.value = [];
  };

  /** 从列表行打开只读原始内容，非法 JSON 也可查看但不能表单保存。 */
  const openResourceDetail = row => {
    resourceDetailRow.value = row;
    resourceDetailVisible.value = true;
  };

  /** 解析预览兼容旧字符串响应；非法 JSON 只展示详情不误报步骤数。 */
  const previewPlaybookStepsSafe = content => {
    try {
      return previewPlaybookSteps(parseResourceContent(content));
    } catch {
      return [];
    }
  };

  const openCreateEntry = type => {
    resetEntryForm();
    entryForm.entryType = type;
    if (type === 'resource') {
      entryForm.resourceType = 'backend_app';
    }
    entryDialogTitle.value = type === 'resource' ? t('diagConfig.entry.addResourceTitle') : t('diagConfig.entry.addKnowledgeTitle');
    entryDialogVisible.value = true;
  };

  /** 编辑资源前校验原始内容，解析失败不打开可保存的空表单。 */
  const openEditEntry = row => {
    let resourceFields;
    let original;
    if (row.entryType === 'resource') {
      try {
        original = parseResourceContent(row.content);
        if (!resourceTypeOptions.some(item => item.value === row.resourceType)) {
          throw new Error(t('diagConfig.msg.unknownResourceType'));
        }
        resourceFields = resourceFieldsFromContent(original);
      } catch (error) {
        proxy.$modal.msgError(error.message);
        openResourceDetail(row);
        return;
      }
    }
    resetEntryForm();
    if (resourceFields) {
      originalResourceContent.value = original;
      unsupportedKeys.value = unsupportedResourceKeys(row.resourceType, original);
    }
    Object.assign(entryForm, {
      entryId: row.entryId,
      scopeType: row.scopeType,
      projectId: row.projectId && row.projectId !== '0' ? row.projectId : undefined,
      moduleCode: row.moduleCode || '',
      entryType: row.entryType,
      resourceType: row.resourceType || 'backend_app',
      resourceKey: row.resourceKey || '',
      title: row.title || '',
      tags: row.tags || '',
      sourceUrl: row.sourceUrl || '',
      enabled: row.enabled !== false,
      sort: row.sort || 0,
      remark: row.remark || '',
    });
    if (resourceFields) {
      Object.assign(entryForm, resourceFields);
    } else {
      entryForm.contentMarkdown = typeof row.content === 'string' ? row.content : '';
    }
    // 编辑时联动加载项目模块选项
    if (entryForm.projectId) {
      loadFormModuleOptions(entryForm.projectId);
    }
    entryDialogTitle.value = row.entryType === 'resource' ? t('diagConfig.entry.editResourceTitle') : t('diagConfig.entry.editKnowledgeTitle');
    entryDialogVisible.value = true;
  };

  const submitEntry = async () => {
    if (!entryForm.title.trim()) {
      proxy.$modal.msgWarning(t('diagConfig.msg.titleRequired'));
      return;
    }
    if (entryNeedProject.value && !entryForm.projectId) {
      proxy.$modal.msgWarning(t('diagConfig.msg.projectRequired'));
      return;
    }
    if (entryNeedModule.value && !entryForm.moduleCode.trim()) {
      proxy.$modal.msgWarning(t('diagConfig.msg.moduleCodeRequired'));
      return;
    }
    let content = '';
    if (entryForm.entryType === 'knowledge') {
      content = entryForm.contentMarkdown;
      if (!content.trim()) {
        proxy.$modal.msgWarning(t('diagConfig.msg.contentRequired'));
        return;
      }
    } else {
      const type = entryForm.resourceType;
      if ((type === 'backend_app' && !entryForm.appCode.trim()) ||
          (['database', 'sqlite'].includes(type) && !entryForm.dbKey.trim()) ||
          (type === 'identifier' && !entryForm.name.trim())) {
        proxy.$modal.msgWarning(t('diagConfig.msg.identifierRequired'));
        return;
      }
      if (type === 'playbook') {
        if (!entryForm.steps.length) {
          proxy.$modal.msgWarning(t('diagConfig.msg.playbookNeedStep'));
          return;
        }
        const invalidStep = entryForm.steps.findIndex(step => !String(step.title ?? '').trim());
        if (invalidStep >= 0) {
          proxy.$modal.msgWarning(t('diagConfig.msg.stepTitleRequired', { index: invalidStep + 1 }));
          return;
        }
      }
      let result;
      try {
        result = buildResourceContent(type, entryForm, originalResourceContent.value);
      } catch (error) {
        proxy.$modal.msgError(error.message);
        return;
      }
      const changes = changedResourceKeys(originalResourceContent.value, result);
      if (entryForm.entryId && (changes.length || unsupportedKeys.value.length)) {
        const changedTip = changes.length ? t('diagConfig.msg.changedFieldsTip', { fields: changes.join(t('diagConfig.msg.listSeparator')) }) : t('diagConfig.msg.noFieldChanges');
        const retainedTip = unsupportedKeys.value.length ? t('diagConfig.msg.retainedFieldsTip', { fields: unsupportedKeys.value.join(t('diagConfig.msg.listSeparator')) }) : '';
        try {
          await proxy.$modal.confirm(`${changedTip}${retainedTip}${t('diagConfig.msg.confirmSave')}`);
        } catch {
          return;
        }
      }
      // 新接口按资源对象提交，knowledge 仍保留 Markdown 字符串。
      content = result;
    }
    const payload = {
      scopeType: entryForm.scopeType,
      projectId: entryNeedProject.value ? entryForm.projectId : 0,
      moduleCode: entryNeedModule.value ? entryForm.moduleCode.trim() : '',
      entryType: entryForm.entryType,
      resourceType: entryForm.entryType === 'resource' ? entryForm.resourceType : '',
      resourceKey: entryForm.entryType === 'resource' ? entryForm.resourceKey.trim() : '',
      title: entryForm.title.trim(),
      content,
      tags: entryForm.tags.trim(),
      sourceUrl: entryForm.sourceUrl.trim(),
      enabled: entryForm.enabled,
      sort: entryForm.sort || 0,
      remark: entryForm.remark || '',
    };
    entrySubmitting.value = true;
    try {
      if (entryForm.entryId) {
        await editDiagEntry({ ...payload, entryId: entryForm.entryId });
        proxy.$modal.msgSuccess(t('ticketPages.common.saveSuccess'));
      } else {
        await createDiagEntry(payload);
        proxy.$modal.msgSuccess(t('diagConfig.msg.addSuccess'));
      }
      entryDialogVisible.value = false;
      loadEntries();
    } catch (e) {
      // request 拦截器已提示
    } finally {
      entrySubmitting.value = false;
    }
  };

  const handleDeleteEntry = row => {
    proxy.$modal
      .confirm(t('diagConfig.msg.deleteEntryConfirm', { title: row.title }))
      .then(async () => {
        await deleteDiagEntry(row.entryId);
        proxy.$modal.msgSuccess(t('ticketPages.common.deleteSuccess'));
        loadEntries();
      })
      .catch(() => {});
  };

  // 移动端「更多」下拉命令分发：详情（仅资源）/ 编辑 / 删除
  const handleEntryCommand = (command, row) => {
    if (command === 'detail') {
      openResourceDetail(row);
    } else if (command === 'edit') {
      openEditEntry(row);
    } else if (command === 'delete') {
      handleDeleteEntry(row);
    }
  };

  // ==================== 字段字典页签 ====================

  const dictTabLoading = ref(false);
  const dictRows = ref([]);
  const dictTotal = ref(0);
  const dictQuery = reactive({
    pageNum: 1,
    pageSize: 20,
    dbKey: '',
    tableName: '',
    keyword: '',
  });
  const dictDialogVisible = ref(false);
  const dictDialogTitle = ref('');
  const dictSubmitting = ref(false);
  const dictForm = reactive({
    dictId: undefined,
    dbKey: '',
    tableName: '',
    columnName: '',
    columnType: '',
    columnDesc: '',
    enumText: '',
    relatedModuleCodes: '',
    enabled: true,
  });

  const loadDicts = async () => {
    dictTabLoading.value = true;
    try {
      const params = { pageNum: dictQuery.pageNum, pageSize: dictQuery.pageSize };
      if (dictQuery.dbKey) params.dbKey = dictQuery.dbKey;
      if (dictQuery.tableName) params.tableName = dictQuery.tableName;
      if (dictQuery.keyword) params.keyword = dictQuery.keyword;
      const res = await listDiagDicts(params);
      dictRows.value = res?.rows || [];
      dictTotal.value = res?.total || 0;
    } catch (e) {
      proxy.$modal.msgError(t('diagConfig.msg.loadDictsFailed'));
    } finally {
      dictTabLoading.value = false;
    }
  };

  const searchDicts = () => {
    dictQuery.pageNum = 1;
    loadDicts();
  };

  const resetDictForm = () => {
    Object.assign(dictForm, {
      dictId: undefined,
      dbKey: '',
      tableName: '',
      columnName: '',
      columnType: '',
      columnDesc: '',
      enumText: '',
      relatedModuleCodes: '',
      enabled: true,
    });
  };

  const openCreateDict = () => {
    resetDictForm();
    dictDialogTitle.value = t('diagConfig.dict.addTitle');
    dictDialogVisible.value = true;
  };

  const openEditDict = row => {
    resetDictForm();
    Object.assign(dictForm, {
      dictId: row.dictId,
      dbKey: row.dbKey || '',
      tableName: row.tableName || '',
      columnName: row.columnName || '',
      columnType: row.columnType || '',
      columnDesc: row.columnDesc || '',
      enumText: Array.isArray(row.enumValues)
        ? row.enumValues.map(item => `${item.value ?? ''}=${item.meaning ?? ''}`).join('\n')
        : '',
      relatedModuleCodes: row.relatedModuleCodes || '',
      enabled: row.enabled !== false,
    });
    dictDialogTitle.value = t('diagConfig.dict.editTitle');
    dictDialogVisible.value = true;
  };

  const submitDict = async () => {
    if (!dictForm.dbKey.trim() || !dictForm.tableName.trim() || !dictForm.columnName.trim()) {
      proxy.$modal.msgWarning(t('diagConfig.msg.dictKeyRequired'));
      return;
    }
    if (!dictForm.columnDesc.trim()) {
      proxy.$modal.msgWarning(t('diagConfig.msg.dictDescRequired'));
      return;
    }
    let enumValues;
    try {
      enumValues = parseEnumValues(dictForm.enumText);
    } catch (error) {
      proxy.$modal.msgWarning(error.message);
      return;
    }
    const payload = {
      dbKey: dictForm.dbKey.trim(),
      tableName: dictForm.tableName.trim(),
      columnName: dictForm.columnName.trim(),
      columnType: dictForm.columnType.trim(),
      columnDesc: dictForm.columnDesc.trim(),
      enumValues,
      relatedModuleCodes: dictForm.relatedModuleCodes.trim(),
      enabled: dictForm.enabled,
    };
    dictSubmitting.value = true;
    try {
      if (dictForm.dictId) {
        await editDiagDict({ ...payload, dictId: dictForm.dictId });
        proxy.$modal.msgSuccess(t('ticketPages.common.saveSuccess'));
      } else {
        await createDiagDict(payload);
        proxy.$modal.msgSuccess(t('diagConfig.msg.addSuccess'));
      }
      dictDialogVisible.value = false;
      loadDicts();
    } catch (e) {
      // request 拦截器已提示
    } finally {
      dictSubmitting.value = false;
    }
  };

  const handleDeleteDict = row => {
    proxy.$modal
      .confirm(t('diagConfig.msg.deleteDictConfirm', { key: `${row.dbKey}.${row.tableName}.${row.columnName}` }))
      .then(async () => {
        await deleteDiagDict(row.dictId);
        proxy.$modal.msgSuccess(t('ticketPages.common.deleteSuccess'));
        loadDicts();
      })
      .catch(() => {});
  };

  // ==================== 字段字典 DDL 批量导入 ====================
  // 交互：粘贴 CREATE TABLE → 后端解析出候选行 → 用户确认/补含义 → 一次性落库

  const ddlDialogVisible = ref(false);
  const ddlImporting = ref(false);
  const ddlParsing = ref(false);
  const ddlForm = reactive({
    dbKey: '',
    ddlText: '',
  });
  // 解析确认列表：columnName/columnType/columnDesc/enumText（enumText 供用户编辑，提交时还原为枚举数组）
  const ddlRows = ref([]);
  // 解析出的表名（用户可改）
  const ddlTableName = ref('');
  const ddlRelatedModuleCodes = ref('');
  const ddlSkipExisting = ref(true);

  const openDdlImport = () => {
    Object.assign(ddlForm, { dbKey: dictQuery.dbKey || '', ddlText: '' });
    ddlRows.value = [];
    ddlTableName.value = '';
    ddlRelatedModuleCodes.value = '';
    ddlSkipExisting.value = true;
    ddlDialogVisible.value = true;
  };

  // DDL 解析：调后端解析 CREATE TABLE，候选行回填确认表格
  const handleParseDdl = async () => {
    if (!ddlForm.ddlText.trim()) {
      proxy.$modal.msgWarning(t('diagConfig.msg.ddlRequired'));
      return;
    }
    ddlParsing.value = true;
    try {
      const res = await parseDictDdl({ ddl: ddlForm.ddlText });
      const data = res?.data || {};
      const rows = Array.isArray(data.rows) ? data.rows : [];
      if (!rows.length) {
        proxy.$modal.msgWarning(t('diagConfig.msg.ddlNoFields'));
        return;
      }
      ddlRows.value = rows.map(row => ({
        columnName: row.columnName || '',
        columnType: row.columnType || '',
        columnDesc: row.columnDesc || '',
        // 枚举值转可编辑文本行（值=含义），meaning 默认与值相同
        enumText: Array.isArray(row.enumValues) ? row.enumValues.map(item => `${item.value}=${item.meaning}`).join('\n') : '',
      }));
      if (data.tableName && !ddlTableName.value) {
        ddlTableName.value = data.tableName;
      }
      proxy.$modal.msgSuccess(t('diagConfig.msg.ddlParsed', { count: rows.length }));
    } catch (e) {
      // request 拦截器已提示解析失败原因
    } finally {
      ddlParsing.value = false;
    }
  };

  // 移除确认列表中的一行（如生成列以外的冗余字段用户不想导入）
  const handleRemoveDdlRow = index => {
    ddlRows.value.splice(index, 1);
  };

  // 提交批量导入：含义为空的行默认用字段名占位，避免整批被拒
  const submitDdlImport = async () => {
    if (!ddlForm.dbKey.trim() || !ddlTableName.value.trim()) {
      proxy.$modal.msgWarning(t('diagConfig.msg.dbAndTableRequired'));
      return;
    }
    if (!ddlRows.value.length) {
      proxy.$modal.msgWarning(t('diagConfig.msg.parseFirst'));
      return;
    }
    let rows;
    try {
      rows = ddlRows.value.map((row, index) => {
        try {
          return {
            columnName: row.columnName,
            columnType: row.columnType || '',
            columnDesc: row.columnDesc.trim() || row.columnName,
            enumValues: parseEnumValues(row.enumText),
          };
        } catch (error) {
          throw new Error(`${t('diagConfig.msg.fieldPrefix', { name: row.columnName || index + 1 })}${error.message}`);
        }
      });
    } catch (error) {
      proxy.$modal.msgWarning(error.message);
      return;
    }
    const payload = {
      dbKey: ddlForm.dbKey.trim(),
      tableName: ddlTableName.value.trim(),
      skipExisting: ddlSkipExisting.value,
      relatedModuleCodes: ddlRelatedModuleCodes.value.trim(),
      rows,
    };
    ddlImporting.value = true;
    try {
      const res = await batchImportDicts(payload);
      const stat = res?.data || {};
      proxy.$modal.msgSuccess(res?.msg || t('diagConfig.msg.importSummary', { inserted: stat.inserted || 0, skipped: stat.skipped || 0 }));
      ddlDialogVisible.value = false;
      // 导入后按库+表刷新列表，方便立即看到结果
      dictQuery.dbKey = payload.dbKey;
      dictQuery.tableName = payload.tableName;
      dictQuery.pageNum = 1;
      loadDicts();
    } catch (e) {
      // request 拦截器已提示
    } finally {
      ddlImporting.value = false;
    }
  };

  // ==================== 解析预览页签 ====================

  const previewLoading = ref(false);
  const previewForm = reactive({ projectId: undefined, moduleCode: '' });
  const previewResult = ref(null);
  const previewActiveTab = ref('resources');

  const runPreview = async () => {
    if (!previewForm.projectId) {
      proxy.$modal.msgWarning(t('diagConfig.msg.projectRequired'));
      return;
    }
    previewLoading.value = true;
    try {
      const res = await resolveDiagContext({
        projectId: previewForm.projectId,
        moduleCode: previewForm.moduleCode || '',
      });
      previewResult.value = res?.data || null;
    } catch (e) {
      previewResult.value = null;
    } finally {
      previewLoading.value = false;
    }
  };

  const handlePreviewProjectChange = projectId => {
    previewForm.moduleCode = '';
    if (projectId) {
      loadFormModuleOptions(projectId);
    }
  };

  // ==================== 初始化 ====================

  onMounted(() => {
    loadProjectOptions();
    loadAppCodeOptions();
    loadEntries();
    loadDicts();
  });
</script>

<template>
  <div class="app-container">
    <el-tabs type="border-card">
      <!-- ==================== 页签1：条目（资源映射/排查知识） ==================== -->
      <el-tab-pane :label="$t('diagConfig.tab.entry')">
        <div class="toolbar-row">
          <el-select v-model="entryQuery.entryType" :placeholder="$t('diagConfig.filter.entryType')" clearable style="width: 130px" @change="searchEntries">
            <el-option :label="$t('diagConfig.entryType.resource')" value="resource" />
            <el-option :label="$t('diagConfig.entryType.knowledge')" value="knowledge" />
          </el-select>
          <el-select v-model="entryQuery.scopeType" :placeholder="$t('diagConfig.filter.scope')" clearable style="width: 160px" @change="searchEntries">
            <el-option v-for="item in scopeTypeOptions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
          <el-select v-model="entryQuery.moduleCode" :placeholder="$t('diagConfig.filter.moduleCode')" clearable filterable style="width: 160px" @change="searchEntries">
            <el-option v-for="code in [...new Set([...formModuleOptions.map(m => m.moduleCode), entryQuery.moduleCode].filter(Boolean))]" :key="code" :label="code" :value="code" />
          </el-select>
          <el-input v-model="entryQuery.keyword" :placeholder="$t('diagConfig.filter.keyword')" clearable style="width: 200px" @keyup.enter="searchEntries" />
          <el-button type="primary" icon="Search" @click="searchEntries">{{ $t('common.button.search') }}</el-button>
          <div class="toolbar-spacer" />
          <el-button type="primary" icon="Plus" @click="openCreateEntry('resource')">{{ $t('diagConfig.entry.addResource') }}</el-button>
          <el-button type="success" icon="Plus" @click="openCreateEntry('knowledge')">{{ $t('diagConfig.entry.addKnowledge') }}</el-button>
        </div>
        <el-table v-loading="entryTabLoading" :data="entryRows" border>
          <el-table-column :label="$t('diagConfig.table.title')" prop="title" min-width="180" show-overflow-tooltip />
          <el-table-column :label="$t('diagConfig.table.type')" width="90" align="center">
            <template #default="{ row }">
              <el-tag :type="row.entryType === 'resource' ? 'primary' : 'success'" size="small">
                {{ row.entryType === 'resource' ? $t('diagConfig.entryType.resourceShort') : $t('diagConfig.entryType.knowledgeShort') }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column :label="$t('diagConfig.table.scope')" width="150" align="center">
            <template #default="{ row }">{{ scopeLabelMap[row.scopeType] || row.scopeType }}</template>
          </el-table-column>
          <el-table-column :label="$t('diagConfig.table.resourceType')" width="110" align="center">
            <template #default="{ row }">{{ row.resourceType ? (resourceTypeLabelMap[row.resourceType] || row.resourceType) : '-' }}</template>
          </el-table-column>
          <el-table-column :label="$t('diagConfig.table.module')" prop="moduleCode" width="110" show-overflow-tooltip>
            <template #default="{ row }">{{ row.moduleCode || '-' }}</template>
          </el-table-column>
          <el-table-column :label="$t('diagConfig.table.tags')" prop="tags" width="140" show-overflow-tooltip>
            <template #default="{ row }">{{ row.tags || '-' }}</template>
          </el-table-column>
          <el-table-column :label="$t('diagConfig.table.enabled')" width="70" align="center">
            <template #default="{ row }">
              <el-tag :type="row.enabled ? 'success' : 'info'" size="small">{{ row.enabled ? $t('ticketPages.common.enabled') : $t('ticketPages.common.disabled') }}</el-tag>
            </template>
          </el-table-column>
          <!-- 操作列：PC 平铺不换行；移动端收纳为「更多」三点下拉，点击展开全部操作 -->
          <el-table-column :label="$t('ticketPages.common.actions')" :width="isMobile ? 70 : 240" align="center" fixed="right" class-name="op-column">
            <template #default="{ row }">
              <template v-if="!isMobile">
                <el-button v-if="row.entryType === 'resource'" link type="info" icon="View" @click="openResourceDetail(row)">{{ $t('ticketPages.common.detail') }}</el-button>
                <el-button link type="primary" icon="Edit" @click="openEditEntry(row)">{{ $t('common.button.edit') }}</el-button>
                <el-button link type="danger" icon="Delete" @click="handleDeleteEntry(row)">{{ $t('common.button.delete') }}</el-button>
              </template>
              <el-dropdown v-else trigger="click" @command="command => handleEntryCommand(command, row)">
                <el-button link type="primary" icon="MoreFilled" :title="$t('ticketPages.logPullRecord.action.moreActions')" :aria-label="$t('ticketPages.logPullRecord.action.moreActions')" />
                <template #dropdown>
                  <el-dropdown-menu>
                    <el-dropdown-item v-if="row.entryType === 'resource'" command="detail">
                      <el-icon><View /></el-icon>{{ $t('ticketPages.common.detail') }}
                    </el-dropdown-item>
                    <el-dropdown-item command="edit">
                      <el-icon><Edit /></el-icon>{{ $t('common.button.edit') }}
                    </el-dropdown-item>
                    <el-dropdown-item command="delete">
                      <el-icon><Delete /></el-icon>{{ $t('common.button.delete') }}
                    </el-dropdown-item>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>
            </template>
          </el-table-column>
        </el-table>
        <pagination v-show="entryTotal > 0" v-model:page="entryQuery.pageNum" v-model:limit="entryQuery.pageSize" :total="entryTotal" @pagination="loadEntries" />
      </el-tab-pane>

      <!-- ==================== 页签2：字段字典 ==================== -->
      <el-tab-pane :label="$t('diagConfig.tab.dict')">
        <div class="toolbar-row">
          <el-input v-model="dictQuery.dbKey" :placeholder="$t('diagConfig.filter.dbKey')" clearable style="width: 160px" @keyup.enter="searchDicts" />
          <el-input v-model="dictQuery.tableName" :placeholder="$t('diagConfig.filter.tableName')" clearable style="width: 160px" @keyup.enter="searchDicts" />
          <el-input v-model="dictQuery.keyword" :placeholder="$t('diagConfig.filter.dictKeyword')" clearable style="width: 180px" @keyup.enter="searchDicts" />
          <el-button type="primary" icon="Search" @click="searchDicts">{{ $t('common.button.search') }}</el-button>
          <div class="toolbar-spacer" />
          <el-button type="success" icon="Upload" @click="openDdlImport">{{ $t('diagConfig.dict.ddlImport') }}</el-button>
          <el-button type="primary" icon="Plus" @click="openCreateDict">{{ $t('diagConfig.dict.addField') }}</el-button>
        </div>
        <el-table v-loading="dictTabLoading" :data="dictRows" border>
          <el-table-column :label="$t('diagConfig.dict.db')" prop="dbKey" width="120" />
          <el-table-column :label="$t('diagConfig.dict.table')" prop="tableName" width="180" show-overflow-tooltip />
          <el-table-column :label="$t('diagConfig.dict.column')" prop="columnName" width="150" show-overflow-tooltip />
          <el-table-column :label="$t('diagConfig.dict.type')" prop="columnType" width="110" />
          <el-table-column :label="$t('diagConfig.dict.meaning')" prop="columnDesc" min-width="220" show-overflow-tooltip />
          <el-table-column :label="$t('diagConfig.dict.enum')" min-width="180" show-overflow-tooltip>
            <template #default="{ row }">
              <template v-if="Array.isArray(row.enumValues) && row.enumValues.length">
                <el-tag v-for="item in row.enumValues.slice(0, 4)" :key="item.value" size="small" type="info" style="margin-right: 4px">
                  {{ item.value }}={{ item.meaning }}
                </el-tag>
                <span v-if="row.enumValues.length > 4">…</span>
              </template>
              <span v-else>-</span>
            </template>
          </el-table-column>
          <el-table-column :label="$t('diagConfig.dict.relatedModules')" prop="relatedModuleCodes" width="130" show-overflow-tooltip>
            <template #default="{ row }">{{ row.relatedModuleCodes || '-' }}</template>
          </el-table-column>
          <el-table-column :label="$t('diagConfig.table.enabled')" width="70" align="center">
            <template #default="{ row }">
              <el-tag :type="row.enabled ? 'success' : 'info'" size="small">{{ row.enabled ? $t('ticketPages.common.enabled') : $t('ticketPages.common.disabled') }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column :label="$t('ticketPages.common.actions')" width="130" align="center" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" icon="Edit" @click="openEditDict(row)">{{ $t('common.button.edit') }}</el-button>
              <el-button link type="danger" icon="Delete" @click="handleDeleteDict(row)">{{ $t('common.button.delete') }}</el-button>
            </template>
          </el-table-column>
        </el-table>
        <pagination v-show="dictTotal > 0" v-model:page="dictQuery.pageNum" v-model:limit="dictQuery.pageSize" :total="dictTotal" @pagination="loadDicts" />
      </el-tab-pane>

      <!-- ==================== 页签3：解析预览 ==================== -->
      <el-tab-pane :label="$t('diagConfig.tab.preview')">
        <el-alert type="info" :closable="false" show-icon :title="$t('diagConfig.preview.alert')" style="margin-bottom: 12px" />
        <div class="toolbar-row">
          <el-select v-model="previewForm.projectId" :placeholder="$t('diagConfig.filter.project')" filterable style="width: 220px" @change="handlePreviewProjectChange">
            <el-option v-for="item in projectOptions" :key="item.projectId" :label="item.projectName" :value="item.projectId" />
          </el-select>
          <el-select v-model="previewForm.moduleCode" :placeholder="$t('diagConfig.filter.moduleCodeOptional')" clearable filterable style="width: 200px">
            <el-option v-for="item in formModuleOptions" :key="item.moduleCode" :label="`${item.moduleName || item.moduleCode} (${item.moduleCode})`" :value="item.moduleCode" />
          </el-select>
          <el-button type="primary" icon="View" :loading="previewLoading" @click="runPreview">{{ $t('diagConfig.preview.run') }}</el-button>
        </div>
        <template v-if="previewResult">
          <el-tabs v-model="previewActiveTab">
            <el-tab-pane :label="$t('diagConfig.preview.resourcesTab', { count: (previewResult.resolvedEntries || []).length })" name="resources">
              <el-empty v-if="!(previewResult.resolvedEntries || []).length" :description="$t('diagConfig.preview.noResources')" :image-size="60" />
              <el-table v-else :data="previewResult.resolvedEntries" border size="small">
                <el-table-column :label="$t('diagConfig.table.title')" prop="title" min-width="160" show-overflow-tooltip />
                <el-table-column :label="$t('diagConfig.table.resourceType')" width="110" align="center">
                  <template #default="{ row }">{{ resourceTypeLabelMap[row.resourceType] || row.resourceType }}</template>
                </el-table-column>
                <el-table-column :label="$t('diagConfig.preview.sourceScope')" width="130" align="center">
                  <template #default="{ row }">{{ scopeLabelMap[row.scopeType] || row.scopeType }}</template>
                </el-table-column>
                <el-table-column :label="$t('diagConfig.preview.overriddenSources')" min-width="130">
                  <template #default="{ row }">
                    <span v-if="row.overriddenSources && row.overriddenSources.length">{{ row.overriddenSources.map(s => scopeLabelMap[s] || s).join(t('diagConfig.msg.listSeparator')) }}</span>
                    <span v-else>-</span>
                  </template>
                </el-table-column>
                <el-table-column :label="$t('diagConfig.preview.content')" min-width="260">
                  <template #default="{ row }">
                    <template v-if="row.resourceType === 'playbook'">
                      <span>{{ $t('diagConfig.preview.playbookSteps', { count: previewPlaybookStepsSafe(row.content).length }) }}</span>
                      <span v-if="previewPlaybookStepsSafe(row.content).length">（{{ previewPlaybookStepsSafe(row.content).slice(0, 3).map(step => step.title).join(' → ') }}）</span>
                      <el-tag size="small" type="warning">{{ $t('diagConfig.preview.toolAuthTag') }}</el-tag>
                    </template>
                    <code v-else class="content-code">{{ typeof row.content === 'object' ? JSON.stringify(row.content) : row.content }}</code>
                    <el-button link type="primary" @click="openResourceDetail(row)">{{ $t('diagConfig.preview.viewDetail') }}</el-button>
                  </template>
                </el-table-column>
              </el-table>
            </el-tab-pane>
            <el-tab-pane :label="$t('diagConfig.preview.knowledgeTab', { count: (previewResult.knowledgeEntries || []).length })" name="knowledge">
              <el-empty v-if="!(previewResult.knowledgeEntries || []).length" :description="$t('diagConfig.preview.noKnowledge')" :image-size="60" />
              <el-collapse v-else>
                <el-collapse-item v-for="row in previewResult.knowledgeEntries" :key="row.entryId" :title="`${row.title}（${scopeLabelMap[row.scopeType] || row.scopeType}）`">
                  <MarkdownView :content="typeof row.content === 'string' ? row.content : JSON.stringify(row.content)" />
                </el-collapse-item>
              </el-collapse>
            </el-tab-pane>
            <el-tab-pane :label="$t('diagConfig.preview.dbDictTab', { count: (previewResult.dbDict || []).length })" name="dbDict">
              <el-empty v-if="!(previewResult.dbDict || []).length" :description="$t('diagConfig.preview.noDbDict')" :image-size="60" />
              <el-table v-else :data="previewResult.dbDict" border size="small">
                <el-table-column :label="$t('diagConfig.dict.db')" prop="dbKey" width="110" />
                <el-table-column :label="$t('diagConfig.dict.table')" prop="tableName" width="160" />
                <el-table-column :label="$t('diagConfig.dict.column')" prop="columnName" width="130" />
                <el-table-column :label="$t('diagConfig.dict.meaning')" prop="columnDesc" min-width="220" show-overflow-tooltip />
              </el-table>
            </el-tab-pane>
          </el-tabs>
          <div class="digest-row">{{ $t('diagConfig.preview.configDigest', { digest: previewResult.configDigest || $t('diagConfig.preview.noConfig') }) }}</div>
        </template>
      </el-tab-pane>
    </el-tabs>

    <!-- 资源与知识使用独立弹窗：知识正文及预览占满可视空间，footer 常驻。 -->
    <el-dialog v-model="entryDialogVisible" :title="entryDialogTitle" :width="entryForm.entryType === 'knowledge' ? '95vw' : 'min(95vw, 820px)'" :class="entryForm.entryType === 'knowledge' ? 'diag-knowledge-dialog' : 'diag-resource-dialog'" append-to-body destroy-on-close>
      <EntryForm :form="entryForm" :scope-options="scopeTypeOptions" :resource-options="resourceTypeOptions"
        :project-options="projectOptions" :module-options="formModuleOptions" :app-code-options="appCodeOptions"
        :unsupported-keys="unsupportedKeys" @scope-change="handleEntryScopeChange" @project-change="handleEntryProjectChange" />
      <template #footer>
        <el-button @click="entryDialogVisible = false">{{ $t('common.button.cancel') }}</el-button>
        <el-button type="primary" :loading="entrySubmitting" @click="submitEntry">{{ $t('common.button.save') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="resourceDetailVisible" :title="$t('diagConfig.dialog.resourceDetail')" width="min(95vw, 800px)" append-to-body>
      <ResourceDetail v-if="resourceDetailRow" :row="resourceDetailRow" />
    </el-dialog>

    <!-- ==================== 字段字典编辑弹窗 ==================== -->
    <el-dialog v-model="dictDialogVisible" :title="dictDialogTitle" width="620px" append-to-body destroy-on-close>
      <el-form :label-width="labelWidth">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item :label="$t('diagConfig.dict.dbKey')" required>
              <el-input v-model="dictForm.dbKey" :placeholder="$t('diagConfig.dict.dbKeyPlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('diagConfig.dict.tableName')" required>
              <el-input v-model="dictForm.tableName" :placeholder="$t('diagConfig.dict.tableNamePlaceholder')" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item :label="$t('diagConfig.dict.columnName')" required>
              <el-input v-model="dictForm.columnName" :placeholder="$t('diagConfig.dict.columnNamePlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('diagConfig.dict.columnType')">
              <el-input v-model="dictForm.columnType" :placeholder="$t('diagConfig.dict.columnTypePlaceholder')" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item :label="$t('diagConfig.dict.meaning')" required>
          <el-input v-model="dictForm.columnDesc" type="textarea" :rows="2" :placeholder="$t('diagConfig.dict.meaningPlaceholder')" />
        </el-form-item>
        <el-form-item :label="$t('diagConfig.dict.enumValues')">
          <el-input v-model="dictForm.enumText" type="textarea" :rows="3" :placeholder="$t('diagConfig.dict.enumValuesPlaceholder')" />
        </el-form-item>
        <el-form-item :label="$t('diagConfig.dict.relatedModules')">
          <el-input v-model="dictForm.relatedModuleCodes" :placeholder="$t('diagConfig.dict.relatedModulesPlaceholder')" />
        </el-form-item>
        <el-form-item :label="$t('diagConfig.dict.enabled')">
          <el-switch v-model="dictForm.enabled" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dictDialogVisible = false">{{ $t('common.button.cancel') }}</el-button>
        <el-button type="primary" :loading="dictSubmitting" @click="submitDict">{{ $t('common.button.save') }}</el-button>
      </template>
    </el-dialog>

    <!-- ==================== 字段字典 DDL 批量导入弹窗 ==================== -->
    <el-dialog v-model="ddlDialogVisible" :title="$t('diagConfig.ddl.title')" width="820px" append-to-body destroy-on-close>
      <el-alert
        type="info"
        :closable="false"
        show-icon
        :title="$t('diagConfig.ddl.alert')"
        style="margin-bottom: 12px"
      />
      <el-form :label-width="labelWidth">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item :label="$t('diagConfig.dict.dbKey')" required>
              <el-input v-model="ddlForm.dbKey" :placeholder="$t('diagConfig.ddl.dbKeyPlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('diagConfig.dict.tableName')">
              <el-input v-model="ddlTableName" :placeholder="$t('diagConfig.ddl.tableNamePlaceholder')" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item :label="$t('diagConfig.ddl.ddlText')">
          <el-input v-model="ddlForm.ddlText" type="textarea" :rows="6" :placeholder="$t('diagConfig.ddl.ddlTextPlaceholder')" />
        </el-form-item>
        <el-form-item label="">
          <el-button type="primary" :loading="ddlParsing" @click="handleParseDdl">{{ $t('diagConfig.ddl.parse') }}</el-button>
        </el-form-item>
        <template v-if="ddlRows.length">
          <el-form-item :label="$t('diagConfig.dict.relatedModules')">
            <el-input v-model="ddlRelatedModuleCodes" :placeholder="$t('diagConfig.ddl.relatedModulesPlaceholder')" />
          </el-form-item>
          <el-form-item :label="$t('diagConfig.ddl.existingRows')">
            <el-radio-group v-model="ddlSkipExisting">
              <el-radio :value="true">{{ $t('diagConfig.ddl.skip') }}</el-radio>
              <el-radio :value="false">{{ $t('diagConfig.ddl.abortOnError') }}</el-radio>
            </el-radio-group>
          </el-form-item>
          <el-form-item :label="$t('diagConfig.ddl.fieldConfirm')">
            <el-table :data="ddlRows" border size="small" max-height="360">
              <el-table-column :label="$t('diagConfig.dict.columnName')" prop="columnName" width="160" show-overflow-tooltip />
              <el-table-column :label="$t('diagConfig.table.type')" prop="columnType" width="150" show-overflow-tooltip />
              <el-table-column :label="$t('diagConfig.dict.meaning')" min-width="200">
                <template #default="{ row }">
                  <el-input v-model="row.columnDesc" size="small" :placeholder="$t('diagConfig.ddl.commentMissing')" />
                </template>
              </el-table-column>
              <el-table-column :label="$t('diagConfig.dict.enumValues')" min-width="180">
                <template #default="{ row }">
                  <el-input v-model="row.enumText" size="small" type="textarea" :rows="1" :placeholder="$t('diagConfig.ddl.enumPlaceholder')" />
                </template>
              </el-table-column>
              <el-table-column :label="$t('ticketPages.common.actions')" width="60" align="center">
                <template #default="{ $index }">
                  <el-button link type="danger" size="small" @click="handleRemoveDdlRow($index)">{{ $t('diagConfig.ddl.remove') }}</el-button>
                </template>
              </el-table-column>
            </el-table>
          </el-form-item>
        </template>
      </el-form>
      <template #footer>
        <el-button @click="ddlDialogVisible = false">{{ $t('common.button.cancel') }}</el-button>
        <el-button type="primary" :loading="ddlImporting" :disabled="!ddlRows.length" @click="submitDdlImport">{{ $t('diagConfig.ddl.import') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
  .toolbar-row {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 12px;
    flex-wrap: wrap;
  }

  .toolbar-spacer {
    flex: 1;
  }

  .content-code {
    font-size: 12px;
    word-break: break-all;
    color: #606266;
  }

  .digest-row {
    margin-top: 12px;
    font-size: 12px;
    color: #909399;
  }

  /* 操作列：PC 端操作按钮不换行，避免「详情 / 编辑 / 删除」折行挤压。
     注意不能写成 .op-column :deep(.cell)：td 由 ElTable 内部渲染、不带本组件
     的 data-v 属性，scoped 选择器命中不了；必须从带 data-v 的根节点向下 :deep。
     text-overflow 须改 clip：默认 ellipsis 会在按钮被轻微裁切时把「…」叠在图标上，
     造成"按钮只剩图标+三个点"的错觉；列宽 240 已按三个图标按钮实测余量放宽。 */
  .app-container :deep(.op-column .cell) {
    white-space: nowrap;
    text-overflow: clip;
  }
</style>

<style>
  /* append-to-body 的弹窗需使用全局类：头尾固定，表单正文独立滚动。 */
  .diag-knowledge-dialog.el-dialog, .diag-resource-dialog.el-dialog {
    display: flex;
    flex-direction: column;
    max-height: 90vh;
    max-height: 90dvh;
    margin-top: 5vh;
    margin-bottom: 0;
  }
  .diag-knowledge-dialog .el-dialog__body, .diag-resource-dialog .el-dialog__body {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
  }
  .diag-knowledge-dialog .el-dialog__footer, .diag-resource-dialog .el-dialog__footer {
    flex: none;
    border-top: 1px solid #ebeef5;
    padding-top: 10px;
  }
  .diag-knowledge-dialog .knowledge-body .md-editor { height: min(56vh, 650px); min-height: 260px; }
  .diag-knowledge-dialog .knowledge-body .md-editor__body { min-height: 0; overflow: hidden; }
  .diag-knowledge-dialog .knowledge-body .md-editor__input { min-height: 0; display: flex; flex-direction: column; }
  .diag-knowledge-dialog .knowledge-body .el-textarea__inner { flex: 1; height: 100%; min-height: 0 !important; overflow-y: auto; }
  .diag-knowledge-dialog .knowledge-body .md-editor__preview-body { overflow-y: auto; }
  @media (max-width: 600px) {
    .diag-knowledge-dialog.el-dialog, .diag-resource-dialog.el-dialog { width: 95vw !important; margin-top: 4vh; }
    .diag-knowledge-dialog .el-dialog__body, .diag-resource-dialog .el-dialog__body { padding: 10px; }
    .diag-knowledge-dialog .knowledge-body .md-editor { height: min(52vh, 520px); }
    .diag-knowledge-dialog .knowledge-body .md-editor__body { flex-direction: column; }
    .diag-knowledge-dialog .knowledge-body .md-editor__input,
    .diag-knowledge-dialog .knowledge-body .md-editor__preview { flex: 1; min-height: 0; }
    .diag-knowledge-dialog .knowledge-body .md-editor__preview { border-left: 0; border-top: 1px solid #e4e7ed; }
  }
</style>
