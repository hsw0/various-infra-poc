import { execFileSync } from 'node:child_process';

export default function runtime(name: string): Buffer {
  return execFileSync(process.env.CONTAINER_ENGINE || './scripts/k8s/engine.py', [
    'exec', '-T', 'toolbox', 'poc-runtime', name,
  ]);
}
