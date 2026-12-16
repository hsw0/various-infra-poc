const { execFileSync } = require('node:child_process');

module.exports = function runtime(name) {
  return execFileSync(process.env.CONTAINER_ENGINE || 'docker', [
    'compose', 'exec', '-T', 'toolbox', 'poc-runtime', name,
  ]);
};
