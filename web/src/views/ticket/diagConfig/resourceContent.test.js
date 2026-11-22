import test from 'node:test';
import assert from 'node:assert/strict';
import {
  parseResourceContent, emptyResourceFields, resourceFieldsFromContent,
  buildResourceContent, unsupportedResourceKeys, changedResourceKeys, previewPlaybookSteps,
} from './resourceContent.js';
import { parseEnumValues } from './enumValues.js';

/** 七类资源均须接受旧 JSON 字符串与新对象，保留扩展键并归一已知蛇形键。 */
test('七类资源无损往返、已知字段 snake/camel 归一', () => {
  const fixtures = {
    backend_app: { app_code: 'pay', default_log_paths: ['/var/log/a', '/var/log/b'], access_desc: '远端' },
    database: { db_key: 'order', db_kind: 'readonly_mysql', access_desc: '只读' },
    sqlite: { db_key: 'pos', db_kind: 'sqlite_snapshot' },
    pos_log_profile: { command_data_type: 2, default_window_minutes: 30, extract_hints: ['提取TID'] },
    code_repo: { repo_url: 'https://git.example/repo.git', default_branch: 'main', purpose: 'POS服务', app_code: 'pos' },
    identifier: { name: 'tid' },
    playbook: { applies_to: '支付超时', steps: [{ title: '找交易', detail: '从日志查 | 保留', tool_hints: ['pull_pos_logs'], newStepKey: 2 }] },
  };
  for (const [type, fixture] of Object.entries(fixtures)) {
    const source = { ...fixture, description: '说明', customNested: { k: [1, 2] } };
    const parsed = parseResourceContent(JSON.stringify(source));
    const fields = resourceFieldsFromContent(parsed);
    const saved = buildResourceContent(type, fields, parsed);
    assert.deepEqual(saved.customNested, source.customNested, type);
    assert.deepEqual(unsupportedResourceKeys(type, saved), ['customNested'], type);
    assert.deepEqual(parseResourceContent(saved), saved, type);
    for (const snake of ['app_code', 'db_key', 'db_kind', 'repo_url', 'default_branch', 'tool_hints']) {
      if (snake === 'tool_hints') continue;
      assert.equal(Object.hasOwn(saved, snake), false, `${type}.${snake}`);
    }
    if (type === 'playbook') {
      assert.equal(saved.steps[0].detail, '从日志查 | 保留');
      assert.deepEqual(saved.steps[0].toolHints, ['pull_pos_logs']);
      assert.equal(saved.steps[0].newStepKey, 2);
    }
  }
});

/** 旧一步手册支持只写标题；步骤可排序/删除后的顺序由输入数组决定。 */
test('Playbook 兼容 title-only、空与有序步骤', () => {
  const content = { steps: [{ title: '旧步骤' }, { title: '后续', detail: '两行\n| 不丢失' }] };
  const fields = resourceFieldsFromContent(content);
  assert.deepEqual(buildResourceContent('playbook', fields, content), content);
  fields.steps.reverse();
  assert.deepEqual(previewPlaybookSteps(buildResourceContent('playbook', fields, content)).map(step => step.title), ['后续', '旧步骤']);
  fields.steps.pop();
  assert.equal(buildResourceContent('playbook', fields, content).steps.length, 1);
  assert.deepEqual(buildResourceContent('playbook', { ...emptyResourceFields(), steps: [] }).steps, []);
});

/** 已有扩展键不会被默默删除，非法 JSON/数组绝不回退为空对象。 */
test('非法内容阻止覆盖且保存差异可见', () => {
  for (const value of ['{broken', '[]', 'null', { _raw: 'x', _parseError: true }]) {
    assert.throws(() => parseResourceContent(value), /阻止编辑覆盖/);
  }
  assert.deepEqual(changedResourceKeys({ extra: 1 }, { extra: 1, appCode: 'a' }), ['appCode']);
});

/** 失效枚举行明确报错，不吞掉用户输入；含多个等号的含义保持原样。 */
test('枚举行严格校验和首个等号切分', () => {
  assert.deepEqual(parseEnumValues('4=UNKNOWN=未确认\n\n5=完成'), [{ value: '4', meaning: 'UNKNOWN=未确认' }, { value: '5', meaning: '完成' }]);
  assert.equal(parseEnumValues(' \n '), null);
  for (const invalid of ['4=正常\n坏行', '=空值', '5= ']) assert.throws(() => parseEnumValues(invalid), /第 .* 行无效/);
});
