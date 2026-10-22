import fs from 'node:fs/promises';
import path from 'node:path';
import { validateBytes } from 'gltf-validator';

let failed = false;
for (const file of ['train-interior.glb', 'carriage-shell.glb', 'seat-module.glb']) {
  const bytes = new Uint8Array(await fs.readFile(path.resolve('public/models', file)));
  const result = await validateBytes(bytes, { uri: file, maxIssues: 100 });
  console.log(file, JSON.stringify({
    errors: result.issues.numErrors,
    warnings: result.issues.numWarnings,
    infos: result.issues.numInfos,
    messages: result.issues.messages.filter((message) => message.severity <= 1),
  }, null, 2));
  failed ||= result.issues.numErrors > 0;
}
if (failed) process.exitCode = 1;
