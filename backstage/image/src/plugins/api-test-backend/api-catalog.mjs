import { readFileSync, writeFileSync } from 'node:fs';
import { parse, parseAllDocuments } from 'yaml';

const { apiTest } = parse(readFileSync('/run/configmaps/backstage/app-config.integrations.yaml', 'utf8'));
const docs = parseAllDocuments(readFileSync(apiTest.catalog, 'utf8'));
const entities = docs.map(doc => {
  const entity = doc.toJS();
  const specFile = entity.spec.definition.$text;
  if (!/^[\w-]+\.(json|yaml)$/.test(specFile)) throw new Error('Invalid API contract filename');
  const source = readFileSync('examples/api/' + specFile, 'utf8');
  const server = entity.metadata.annotations?.['portal.example.org/test-server'];
  if (entity.metadata.name === 'grouper-portal') {
    const spec = parse(source);
    spec.servers = [{ url: new URL(server).origin }];
    entity.spec.definition = JSON.stringify(spec);
  } else if (specFile === 'scim.yaml' || entity.metadata.name === 'keycloak-admin') {
    const spec = parse(source);
    spec.servers = [{ url: specFile === 'scim.yaml' ? server : new URL(server).origin }];
    spec.components.securitySchemes ??= {};
    spec.components.securitySchemes.bearer = { type: 'http', scheme: 'bearer' };
    spec.security = [{ bearer: [] }];
    entity.spec.definition = JSON.stringify(spec);
  } else {
    entity.spec.definition = source;
  }
  return JSON.stringify(entity);
});
writeFileSync('/tmp/apis.yaml', entities.join('\n---\n') + '\n');
