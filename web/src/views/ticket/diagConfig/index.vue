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
  import MarkdownEditor from '@/components/common/MarkdownEditor.vue';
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
  import FormFieldHelp from '@/components/common/FormFieldHelp.vue';

  const { proxy } = getCurrentInstance();
  const { projectOptions, loadProjectOptions, loadFormModuleOptions, formModuleOptions } = useOptions();

  // ==================== 通用常量 ====================

  // 作用域选项：与后端 VO 常量一致
  const scopeTypeOptions = [
    { value: 'global', label: '各项目通用', tip: '所有项目共享' },
    { value: 'project', label: '独立项目', tip: '仅指定项目生效' },
    { value: 'module_common', label: '同类模块（跨项目）', tip: '按模块编码跨项目复用' },
    { value: 'module_project', label: '项目内模块', tip: '最具体，优先级最高' },
  ];

  // 资源类型选项：resource 条目可选
  const resourceTypeOptions = [
    { value: 'backend_app', label: '后端应用' },
    { value: 'database', label: '数据库' },
    { value: 'sqlite', label: 'POS本地库' },
    { value: 'pos_log_profile', label: 'POS日志档案' },
    { value: 'code_repo', label: '代码仓库' },
    { value: 'identifier', label: '业务标识' },
    { value: 'playbook', label: '排查手册' },
  ];

  const resourceTypeLabelMap = Object.fromEntries(resourceTypeOptions.map(item => [item.value, item.label]));
  const scopeLabelMap = Object.fromEntries(scopeTypeOptions.map(item => [item.value, item.label]));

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
    appCode: '',
    dbKey: '',
    dbKind: 'sqlite_snapshot',
    name: '',
    description: '',
    defaultWindowMinutes: undefined,
    commandDataType: 1,
    extractHintsText: '',
    accessDesc: '',
    appliesTo: '',
    playbookStepsText: '',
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
  // resource 条目按资源类型联动显示的字段
  const entryShowAppCode = computed(() => entryForm.entryType === 'resource' && entryForm.resourceType === 'backend_app');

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
  const entryShowDb = computed(() => entryForm.entryType === 'resource' && ['database', 'sqlite'].includes(entryForm.resourceType));
  const entryShowName = computed(() => entryForm.entryType === 'resource' && entryForm.resourceType === 'identifier');
  const entryShowPosProfile = computed(() => entryForm.entryType === 'resource' && entryForm.resourceType === 'pos_log_profile');
  // 代码仓库可选关联应用：下拉复用应用注册表，声明后 prompt 渲染挂到对应应用行下
  const entryShowRepoApp = computed(() => entryForm.entryType === 'resource' && entryForm.resourceType === 'code_repo');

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
      proxy.$modal.msgError('加载诊断配置条目失败');
    } finally {
      entryTabLoading.value = false;
    }
  };

  const searchEntries = () => {
    entryQuery.pageNum = 1;
    loadEntries();
  };

  // 作用域变化时联动清理无关字段
  const handleEntryScopeChange = () => {
    if (!entryNeedProject.value) {
      entryForm.projectId = undefined;
    }
    if (!entryNeedModule.value) {
      entryForm.moduleCode = '';
    }
  };

  // 项目变化时联动加载该项目模块选项
  const handleEntryProjectChange = projectId => {
    entryForm.moduleCode = '';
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
      appCode: '',
      dbKey: '',
      dbKind: 'sqlite_snapshot',
      name: '',
      description: '',
      defaultWindowMinutes: undefined,
      commandDataType: 1,
      extractHintsText: '',
      accessDesc: '',
      appliesTo: '',
      playbookStepsText: '',
      tags: '',
      sourceUrl: '',
      enabled: true,
      sort: 0,
      remark: '',
    });
  };

  // resource 表单字段 → content JSON 对象（按 resourceType 收敛）
  const buildResourceContent = () => {
    const type = entryForm.resourceType;
    const content = {};
    if (type === 'backend_app') {
      content.appCode = entryForm.appCode.trim();
      content.description = entryForm.description.trim();
      if (entryForm.accessDesc.trim()) content.accessDesc = entryForm.accessDesc.trim();
    } else if (type === 'database' || type === 'sqlite') {
      content.dbKey = entryForm.dbKey.trim();
      content.dbKind = type === 'sqlite' ? 'sqlite_snapshot' : entryForm.dbKind;
      content.description = entryForm.description.trim();
      if (entryForm.accessDesc.trim()) content.accessDesc = entryForm.accessDesc.trim();
    } else if (type === 'identifier') {
      content.name = entryForm.name.trim();
      content.description = entryForm.description.trim();
    } else if (type === 'code_repo') {
      // 代码仓库：可选关联应用编码（prompt 渲染时挂到对应应用行下）
      content.description = entryForm.description.trim();
      if (entryForm.appCode.trim()) content.appCode = entryForm.appCode.trim();
    } else if (type === 'playbook') {
      // 排查手册：适用场景 + 有序步骤（步骤文本按行解析，格式：步骤标题 | 要点 | 手段1,手段2）
      content.description = entryForm.description.trim();
      if (entryForm.appliesTo.trim()) content.appliesTo = entryForm.appliesTo.trim();
      const steps = entryForm.playbookStepsText
        .split('\n')
        .map(line => line.trim())
        .filter(Boolean)
        .map(line => {
          const [title, detail = '', hints = ''] = line.split('|').map(part => part.trim());
          const step = { title };
          if (detail) step.detail = detail;
          const toolHints = hints
            .split(/[，,]/)
            .map(item => item.trim())
            .filter(Boolean);
          if (toolHints.length) step.toolHints = toolHints;
          return step;
        });
      if (steps.length) content.steps = steps;
    } else if (type === 'pos_log_profile') {
      if (entryForm.commandDataType) content.commandDataType = entryForm.commandDataType;
      if (entryForm.defaultWindowMinutes) content.defaultWindowMinutes = entryForm.defaultWindowMinutes;
      content.description = entryForm.description.trim();
      const hints = entryForm.extractHintsText
        .split('\n')
        .map(item => item.trim())
        .filter(Boolean);
      if (hints.length) content.extractHints = hints;
    } else {
      content.description = entryForm.description.trim();
    }
    return content;
  };

  // content JSON 对象 → resource 表单字段（编辑回显）
  const fillResourceFormFromContent = content => {
    entryForm.appCode = content?.appCode || '';
    entryForm.dbKey = content?.dbKey || '';
    entryForm.dbKind = content?.dbKind || 'sqlite_snapshot';
    entryForm.name = content?.name || '';
    entryForm.description = content?.description || '';
    entryForm.defaultWindowMinutes = content?.defaultWindowMinutes;
    entryForm.commandDataType = content?.commandDataType || 1;
    entryForm.extractHintsText = Array.isArray(content?.extractHints) ? content.extractHints.join('\n') : '';
    entryForm.accessDesc = content?.accessDesc || '';
    entryForm.appliesTo = content?.appliesTo || '';
    // 步骤回显为单行文本（步骤标题 | 要点 | 手段1,手段2）
    entryForm.playbookStepsText = Array.isArray(content?.steps)
      ? content.steps
          .map(step => {
            if (!step?.title) return '';
            const detail = step.detail || '';
            const hints = Array.isArray(step.toolHints) ? step.toolHints.join(',') : '';
            return [step.title, detail, hints].filter(part => part !== '').join(' | ');
          })
          .filter(Boolean)
          .join('\n')
      : '';
  };

  const openCreateEntry = type => {
    resetEntryForm();
    entryForm.entryType = type;
    if (type === 'resource') {
      entryForm.resourceType = 'backend_app';
    }
    entryDialogTitle.value = type === 'resource' ? '新增资源映射' : '新增排查知识';
    entryDialogVisible.value = true;
  };

  const openEditEntry = row => {
    resetEntryForm();
    Object.assign(entryForm, {
      entryId: row.entryId,
      scopeType: row.scopeType,
      projectId: row.projectId && row.projectId !== '0' ? Number(row.projectId) : undefined,
      moduleCode: row.moduleCode || '',
      entryType: row.entryType,
      resourceType: row.resourceType || 'backend_app',
      resourceKey: row.resourceKey || '',
      title: row.title || '',
      tags: row.tags || '',
      sourceUrl: row.sourceUrl || '',
      enabled: row.enabled !== false,
      sort: row.sort || 0,
    });
    if (row.entryType === 'resource') {
      fillResourceFormFromContent(typeof row.content === 'object' ? row.content : null);
    } else {
      entryForm.contentMarkdown = typeof row.content === 'string' ? row.content : '';
    }
    // 编辑时联动加载项目模块选项
    if (entryForm.projectId) {
      loadFormModuleOptions(entryForm.projectId);
    }
    entryDialogTitle.value = row.entryType === 'resource' ? '编辑资源映射' : '编辑排查知识';
    entryDialogVisible.value = true;
  };

  const submitEntry = async () => {
    if (!entryForm.title.trim()) {
      proxy.$modal.msgWarning('标题不能为空');
      return;
    }
    if (entryNeedProject.value && !entryForm.projectId) {
      proxy.$modal.msgWarning('当前作用域必须选择项目');
      return;
    }
    if (entryNeedModule.value && !entryForm.moduleCode.trim()) {
      proxy.$modal.msgWarning('当前作用域必须填写模块编码');
      return;
    }
    let content = '';
    if (entryForm.entryType === 'knowledge') {
      content = entryForm.contentMarkdown.trim();
      if (!content) {
        proxy.$modal.msgWarning('知识正文不能为空');
        return;
      }
    } else {
      content = JSON.stringify(buildResourceContent());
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
        proxy.$modal.msgSuccess('保存成功');
      } else {
        await createDiagEntry(payload);
        proxy.$modal.msgSuccess('新增成功');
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
      .confirm(`确认删除配置条目「${row.title}」？`)
      .then(async () => {
        await deleteDiagEntry(row.entryId);
        proxy.$modal.msgSuccess('删除成功');
        loadEntries();
      })
      .catch(() => {});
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
      proxy.$modal.msgError('加载字段字典失败');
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
    dictDialogTitle.value = '新增字段字典';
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
    dictDialogTitle.value = '编辑字段字典';
    dictDialogVisible.value = true;
  };

  // 枚举文本 "4=UNKNOWN含义" 每行一条 → [{value, meaning}]
  const buildEnumValues = () => {
    const text = dictForm.enumText.trim();
    if (!text) return null;
    const items = text
      .split('\n')
      .map(line => line.trim())
      .filter(Boolean)
      .map(line => {
        const idx = line.indexOf('=');
        if (idx <= 0) return null;
        return { value: line.slice(0, idx).trim(), meaning: line.slice(idx + 1).trim() };
      })
      .filter(Boolean);
    return items.length ? items : null;
  };

  const submitDict = async () => {
    if (!dictForm.dbKey.trim() || !dictForm.tableName.trim() || !dictForm.columnName.trim()) {
      proxy.$modal.msgWarning('库标识/表名/字段名均不能为空');
      return;
    }
    if (!dictForm.columnDesc.trim()) {
      proxy.$modal.msgWarning('字段含义不能为空');
      return;
    }
    const payload = {
      dbKey: dictForm.dbKey.trim(),
      tableName: dictForm.tableName.trim(),
      columnName: dictForm.columnName.trim(),
      columnType: dictForm.columnType.trim(),
      columnDesc: dictForm.columnDesc.trim(),
      enumValues: buildEnumValues(),
      relatedModuleCodes: dictForm.relatedModuleCodes.trim(),
      enabled: dictForm.enabled,
    };
    dictSubmitting.value = true;
    try {
      if (dictForm.dictId) {
        await editDiagDict({ ...payload, dictId: dictForm.dictId });
        proxy.$modal.msgSuccess('保存成功');
      } else {
        await createDiagDict(payload);
        proxy.$modal.msgSuccess('新增成功');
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
      .confirm(`确认删除字段「${row.dbKey}.${row.tableName}.${row.columnName}」？`)
      .then(async () => {
        await deleteDiagDict(row.dictId);
        proxy.$modal.msgSuccess('删除成功');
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
      proxy.$modal.msgWarning('请先粘贴 CREATE TABLE 建表语句');
      return;
    }
    ddlParsing.value = true;
    try {
      const res = await parseDictDdl({ ddl: ddlForm.ddlText });
      const data = res?.data || {};
      const rows = Array.isArray(data.rows) ? data.rows : [];
      if (!rows.length) {
        proxy.$modal.msgWarning('未解析出字段定义');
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
      proxy.$modal.msgSuccess(`解析出 ${rows.length} 个字段，请确认含义后提交`);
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

  // 枚举文本 → [{value, meaning}]（与单行编辑口径一致）
  const buildDdlEnumValues = enumText => {
    const text = (enumText || '').trim();
    if (!text) return null;
    const items = text
      .split('\n')
      .map(line => line.trim())
      .filter(Boolean)
      .map(line => {
        const idx = line.indexOf('=');
        if (idx <= 0) return null;
        return { value: line.slice(0, idx).trim(), meaning: line.slice(idx + 1).trim() };
      })
      .filter(Boolean);
    return items.length ? items : null;
  };

  // 提交批量导入：含义为空的行默认用字段名占位，避免整批被拒
  const submitDdlImport = async () => {
    if (!ddlForm.dbKey.trim() || !ddlTableName.value.trim()) {
      proxy.$modal.msgWarning('库标识与表名均不能为空');
      return;
    }
    if (!ddlRows.value.length) {
      proxy.$modal.msgWarning('请先解析 DDL 生成字段行');
      return;
    }
    const payload = {
      dbKey: ddlForm.dbKey.trim(),
      tableName: ddlTableName.value.trim(),
      skipExisting: ddlSkipExisting.value,
      relatedModuleCodes: ddlRelatedModuleCodes.value.trim(),
      rows: ddlRows.value.map(row => ({
        columnName: row.columnName,
        columnType: row.columnType || '',
        columnDesc: row.columnDesc.trim() || row.columnName,
        enumValues: buildDdlEnumValues(row.enumText),
      })),
    };
    ddlImporting.value = true;
    try {
      const res = await batchImportDicts(payload);
      const stat = res?.data || {};
      proxy.$modal.msgSuccess(res?.msg || `导入完成：新增 ${stat.inserted || 0} 条，跳过 ${stat.skipped || 0} 条`);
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
      proxy.$modal.msgWarning('请选择项目');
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
      <el-tab-pane label="资源配置与排查知识">
        <div class="toolbar-row">
          <el-select v-model="entryQuery.entryType" placeholder="条目类型" clearable style="width: 130px" @change="searchEntries">
            <el-option label="资源映射" value="resource" />
            <el-option label="排查知识" value="knowledge" />
          </el-select>
          <el-select v-model="entryQuery.scopeType" placeholder="作用域" clearable style="width: 160px" @change="searchEntries">
            <el-option v-for="item in scopeTypeOptions" :key="item.value" :label="item.label" :value="item.value" />
          </el-select>
          <el-select v-model="entryQuery.moduleCode" placeholder="模块编码" clearable filterable style="width: 160px" @change="searchEntries">
            <el-option v-for="code in [...new Set([...formModuleOptions.map(m => m.moduleCode), entryQuery.moduleCode].filter(Boolean))]" :key="code" :label="code" :value="code" />
          </el-select>
          <el-input v-model="entryQuery.keyword" placeholder="标题/标签/内容关键词" clearable style="width: 200px" @keyup.enter="searchEntries" />
          <el-button type="primary" icon="Search" @click="searchEntries">搜索</el-button>
          <div class="toolbar-spacer" />
          <el-button type="primary" icon="Plus" @click="openCreateEntry('resource')">新增资源映射</el-button>
          <el-button type="success" icon="Plus" @click="openCreateEntry('knowledge')">新增排查知识</el-button>
        </div>
        <el-table v-loading="entryTabLoading" :data="entryRows" border>
          <el-table-column label="标题" prop="title" min-width="180" show-overflow-tooltip />
          <el-table-column label="类型" width="90" align="center">
            <template #default="{ row }">
              <el-tag :type="row.entryType === 'resource' ? 'primary' : 'success'" size="small">
                {{ row.entryType === 'resource' ? '资源' : '知识' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="作用域" width="150" align="center">
            <template #default="{ row }">{{ scopeLabelMap[row.scopeType] || row.scopeType }}</template>
          </el-table-column>
          <el-table-column label="资源类型" width="110" align="center">
            <template #default="{ row }">{{ row.resourceType ? (resourceTypeLabelMap[row.resourceType] || row.resourceType) : '-' }}</template>
          </el-table-column>
          <el-table-column label="模块" prop="moduleCode" width="110" show-overflow-tooltip>
            <template #default="{ row }">{{ row.moduleCode || '-' }}</template>
          </el-table-column>
          <el-table-column label="标签" prop="tags" width="140" show-overflow-tooltip>
            <template #default="{ row }">{{ row.tags || '-' }}</template>
          </el-table-column>
          <el-table-column label="启用" width="70" align="center">
            <template #default="{ row }">
              <el-tag :type="row.enabled ? 'success' : 'info'" size="small">{{ row.enabled ? '启用' : '停用' }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="130" align="center" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" icon="Edit" @click="openEditEntry(row)">编辑</el-button>
              <el-button link type="danger" icon="Delete" @click="handleDeleteEntry(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
        <pagination v-show="entryTotal > 0" v-model:page="entryQuery.pageNum" v-model:limit="entryQuery.pageSize" :total="entryTotal" @pagination="loadEntries" />
      </el-tab-pane>

      <!-- ==================== 页签2：字段字典 ==================== -->
      <el-tab-pane label="数据库字段字典">
        <div class="toolbar-row">
          <el-input v-model="dictQuery.dbKey" placeholder="库标识如 pos_db" clearable style="width: 160px" @keyup.enter="searchDicts" />
          <el-input v-model="dictQuery.tableName" placeholder="表名" clearable style="width: 160px" @keyup.enter="searchDicts" />
          <el-input v-model="dictQuery.keyword" placeholder="字段/含义关键词" clearable style="width: 180px" @keyup.enter="searchDicts" />
          <el-button type="primary" icon="Search" @click="searchDicts">搜索</el-button>
          <div class="toolbar-spacer" />
          <el-button type="success" icon="Upload" @click="openDdlImport">DDL导入</el-button>
          <el-button type="primary" icon="Plus" @click="openCreateDict">新增字段</el-button>
        </div>
        <el-table v-loading="dictTabLoading" :data="dictRows" border>
          <el-table-column label="库" prop="dbKey" width="120" />
          <el-table-column label="表" prop="tableName" width="180" show-overflow-tooltip />
          <el-table-column label="字段" prop="columnName" width="150" show-overflow-tooltip />
          <el-table-column label="类型" prop="columnType" width="110" />
          <el-table-column label="含义" prop="columnDesc" min-width="220" show-overflow-tooltip />
          <el-table-column label="枚举" min-width="180" show-overflow-tooltip>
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
          <el-table-column label="关联模块" prop="relatedModuleCodes" width="130" show-overflow-tooltip>
            <template #default="{ row }">{{ row.relatedModuleCodes || '-' }}</template>
          </el-table-column>
          <el-table-column label="启用" width="70" align="center">
            <template #default="{ row }">
              <el-tag :type="row.enabled ? 'success' : 'info'" size="small">{{ row.enabled ? '启用' : '停用' }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="130" align="center" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" icon="Edit" @click="openEditDict(row)">编辑</el-button>
              <el-button link type="danger" icon="Delete" @click="handleDeleteDict(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
        <pagination v-show="dictTotal > 0" v-model:page="dictQuery.pageNum" v-model:limit="dictQuery.pageSize" :total="dictTotal" @pagination="loadDicts" />
      </el-tab-pane>

      <!-- ==================== 页签3：解析预览 ==================== -->
      <el-tab-pane label="解析预览">
        <el-alert type="info" :closable="false" show-icon title="按项目+模块执行四层作用域合并，预览实际注入 AI 分析的知识内容。资源按高层覆盖低层，知识全量合并。" style="margin-bottom: 12px" />
        <div class="toolbar-row">
          <el-select v-model="previewForm.projectId" placeholder="项目" filterable style="width: 220px" @change="handlePreviewProjectChange">
            <el-option v-for="item in projectOptions" :key="item.projectId" :label="item.projectName" :value="item.projectId" />
          </el-select>
          <el-select v-model="previewForm.moduleCode" placeholder="模块编码（可空）" clearable filterable style="width: 200px">
            <el-option v-for="item in formModuleOptions" :key="item.moduleCode" :label="`${item.moduleName || item.moduleCode} (${item.moduleCode})`" :value="item.moduleCode" />
          </el-select>
          <el-button type="primary" icon="View" :loading="previewLoading" @click="runPreview">执行解析</el-button>
        </div>
        <template v-if="previewResult">
          <el-tabs v-model="previewActiveTab">
            <el-tab-pane :label="`生效资源（${(previewResult.resolvedEntries || []).length}）`" name="resources">
              <el-empty v-if="!(previewResult.resolvedEntries || []).length" description="无生效资源" :image-size="60" />
              <el-table v-else :data="previewResult.resolvedEntries" border size="small">
                <el-table-column label="标题" prop="title" min-width="160" show-overflow-tooltip />
                <el-table-column label="资源类型" width="110" align="center">
                  <template #default="{ row }">{{ resourceTypeLabelMap[row.resourceType] || row.resourceType }}</template>
                </el-table-column>
                <el-table-column label="来源作用域" width="130" align="center">
                  <template #default="{ row }">{{ scopeLabelMap[row.scopeType] || row.scopeType }}</template>
                </el-table-column>
                <el-table-column label="被覆盖来源" min-width="130">
                  <template #default="{ row }">
                    <span v-if="row.overriddenSources && row.overriddenSources.length">{{ row.overriddenSources.map(s => scopeLabelMap[s] || s).join('、') }}</span>
                    <span v-else>-</span>
                  </template>
                </el-table-column>
                <el-table-column label="内容" min-width="260">
                  <template #default="{ row }">
                    <code class="content-code">{{ typeof row.content === 'object' ? JSON.stringify(row.content) : row.content }}</code>
                  </template>
                </el-table-column>
              </el-table>
            </el-tab-pane>
            <el-tab-pane :label="`排查知识（${(previewResult.knowledgeEntries || []).length}）`" name="knowledge">
              <el-empty v-if="!(previewResult.knowledgeEntries || []).length" description="无排查知识" :image-size="60" />
              <el-collapse v-else>
                <el-collapse-item v-for="row in previewResult.knowledgeEntries" :key="row.entryId" :title="`${row.title}（${scopeLabelMap[row.scopeType] || row.scopeType}）`">
                  <MarkdownView :content="typeof row.content === 'string' ? row.content : JSON.stringify(row.content)" />
                </el-collapse-item>
              </el-collapse>
            </el-tab-pane>
            <el-tab-pane :label="`字段字典（${(previewResult.dbDict || []).length}）`" name="dbDict">
              <el-empty v-if="!(previewResult.dbDict || []).length" description="无关联字段字典" :image-size="60" />
              <el-table v-else :data="previewResult.dbDict" border size="small">
                <el-table-column label="库" prop="dbKey" width="110" />
                <el-table-column label="表" prop="tableName" width="160" />
                <el-table-column label="字段" prop="columnName" width="130" />
                <el-table-column label="含义" prop="columnDesc" min-width="220" show-overflow-tooltip />
              </el-table>
            </el-tab-pane>
          </el-tabs>
          <div class="digest-row">配置摘要指纹：{{ previewResult.configDigest || '（无配置）' }}</div>
        </template>
      </el-tab-pane>
    </el-tabs>

    <!-- ==================== 条目编辑弹窗 ==================== -->
    <el-dialog v-model="entryDialogVisible" :title="entryDialogTitle" width="780px" append-to-body destroy-on-close>
      <el-form label-width="110px">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="作用域" required>
              <el-select v-model="entryForm.scopeType" @change="handleEntryScopeChange">
                <el-option v-for="item in scopeTypeOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="条目类型" required>
              <el-radio-group v-model="entryForm.entryType" :disabled="!!entryForm.entryId">
                <el-radio-button value="knowledge">排查知识</el-radio-button>
                <el-radio-button value="resource">资源映射</el-radio-button>
              </el-radio-group>
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col v-if="entryNeedProject" :span="12">
            <el-form-item label="项目" required>
              <el-select v-model="entryForm.projectId" filterable @change="handleEntryProjectChange">
                <el-option v-for="item in projectOptions" :key="item.projectId" :label="item.projectName" :value="item.projectId" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col v-if="entryNeedModule" :span="12">
            <el-form-item label="模块" required>
              <el-select v-model="entryForm.moduleCode" filterable allow-create default-first-option placeholder="选择或输入模块编码">
                <el-option v-for="item in formModuleOptions" :key="item.moduleCode" :label="`${item.moduleName || item.moduleCode} (${item.moduleCode})`" :value="item.moduleCode" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="标题" required>
              <el-input v-model="entryForm.title" maxlength="200" placeholder="列表展示与关键词匹配" />
            </el-form-item>
          </el-col>
          <el-col v-if="entryForm.entryType === 'resource'" :span="12">
            <el-form-item label="资源类型" required>
              <el-select v-model="entryForm.resourceType" :disabled="!!entryForm.entryId">
                <el-option v-for="item in resourceTypeOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>

        <!-- resource 条目：按资源类型联动表单 -->
        <template v-if="entryForm.entryType === 'resource'">
          <el-row :gutter="12">
            <el-col v-if="entryShowAppCode" :span="12">
              <el-form-item label="应用编码" required>
                <!-- 控件+问号同行：flex 容器包裹（select 占满剩余宽度，问号固定右侧） -->
                <div class="control-with-help">
                  <el-select
                    v-model="entryForm.appCode"
                    filterable
                    allow-create
                    default-first-option
                    placeholder="从探查配置选择，或手动输入"
                    style="flex: 1; min-width: 0"
                  >
                    <el-option v-for="item in appCodeOptions" :key="item.value" :label="item.label" :value="item.value" />
                  </el-select>
                  <FormFieldHelp content="应用编码的唯一权威来源是「同步自动化配置页 → 来源与拉取 → 后端日志探查卡 → 应用注册表（apps）」，探查与 AI 取证均按它匹配实例，此处下拉选择即保证口径一致；清单未覆盖时可直接键入新编码，清单为空请先到上述入口维护。" />
                </div>
              </el-form-item>
            </el-col>
            <el-col v-if="entryShowDb" :span="12">
              <el-form-item label="数据库标识" required>
                <el-input v-model="entryForm.dbKey" placeholder="如 pos_db / payment_db" />
              </el-form-item>
            </el-col>
            <el-col v-if="entryShowName" :span="12">
              <el-form-item label="标识名" required>
                <el-input v-model="entryForm.name" placeholder="如 tid / order_no" />
              </el-form-item>
            </el-col>
            <el-col v-if="entryShowRepoApp" :span="12">
              <el-form-item label="关联应用">
                <div class="control-with-help">
                  <el-select
                    v-model="entryForm.appCode"
                    filterable
                    allow-create
                    clearable
                    default-first-option
                    placeholder="可选：选择该仓库对应的应用编码"
                    style="flex: 1; min-width: 0"
                  >
                    <el-option v-for="item in appCodeOptions" :key="item.value" :label="item.label" :value="item.value" />
                  </el-select>
                  <FormFieldHelp content="声明该仓库对应的后端应用后，AI 提示词中会把仓库挂到对应应用条目下展示（应用→仓库对应关系一目了然）；留空则独立成行。" />
                </div>
              </el-form-item>
            </el-col>
          </el-row>
          <el-form-item v-if="entryForm.entryType === 'resource' && entryForm.resourceType === 'playbook'" label="适用场景">
            <el-input v-model="entryForm.appliesTo" placeholder="AI 据此判断工单是否适用该手册，如：工单含支付超时且订单待支付" />
          </el-form-item>
          <el-form-item v-if="entryForm.entryType === 'resource' && entryForm.resourceType === 'playbook'" label="排查步骤">
            <el-input
              v-model="entryForm.playbookStepsText"
              type="textarea"
              :rows="6"
              placeholder="每行一步，格式：步骤标题 | 执行要点 | 取证手段1,取证手段2（手段如 query_datastore/pull_backend_logs，可省略）"
            />
            <div class="form-tip">步骤按行顺序注入 AI 提示词；要点与手段可选。AI 匹配适用场景后按步骤顺序取证。</div>
          </el-form-item>
          <el-form-item v-if="entryForm.entryType === 'resource'" label="资源键">
            <el-input v-model="entryForm.resourceKey" placeholder="覆盖合并键，留空用标题" />
          </el-form-item>
          <el-form-item label="说明">
            <el-input v-model="entryForm.description" type="textarea" :rows="2" placeholder="资源职责说明（注入 prompt）" />
          </el-form-item>
          <el-row :gutter="12">
            <el-col v-if="entryShowPosProfile" :span="12">
              <el-form-item label="数据类型">
                <el-radio-group v-model="entryForm.commandDataType">
                  <el-radio :value="1">日志</el-radio>
                  <el-radio :value="2">DB</el-radio>
                </el-radio-group>
              </el-form-item>
            </el-col>
            <el-col v-if="entryShowPosProfile" :span="12">
              <el-form-item label="默认时间窗">
                <el-input-number v-model="entryForm.defaultWindowMinutes" :min="5" :max="1440" controls-position="right" style="width: 160px" />
                <span class="form-tip">分钟</span>
              </el-form-item>
            </el-col>
          </el-row>
          <el-form-item v-if="entryShowPosProfile" label="提取要点">
            <el-input v-model="entryForm.extractHintsText" type="textarea" :rows="2" placeholder="每行一条，如：提取TID" />
          </el-form-item>
          <el-form-item v-if="entryShowDb" label="查询入口">
            <el-input v-model="entryForm.accessDesc" placeholder="查询方式说明（只读查询入口描述）" />
          </el-form-item>
        </template>

        <!-- knowledge 条目：Markdown 编辑器 -->
        <el-form-item v-if="entryForm.entryType === 'knowledge'" label="知识正文" required>
          <MarkdownEditor v-model="entryForm.contentMarkdown" :rows="14" placeholder="排查经验正文，支持 Markdown" />
        </el-form-item>

        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="标签">
              <el-input v-model="entryForm.tags" placeholder="逗号分隔，如：支付,超时,tid" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="原文链接">
              <el-input v-model="entryForm.sourceUrl" placeholder="飞书等文档链接（备查）" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="排序">
              <el-input-number v-model="entryForm.sort" :min="0" controls-position="right" style="width: 140px" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="启用">
              <el-switch v-model="entryForm.enabled" />
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>
      <template #footer>
        <el-button @click="entryDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="entrySubmitting" @click="submitEntry">保存</el-button>
      </template>
    </el-dialog>

    <!-- ==================== 字段字典编辑弹窗 ==================== -->
    <el-dialog v-model="dictDialogVisible" :title="dictDialogTitle" width="620px" append-to-body destroy-on-close>
      <el-form label-width="100px">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="库标识" required>
              <el-input v-model="dictForm.dbKey" placeholder="如 pos_db" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="表名" required>
              <el-input v-model="dictForm.tableName" placeholder="如 payment_record；库级描述用 __db__" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="字段名" required>
              <el-input v-model="dictForm.columnName" placeholder="字段名；表级描述用 __table__" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="数据类型">
              <el-input v-model="dictForm.columnType" placeholder="如 TEXT / INTEGER" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="含义" required>
          <el-input v-model="dictForm.columnDesc" type="textarea" :rows="2" placeholder="字段业务含义" />
        </el-form-item>
        <el-form-item label="枚举值">
          <el-input v-model="dictForm.enumText" type="textarea" :rows="3" placeholder="每行一条：值=含义，如&#10;4=UNKNOWN=请求已发出未确认结果" />
        </el-form-item>
        <el-form-item label="关联模块">
          <el-input v-model="dictForm.relatedModuleCodes" placeholder="模块编码逗号分隔，控制按模块注入" />
        </el-form-item>
        <el-form-item label="启用">
          <el-switch v-model="dictForm.enabled" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dictDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="dictSubmitting" @click="submitDict">保存</el-button>
      </template>
    </el-dialog>

    <!-- ==================== 字段字典 DDL 批量导入弹窗 ==================== -->
    <el-dialog v-model="ddlDialogVisible" title="DDL 导入字段字典" width="820px" append-to-body destroy-on-close>
      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="粘贴 MySQL CREATE TABLE 建表语句，解析出字段清单后确认提交；COMMENT 作为字段含义，缺失的可补填；生成列与索引定义自动跳过。"
        style="margin-bottom: 12px"
      />
      <el-form label-width="100px">
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="库标识" required>
              <el-input v-model="ddlForm.dbKey" placeholder="如 cpos_df，须与数据库资源的数据库标识一致" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="表名">
              <el-input v-model="ddlTableName" placeholder="解析后自动回填，可修改" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="建表语句">
          <el-input v-model="ddlForm.ddlText" type="textarea" :rows="6" placeholder="CREATE TABLE `sale` ( ... ) ENGINE=InnoDB COMMENT='销售订单';" />
        </el-form-item>
        <el-form-item label="">
          <el-button type="primary" :loading="ddlParsing" @click="handleParseDdl">解析</el-button>
        </el-form-item>
        <template v-if="ddlRows.length">
          <el-form-item label="关联模块">
            <el-input v-model="ddlRelatedModuleCodes" placeholder="模块编码逗号分隔，整批共用，留空对所有模块可见" />
          </el-form-item>
          <el-form-item label="已存在行">
            <el-radio-group v-model="ddlSkipExisting">
              <el-radio :value="true">跳过</el-radio>
              <el-radio :value="false">报错中断</el-radio>
            </el-radio-group>
          </el-form-item>
          <el-form-item label="字段确认">
            <el-table :data="ddlRows" border size="small" max-height="360">
              <el-table-column label="字段名" prop="columnName" width="160" show-overflow-tooltip />
              <el-table-column label="类型" prop="columnType" width="150" show-overflow-tooltip />
              <el-table-column label="含义" min-width="200">
                <template #default="{ row }">
                  <el-input v-model="row.columnDesc" size="small" placeholder="COMMENT 缺失，请补填" />
                </template>
              </el-table-column>
              <el-table-column label="枚举值" min-width="180">
                <template #default="{ row }">
                  <el-input v-model="row.enumText" size="small" type="textarea" :rows="1" placeholder="每行：值=含义（可空）" />
                </template>
              </el-table-column>
              <el-table-column label="操作" width="60" align="center">
                <template #default="{ $index }">
                  <el-button link type="danger" size="small" @click="handleRemoveDdlRow($index)">移除</el-button>
                </template>
              </el-table-column>
            </el-table>
          </el-form-item>
        </template>
      </el-form>
      <template #footer>
        <el-button @click="ddlDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="ddlImporting" :disabled="!ddlRows.length" @click="submitDdlImport">导入</el-button>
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

  /* 控件与问号同行（探查页 control-with-tip 同款）：控件占满剩余宽度，问号固定不换行 */
  .control-with-help {
    display: flex;
    align-items: center;
    gap: 4px;
    width: 100%;
  }

  .content-code {
    font-size: 12px;
    word-break: break-all;
    color: #606266;
  }

  .form-tip {
    margin-left: 8px;
    color: #909399;
    font-size: 12px;
  }

  .digest-row {
    margin-top: 12px;
    font-size: 12px;
    color: #909399;
  }
</style>
