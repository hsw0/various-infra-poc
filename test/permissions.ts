import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import type { PortalProduct } from './portal-types.ts';

export interface PermissionRequest {
  form: string;
  title: string;
  description: string;
  approvers: string[];
  targets: string[];
  service?: string;
  name?: string;
  client?: string;
  icon?: string;
  url?: string | null;
  directoryGroup?: string;
  eligible?: string;
}

interface Catalog {
  directories: Record<string, { service: string; directory: string; workspace: string }>;
  licenseOperators: string[];
  automaticServices: { id: string; name: string; keywords: string[]; accountProvisioningGroup: string }[];
  requests: Record<string, PermissionRequest>;
  products: PortalProduct[];
}

// Read the same generated catalog as Grouper, once per test run. Help needs no live stack.
let loaded: Catalog | undefined;
function catalog(): Catalog {
  if (loaded) return loaded;
  const result = spawnSync(process.env.CONTAINER_ENGINE || './scripts/k8s/engine.py', [
    'exec', '-T', 'grouper-web', 'cat', '/run/configmaps/catalog/permissions.json',
  ], { encoding: 'utf8', stdio: 'pipe', timeout: 30000 });
  if (result.status !== 0) throw new Error('Grouper의 권한 설정을 읽을 수 없습니다.');
  let data: Catalog;
  try {
    data = JSON.parse(result.stdout);
  } catch {
    throw new Error('Grouper 권한 설정의 JSON 형식을 확인하세요.');
  }
  assert.ok(data?.requests && data.directories && Array.isArray(data.products) && Array.isArray(data.licenseOperators),
    'Grouper 권한 설정에 신청 항목, 서비스 또는 좌석 담당자 목록이 없습니다.');
  const services = new Set<string>();
  for (const product of data.products) {
    assert.ok(typeof product.id === 'string' && /^[a-z][a-z0-9-]{0,45}[a-z0-9]$/.test(product.id) &&
      !services.has(product.id),
      '서비스 식별자 형식과 중복 여부를 확인하세요.');
    services.add(product.id);
    if (product.seats) {
      assert.ok(product.fulfillment === 'groupBudget' || product.fulfillment === 'manual',
        '좌석 정책의 배정 방식을 확인하세요.');
      assert.ok(product.group === 'app:' + product.id + ':users' && product.seats && product.approvers?.length,
        '좌석 서비스의 그룹, 좌석 종류 및 담당자 설정을 확인하세요.');
    } else {
      assert.ok(!('group' in product || 'seats' in product || 'approvers' in product || 'canRequest' in product),
        '일반 권한의 신청 조건과 승인자는 권한별로 설정하세요.');
    }
  }
  for (const [group, rule] of Object.entries(data.requests)) {
    if (rule.service === undefined) {
      assert.ok(/^access:[A-Za-z][A-Za-z0-9]{0,47}$/.test(group), '사내 앱 그룹 이름 또는 대상 서비스 설정을 확인하세요.');
      continue;
    }
    const match = /^access:([^:]+):[A-Za-z][A-Za-z0-9]{0,47}$/.exec(group);
    assert.ok(match && match[1] === rule.service && services.has(rule.service),
      '권한 그룹 이름과 대상 서비스 설정을 확인하세요.');
  }
  loaded = data;
  return data;
}

export const requests = () => catalog().requests;
export const directories = () => Object.values(catalog().directories);
export const automaticServices = () => catalog().automaticServices;
export function slack() {
  const item = automaticServices().find(service => service.id === 'slack');
  assert.ok(item, 'Missing the configured Slack test service');
  return item;
}
export const products = () => catalog().products;
export const licenseOperators = () => catalog().licenseOperators;

export function applications() {
  return Object.entries(requests()).flatMap(([group, rule]) => {
    if (!rule.directoryGroup) return [];
    const { client, name, icon } = rule;
    assert.ok(client && name && icon, rule.title + ' 포털 연결 설정을 확인하세요.');
    return [{ ...rule, group, client, name, icon }];
  });
}

export function application(input?: string) {
  const tool = applications().find(item => input ? [item.group, item.name, item.client].includes(input) : !item.eligible);
  assert.ok(tool, '실행 중인 권한 설정에 등록된 사내 도구를 선택하세요.');
  return tool;
}
